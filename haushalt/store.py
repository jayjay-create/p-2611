"""The stored data, its one file and the copy of it in iCloud Drive."""

import json
import os
import tempfile
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from haushalt.drafts import KINDS, MODES, Period

SCHEMA = 1
LIST_TITLE = "Haushalt"
STATES = ("open", "complete", "settled", "remove")


class DataError(Exception):
    """The data cannot be read. The message is German and meant for the page."""


@dataclass
class Recurring:
    """A maintenance job or an inspection date."""

    kind: str
    title: str
    note: str
    lead_days: int
    every: Period
    mode: str
    anchor: date
    due: date
    last_done: date | None = None


@dataclass(frozen=True)
class Missed:
    end: date
    deadline: date


@dataclass
class Contract:
    """A cancellation deadline."""

    title: str
    note: str
    lead_days: int
    contract_end: date
    notice: Period
    renewal: Period | None
    watch_from: date
    decided: list[date] = field(default_factory=list)
    # Missed terms carried over a change of the contract's fields.
    missed: list[Missed] = field(default_factory=list)
    ended: bool = False
    kind: str = "cancellation"


Entry = Recurring | Contract


@dataclass
class Record:
    """One line of the ledger: which reminder belongs to what."""

    entry: str | None  # None: the monthly heartbeat
    key: str | None  # the occurrence; None once it is ticked
    state: str
    missing_since: datetime | None = None


@dataclass
class Data:
    list_id: str | None = None
    entries: dict[str, Entry] = field(default_factory=dict)
    reminders: dict[str, Record] = field(default_factory=dict)


def dump(data: Data) -> bytes:
    document = {
        "schema": SCHEMA,
        "list": {"id": data.list_id, "title": LIST_TITLE},
        "entries": {key: _entry_json(entry) for key, entry in data.entries.items()},
        "reminders": {
            rid: {
                "entry": record.entry,
                "key": record.key,
                "state": record.state,
                "missing_since": record.missing_since and record.missing_since.isoformat(),
            }
            for rid, record in data.reminders.items()
        },
    }
    return (json.dumps(document, ensure_ascii=False, indent=1) + "\n").encode("utf-8")


def parse(content: bytes) -> Data:
    """The data in `content`. Anything unexpected is a `ValueError` and nothing is guessed."""
    try:
        document = json.loads(content.decode("utf-8"))
        if document["schema"] != SCHEMA:
            raise ValueError(f"unknown schema {document['schema']!r}")
        list_id = document["list"]["id"]
        data = Data(list_id=None if list_id is None else _str(list_id))
        for key, raw in document["entries"].items():
            data.entries[key] = _entry(raw)
        for rid, raw in document["reminders"].items():
            data.reminders[rid] = _record(raw)
        return data
    except (KeyError, TypeError, AttributeError, RecursionError) as error:
        raise ValueError(f"unexpected form: {error!r}") from error


class Store:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> Data | None:
        """None where no file exists yet."""
        try:
            content = self.path.read_bytes()
        except FileNotFoundError:
            return None
        except OSError as error:
            raise DataError(self._broken(error)) from error
        try:
            return parse(content)
        except ValueError as error:
            raise DataError(self._broken(error)) from error

    def save(self, data: Data) -> bytes:
        """Replaces the file as a whole. Returns what it now holds."""
        content = dump(data)
        if self._current() != content:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            write_atomically(self.path, content)
        return content

    def _current(self) -> bytes | None:
        try:
            return self.path.read_bytes()
        except FileNotFoundError:
            return None

    def _broken(self, error: Exception) -> str:
        return (
            f"Die Datendatei ist beschädigt oder nicht lesbar: {self.path}. "
            "Sie bleibt unverändert; bis sie in Ordnung ist, wird nichts gespeichert, "
            f"kopiert oder erinnert. ({type(error).__name__})"
        )


class Backup:
    """The copy below the iCloud Drive folder `root`, which is never created."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.path = root / "haushalt" / "data.json"
        self._copied: bytes | None = None

    def exists(self) -> bool:
        return self.path.exists()

    def copy(self, content: bytes) -> None:
        """Raises `OSError` where the copy cannot be made."""
        if not self.root.is_dir():
            raise FileNotFoundError(f"iCloud Drive fehlt: {self.root}")
        if content == self._copied and self.path.exists():
            return
        self.path.parent.mkdir(exist_ok=True)
        write_atomically(self.path, content)
        self._copied = content


def write_atomically(path: Path, content: bytes) -> None:
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    temporary = Path(name)
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def _entry_json(entry: Entry) -> dict[str, Any]:
    out: dict[str, Any] = {
        "kind": entry.kind,
        "title": entry.title,
        "note": entry.note,
        "lead_days": entry.lead_days,
    }
    if isinstance(entry, Contract):
        out |= {
            "contract_end": entry.contract_end.isoformat(),
            "notice": [entry.notice.n, entry.notice.unit],
            "renewal": entry.renewal and [entry.renewal.n, entry.renewal.unit],
            "watch_from": entry.watch_from.isoformat(),
            "decided": [end.isoformat() for end in entry.decided],
            "missed": [[m.end.isoformat(), m.deadline.isoformat()] for m in entry.missed],
            "ended": entry.ended,
        }
    else:
        out |= {
            "every": [entry.every.n, entry.every.unit],
            "mode": entry.mode,
            "anchor": entry.anchor.isoformat(),
            "due": entry.due.isoformat(),
            "last_done": entry.last_done and entry.last_done.isoformat(),
        }
    return out


def _entry(raw: Any) -> Entry:
    kind = raw["kind"]
    if kind not in KINDS:
        raise ValueError(f"unknown kind {kind!r}")
    title, note, lead = _str(raw["title"]), _str(raw["note"]), _int(raw["lead_days"])
    if kind == "cancellation":
        return Contract(
            title,
            note,
            lead,
            contract_end=date.fromisoformat(raw["contract_end"]),
            notice=_period(raw["notice"], least=0),
            renewal=None if raw["renewal"] is None else _period(raw["renewal"], least=1),
            watch_from=date.fromisoformat(raw["watch_from"]),
            decided=[date.fromisoformat(end) for end in raw["decided"]],
            missed=[
                Missed(date.fromisoformat(end), date.fromisoformat(deadline))
                for end, deadline in raw["missed"]
            ],
            ended=_bool(raw["ended"]),
        )
    if raw["mode"] not in MODES:
        raise ValueError(f"unknown mode {raw['mode']!r}")
    last_done = raw["last_done"]
    return Recurring(
        kind,
        title,
        note,
        lead,
        every=_period(raw["every"], least=1),
        mode=raw["mode"],
        anchor=date.fromisoformat(raw["anchor"]),
        due=date.fromisoformat(raw["due"]),
        last_done=None if last_done is None else date.fromisoformat(last_done),
    )


def _record(raw: Any) -> Record:
    if raw["state"] not in STATES:
        raise ValueError(f"unknown state {raw['state']!r}")
    since = raw["missing_since"]
    return Record(
        entry=None if raw["entry"] is None else _str(raw["entry"]),
        key=None if raw["key"] is None else _str(raw["key"]),
        state=raw["state"],
        missing_since=None if since is None else datetime.fromisoformat(since),
    )


def _period(raw: Any, *, least: int) -> Period:
    n, unit = raw
    if unit not in ("days", "weeks", "months", "years") or _int(n) < least:
        raise ValueError(f"unknown period {raw!r}")
    return Period(n, unit)


def _str(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError(f"not a text: {value!r}")
    return value


def _int(value: Any) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError(f"not a whole number: {value!r}")
    return value


def _bool(value: Any) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"neither true nor false: {value!r}")
    return value
