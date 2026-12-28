"""A household in a temporary directory, with a stand-in for Reminders and a set clock."""

from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from haushalt.bridge import Bridge, FakeBridge
from haushalt.drafts import Cancellation, Inspection, Maintenance, Period
from haushalt.household import Household, Item, Wall
from haushalt.ownlist import OwnList
from haushalt.store import Backup, Store


class SetClock:
    def __init__(self, now: datetime) -> None:
        self.current = now

    def now(self) -> datetime:
        return self.current


class World:
    def __init__(self, root: Path, today: str = "2027-01-04", fake: FakeBridge | None = None):
        self.root = root
        self.data = root / "data" / "data.json"
        self.icloud = root / "icloud"
        self.icloud.mkdir(exist_ok=True)
        self.clock = SetClock(datetime.combine(date.fromisoformat(today), time(8, 0)))
        self.fake = fake or FakeBridge()
        self.home = self.restart()

    def restart(self, bridge: Bridge | None = None) -> Household:
        """The process as it starts anew: only the files and Reminders remain."""
        self.home = Household(
            Store(self.data),
            OwnList(bridge or self.fake),
            Backup(self.icloud, self.data.parent),
            self.clock,
        )
        return self.home

    @property
    def today(self) -> date:
        return self.clock.current.date()

    def at(self, day: str, hour: int = 8) -> None:
        self.clock.current = datetime.combine(date.fromisoformat(day), time(hour, 0))

    def run(self, day: str | None = None) -> None:
        if day:
            self.at(day)
        self.home.run()

    def run_daily(self, until: str) -> None:
        while self.today < date.fromisoformat(until):
            self.clock.current += timedelta(days=1)
            self.home.run()

    def items(self) -> list[Item]:
        wall = self.home.wall()
        return wall.earlier + [i for month in wall.months for i in month.items] + wall.beyond

    def item(self, title: str) -> Item:
        found = [item for item in self.items() if item.title == title]
        assert len(found) == 1, f"{title}: {found}"
        return found[0]

    def dues(self, title: str) -> list[str]:
        return [item.due for item in self.items() if item.title == title]

    def tick(self, title: str) -> Wall:
        return self.home.tick(self.item(title).ref)

    def entry_id(self, title: str) -> str:
        return next(item.ref.entry for item in self.items() if item.title == title)

    def reminders(self, *, done: bool = False) -> list[dict[str, Any]]:
        """The reminders in the tool's lists, open ones unless `done`."""
        return [
            {"id": key, **item}
            for found in self.fake.lists().values()
            if found["title"] == "Haushalt"
            for key, item in found["items"].items()
            if item["completed"] == done
        ]

    def reminder(self, start: str) -> dict[str, Any]:
        found = [item for item in self.reminders() if item["title"].startswith(start)]
        assert len(found) == 1, f"{start}: {[item['title'] for item in self.reminders()]}"
        return found[0]

    def heartbeats(self, *, done: bool = False) -> list[dict[str, Any]]:
        return [r for r in self.reminders(done=done) if r["title"].startswith("Haushalt läuft")]

    def copies(self) -> dict[str, bytes]:
        """Every file below iCloud Drive."""
        return {p.name: p.read_bytes() for p in self.icloud.glob("haushalt/*") if p.is_file()}

    def copy(self) -> bytes:
        """The one copy this install has made."""
        (content,) = self.copies().values()
        return content

    def problems(self) -> list[str]:
        return [problem.code for problem in self.home.wall().problems]


def maintenance(
    title: str = "Heizung",
    due: str = "2027-03-01",
    every: tuple[int, str] = (1, "years"),
    **more: Any,
) -> Maintenance:
    return Maintenance(title, more.pop("note", ""), date.fromisoformat(due), Period(*every), **more)


def inspection(
    title: str = "TÜV", due: str = "2027-03-01", every: tuple[int, str] = (2, "years"), **more: Any
) -> Inspection:
    return Inspection(title, more.pop("note", ""), date.fromisoformat(due), Period(*every), **more)


def cancellation(
    title: str = "Strom",
    end: str = "2027-12-31",
    notice: tuple[int, str] = (3, "months"),
    renewal: tuple[int, str] | None = (12, "months"),
    **more: Any,
) -> Cancellation:
    return Cancellation(
        title,
        more.pop("note", ""),
        date.fromisoformat(end),
        Period(*notice),
        Period(*renewal) if renewal else None,
        **more,
    )
