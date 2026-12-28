"""The seam `Bridge.call`: what is foreign stays as it is."""

import ast
import contextlib
import json
import plistlib
import random
from collections.abc import Callable
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from world import World, cancellation, inspection, maintenance

from haushalt import install
from haushalt.drafts import Draft
from haushalt.household import Unknown

PACKAGE = Path(__file__).parent.parent / "haushalt"


class Foreign:
    """Reminders that are not the tool's, planted and then compared."""

    def __init__(self, world: World) -> None:
        self.world = world
        fake = world.fake
        self.other = fake.add_list("Einkauf")
        self.same_name = fake.add_list("Haushalt")  # a list of the person's with our name
        self.ids = {
            fake.add_item(self.other, title="Milch"),
            fake.add_item(self.same_name, title="Heizung bis 01.03."),
        }
        self.copied: set[str] = set()

    def plant(self) -> None:
        """An unmarked item and one with an unknown marker in our list, and copies of our
        markers in another."""
        ours = self.own_list()
        fake = self.world.fake
        self.ids.add(fake.add_item(ours, title="Heizung bis 01.03.", notes="von Hand"))
        self.ids.add(fake.add_item(ours, title="fremd", url="haushalt-tool://r/r_0000000000000000"))
        self.copy_marker()

    def copy_marker(self) -> None:
        for item in self.world.fake.lists()[self.own_list()]["items"].values():
            if item["url"] and item["url"] not in self.copied:
                self.copied.add(item["url"])
                self.ids.add(self.world.fake.add_item(self.other, **item))

    def own_list(self) -> str:
        found: str = json.loads(self.world.data.read_bytes())["list"]["id"]
        return found

    def snapshot(self) -> dict[str, Any]:
        return {
            item_id: (list_id, item)
            for list_id, found in self.world.fake.lists().items()
            for item_id, item in found["items"].items()
            if item_id in self.ids
        }


class Flaky:
    """The bridge of a process that now and then dies at a write. It notes each write
    aimed at a foreign item: asking is wrong already, whatever the other side answers."""

    def __init__(
        self, world: World, chance: random.Random, foreign: Foreign, aimed: list[Any]
    ) -> None:
        self.world = world
        self.chance = chance
        self.foreign = foreign
        self.aimed = aimed

    def call(self, request: dict[str, Any]) -> dict[str, Any]:
        if request["op"] in ("save", "remove"):
            if request["item"] in self.foreign.ids:
                self.aimed.append(request)
            if self.chance.random() < 0.1:
                if self.chance.random() < 0.5:
                    self.world.fake.call(request)
                raise Crash
        return self.world.fake.call(request)


class Crash(BaseException):
    pass


@pytest.mark.parametrize("seed", range(40))
def test_no_sequence_touches_a_foreign_reminder(tmp_path: Path, seed: int) -> None:
    chance = random.Random(seed)
    world = World(tmp_path)
    foreign = Foreign(world)
    aimed: list[Any] = []

    def restart() -> None:
        world.restart(Flaky(world, chance, foreign, aimed))

    restart()
    drafts: list[Callable[..., Draft]] = [maintenance, inspection, cancellation]

    def run() -> None:
        try:
            world.run()
        except Crash:
            restart()

    while not (world.data.exists() and json.loads(world.data.read_bytes())["list"]["id"]):
        run()
    foreign.plant()
    before = foreign.snapshot()

    def step() -> None:
        items = world.items()
        own = [r for r in world.reminders() if r["id"] not in foreign.ids]
        action = chance.choice(
            [
                "add",
                "add",
                "change",
                "tick",
                "phone",
                "swipe",
                "cancel",
                "delete",
                "access",
                "copy",
                "run",
                "run",
                "later",
                "later",
            ]
        )
        if action == "add":
            day = world.today + timedelta(days=chance.randint(-30, 60))
            make = chance.choice(drafts)
            if make is cancellation:
                end = day + timedelta(days=100)
                world.home.add(cancellation(f"E{chance.randint(0, 3)}", end.isoformat()))
            else:
                world.home.add(make(f"E{chance.randint(0, 3)}", day.isoformat()))
        elif action == "change" and items:
            entry = chance.choice(items).ref.entry
            draft = world.home.entry(entry)
            world.home.change(entry, replace(draft, title=f"E{chance.randint(0, 3)} neu"))
        elif action == "tick" and items:
            world.home.tick(chance.choice(items).ref)
        elif action == "phone" and own:
            world.fake.tick_item(chance.choice(own)["id"], world.today)
        elif action == "swipe" and own:
            world.fake.delete_item(chance.choice(own)["id"])
        elif action == "cancel":
            contracts = [i for i in items if "cancel" in i.can]
            if contracts:
                world.home.cancel(chance.choice(contracts).ref.entry)
        elif action == "delete" and items:
            world.home.delete(chance.choice(items).ref.entry)
        elif action == "access":
            world.fake.set_access(chance.random() < 0.5)
        elif action == "copy":
            world.fake.set_access(True)
            foreign.copy_marker()
            before.update(foreign.snapshot())
        elif action == "run":
            run()
        elif action == "later":
            world.clock.current += timedelta(days=chance.randint(1, 20))
            run()

    for _ in range(150):
        with contextlib.suppress(Unknown):
            step()
        world.fake.set_access(world.fake.call({"op": "request_access"})["ok"])
        assert foreign.snapshot() == before
        assert aimed == []


def test_a_list_is_never_adopted_and_a_lost_one_is_replaced(world: World) -> None:
    theirs = world.fake.add_list("Haushalt")
    world.home.add(maintenance("X", "2027-01-08"))
    world.run()
    ours = json.loads(world.data.read_bytes())["list"]["id"]
    assert ours != theirs
    marked = world.reminder("X")
    world.fake.move_item(marked.pop("id"), theirs)  # their list now holds one of our markers
    world.fake.delete_list(ours)
    for _ in range(3):
        world.run()
    new = json.loads(world.data.read_bytes())["list"]["id"]
    assert new not in (ours, theirs)
    assert list(world.fake.lists()[theirs]["items"].values()) == [marked]
    titles = [i["title"] for i in world.fake.lists()[new]["items"].values()]
    assert "X bis 08.01." in titles


def test_of_two_items_with_one_marker_neither_is_changed(world: World) -> None:
    world.home.add(maintenance("X", "2027-01-08"))
    world.run()
    original = world.reminder("X")
    original.pop("id")
    ours = json.loads(world.data.read_bytes())["list"]["id"]
    world.fake.add_item(ours, **{**original, "title": "Kopie"})

    def both() -> list[dict[str, Any]]:
        items = world.fake.lists()[ours]["items"].values()
        return sorted((i for i in items if i["url"] == original["url"]), key=lambda i: i["title"])

    before = both()
    assert len(before) == 2
    world.run("2027-01-07")
    assert both() == before
    assert world.problems() == ["duplicate"]
    world.home.delete(world.entry_id("X"))
    world.run()
    assert both() == before


def test_a_completed_one_of_two_counts_as_a_tick(world: World) -> None:
    world.home.add(maintenance("X", "2027-01-08", every=(1, "months")))
    world.run()
    copy = world.reminder("X")
    copy.pop("id")
    ours = json.loads(world.data.read_bytes())["list"]["id"]
    copy_id = world.fake.add_item(ours, **copy)
    world.fake.tick_item(copy_id, date(2027, 1, 5))
    world.run("2027-01-06")
    assert world.dues("X") == ["2027-02-05"]


def test_deleting_an_entry_removes_exactly_its_own_reminders(world: World) -> None:
    world.home.add(maintenance("X", "2027-01-08", every=(1, "weeks")))
    world.home.add(maintenance("Y", "2027-01-08"))
    world.run()
    world.tick("X")  # a completed reminder of X and an open one
    world.run()
    everything = world.reminders() + world.reminders(done=True)
    theirs = [r for r in everything if not r["title"].startswith("X ")]
    assert len(everything) - len(theirs) == 2
    world.home.delete(world.entry_id("X"))
    world.run()
    left = world.reminders() + world.reminders(done=True)
    assert sorted(r["id"] for r in left) == sorted(r["id"] for r in theirs)


def test_an_own_reminder_deleted_without_a_tick_returns_after_two_runs(world: World) -> None:
    world.home.add(maintenance("X", "2027-01-08"))
    world.run()
    world.fake.delete_item(world.reminder("X")["id"])

    def there() -> int:
        return len([r for r in world.reminders() if r["title"].startswith("X")])

    world.run()
    assert there() == 0
    world.run()
    assert there() == 1
    assert world.dues("X") == ["2027-01-08"]


def test_the_url_field_may_be_lost_the_notes_line_still_marks(world: World) -> None:
    world.home.add(maintenance("X", "2027-01-08"))
    world.run()
    reminder = world.reminder("X")
    world.fake.edit_item(reminder["id"], url="")
    world.fake.tick_item(reminder["id"], date(2027, 1, 4))
    world.run()
    assert world.dues("X") == ["2028-01-04"]


def imports_of(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text("utf-8"))):
        if isinstance(node, ast.Import):
            found |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            found.add((node.module or "").split(".")[0])
    return found


def test_only_the_eventkit_bridge_starts_the_helper(tmp_path: Path) -> None:
    starters = {
        path.name
        for path in PACKAGE.rglob("*.py")
        if imports_of(path) & {"subprocess", "multiprocessing", "pty"}
    }
    # The installer runs the compiler and launchctl; below, what it runs.
    assert starters == {"bridge_eventkit.py", "install.py"}

    commands: list[list[str]] = []
    asked: list[dict[str, Any]] = []

    class Recorded:
        def __init__(self, helper: Path) -> None:
            pass

        def call(self, request: dict[str, Any]) -> dict[str, Any]:
            asked.append(request)
            return {"ok": True}

    def record(command: list[str]) -> int:
        commands.append(command)
        return 0

    install.install(tmp_path, load=False, run=record, bridge=Recorded, say=lambda _: None)
    helper = str(install.paths(tmp_path)["helper"])
    assert [c[0] for c in commands] == ["swiftc", "codesign"]
    assert helper not in [c[0] for c in commands]
    assert asked == [{"op": "request_access"}]


def installed(home: Path) -> None:
    """A first install, without launchd and Reminders."""
    install.install(home, load=False, access=False, run=lambda _: 0, say=lambda _: None)


@pytest.mark.parametrize("failing", ["swiftc", "codesign"])
def test_a_reinstall_that_cannot_build_leaves_the_service_running(
    tmp_path: Path, failing: str
) -> None:
    installed(tmp_path)
    commands: list[list[str]] = []
    said: list[str] = []

    def record(command: list[str]) -> int:
        commands.append(command)
        return int(command[0] == failing)

    with pytest.raises(install.Failed):
        install.install(tmp_path, access=False, run=record, say=said.append)
    assert not [c for c in commands if c[0] == "launchctl"]


def test_a_reinstall_onto_a_taken_port_leaves_the_service_running(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    installed(tmp_path)
    commands: list[list[str]] = []
    said: list[str] = []
    monkeypatch.setattr(install, "port_is_free", lambda port: False)

    def record(command: list[str]) -> int:
        commands.append(command)
        return 0

    with pytest.raises(install.Failed, match="belegt"):
        install.install(tmp_path, 9999, access=False, run=record, say=said.append)
    assert not [c for c in commands if c[:2] == ["launchctl", "bootout"]]


@pytest.mark.parametrize(
    ("old_starts_again", "says"), [(True, "läuft wieder"), (False, "install.command")]
)
def test_a_new_service_that_does_not_start_is_said_and_the_old_one_tried(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, old_starts_again: bool, says: str
) -> None:
    installed(tmp_path)
    said: list[str] = []
    monkeypatch.setattr(install, "port_is_free", lambda port: True)
    plist = install.paths(tmp_path)["plist"]
    before = plist.read_bytes()
    starts: list[bytes] = []

    def record(command: list[str]) -> int:
        if command[:2] != ["launchctl", "bootstrap"]:
            return 0
        starts.append(plist.read_bytes())
        return 0 if len(starts) == 2 and old_starts_again else 1

    with pytest.raises(install.Failed, match=says):
        install.install(tmp_path, 9999, access=False, run=record, say=said.append)
    assert len(starts) == 2 and starts[1] == before == plist.read_bytes()


def test_the_double_click_link_carries_the_secret_of_a_private_file(tmp_path: Path) -> None:
    installed(tmp_path)
    where = install.paths(tmp_path)
    url = plistlib.loads(where["webloc"].read_bytes())["URL"]
    assert url.startswith("http://127.0.0.1:8747/#")  # the secret, never sent as a path
    secret = where["data"] / "token"
    assert secret.stat().st_mode & 0o777 == 0o600
    assert where["webloc"].stat().st_mode & 0o777 == 0o600
    assert url == f"http://127.0.0.1:8747/#{secret.read_text()}"
    assert len(secret.read_text()) == 64
    installed(tmp_path)  # a second install keeps it, so that open pages still work
    assert plistlib.loads(where["webloc"].read_bytes())["URL"] == url


def test_a_port_held_by_another_program_is_not_called_running_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    installed(tmp_path)
    said: list[str] = []
    monkeypatch.setattr(install, "port_is_free", lambda port: False)
    monkeypatch.setattr(install.time, "sleep", lambda seconds: None)
    with pytest.raises(install.Failed, match="belegt") as failed:
        install.install(tmp_path, load=True, access=False, run=lambda _: 0, say=said.append)
    assert "läuft wieder" not in str(failed.value)
    assert "sobald der Port frei ist" in str(failed.value)
