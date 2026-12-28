"""The rules: what is open, when it is ticked, when it rings, and what Reminders should
hold. Pure: nothing here reads a clock, a file or Reminders."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from haushalt import dates
from haushalt.ownlist import Complete, Content, Create, Delete, Op, Seen, Update
from haushalt.store import Contract, Data, Entry, Missed, Record, Recurring

ALARM_TIME = time(9, 0)
# A reminder is created this long before its first ping, so that the iPhone has it
# even where the Mac is off on that day.
CREATE_AHEAD = timedelta(days=14)
LAST_WEEK = timedelta(days=7)
HEARTBEAT = "heartbeat/"


@dataclass(frozen=True)
class Occurrence:
    entry_id: str
    key: str  # the due date, for cancellations the term end
    due: date
    missed: bool = False  # a cancellation deadline that has passed


def terms(contract: Contract) -> Iterator[tuple[date, date]]:
    """Each term as (end, deadline), in order."""
    k = 0
    while True:
        end = contract.contract_end
        if contract.renewal:
            end = dates.add(end, k * contract.renewal.n, contract.renewal.unit)
        yield end, deadline_of(contract, end)
        if not contract.renewal or end.year > 9000:
            return
        k += 1


def deadline_of(contract: Contract, end: date) -> date:
    return dates.add(end, -contract.notice.n, contract.notice.unit)


def upcoming(contract: Contract, today: date) -> Iterator[tuple[date, date]]:
    """The undecided terms whose deadline is today or later."""
    for end, deadline in terms(contract):
        if deadline >= today and end not in contract.decided:
            yield end, deadline


def missed_terms(contract: Contract, today: date) -> list[Missed]:
    found = {m.end: m for m in contract.missed}
    for end, deadline in terms(contract):
        if deadline >= today:
            break
        if deadline >= contract.watch_from:
            found[end] = Missed(end, deadline)
    return sorted(
        (m for m in found.values() if m.end not in contract.decided), key=lambda m: m.deadline
    )


def occurrences(entry_id: str, entry: Entry, today: date) -> list[Occurrence]:
    """What is open of an entry."""
    if isinstance(entry, Recurring):
        return [Occurrence(entry_id, recurring_key(entry), entry.due)]
    if entry.ended:
        return []
    found = [
        Occurrence(entry_id, m.end.isoformat(), m.deadline, missed=True)
        for m in missed_terms(entry, today)
    ]
    for end, deadline in upcoming(entry, today):
        found.append(Occurrence(entry_id, end.isoformat(), deadline))
        break
    return found


def recurring_key(entry: Recurring) -> str:
    return f"{entry.due.isoformat()}/{entry.ticks}"


def fixed_date(entry: Recurring, k: int) -> date:
    return dates.add(entry.anchor, k * entry.every.n, entry.every.unit)


def settle(entry: Entry, key: str, done_on: date, today: date) -> bool:
    """Ticks the occurrence `key`. A stale or repeated tick changes nothing."""
    if isinstance(entry, Recurring):
        if key != recurring_key(entry):
            return False
        if entry.mode == "after_completion":
            entry.due = dates.add(done_on, entry.every.n, entry.every.unit)
        else:
            after = max(entry.due, done_on)
            k = 1
            while fixed_date(entry, k) <= after:
                k += 1
            entry.due = fixed_date(entry, k)
        entry.last_done = done_on
        entry.ticks += 1
        return True
    if key not in [o.key for o in occurrences("", entry, today)]:
        return False
    end = date.fromisoformat(key)
    entry.decided.append(end)
    entry.missed = [m for m in entry.missed if m.end != end]
    return True


def ping_day(due: date, lead_days: int, today: date) -> date:
    """The next day to notify: `due - lead`, then every 7 days, then daily in the last
    week (or from `due - lead` where that is later) without end."""
    start = due - timedelta(days=lead_days)
    daily = max(start, due - LAST_WEEK)
    if today <= start:
        return start
    if today >= daily:
        return today
    weeks = ((today - start).days + 6) // 7
    return min(start + timedelta(weeks=weeks), daily)


def alarm(day: date, now: datetime) -> datetime:
    """09:00 on `day`; where that has passed, two minutes from now."""
    due = datetime.combine(day, ALARM_TIME)
    if due > now:
        return due
    soon = (now + timedelta(minutes=2)).replace(second=0, microsecond=0)
    return min(soon, datetime.combine(now.date(), time(23, 59)))


def reminder_title(entry: Entry, occurrence: Occurrence, day: date) -> str:
    until = dates.short(occurrence.due, day)
    if isinstance(entry, Recurring):
        return f"{entry.title} bis {until}"
    verb = "" if entry.title.lower().endswith("kündigen") else " kündigen"
    return f"{entry.title}{verb} bis {until}"


def heartbeat_title(data: Data, today: date) -> str:
    coming = sorted(
        (o for key, entry in data.entries.items() for o in occurrences(key, entry, today)),
        key=lambda o: o.due,
    )[:3]
    named = ", ".join(
        f"{data.entries[o.entry_id].title} ({dates.short(o.due, today)})" for o in coming
    )
    return f"Haushalt läuft. Als Nächstes: {named or 'nichts offen'}"


def plan(data: Data, seen: dict[str, Seen], now: datetime, new_rid: Callable[[], str]) -> list[Op]:
    """Takes over the ticks, brings the ledger of `data` up to date and returns what has
    to happen in Reminders."""
    today = now.date()
    _take_over_ticks(data, seen, today)

    wanted = {
        (o.entry_id, o.key): o
        for entry_id, entry in data.entries.items()
        for o in occurrences(entry_id, entry, today)
    }
    month = f"{HEARTBEAT}{today:%Y-%m}"
    ops: list[Op] = []
    beating = any(r.entry is None and r.key == month for r in data.reminders.values())
    if not beating:
        _retire_heartbeats(data)
    covered: set[tuple[str, str]] = set()

    for rid, record in list(data.reminders.items()):
        item = seen.get(rid)
        single = item is not None and item.copies == 1
        if record.state == "open" and record.entry is not None:
            occurrence = wanted.get((record.entry, record.key or ""))
            if occurrence is None:
                record.state, record.key = "remove", None
            else:
                covered.add((occurrence.entry_id, occurrence.key))

        if record.state == "open":
            if item is None:
                # Deleted without a tick: made again after two runs. One whose saving is
                # still outstanding is marked already, and is tried at once.
                if record.missing_since is None:
                    record.missing_since = now
                    continue
                ops.append(Create(rid, _content(data, wanted, rid, now)))
                continue
            record.missing_since = None
            if single and record.entry is not None:
                changed = _rewrite(data, wanted[(record.entry, record.key or "")], item, now)
                if changed:
                    ops.append(Update(rid, changed))
        elif record.state == "complete":
            if item is None or item.completed_on:
                record.state = "settled"
            elif single:
                ops.append(Complete(rid))
        elif record.state == "remove":
            if item is None:
                del data.reminders[rid]
            elif single:
                ops.append(Delete(rid))

    for (entry_id, key), occurrence in wanted.items():
        if (entry_id, key) in covered:
            continue
        start = occurrence.due - timedelta(days=data.entries[entry_id].lead_days)
        if today < start - CREATE_AHEAD:
            continue
        rid = new_rid()
        data.reminders[rid] = Record(entry_id, key, "open", missing_since=now)
        ops.append(Create(rid, _content(data, wanted, rid, now)))

    if not beating:
        rid = new_rid()
        data.reminders[rid] = Record(None, month, "open", missing_since=now)
        ops.append(Create(rid, _content(data, {}, rid, now)))
    return ops


def _take_over_ticks(data: Data, seen: dict[str, Seen], today: date) -> None:
    ticked = [
        (rid, item.completed_on)
        for rid, item in seen.items()
        if item.completed_on and rid in data.reminders and data.reminders[rid].state == "open"
    ]
    for rid, done_on in sorted(ticked, key=lambda pair: pair[1]):
        record = data.reminders[rid]
        record.state = "settled"
        record.missing_since = None
        if record.entry is None:
            continue  # the heartbeat keeps its month
        entry = data.entries.get(record.entry)
        if entry is not None and record.key is not None:
            settle(entry, record.key, done_on, today)
        record.key = None


def _content(
    data: Data, wanted: dict[tuple[str, str], Occurrence], rid: str, now: datetime
) -> Content:
    record = data.reminders[rid]
    today = now.date()
    if record.entry is None:
        return Content(heartbeat_title(data, today), "", alarm(today, now))
    entry = data.entries[record.entry]
    occurrence = wanted[(record.entry, record.key or "")]
    day = ping_day(occurrence.due, entry.lead_days, today)
    return Content(reminder_title(entry, occurrence, day), entry.note, alarm(day, now))


def _rewrite(data: Data, occurrence: Occurrence, item: Seen, now: datetime) -> Content | None:
    """The new content of an existing reminder, or None where nothing differs."""
    entry = data.entries[occurrence.entry_id]
    day = ping_day(occurrence.due, entry.lead_days, now.date())
    title = reminder_title(entry, occurrence, day)
    same_day = item.due is not None and item.due.date() == day
    if same_day and item.title == title and item.note == entry.note.strip():
        return None
    due = item.due if same_day and item.due else alarm(day, now)
    return Content(title, entry.note, due)


def _retire_heartbeats(data: Data) -> None:
    """Before a new month's sign of life: an older one still open is to be completed."""
    for rid, record in list(data.reminders.items()):
        if record.entry is not None:
            continue
        if record.state == "open":
            record.state = "complete"
        elif record.state == "settled":
            del data.reminders[rid]
