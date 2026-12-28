"""Calendar arithmetic on plain dates. Pure."""

import calendar
from datetime import date, timedelta

UNITS = ("days", "weeks", "months", "years")

MONTH_NAMES = (
    "Januar",
    "Februar",
    "März",
    "April",
    "Mai",
    "Juni",
    "Juli",
    "August",
    "September",
    "Oktober",
    "November",
    "Dezember",
)


def month_length(year: int, month: int) -> int:
    return calendar.monthrange(year, month)[1]


def add(day: date, n: int, unit: str) -> date:
    """`day` moved by n units. Months and years clamp to the month's length,
    and a month-end stays a month-end."""
    if unit == "days":
        return day + timedelta(days=n)
    if unit == "weeks":
        return day + timedelta(weeks=n)
    months = n * 12 if unit == "years" else n
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    month += 1
    length = month_length(year, month)
    at_end = day.day == month_length(day.year, day.month)
    return date(year, month, length if at_end else min(day.day, length))


def long(day: date) -> str:
    return f"{day.day:02}.{day.month:02}.{day.year}"


def short(day: date, today: date) -> str:
    """Day and month, with the year only where it is not this one."""
    return f"{day.day:02}.{day.month:02}." if day.year == today.year else long(day)
