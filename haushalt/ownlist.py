"""The tool's own list in Apple Reminders, and the only holder of the bridge to it.

A reminder is own only if all three hold: it is in the tool's list, it carries the
marker `haushalt-tool://r/<rid>` and `<rid>` is in the ledger. Nothing else is ever
handed to the caller, changed or removed.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from haushalt.bridge import MARKER_PREFIX, Bridge, marker_of
from haushalt.store import LIST_TITLE

DUE_FORMAT = "%Y-%m-%dT%H:%M"


class NoAccess(Exception):
    """macOS does not let the tool into Reminders."""


class BridgeError(Exception):
    """A call to Reminders failed."""


@dataclass(frozen=True)
class Content:
    title: str
    note: str
    due: datetime


@dataclass(frozen=True)
class Create:
    rid: str
    content: Content


@dataclass(frozen=True)
class Update:
    rid: str
    content: Content


@dataclass(frozen=True)
class Complete:
    rid: str


@dataclass(frozen=True)
class Delete:
    rid: str


Op = Create | Update | Complete | Delete


@dataclass(frozen=True)
class Seen:
    """What Reminders holds under one marker."""

    rid: str
    copies: int
    completed_on: date | None  # set if any copy is ticked
    title: str
    note: str
    due: datetime | None


@dataclass(frozen=True)
class Fetched:
    list_id: str
    seen: dict[str, Seen]


@dataclass(frozen=True)
class Result:
    op: Op
    ok: bool
    problem: str = ""  # "duplicate", "missing" or "failed"


def _fields(rid: str, content: Content) -> dict[str, Any]:
    marker = MARKER_PREFIX + rid
    return {
        "title": content.title,
        "notes": f"{content.note}\n{marker}" if content.note else marker,
        "url": marker,
        "due": content.due.strftime(DUE_FORMAT),
    }


def _note_without_marker(notes: str) -> str:
    lines = notes.rstrip().splitlines()
    if lines and lines[-1].strip().startswith(MARKER_PREFIX):
        lines = lines[:-1]
    return "\n".join(lines).strip()


class OwnList:
    def __init__(self, bridge: Bridge) -> None:
        self._bridge = bridge

    def fetch(self, list_id: str | None, known: Iterable[str]) -> Fetched:
        """The reminders in our list whose id the ledger knows. Where the list is gone,
        a new one is created; an existing one is never taken over."""
        answer = self._call({"op": "ensure_list", "id": list_id, "title": LIST_TITLE})
        list_id = str(answer["id"])
        seen = {
            rid: self._seen(rid, items) for rid, items in self._by_rid(list_id, set(known)).items()
        }
        return Fetched(list_id, seen)

    def apply(self, list_id: str, ops: list[Op], known: Iterable[str]) -> list[Result]:
        known = set(known)
        items = self._by_rid(list_id, known)
        return [self._apply(list_id, op, items.get(op.rid, []), known) for op in ops]

    def _apply(self, list_id: str, op: Op, items: list[dict[str, Any]], known: set[str]) -> Result:
        if op.rid not in known:
            return Result(op, False, "failed")
        if len(items) > 1:
            return Result(op, False, "duplicate")
        item = items[0] if items else None
        marker = MARKER_PREFIX + op.rid
        request: dict[str, Any] = {"list": list_id, "marker": marker}
        match op:
            case Create() | Update() if item is not None:
                if item.get("completed"):
                    return Result(op, True)  # ticked meanwhile: the next run takes it over
                request |= {"op": "save", "item": item["id"], "fields": _fields(op.rid, op.content)}
            case Create():
                request |= {"op": "save", "item": None, "fields": _fields(op.rid, op.content)}
            case Update() | Complete() if item is None:
                return Result(op, False, "missing")
            case Complete():
                assert item is not None
                request |= {"op": "save", "item": item["id"], "fields": {"completed": True}}
            case Delete():
                if item is None:
                    return Result(op, True)
                request |= {"op": "remove", "item": item["id"]}
        try:
            self._call(request)
        except BridgeError:
            return Result(op, False, "failed")
        return Result(op, True)

    def _by_rid(self, list_id: str, known: set[str]) -> dict[str, list[dict[str, Any]]]:
        found: dict[str, list[dict[str, Any]]] = {}
        for item in self._call({"op": "fetch", "list": list_id})["items"]:
            marker = marker_of(item)
            if marker is None:
                continue
            rid = marker.removeprefix(MARKER_PREFIX)
            if rid in known:
                found.setdefault(rid, []).append(item)
        return found

    def _seen(self, rid: str, items: list[dict[str, Any]]) -> Seen:
        ticked = [item for item in items if item.get("completed")]
        completed_on = None
        if ticked:
            raw = ticked[0].get("completed_on")
            completed_on = date.fromisoformat(raw) if raw else date.today()
        due = items[0].get("due")
        return Seen(
            rid,
            len(items),
            completed_on,
            title=str(items[0].get("title") or ""),
            note=_note_without_marker(str(items[0].get("notes") or "")),
            due=datetime.strptime(due, DUE_FORMAT) if due else None,
        )

    def _call(self, request: dict[str, Any]) -> dict[str, Any]:
        answer = self._bridge.call(request)
        if answer.get("ok"):
            return answer
        if answer.get("error") == "no_access":
            raise NoAccess
        raise BridgeError(f"{request['op']}: {answer.get('error')} {answer.get('message', '')}")
