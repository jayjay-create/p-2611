"""The household: everything the page and the background loop can do.

One lock guards the data file. Only `run()` talks to Apple Reminders, outside the lock,
and its results apply only to ledger lines nobody changed meanwhile. Page actions write
the data file alone.
"""

import logging
import secrets
import threading
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import Protocol

from haushalt import dates, drafts, plan
from haushalt.drafts import Cancellation, Draft, Invalid
from haushalt.ownlist import (
    Complete,
    Create,
    Delete,
    NoAccess,
    OwnList,
    Result,
    Seen,
)
from haushalt.store import (
    Backup,
    Contract,
    CopyHeld,
    Data,
    DataError,
    Entry,
    Missed,
    Record,
    Recurring,
    Store,
)

SOON = timedelta(days=14)
MONTHS = 12
PREVIEWED = 3

log = logging.getLogger("haushalt")


class Clock(Protocol):
    def now(self) -> datetime: ...


class SystemClock:
    def now(self) -> datetime:
        return datetime.now()


class Unknown(Exception):
    """No entry has this id."""


@dataclass(frozen=True)
class Ref:
    entry: str
    key: str


@dataclass(frozen=True)
class Item:
    ref: Ref
    kind: str
    title: str
    note: str
    due: str
    day: int
    due_text: str
    tone: str  # "overdue", "soon" or "later"
    label: str
    can: list[str]


@dataclass(frozen=True)
class Month:
    label: str
    days: int
    today: int | None
    items: list[Item] = field(default_factory=list)


@dataclass(frozen=True)
class Problem:
    code: str
    text: str


@dataclass(frozen=True)
class Wall:
    empty: bool
    problems: list[Problem]
    last_run: str | None
    earlier: list[Item]  # overdue since before this month
    months: list[Month]
    beyond: list[Item]
    done: list[Item]  # contracts with nothing left open, kept in reach


@dataclass(frozen=True)
class Preview:
    title: str
    dates: list[str]


class Household:
    def __init__(self, store: Store, reminders: OwnList, backup: Backup, clock: Clock) -> None:
        self._store = store
        self._reminders = reminders
        self._backup = backup
        self._clock = clock
        self._lock = threading.Lock()
        self._running = threading.Lock()
        self._problems: list[Problem] = []
        self._last_run: datetime | None = None
        # Kept so that a data file that cannot be written does not cost a new list per run.
        self._list_id: str | None = None

    # ---- reading

    def wall(self) -> Wall:
        today = self._clock.now().date()
        problems = list(self._problems)
        try:
            with self._lock:
                data = self._load()
        except DataError as error:
            data = Data()
            problems = [Problem("data_unreadable", str(error))]

        months: list[Month] = []
        for offset in range(MONTHS):
            first = dates.add(today.replace(day=1), offset, "months").replace(day=1)
            months.append(
                Month(
                    f"{dates.MONTH_NAMES[first.month - 1]} {first.year}",
                    dates.month_length(first.year, first.month),
                    today.day if offset == 0 else None,
                )
            )
        earlier: list[Item] = []
        beyond: list[Item] = []
        done: list[Item] = []
        found = []
        for entry_id, entry in data.entries.items():
            occurrences = plan.occurrences(entry_id, entry, today)
            found += [(occurrence, entry) for occurrence in occurrences]
            if isinstance(entry, Contract) and not entry.ended and not occurrences:
                done.append(self._done(entry_id, entry, today))
        for occurrence, entry in sorted(found, key=lambda pair: (pair[0].due, pair[1].title)):
            item = self._item(occurrence, entry, today)
            due = occurrence.due
            offset = (due.year - today.year) * 12 + due.month - today.month
            if offset < 0:
                earlier.append(replace(item, due_text=dates.long(due)))
            elif offset >= MONTHS:
                beyond.append(item)
            else:
                months[offset].items.append(item)
        broken = any(p.code == "data_unreadable" for p in problems)
        return Wall(
            empty=not (found or done or broken),
            problems=problems,
            last_run=self._last_run.isoformat(timespec="seconds") if self._last_run else None,
            earlier=earlier,
            months=months,
            beyond=beyond,
            done=sorted(done, key=lambda item: item.title),
        )

    def _done(self, entry_id: str, entry: Contract, today: date) -> Item:
        end = entry.decided[-1] if entry.decided else entry.contract_end
        deadline = plan.deadline_of(entry, end)
        return Item(
            Ref(entry_id, end.isoformat()),
            entry.kind,
            entry.title,
            entry.note,
            deadline.isoformat(),
            deadline.day,
            dates.short(deadline, today),
            "later",
            "abgehakt",
            ["change", "cancel", "delete"],
        )

    def entry(self, entry_id: str) -> Draft:
        with self._lock:
            entry = self._known(self._load(), entry_id)
        if isinstance(entry, Contract):
            return Cancellation(
                entry.title,
                entry.note,
                entry.contract_end,
                entry.notice,
                entry.renewal,
                entry.lead_days,
                ticked=dates.long(entry.decided[-1]) if entry.decided else None,
            )
        cls = drafts.Maintenance if entry.kind == "maintenance" else drafts.Inspection
        return cls(entry.title, entry.note, entry.due, entry.every, entry.mode, entry.lead_days)

    def preview(self, draft: Draft) -> Preview:
        """The computed deadline and the next dates. Saves nothing."""
        draft = drafts.check(draft)
        today = self._clock.now().date()
        if isinstance(draft, Cancellation):
            contract = self._contract(draft, today)
            found: list[date] = []
            for _, deadline in plan.upcoming(contract, today):
                found.append(deadline)
                if len(found) == PREVIEWED:
                    break
            if not found:
                raise _passed()
            return Preview("Kündigungsfrist", [dates.long(day) for day in found])
        recurring = self._recurring(draft)
        found = [recurring.due]
        for k in range(1, PREVIEWED):
            if recurring.mode == "fixed":
                found.append(plan.fixed_date(recurring, k))
            else:
                found.append(dates.add(found[-1], recurring.every.n, recurring.every.unit))
        title = "Termine" if recurring.mode == "fixed" else "Termine, wenn pünktlich abgehakt"
        return Preview(title, [dates.long(day) for day in found])

    # ---- page actions

    def add(self, draft: Draft) -> Wall:
        draft = drafts.check(draft)
        today = self._clock.now().date()
        entry: Entry
        if isinstance(draft, Cancellation):
            entry = self._contract(draft, today)
            if not plan.occurrences("", entry, today):
                raise _passed()
        else:
            entry = self._recurring(draft)

        def change(data: Data) -> None:
            data.entries[f"e_{secrets.token_hex(8)}"] = entry

        return self._write(change)

    def change(self, entry_id: str, draft: Draft) -> Wall:
        draft = drafts.check(draft)
        today = self._clock.now().date()

        def change(data: Data) -> None:
            old = self._known(data, entry_id)
            if draft.kind != old.kind:
                raise Invalid("kind", "Die Art eines Eintrags lässt sich nicht ändern.")
            if isinstance(draft, Cancellation):
                assert isinstance(old, Contract)
                data.entries[entry_id] = self._changed_contract(old, draft, today)
                return
            assert isinstance(old, Recurring)
            new = replace(self._recurring(draft), last_done=old.last_done, ticks=old.ticks)
            if (draft.first_due, draft.every, draft.mode) == (old.due, old.every, old.mode):
                new.anchor = old.anchor  # an unchanged rhythm keeps counting from its start
            data.entries[entry_id] = new

        return self._write(change)

    def cancel(self, entry_id: str) -> Wall:
        def change(data: Data) -> None:
            entry = data.entries.get(entry_id)
            if entry is None:
                raise Unknown(entry_id)
            if not isinstance(entry, Contract):
                raise Invalid("kind", "Gekündigt gibt es nur bei Kündigungsfristen.")
            entry.ended = True
            entry.missed = []
            for record in data.reminders.values():
                if record.entry == entry_id and record.state == "open":
                    record.state, record.key = "complete", None

        return self._write(change)

    def delete(self, entry_id: str) -> Wall:
        def change(data: Data) -> None:
            if data.entries.pop(entry_id, None) is None:
                return
            for record in data.reminders.values():
                if record.entry == entry_id:
                    record.state, record.key = "remove", None

        return self._write(change)

    def tick(self, ref: Ref) -> Wall:
        now = self._clock.now()

        def change(data: Data) -> None:
            entry = data.entries.get(ref.entry)
            if entry is None or not plan.settle(entry, ref.key, now.date(), now.date()):
                return
            for record in data.reminders.values():
                if (record.entry, record.key, record.state) == (ref.entry, ref.key, "open"):
                    record.state, record.key = "complete", None

        return self._write(change)

    # ---- the background run

    def run(self) -> None:
        """Safe at any moment, any number of times. Never raises."""
        with self._running:
            try:
                self._run()
            except Exception as error:
                log.exception("run failed")
                # Nothing was proved sound, so what was shown before stays.
                kept = [p for p in self._problems if p.code != "run_failed"]
                failed = Problem("run_failed", f"Der letzte Lauf ist fehlgeschlagen: {error}")
                self._problems = [*kept, failed]

    def _run(self) -> None:
        try:
            with self._lock:
                data = self._load()
        except DataError:
            return  # wall() reports it; nothing is touched
        problems: list[Problem] = []
        synced = False
        try:
            self._sync(data, problems)
            synced = True
        except NoAccess:
            problems.append(
                Problem(
                    "reminders_denied",
                    "Kein Zugriff auf Erinnerungen. Erlaube ihn in den Systemeinstellungen "
                    "unter „Datenschutz & Sicherheit“ → „Erinnerungen“.",
                )
            )
        except Exception as error:
            log.exception("reminding failed")
            problems.append(_failed(str(error)))
        if not synced:  # duplicates could not be looked at again
            problems += [p for p in self._problems if p.code == "duplicate"]
        self._copy(problems)
        self._problems = problems
        self._last_run = self._clock.now()

    def _sync(self, data: Data, problems: list[Problem]) -> None:
        fetched = self._reminders.fetch(data.list_id or self._list_id, set(data.reminders))
        self._list_id = fetched.list_id
        with self._lock:
            data = self._load()
            data.list_id = fetched.list_id
            ops = plan.plan(data, fetched.seen, self._clock.now(), _new_rid)
            self._store.save(data)  # before applying: a crash then makes no duplicate
            planned = {op.rid: replace(data.reminders[op.rid]) for op in ops}
            known = set(data.reminders)
            titles = _duplicates(fetched.seen)
        if titles:
            problems.append(
                Problem(
                    "duplicate",
                    f"Zwei Erinnerungen tragen dieselbe Kennung: {titles}. Das Programm ändert "
                    "keine davon. Lösche die überzählige in der App „Erinnerungen“.",
                )
            )
        if not ops:
            return
        results = self._reminders.apply(fetched.list_id, ops, known)
        with self._lock:
            data = self._load()
            self._apply(data, results, planned)
            self._store.save(data)
        if any(not r.ok and r.problem == "failed" for r in results):
            problems.append(_failed("Nicht alle Änderungen kamen an."))

    def _apply(self, data: Data, results: list[Result], planned: dict[str, Record]) -> None:
        for result in results:
            rid = result.op.rid
            if not result.ok or data.reminders.get(rid) != planned[rid]:
                continue
            if isinstance(result.op, Create):
                data.reminders[rid].missing_since = None
            elif isinstance(result.op, Complete):
                data.reminders[rid].state = "settled"
            elif isinstance(result.op, Delete):
                del data.reminders[rid]

    def _copy(self, problems: list[Problem]) -> None:
        try:
            with self._lock:
                data = self._load()
                content = self._store.save(data)
            self._backup.copy(content, empty=not data.entries)
            if not data.entries and self._backup.others():
                problems.append(
                    Problem(
                        "copy_found",
                        "In iCloud Drive liegt eine Kopie von Daten, hier ist aber noch nichts "
                        f"eingetragen: {self._backup.folder}. Um sie zu übernehmen: Haushalt "
                        "beenden, die neueste Datei daraus als data.json nach "
                        f"{self._store.path.parent} kopieren, Haushalt wieder starten. Die Kopie "
                        "selbst bleibt, wie sie ist.",
                    )
                )
        except CopyHeld as held:
            log.warning("copy held: %s", held)
            problems.append(
                Problem(
                    "copy_held",
                    f"In iCloud Drive liegt eine Datei, die dieses Programm nicht geschrieben hat: "
                    f"{held}. Sie wird nicht überschrieben, deshalb gibt es gerade keine Kopie. "
                    "Verschiebe oder benenne sie um; der nächste Lauf kopiert dann wieder.",
                )
            )
        except (OSError, DataError) as error:
            log.warning("copy failed: %s", error)
            problems.append(
                Problem(
                    "copy_failed",
                    "Die Kopie nach iCloud Drive ist fehlgeschlagen. Die Daten liegen nur auf "
                    f"diesem Mac. Der nächste Lauf versucht es wieder. ({error})",
                )
            )

    # ---- helpers

    def _load(self) -> Data:
        data = self._store.load()
        if data is not None:
            return data
        if self._backup.exists():
            raise DataError(
                f"Die Datendatei fehlt ({self._store.path}), in iCloud Drive liegt aber eine "
                f"Kopie ({self._backup.folder}). Kopiere die neueste Datei daraus als data.json "
                "an den Platz der Datendatei. Nur wenn du neu anfangen willst, entferne die "
                "Kopien."
            )
        return Data()

    def _write(self, change: Callable[[Data], None]) -> Wall:
        with self._lock:
            data = self._load()
            change(data)
            self._store.save(data)
        return self.wall()

    def _known(self, data: Data, entry_id: str) -> Entry:
        entry = data.entries.get(entry_id)
        if entry is None or (isinstance(entry, Contract) and entry.ended):
            raise Unknown(entry_id)
        return entry

    def _recurring(self, draft: drafts.Maintenance | drafts.Inspection) -> Recurring:
        return Recurring(
            draft.kind,
            draft.title,
            draft.note,
            draft.lead_days,
            draft.every,
            draft.mode,
            anchor=draft.first_due,
            due=draft.first_due,
        )

    def _contract(self, draft: Cancellation, today: date) -> Contract:
        return Contract(
            draft.title,
            draft.note,
            draft.lead_days,
            draft.contract_end,
            draft.notice,
            draft.renewal,
            watch_from=today,
        )

    def _changed_contract(self, old: Contract, draft: Cancellation, today: date) -> Contract:
        new = self._contract(draft, today)
        new.decided = list(old.decided)
        terms = (old.contract_end, old.notice, old.renewal)
        changed = terms != (new.contract_end, new.notice, new.renewal)
        if changed:
            # What was missed stays until ticked, unless the new terms move it into the future.
            new.missed = [
                m for m in plan.missed_terms(old, today) if plan.deadline_of(new, m.end) < today
            ]
        else:
            new.watch_from, new.missed = old.watch_from, list(old.missed)
        if draft.reopen and new.decided:
            end = new.decided.pop()  # the latest tick is taken back
            deadline = plan.deadline_of(new, end)
            if deadline < today:  # it may lie before the watched days: kept as missed
                new.missed = [m for m in new.missed if m.end != end] + [Missed(end, deadline)]
        ticked = new.renewal is None and new.contract_end in new.decided
        if changed and not ticked and not plan.occurrences("", new, today):
            raise _passed()
        return new

    def _item(self, occurrence: plan.Occurrence, entry: Entry, today: date) -> Item:
        days = (occurrence.due - today).days
        if days < 0:
            tone = "overdue"
        elif occurrence.due - today <= SOON:
            tone = "soon"
        else:
            tone = "later"
        if occurrence.missed:
            label = "Frist verpasst"
        elif days < 0:
            label = f"seit {-days} {'Tag' if days == -1 else 'Tagen'} überfällig"
        else:
            label = {0: "heute", 1: "morgen"}.get(days, f"in {days} Tagen")
        can = ["tick", "change", "delete"]
        if isinstance(entry, Contract):
            can.insert(2, "cancel")
        return Item(
            Ref(occurrence.entry_id, occurrence.key),
            entry.kind,
            entry.title,
            entry.note,
            occurrence.due.isoformat(),
            occurrence.due.day,
            dates.short(occurrence.due, today),
            tone,
            label,
            can,
        )


def _new_rid() -> str:
    return f"r_{secrets.token_hex(8)}"


def _passed() -> Invalid:
    return Invalid(
        "contract_end",
        "Diese Kündigungsfrist ist schon vorbei. Ohne Verlängerung gibt es keine weitere.",
    )


def _failed(detail: str) -> Problem:
    return Problem(
        "reminders_failed",
        f"Die Erinnerungen konnten nicht vollständig abgeglichen werden. ({detail})",
    )


def _duplicates(seen: dict[str, Seen]) -> str:
    return ", ".join(f"„{item.title}“" for item in seen.values() if item.copies > 1)
