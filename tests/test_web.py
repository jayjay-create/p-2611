"""The seam `haushalt/web.py`: replies and refusals over HTTP."""

import json
from collections.abc import Iterator
from http.client import HTTPConnection
from pathlib import Path
from typing import Any

import pytest
from serving import serving
from world import World, cancellation, maintenance

from haushalt import drafts
from haushalt.web import Server

DRAFT = {
    "kind": "maintenance",
    "title": "Heizung",
    "note": "",
    "first_due": "2027-03-01",
    "every": {"n": 1, "unit": "years"},
    "mode": "after_completion",
    "lead_days": None,
}


@pytest.fixture
def site(tmp_path: Path) -> Iterator[tuple[World, Server]]:
    with serving(tmp_path) as found:
        yield found


def ask(
    server: Server,
    method: str,
    path: str,
    body: object = None,
    headers: dict[str, str | None] | None = None,
) -> tuple[int, Any]:
    """A request as the page sends it; `headers` replaces one, or drops it with None."""
    sent: dict[str, str | None] = {
        "Host": server.host,
        "X-Haushalt-Token": getattr(server, "token", ""),
    }
    if method != "GET":
        sent |= {
            "Content-Type": "application/json",
            "X-Haushalt": "1",
            "Origin": server.origin,
        }
    sent |= headers or {}
    connection = HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
    try:
        content = body if isinstance(body, bytes) else json.dumps(body).encode()
        connection.putrequest(method, path, skip_host=True)
        for name, value in sent.items():
            if value is not None:
                connection.putheader(name, value)
        if method != "GET":
            connection.putheader("Content-Length", str(len(content)))
        connection.endheaders(content if method != "GET" else None)
        response = connection.getresponse()
        answer = response.read()
        is_json = response.headers["Content-Type"] == "application/json"
        return response.status, json.loads(answer) if is_json else answer.decode()
    finally:
        connection.close()


def writes(world: World) -> list[tuple[str, str, object]]:
    item = world.item("Heizung")
    entry = item.ref.entry
    return [
        ("POST", "/api/entries", DRAFT),
        ("PUT", f"/api/entries/{entry}", DRAFT | {"title": "Anders"}),
        ("POST", "/api/tick", {"entry": entry, "key": item.ref.key}),
        ("POST", f"/api/entries/{entry}/cancel", None),
        ("DELETE", f"/api/entries/{entry}", None),
        ("POST", "/api/preview", DRAFT),
    ]


@pytest.mark.parametrize(
    "headers",
    [
        {"X-Haushalt": None},
        {"Content-Type": "text/plain"},
        {"Content-Type": None},
        {"Origin": None},
        {"Origin": "http://evil.example"},
        {"Origin": "null"},
        {"Host": "evil.example:{port}"},  # another name, the right port
        {"Host": "localhost:{port}"},
        {"Host": None},
    ],
)
def test_a_write_that_is_not_the_pages_is_refused(
    site: tuple[World, Server], headers: dict[str, str | None]
) -> None:
    world, server = site
    world.home.add(maintenance())
    before = world.data.read_bytes()
    port = str(server.server_address[1])
    headers = {name: value and value.replace("{port}", port) for name, value in headers.items()}
    for method, path, body in writes(world):
        status, _ = ask(server, method, path, body, headers)
        assert status == 403, (method, path)
    assert world.data.read_bytes() == before


@pytest.mark.parametrize("host", ["evil.example:{port}", "localhost:{port}", "evil.example", None])
def test_a_read_with_another_host_is_refused(site: tuple[World, Server], host: str | None) -> None:
    world, server = site
    world.home.add(maintenance())
    entry = world.item("Heizung").ref.entry
    host = host and host.replace("{port}", str(server.server_address[1]))
    for path in ("/", "/app.js", "/api/wall", f"/api/entries/{entry}"):
        status, answer = ask(server, "GET", path, headers={"Host": host})
        assert status == 403, path
        assert "Heizung" not in str(answer)


def test_the_replies(site: tuple[World, Server]) -> None:
    _, server = site
    status, wall = ask(server, "GET", "/api/wall")
    assert status == 200 and wall["empty"] and len(wall["months"]) == 12
    status, preview = ask(server, "POST", "/api/preview", DRAFT)
    assert (status, preview["dates"][0]) == (200, "01.03.2027")
    status, wall = ask(server, "POST", "/api/entries", DRAFT)
    assert status == 200
    ref = wall["months"][2]["items"][0]["ref"]
    entry = ref["entry"]
    assert ask(server, "GET", f"/api/entries/{entry}") == (200, DRAFT | {"lead_days": 7})
    status, wall = ask(server, "PUT", f"/api/entries/{entry}", DRAFT | {"title": "Therme"})
    assert wall["months"][2]["items"][0]["title"] == "Therme"
    status, wall = ask(server, "POST", "/api/tick", ref)
    assert [item["due"] for item in wall["beyond"]] == ["2028-01-04"]
    status, wall = ask(server, "DELETE", f"/api/entries/{entry}")
    assert status == 200 and wall["empty"]
    assert ask(server, "GET", f"/api/entries/{entry}")[0] == 404
    assert ask(server, "POST", f"/api/entries/{entry}/cancel")[0] == 404
    assert ask(server, "GET", "/api/nothing")[0] == 404
    assert ask(server, "GET", "/../store.py")[0] == 404


@pytest.mark.parametrize(
    ("body", "field"),
    [
        (DRAFT | {"title": ""}, "title"),
        (DRAFT | {"first_due": "2027-02-30"}, "first_due"),
        (DRAFT | {"first_due": ""}, "first_due"),
        (DRAFT | {"every": {"n": "drei", "unit": "years"}}, "every"),
        (DRAFT | {"every": {"n": 10**30, "unit": "years"}}, "every"),
        (DRAFT | {"lead_days": "bald"}, "lead_days"),
        (DRAFT | {"kind": "party"}, "kind"),
        ([1], "kind"),
        (b"{", "kind"),
        (b"[" * 40000, "kind"),
        (DRAFT | {"ignored": "x" * 70000}, "kind"),  # sound but for its size
    ],
)
def test_invalid_input_is_answered_at_the_field(
    site: tuple[World, Server], body: object, field: str
) -> None:
    world, server = site
    status, answer = ask(server, "POST", "/api/entries", body)
    assert (status, answer["field"]) == (400, field)
    assert answer["message"]
    assert not world.data.exists()


def test_a_damaged_data_file_refuses_writes(site: tuple[World, Server]) -> None:
    world, server = site
    world.data.parent.mkdir(exist_ok=True)
    world.data.write_bytes(b"{")
    status, answer = ask(server, "POST", "/api/entries", DRAFT)
    assert status == 503 and "beschädigt" in answer["message"]
    assert world.data.read_bytes() == b"{"
    assert drafts.parse(DRAFT)


@pytest.mark.parametrize("token", [None, "", "0" * 64, "ä"])
def test_without_the_secret_no_data_is_read_or_written(
    site: tuple[World, Server], token: str | None
) -> None:
    world, server = site
    world.home.add(maintenance())
    before = world.data.read_bytes()
    entry = world.item("Heizung").ref.entry
    reads: list[tuple[str, str, object]] = [
        ("GET", "/api/wall", None),
        ("GET", f"/api/entries/{entry}", None),
    ]
    for method, path, body in reads + writes(world):
        status, answer = ask(server, method, path, body, {"X-Haushalt-Token": token})
        assert status == 401, (method, path)
        assert "Heizung" not in str(answer)
    assert world.data.read_bytes() == before


def test_a_mistaken_tick_on_a_contract_is_taken_back_with_change(
    site: tuple[World, Server],
) -> None:
    world, server = site
    world.home.add(cancellation("Strom"))
    world.tick("Strom")
    entry = world.entry_id("Strom")
    _, draft = ask(server, "GET", f"/api/entries/{entry}")
    ask(server, "PUT", f"/api/entries/{entry}", draft | {"title": "Gas"})
    assert world.dues("Gas") == ["2028-09-30"]  # a change of the name takes nothing back
    status, _ = ask(server, "PUT", f"/api/entries/{entry}", draft | {"reopen": True})
    assert status == 200
    assert world.dues("Strom") == ["2027-09-30"]
    assert ask(server, "GET", f"/api/entries/{entry}")[1]["ticked"] is None


def test_a_ticked_contract_without_renewal_stays_on_the_page(site: tuple[World, Server]) -> None:
    world, server = site
    world.home.add(cancellation("Strom", renewal=None))
    world.tick("Strom")
    _, wall = ask(server, "GET", "/api/wall")
    assert "Strom" in json.dumps(wall) and not wall["empty"]
    assert [i["can"] for i in wall["done"]] == [["change", "cancel", "delete"]]


def test_an_overdue_entry_of_an_earlier_month_is_not_a_date_of_this_one(
    site: tuple[World, Server],
) -> None:
    world, server = site
    world.home.add(maintenance("alt", "2026-11-05"))
    world.home.add(maintenance("neu", "2027-01-02"))
    _, wall = ask(server, "GET", "/api/wall")
    assert [i["title"] for i in wall["months"][0]["items"]] == ["neu"]
    assert [(i["title"], i["tone"], i["due_text"]) for i in wall["earlier"]] == [
        ("alt", "overdue", "05.11.2026")
    ]
