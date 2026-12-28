"""The seam `haushalt/household.py`: stories, date rules, reminding, crash order."""

import json
import re
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from world import World, cancellation, inspection, maintenance

from haushalt.drafts import Draft, Invalid, Maintenance, Period
from haushalt.store import DataError

# ---- repeats


def test_after_completion_counts_from_the_completion_date(world: World) -> None:
    world.home.add(maintenance(due="2027-03-01", every=(3, "months")))
    world.at("2027-03-17")
    world.tick("Heizung")
    assert world.dues("Heizung") == ["2027-06-17"]


@pytest.mark.parametrize(
    ("first", "ticked_on", "expected"),
    [
        # Counted from the anchor, 30.01. does not become a month-end after February.
        ("2027-01-30", ["2027-01-30", "2027-02-28"], ["2027-02-28", "2027-03-30"]),
        ("2027-01-31", ["2027-01-31", "2027-02-28"], ["2027-02-28", "2027-03-31"]),
        # Early: after the due date. Late: after the completion date.
        ("2027-03-10", ["2027-02-01"], ["2027-04-10"]),
        ("2027-03-10", ["2027-03-10", "2027-03-15"], ["2027-04-10", "2027-05-10"]),
        ("2027-03-10", ["2027-06-15"], ["2027-07-10"]),
        ("2027-03-10", ["2027-06-10"], ["2027-07-10"]),
    ],
)
def test_fixed_rhythm_takes_the_next_date_after_due_and_completion(
    world: World, first: str, ticked_on: list[str], expected: list[str]
) -> None:
    world.at("2027-01-04")
    world.home.add(maintenance(due=first, every=(1, "months"), mode="fixed"))
    for day, after in zip(ticked_on, expected, strict=True):
        world.at(day)
        world.tick("Heizung")
        assert world.dues("Heizung") == [after]


def test_changing_the_name_keeps_the_rhythm_counting_from_its_start(world: World) -> None:
    world.home.add(maintenance(due="2027-01-30", every=(1, "months"), mode="fixed"))
    world.at("2027-01-30")
    world.tick("Heizung")
    entry = world.entry_id("Heizung")
    world.home.change(entry, replace(world.home.entry(entry), title="Therme"))
    world.at("2027-02-28")
    world.tick("Therme")
    assert world.dues("Therme") == ["2027-03-30"]


def test_the_edit_form_reads_back_what_was_typed(world: World) -> None:
    draft = cancellation(note="Kundennr. 4", lead_days=50)
    world.home.add(draft)
    assert world.home.entry(world.entry_id("Strom")) == draft


# ---- cancellation deadlines


@pytest.mark.parametrize(
    ("end", "notice", "deadline"),
    [
        ("2027-12-31", (3, "months"), "2027-09-30"),
        ("2027-09-30", (1, "months"), "2027-08-31"),
        ("2027-06-30", (3, "months"), "2027-03-31"),
        ("2027-06-15", (6, "weeks"), "2027-05-04"),
    ],
)
def test_the_deadline_is_term_end_minus_notice(
    world: World, end: str, notice: tuple[int, str], deadline: str
) -> None:
    world.home.add(cancellation(end=end, notice=notice))
    assert world.dues("Strom") == [deadline]


def test_the_form_learns_the_deadline_before_saving(world: World) -> None:
    preview = world.home.preview(cancellation())
    assert preview.dates == ["30.09.2027", "30.09.2028", "30.09.2029"]
    assert not world.data.exists()


def test_a_single_term_whose_deadline_has_passed_is_refused(world: World) -> None:
    with pytest.raises(Invalid) as refused:
        world.home.add(cancellation(end="2027-02-28", renewal=None))
    assert refused.value.field == "contract_end"


def test_a_missed_deadline_stays_until_its_own_tick(world: World) -> None:
    world.home.add(cancellation())
    world.at("2027-10-01")
    assert [(i.due, i.label) for i in world.items()] == [
        ("2027-09-30", "Frist verpasst"),
        ("2028-09-30", "in 365 Tagen"),
    ]
    world.run("2028-10-01")
    assert [i.label for i in world.items()][:2] == ["Frist verpasst", "Frist verpasst"]
    assert world.dues("Strom") == ["2027-09-30", "2028-09-30", "2029-09-30"]

    newer = next(i for i in world.items() if i.due == "2028-09-30")
    world.home.tick(newer.ref)
    assert world.dues("Strom") == ["2027-09-30", "2029-09-30"]


def test_a_missed_deadline_survives_a_change_of_the_notice_period(world: World) -> None:
    world.home.add(cancellation())
    world.at("2027-10-01")
    entry = world.entry_id("Strom")
    world.home.change(entry, cancellation(notice=(4, "months")))
    assert world.dues("Strom") == ["2027-09-30", "2028-08-31"]


def test_a_term_ticked_before_its_deadline_is_no_longer_open(world: World) -> None:
    world.home.add(cancellation())
    world.run("2027-09-01")
    world.tick("Strom")
    assert world.dues("Strom") == ["2028-09-30"]
    world.run("2027-10-02")
    assert [i.label for i in world.items()] == ["in 364 Tagen"]


def test_gekuendigt_leaves_the_wall_and_completes_its_reminders(world: World) -> None:
    world.home.add(cancellation())
    world.run("2027-10-01")
    assert len([r for r in world.reminders() if r["title"].startswith("Strom")]) >= 1
    world.home.cancel(world.entry_id("Strom"))
    assert world.items() == []
    world.run()
    assert [r for r in world.reminders() if r["title"].startswith("Strom")] == []
    assert [r for r in world.reminders(done=True) if r["title"].startswith("Strom")]


# ---- invalid input


@pytest.mark.parametrize(
    ("draft", "field"),
    [
        (maintenance(title="   "), "title"),
        (maintenance(title="x" * 201), "title"),
        (maintenance(note="x" * 2001), "note"),
        (maintenance(title="\ud800"), "title"),
        (maintenance(due="1999-12-31"), "first_due"),
        (maintenance(every=(0, "months")), "every"),
        (maintenance(every=(101, "years")), "every"),
        (maintenance(every=(1, "fortnights")), "every"),
        (maintenance(mode="sometimes"), "mode"),
        (maintenance(lead_days=-1), "lead_days"),
        (maintenance(lead_days="7"), "lead_days"),
        (cancellation(end="2101-01-01"), "contract_end"),
        (cancellation(notice=(-1, "months")), "notice"),
        (cancellation(renewal=(0, "months")), "renewal"),
    ],
)
def test_invalid_input_names_the_field_in_german_and_saves_nothing(
    world: World, draft: Draft, field: str
) -> None:
    with pytest.raises(Invalid) as refused:
        world.home.add(draft)
    assert refused.value.field == field
    assert re.match(r"(Bitte|Der|Die) ", refused.value.message)
    assert not world.data.exists()


def test_an_invalid_change_leaves_the_entry_as_it_was(world: World) -> None:
    world.home.add(maintenance())
    before = world.data.read_bytes()
    with pytest.raises(Invalid):
        world.home.change(world.entry_id("Heizung"), maintenance(every=(0, "days")))
    with pytest.raises(Invalid):
        world.home.change(world.entry_id("Heizung"), cancellation())
    assert world.data.read_bytes() == before


# ---- reminding


@pytest.mark.parametrize(
    ("draft", "lead"),
    [
        (cancellation(title="X", end="2027-12-31"), 42),
        (inspection("X", "2027-09-30"), 28),
        (maintenance("X", "2027-09-30"), 7),
    ],
)
def test_lead_times_default_by_kind(world: World, draft: Draft, lead: int) -> None:
    world.home.add(draft)
    due = date(2027, 9, 30)
    world.run(date.fromordinal(due.toordinal() - lead - 15).isoformat())
    assert [r["title"] for r in world.reminders() if r["title"].startswith("X")] == []
    world.run(date.fromordinal(due.toordinal() - lead - 14).isoformat())
    assert world.reminder("X")["due"] == f"{date.fromordinal(due.toordinal() - lead)}T09:00"


def ping_days(world: World, start: str, until: str) -> list[str]:
    """The days the one reminder of X was set to, as a run each day moves it on."""
    seen: list[str] = []
    world.run(start)
    while True:
        day = world.reminder("X")["due"][:10]
        if day not in seen:
            seen.append(day)
        if world.today >= date.fromisoformat(until):
            return seen
        world.run_daily(date.fromordinal(world.today.toordinal() + 1).isoformat())


def test_pings_are_weekly_then_daily_in_the_last_week_and_after(world: World) -> None:
    world.home.add(inspection("X", "2027-03-31", lead_days=28))
    assert ping_days(world, "2027-02-20", "2027-04-03") == [
        "2027-03-03",
        "2027-03-10",
        "2027-03-17",
        *[f"2027-03-{day}" for day in range(24, 32)],
        "2027-04-01",
        "2027-04-02",
        "2027-04-03",
    ]


def test_a_lead_that_is_no_multiple_of_seven_turns_daily_a_week_before(world: World) -> None:
    world.home.add(inspection("X", "2027-03-31", lead_days=17))
    assert ping_days(world, "2027-03-10", "2027-03-26") == [
        "2027-03-14",
        "2027-03-21",
        "2027-03-24",
        "2027-03-25",
        "2027-03-26",
    ]


def test_with_a_lead_under_seven_days_it_is_daily_from_the_lead(world: World) -> None:
    world.home.add(maintenance("X", "2027-03-31", lead_days=3))
    assert ping_days(world, "2027-03-20", "2027-03-30") == [
        "2027-03-28",
        "2027-03-29",
        "2027-03-30",
    ]


def test_the_reminder_holds_the_real_date_the_note_and_the_marker(world: World) -> None:
    world.home.add(cancellation(note="Kundennr. 4"))
    world.run("2027-08-19")
    reminder = world.reminder("Strom")
    assert reminder["title"] == "Strom kündigen bis 30.09."
    assert reminder["url"].startswith("haushalt-tool://r/r_")
    assert reminder["notes"] == f"Kundennr. 4\n{reminder['url']}"


def test_after_nine_the_alarm_is_two_minutes_from_now(world: World) -> None:
    world.home.add(maintenance("X", "2027-01-04"))
    world.at("2027-01-04", hour=14)
    world.run()
    assert world.reminder("X")["due"] == "2027-01-04T14:02"
    world.at("2027-01-04", hour=15)
    world.run()
    assert world.reminder("X")["due"] == "2027-01-04T14:02"


def test_a_changed_name_reaches_the_reminder(world: World) -> None:
    world.home.add(maintenance("X", "2027-01-08"))
    world.run()
    entry = world.entry_id("X")
    world.home.change(entry, replace(world.home.entry(entry), title="Y"))
    world.run()
    assert world.reminder("Y")["title"] == "Y bis 08.01."
    assert not [r for r in world.reminders() if r["title"].startswith("X")]


def test_a_changed_date_replaces_the_reminder(world: World) -> None:
    world.home.add(maintenance("X", "2027-01-08"))
    world.run()
    world.home.change(world.entry_id("X"), maintenance("X", "2027-01-09"))
    world.run()
    assert world.reminder("X")["title"] == "X bis 09.01."


def test_the_heartbeat_comes_once_a_month_with_an_alarm_and_never_ahead(world: World) -> None:
    world.home.add(maintenance("Heizung", "2027-05-01"))
    world.run("2027-01-04")
    first = world.heartbeats()
    assert [r["title"] for r in first] == ["Haushalt läuft. Als Nächstes: Heizung (01.05.)"]
    assert first[0]["due"] == "2027-01-04T09:00"
    world.run_daily("2027-01-31")
    assert world.heartbeats() == first and world.heartbeats(done=True) == []

    world.run("2027-02-01")
    assert [r["due"] for r in world.heartbeats()] == ["2027-02-01T09:00"]
    assert [r["id"] for r in world.heartbeats(done=True)] == [first[0]["id"]]


def test_a_ticked_heartbeat_is_not_made_again_that_month(world: World) -> None:
    world.run("2027-01-04")
    world.fake.tick_item(world.heartbeats()[0]["id"], date(2027, 1, 4))
    world.run("2027-01-05")
    world.run("2027-01-06")
    assert world.heartbeats() == []


# ---- ticks from the iPhone


def test_a_tick_on_the_iphone_is_taken_over_with_its_completion_date(world: World) -> None:
    world.home.add(maintenance("X", "2027-01-08", every=(1, "months")))
    world.run()
    world.fake.tick_item(world.reminder("X")["id"], date(2027, 1, 7))
    world.run("2027-01-20")  # the Mac was off meanwhile
    assert world.dues("X") == ["2027-02-07"]


def test_ticking_in_both_places_counts_once(world: World) -> None:
    world.home.add(maintenance("X", "2027-01-08", every=(1, "months")))
    world.run()
    reminder = world.reminder("X")["id"]
    world.fake.tick_item(reminder, date(2027, 1, 4))
    ref = world.item("X").ref
    world.home.tick(ref)
    world.at("2027-01-05")
    world.home.tick(ref)  # a second click on a stale page, a day later
    world.run("2027-01-25")
    world.run()
    assert world.dues("X") == ["2027-02-04"]


def test_a_stale_click_after_the_iphone_tick_counts_nothing(world: World) -> None:
    world.home.add(maintenance("X", "2027-01-08", every=(1, "months")))
    world.run()
    ref = world.item("X").ref
    world.fake.tick_item(world.reminder("X")["id"], date(2027, 1, 4))
    world.run()
    world.at("2027-01-06")
    world.home.tick(ref)
    assert world.dues("X") == ["2027-02-04"]


def test_a_tick_in_the_browser_reaches_the_iphone(world: World) -> None:
    world.home.add(maintenance("X", "2027-01-08"))
    world.run()
    reminder = world.reminder("X")["id"]
    world.tick("X")
    world.run()
    assert reminder in [r["id"] for r in world.reminders(done=True)]


def test_without_access_the_page_still_works_and_delivers_later(world: World) -> None:
    world.run()
    world.fake.set_access(False)
    world.home.add(maintenance("X", "2027-01-08"))
    world.run()
    assert world.problems() == ["reminders_denied"]
    assert world.dues("X") == ["2027-01-08"]
    world.fake.set_access(True)
    world.run()
    assert world.problems() == []
    assert world.reminder("X")


# ---- crashes


class Crash(BaseException):
    """The process dies: nothing may catch it."""


class Dying:
    def __init__(self, world: World, *, after_saving: bool) -> None:
        self.world = world
        self.after_saving = after_saving

    def call(self, request: dict[str, Any]) -> dict[str, Any]:
        if request["op"] == "save":
            if self.after_saving:
                self.world.fake.call(request)
            raise Crash
        return self.world.fake.call(request)


@pytest.mark.parametrize("after_saving", [False, True])
def test_a_crash_between_ledger_and_reminders_makes_no_duplicate(
    world: World, after_saving: bool
) -> None:
    world.home.add(maintenance("X", "2027-01-08"))
    world.restart(Dying(world, after_saving=after_saving))
    with pytest.raises(Crash):
        world.run()
    world.restart()
    for _ in range(4):
        world.run()
    assert [r["title"] for r in world.reminders() if r["title"].startswith("X")] == ["X bis 08.01."]


# ---- the data file and its copy


@pytest.mark.parametrize(
    "content",
    [b"", b"{", b"[]", b'{"schema": 2}', b'{"schema": 1, "list": {"id": null}, "entries": []}'],
)
def test_an_unreadable_data_file_is_reported_and_left_as_it_is(
    world: World, content: bytes
) -> None:
    world.home.add(maintenance())
    world.run()
    copy = world.copy()
    reminders = world.fake.lists()
    world.data.write_bytes(content)
    world.restart()
    world.run("2027-03-01")
    assert world.problems() == ["data_unreadable"]
    assert not world.home.wall().empty
    with pytest.raises(Exception, match="beschädigt"):
        world.home.add(maintenance("Neu"))
    assert world.data.read_bytes() == content
    assert world.copy() == copy
    assert world.fake.lists() == reminders


def test_a_lost_data_file_is_not_replaced_by_an_empty_one_over_its_copy(world: World) -> None:
    world.home.add(maintenance())
    world.run()
    copy = world.copy()
    world.data.unlink()
    world.restart()
    world.run()
    assert world.problems() == ["data_unreadable"]
    assert not world.data.exists()
    assert world.copy() == copy


def test_a_ticked_occurrence_keeps_no_date_in_the_ledger(world: World) -> None:
    world.home.add(maintenance("X", "2027-01-08", every=(1, "months")))
    world.home.add(cancellation("Y", end="2027-04-30"))
    world.home.add(maintenance("Z", "2027-01-09"))
    world.run()
    world.tick("X")
    world.tick("Y")
    world.fake.tick_item(world.reminder("Z")["id"], date(2027, 1, 4))
    ledger = json.loads(world.data.read_bytes())["reminders"]
    ticked = [r for r in ledger.values() if r["state"] != "open"]
    assert len(ticked) == 2 and all(r["key"] is None for r in ticked)
    world.run()
    ledger = json.loads(world.data.read_bytes())["reminders"]
    ticked = [r for r in ledger.values() if r["state"] == "settled"]
    assert len(ticked) == 3 and all(r["key"] is None for r in ticked)


def copied(world: World) -> Any:
    return json.loads(world.copy())


def test_the_data_is_copied_after_a_change(world: World) -> None:
    world.home.add(maintenance("X"))
    world.run()
    assert [e["title"] for e in copied(world)["entries"].values()] == ["X"]
    world.home.change(world.entry_id("X"), maintenance("Y"))
    world.run()
    assert [e["title"] for e in copied(world)["entries"].values()] == ["Y"]
    assert copied(world) == json.loads(world.data.read_bytes())


def test_a_missing_icloud_drive_is_shown_and_not_created(world: World, tmp_path: Path) -> None:
    world.icloud.rmdir()
    world.home.add(maintenance())
    world.run()
    assert world.problems() == ["copy_failed"]
    assert "iCloud Drive fehlt" in world.home.wall().problems[0].text
    assert not world.icloud.exists()
    world.icloud.mkdir()
    world.run()
    assert world.problems() == []
    assert copied(world)["entries"]


def test_a_failed_write_of_the_copy_is_shown_and_retried(world: World) -> None:
    (world.icloud / "haushalt").write_text("a file where the folder belongs")
    world.home.add(maintenance())
    world.run()
    assert world.problems() == ["copy_failed"]
    (world.icloud / "haushalt").unlink()
    world.run()
    assert world.problems() == []


# ---- the wall


def test_the_wall_tones_and_places_entries(world: World) -> None:
    world.home.add(maintenance("alt", "2026-11-05"))
    world.home.add(maintenance("bald", "2027-01-18"))
    world.home.add(maintenance("dann", "2027-01-19"))
    world.home.add(maintenance("Dezember", "2027-12-31"))
    world.home.add(maintenance("fern", "2028-01-01"))
    wall = world.home.wall()
    assert [m.label for m in wall.months][::11] == ["Januar 2027", "Dezember 2027"]
    assert [(i.title, i.tone) for i in wall.earlier] == [("alt", "overdue")]
    assert [(i.title, i.tone) for i in wall.months[0].items] == [
        ("bald", "soon"),
        ("dann", "later"),
    ]
    assert [i.title for i in wall.months[11].items] == ["Dezember"]
    assert [i.title for i in wall.beyond] == ["fern"]


def test_a_period_in_days_and_weeks(world: World) -> None:
    world.home.add(maintenance("X", "2027-01-04", every=(10, "days")))
    world.tick("X")
    assert world.dues("X") == ["2027-01-14"]
    entry = world.entry_id("X")
    draft = world.home.entry(entry)
    assert isinstance(draft, Maintenance)
    world.home.change(entry, replace(draft, every=Period(2, "weeks")))
    world.tick("X")
    assert world.dues("X") == ["2027-01-18"]


# ---- the copy of another Mac or an earlier install

THEIRS = b'{"from": "the old Mac"}'


def plant(world: World, name: str = "data.json") -> None:
    folder = world.icloud / "haushalt"
    folder.mkdir(exist_ok=True)
    (folder / name).write_bytes(THEIRS)


def test_a_copy_that_appears_after_the_first_run_is_never_overwritten(world: World) -> None:
    world.home.add(maintenance("X"))
    world.run()
    for name in ("data.json", *world.copies()):
        plant(world, name)  # as iCloud delivers it late, also over the tool's own file
    planted = world.copies()
    world.home.add(maintenance("Y"))
    world.run()
    world.restart()
    world.run()
    assert {name: world.copies().get(name) for name in planted} == planted
    assert "copy_held" in world.problems()
    assert "nicht geschrieben" in " ".join(p.text for p in world.home.wall().problems)


def test_a_fresh_start_puts_no_empty_data_into_icloud(world: World) -> None:
    world.run()
    assert world.copies() == {}
    world.home.add(maintenance("X"))
    world.run()
    assert len(world.copies()) == 1
    world.home.delete(world.entry_id("X"))  # emptied on purpose: that is copied
    world.run()
    assert [json.loads(c)["entries"] for c in world.copies().values()] == [{}]


def test_an_old_copy_arriving_at_an_empty_tool_is_pointed_out(world: World) -> None:
    world.run()  # installed before iCloud had synced
    plant(world)
    world.run()
    assert world.problems() == ["copy_found"]
    assert str(world.icloud / "haushalt") in world.home.wall().problems[0].text
    world.home.add(maintenance("X"))
    world.run()
    assert world.problems() == []
    assert world.copies()["data.json"] == THEIRS


def test_the_tool_goes_on_writing_its_own_copy_after_a_restart(world: World) -> None:
    world.home.add(maintenance("X"))
    world.run()
    name = list(world.copies())
    world.restart()
    world.home.add(maintenance("Y"))
    world.run()
    assert list(world.copies()) == name and world.problems() == []
    assert b'"Y"' in world.copies()[name[0]]


# ---- the same date twice


def test_a_stale_click_counts_nothing_when_the_next_date_is_the_same(world: World) -> None:
    world.home.add(maintenance("X", "2027-01-11", every=(1, "weeks")))
    world.run()
    ref = world.item("X").ref
    world.fake.tick_item(world.reminder("X")["id"], date(2027, 1, 4))  # one week ahead of due
    world.run()
    assert world.dues("X") == ["2027-01-11"]
    world.at("2027-01-05")  # a day later, so that counting twice would move the date
    world.home.tick(ref)  # the page still shows what it showed before the phone's tick
    assert world.dues("X") == ["2027-01-11"]
    world.run()
    assert world.reminder("X")["title"] == "X bis 11.01."
    world.home.tick(world.item("X").ref)  # the new occurrence itself can be ticked
    assert world.dues("X") == ["2027-01-12"]


# ---- a save that keeps failing


class NoSaving:
    def __init__(self, world: World) -> None:
        self.world = world
        self.attempts = 0

    def call(self, request: dict[str, Any]) -> dict[str, Any]:
        if request["op"] == "save":
            self.attempts += 1
            return {"ok": False, "error": "failed", "message": "disk full"}
        return self.world.fake.call(request)


def test_a_save_that_keeps_failing_is_retried_and_shown_every_run(world: World) -> None:
    world.home.add(maintenance("X", "2027-01-08"))
    bridge = NoSaving(world)
    world.restart(bridge)
    for round_ in range(1, 5):
        world.run()
        assert world.problems() == ["reminders_failed"], round_
        assert bridge.attempts == 2 * round_, round_  # the entry and the heartbeat
    world.restart()
    world.run()
    assert world.problems() == []
    assert world.reminder("X")


# ---- what is refused, and only for this


def test_a_file_of_another_schema_is_refused_however_complete(world: World) -> None:
    world.home.add(maintenance())
    content = world.data.read_bytes().replace(b'"schema": 1', b'"schema": 2')
    assert content != world.data.read_bytes()
    world.data.write_bytes(content)
    assert world.problems() == ["data_unreadable"]
    world.run()
    assert world.data.read_bytes() == content


def test_with_the_data_file_lost_a_page_write_makes_no_new_one(world: World) -> None:
    world.home.add(maintenance())
    world.run()
    copy = world.copy()
    world.data.unlink()
    with pytest.raises(DataError, match="Kopie"):
        world.home.add(maintenance("Neu"))
    assert not world.data.exists()
    assert world.copy() == copy


def test_the_monthly_reminder_names_the_three_nearest(world: World) -> None:
    for title, due in [
        ("Mai", "2027-05-01"),
        ("Februar", "2027-02-01"),
        ("Juni", "2027-06-01"),
        ("April", "2027-04-01"),
        ("März", "2027-03-01"),
    ]:
        world.home.add(maintenance(title, due))
    world.run()
    assert [r["title"] for r in world.heartbeats()] == [
        "Haushalt läuft. Als Nächstes: Februar (01.02.), März (01.03.), April (01.04.)"
    ]
