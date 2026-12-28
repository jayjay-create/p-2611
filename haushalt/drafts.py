"""What the user types in: the three kinds of entry and the check of their fields."""

import re
from dataclasses import dataclass
from datetime import date

from haushalt import dates

LEAD_DAYS = {"maintenance": 7, "inspection": 28, "cancellation": 42}
KINDS = tuple(LEAD_DAYS)
MODES = ("after_completion", "fixed")

FIRST_DATE = date(2000, 1, 1)
LAST_DATE = date(2100, 12, 31)
# One hundred years in each unit: a longer period is a typing error.
MOST = {"days": 36500, "weeks": 5200, "months": 1200, "years": 100}
MOST_LEAD_DAYS = 730
MOST_TITLE = 200
MOST_NOTE = 2000


class Invalid(Exception):
    def __init__(self, field: str, message: str) -> None:
        super().__init__(f"{field}: {message}")
        self.field = field
        self.message = message


@dataclass(frozen=True)
class Period:
    n: int
    unit: str


@dataclass(frozen=True)
class Maintenance:
    title: str
    note: str
    first_due: date
    every: Period
    mode: str = "after_completion"
    lead_days: int = LEAD_DAYS["maintenance"]
    kind: str = "maintenance"


@dataclass(frozen=True)
class Inspection:
    title: str
    note: str
    first_due: date
    every: Period
    mode: str = "after_completion"
    lead_days: int = LEAD_DAYS["inspection"]
    kind: str = "inspection"


@dataclass(frozen=True)
class Cancellation:
    title: str
    note: str
    contract_end: date
    notice: Period
    renewal: Period | None
    lead_days: int = LEAD_DAYS["cancellation"]
    kind: str = "cancellation"
    ticked: str | None = None  # the term the latest tick decided; only read
    reopen: bool = False  # with "change": take that tick back


Draft = Maintenance | Inspection | Cancellation


def check(draft: Draft) -> Draft:
    """The draft with its texts tidied, or `Invalid` at the first field that is wrong."""
    title = _title(draft.title)
    note = _text("note", draft.note).strip()
    if len(note) > MOST_NOTE:
        raise Invalid("note", f"Die Notiz ist zu lang (höchstens {MOST_NOTE} Zeichen).")
    if not _whole(draft.lead_days) or not 0 <= draft.lead_days <= MOST_LEAD_DAYS:
        raise Invalid("lead_days", f"Bitte eine Zahl von 0 bis {MOST_LEAD_DAYS} Tagen angeben.")

    if isinstance(draft, Cancellation):
        _date("contract_end", draft.contract_end)
        _period("notice", draft.notice, least=0)
        if draft.renewal is not None:
            _period("renewal", draft.renewal, least=1)
        return Cancellation(
            title,
            note,
            draft.contract_end,
            draft.notice,
            draft.renewal,
            draft.lead_days,
            reopen=draft.reopen,
        )

    _date("first_due", draft.first_due)
    _period("every", draft.every, least=1)
    if draft.mode not in MODES:
        raise Invalid("mode", "Bitte den Rhythmus wählen.")
    return type(draft)(title, note, draft.first_due, draft.every, draft.mode, draft.lead_days)


def parse(raw: object) -> Draft:
    """A draft from the JSON the page sends."""
    if not isinstance(raw, dict):
        raise Invalid("kind", "Die Eingabe ist unlesbar.")
    kind = raw.get("kind")
    if kind not in KINDS:
        raise Invalid("kind", "Bitte die Art wählen.")
    title = _title(raw.get("title", ""))  # first, as it stands first in the form
    note = raw.get("note", "")
    lead = raw.get("lead_days")
    if lead is None or lead == "":
        lead = LEAD_DAYS[kind]
    draft: Draft
    if kind == "cancellation":
        renewal = raw.get("renewal")
        draft = Cancellation(
            title,
            note,
            _parse_date("contract_end", raw.get("contract_end")),
            _parse_period("notice", raw.get("notice")),
            None if renewal is None else _parse_period("renewal", renewal),
            lead,
            reopen=raw.get("reopen") is True,
        )
    else:
        cls = Maintenance if kind == "maintenance" else Inspection
        draft = cls(
            title,
            note,
            _parse_date("first_due", raw.get("first_due")),
            _parse_period("every", raw.get("every")),
            raw.get("mode", "after_completion"),
            lead,
        )
    return check(draft)


def to_json(draft: Draft) -> dict[str, object]:
    out: dict[str, object] = {
        "kind": draft.kind,
        "title": draft.title,
        "note": draft.note,
        "lead_days": draft.lead_days,
    }
    if isinstance(draft, Cancellation):
        out["contract_end"] = draft.contract_end.isoformat()
        out["notice"] = _period_json(draft.notice)
        out["renewal"] = None if draft.renewal is None else _period_json(draft.renewal)
        out["ticked"] = draft.ticked
    else:
        out["first_due"] = draft.first_due.isoformat()
        out["every"] = _period_json(draft.every)
        out["mode"] = draft.mode
    return out


def _period_json(period: Period) -> dict[str, object]:
    return {"n": period.n, "unit": period.unit}


def _title(value: object) -> str:
    title = " ".join(_text("title", value).split())
    if not title:
        raise Invalid("title", "Bitte einen Namen eingeben.")
    if len(title) > MOST_TITLE:
        raise Invalid("title", f"Der Name ist zu lang (höchstens {MOST_TITLE} Zeichen).")
    return title


def _whole(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _text(field: str, value: object) -> str:
    if not isinstance(value, str):
        raise Invalid(field, "Bitte Text eingeben.")
    try:
        value.encode("utf-8")  # a lone surrogate could never be saved
    except UnicodeEncodeError:
        raise Invalid(field, "Der Text enthält unlesbare Zeichen.") from None
    return value


def _date(field: str, value: date) -> None:
    if not FIRST_DATE <= value <= LAST_DATE:
        raise Invalid(
            field,
            f"Bitte ein Datum von {dates.long(FIRST_DATE)} bis {dates.long(LAST_DATE)} angeben.",
        )


def _period(field: str, period: Period, *, least: int) -> None:
    if period.unit not in dates.UNITS:
        raise Invalid(field, "Bitte die Einheit wählen.")
    if not _whole(period.n) or not least <= period.n <= MOST[period.unit]:
        raise Invalid(field, f"Bitte eine ganze Zahl von {least} bis {MOST[period.unit]} angeben.")


def _parse_date(field: str, value: object) -> date:
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    raise Invalid(field, "Bitte ein gültiges Datum angeben.")


def _parse_period(field: str, value: object) -> Period:
    if isinstance(value, dict):
        n, unit = value.get("n"), value.get("unit")
        if isinstance(n, int) and not isinstance(n, bool) and isinstance(unit, str):
            return Period(n, unit)
    raise Invalid(field, "Bitte eine ganze Zahl angeben.")
