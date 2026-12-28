"""The protocol to Apple Reminders, JSON in and JSON out, and a stand-in for it.

Requests, each answered with `{"ok": true, ...}` or
`{"ok": false, "error": "no_access" | "not_found" | "refused" | "failed", "message": ...}`:

    {"op": "request_access"}
    {"op": "ensure_list", "id": str | null, "title": str}            -> {"id": str}
    {"op": "fetch", "list": str}                                      -> {"items": [item]}
    {"op": "save", "list": str, "item": str | null, "marker": str, "fields": {...}}
                                                                      -> {"id": str}
    {"op": "remove", "list": str, "item": str, "marker": str}

`item` is `{"id", "title", "notes", "url", "due", "completed", "completed_on"}`; `fields`
holds any of title, notes, url, due ("2027-01-31T09:00") and completed. An existing item
is changed or removed only if both its list and its marker are those of the request.
"""

import json
from datetime import date
from pathlib import Path
from typing import Any, Protocol

MARKER_PREFIX = "haushalt-tool://r/"


def marker_of(item: dict[str, Any]) -> str | None:
    """The marker an item carries: in its URL field, else as the last line of its notes.
    The helper reads it the same way."""
    url = item.get("url") or ""
    if url.startswith(MARKER_PREFIX):
        return str(url)
    lines = str(item.get("notes") or "").rstrip().splitlines()
    last = lines[-1].strip() if lines else ""
    return last if last.startswith(MARKER_PREFIX) else None


class Bridge(Protocol):
    def call(self, request: dict[str, Any]) -> dict[str, Any]: ...


class FakeBridge:
    """Reminders in memory, or in a file that a test and a server both see.

    Besides `call`, it offers what a person does on the iPhone: add, tick, delete, move.
    """

    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self._state: dict[str, Any] = {"lists": {}, "next": 1, "access": True}

    # ---- the protocol

    def call(self, request: dict[str, Any]) -> dict[str, Any]:
        self._read()
        # A round trip through JSON, as the real helper gets it.
        answer = self._answer(json.loads(json.dumps(request)))
        self._write()
        result: dict[str, Any] = json.loads(json.dumps(answer))
        return result

    def _answer(self, request: dict[str, Any]) -> dict[str, Any]:
        if not self._state["access"]:
            return {"ok": False, "error": "no_access"}
        op = request["op"]
        lists = self._state["lists"]
        if op == "request_access":
            return {"ok": True}
        if op == "ensure_list":
            if request["id"] in lists:
                return {"ok": True, "id": request["id"]}
            return {"ok": True, "id": self._new_list(request["title"])}
        if request["list"] not in lists:
            return {"ok": False, "error": "not_found"}
        items = lists[request["list"]]["items"]
        if op == "fetch":
            return {"ok": True, "items": [{"id": key, **item} for key, item in items.items()]}

        key = request["item"]
        if key is not None:
            item = items.get(key)
            if item is None or marker_of(item) != request["marker"]:
                return {"ok": False, "error": "refused"}
        if op == "remove":
            if key is None:
                return {"ok": False, "error": "refused"}
            del items[key]
            return {"ok": True}
        if op == "save":
            if key is None:
                key = self._new_item(request["list"])
            item = items[key]
            item.update(request["fields"])
            if request["fields"].get("completed"):
                item["completed_on"] = date.today().isoformat()
            return {"ok": True, "id": key}
        return {"ok": False, "error": "failed", "message": f"unknown op {op}"}

    # ---- what a person does

    def set_access(self, access: bool) -> None:
        self._read()
        self._state["access"] = access
        self._write()

    def add_list(self, title: str) -> str:
        self._read()
        key = self._new_list(title)
        self._write()
        return key

    def add_item(self, list_id: str, **fields: Any) -> str:
        self._read()
        key = self._new_item(list_id)
        self._state["lists"][list_id]["items"][key].update(fields)
        self._write()
        return key

    def tick_item(self, item_id: str, on: date) -> None:
        self.edit_item(item_id, completed=True, completed_on=on.isoformat())

    def edit_item(self, item_id: str, **fields: Any) -> None:
        self._read()
        self._find(item_id)[item_id].update(fields)
        self._write()

    def delete_item(self, item_id: str) -> None:
        self._read()
        del self._find(item_id)[item_id]
        self._write()

    def move_item(self, item_id: str, list_id: str) -> None:
        self._read()
        items = self._find(item_id)
        self._state["lists"][list_id]["items"][item_id] = items.pop(item_id)
        self._write()

    def delete_list(self, list_id: str) -> None:
        self._read()
        del self._state["lists"][list_id]
        self._write()

    def lists(self) -> dict[str, Any]:
        """A copy of everything: id to title and items."""
        self._read()
        result: dict[str, Any] = json.loads(json.dumps(self._state["lists"]))
        return result

    # ---- helpers

    def _new_list(self, title: str) -> str:
        key = f"list-{self._number()}"
        self._state["lists"][key] = {"title": title, "items": {}}
        return key

    def _new_item(self, list_id: str) -> str:
        key = f"item-{self._number()}"
        self._state["lists"][list_id]["items"][key] = {
            "title": "",
            "notes": "",
            "url": "",
            "due": None,
            "completed": False,
            "completed_on": None,
        }
        return key

    def _number(self) -> int:
        number: int = self._state["next"]
        self._state["next"] = number + 1
        return number

    def _find(self, item_id: str) -> dict[str, Any]:
        for found in self._state["lists"].values():
            if item_id in found["items"]:
                items: dict[str, Any] = found["items"]
                return items
        raise KeyError(item_id)

    def _read(self) -> None:
        if self.path and self.path.exists():
            self._state = json.loads(self.path.read_text("utf-8"))

    def _write(self) -> None:
        if self.path:
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps(self._state), "utf-8")
            temporary.replace(self.path)
