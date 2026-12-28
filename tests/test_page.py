"""The page in a real browser, against the server with a file-backed stand-in."""

import re
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest
from playwright.sync_api import Locator, Page, expect
from serving import serving
from world import World, cancellation, inspection, maintenance

from haushalt.web import Server

RED, YELLOW = "rgb(229, 72, 77)", "rgb(242, 179, 61)"


@pytest.fixture
def site(tmp_path: Path) -> Iterator[tuple[World, Server]]:
    with serving(tmp_path) as found:
        yield found


def visit(page: Page, server: Server) -> None:
    page.set_default_timeout(5000)
    page.goto(server.origin)


def rows(page: Page) -> Locator:
    return page.locator(".row.month")


def entry(page: Page, title: str) -> Locator:
    return page.locator("#planner .entry", has_text=title)


def panel_field(page: Page, name: str) -> Locator:
    return page.locator(f"#form [name={name}]")


def test_the_empty_page_leads_to_the_first_entry(page: Page, site: tuple[World, Server]) -> None:
    world, server = site
    visit(page, server)
    page.get_by_role("button", name="Ersten Eintrag anlegen").click()
    panel_field(page, "kind").select_option("cancellation")
    panel_field(page, "title").fill("Strom")
    panel_field(page, "contract_end").fill("2027-12-31")
    panel_field(page, "notice_n").fill("3")
    panel_field(page, "renewal_n").fill("12")
    expect(page.locator("#preview")).to_contain_text("Kündigungsfrist: 30.09.2027")
    assert not world.data.exists()
    page.get_by_role("button", name="Speichern").click()
    expect(entry(page, "Strom")).to_have_count(1)
    expect(page.locator("#panel")).to_be_hidden()
    expect(page.locator("#empty")).to_be_hidden()


def test_invalid_input_is_shown_at_the_field(page: Page, site: tuple[World, Server]) -> None:
    world, server = site
    visit(page, server)
    page.get_by_role("button", name="Neuer Eintrag").click()
    page.get_by_role("button", name="Speichern").click()
    expect(page.locator(".error[data-field=title]")).to_have_text("Bitte einen Namen eingeben.")
    expect(panel_field(page, "title")).to_have_value("")
    assert not world.data.exists()


def test_the_wall_shows_twelve_months_and_one_day_per_entry(
    page: Page, site: tuple[World, Server]
) -> None:
    world, server = site
    world.home.add(maintenance("alt", "2026-12-20"))
    world.home.add(maintenance("bald", "2027-01-18"))
    world.home.add(inspection("dann", "2027-01-19"))
    world.home.add(maintenance("Silvester", "2027-12-31"))
    world.home.add(inspection("fern", "2028-06-01"))
    visit(page, server)
    expect(page.get_by_role("heading", name="Was ansteht")).to_be_visible()
    expect(rows(page)).to_have_count(12)
    expect(rows(page).first.locator(".label")).to_have_text("Januar 2027")
    expect(rows(page).last.locator(".label")).to_have_text("Dezember 2027")
    expect(rows(page).first.locator(".total")).to_have_text("3")
    expect(rows(page).first.locator(".total")).to_have_class(re.compile("many"))
    expect(rows(page).first.locator(".today")).to_have_count(1)
    expect(page.locator(".today")).to_have_count(1)

    for title, day in (("alt", "20"), ("bald", "18"), ("Silvester", "31")):
        expect(entry(page, title)).to_have_count(1)
        expect(entry(page, title).locator(".day")).to_have_text(day)
        width = page.locator(".head .days span").first.bounding_box()
        mark = entry(page, title).locator(".day").bounding_box()
        column = page.locator(".head .days span").nth(int(day) - 1).bounding_box()
        assert width and mark and column
        assert abs(mark["x"] - column["x"]) < 3 and abs(mark["width"] - width["width"]) < 3

    expect(entry(page, "alt").locator(".day")).to_have_css("background-color", RED)
    expect(entry(page, "bald").locator(".day")).to_have_css("background-color", YELLOW)
    expect(entry(page, "dann").locator(".day")).not_to_have_css("background-color", YELLOW)
    expect(page.locator("#tiles li")).to_have_count(4)
    expect(page.locator("#tiles li").nth(1)).to_contain_text("in 14 Tagen")
    expect(page.locator("#beyond")).to_contain_text("01.06.2028 fern")
    expect(page.locator("#planner")).not_to_contain_text("fern")


def test_a_click_allows_ticking_off(page: Page, site: tuple[World, Server]) -> None:
    world, server = site
    world.home.add(maintenance("Heizung", "2027-01-10", every=(1, "months")))
    visit(page, server)
    entry(page, "Heizung").click()
    page.get_by_role("button", name="Abhaken").click()
    expect(entry(page, "Heizung").locator(".day")).to_have_text("4")
    assert world.dues("Heizung") == ["2027-02-04"]


def test_a_click_allows_changing_in_a_prefilled_form(
    page: Page, site: tuple[World, Server]
) -> None:
    world, server = site
    world.home.add(cancellation("Strom", note="Kundennr. 4", lead_days=50))
    visit(page, server)
    page.locator("#tiles button").first.click()
    for name, value in (
        ("title", "Strom"),
        ("note", "Kundennr. 4"),
        ("contract_end", "2027-12-31"),
        ("notice_n", "3"),
        ("notice_unit", "months"),
        ("renewal_n", "12"),
        ("lead_days", "50"),
    ):
        expect(panel_field(page, name)).to_have_value(value)
    panel_field(page, "title").fill("Gas")
    page.get_by_role("button", name="Speichern").click()
    expect(entry(page, "Gas")).to_have_count(1)
    assert world.home.entry(world.entry_id("Gas")) == cancellation(
        "Gas", note="Kundennr. 4", lead_days=50
    )


def test_a_click_allows_cancelling_and_deleting(page: Page, site: tuple[World, Server]) -> None:
    world, server = site
    world.home.add(cancellation("Strom"))
    world.home.add(maintenance("Heizung", "2027-02-01"))
    visit(page, server)
    page.on("dialog", lambda dialog: dialog.accept())
    entry(page, "Heizung").click()
    expect(page.get_by_role("button", name="Gekündigt")).to_be_hidden()
    page.get_by_role("button", name="Löschen").click()
    expect(entry(page, "Heizung")).to_have_count(0)
    entry(page, "Strom").click()
    page.get_by_role("button", name="Gekündigt").click()
    expect(entry(page, "Strom")).to_have_count(0)
    assert world.items() == []


def test_escape_closes_and_a_declined_question_deletes_nothing(
    page: Page, site: tuple[World, Server]
) -> None:
    world, server = site
    world.home.add(maintenance("Heizung", "2027-02-01"))
    visit(page, server)
    page.on("dialog", lambda dialog: dialog.dismiss())
    entry(page, "Heizung").click()
    page.get_by_role("button", name="Löschen").click()
    page.keyboard.press("Escape")
    expect(page.locator("#panel")).to_be_hidden()
    assert world.dues("Heizung") == ["2027-02-01"]


def test_missing_access_and_a_failed_copy_are_shown(page: Page, site: tuple[World, Server]) -> None:
    world, server = site
    world.fake.set_access(False)
    world.icloud.rmdir()
    world.run()
    visit(page, server)
    expect(page.locator("#problems")).to_contain_text("Kein Zugriff auf Erinnerungen")
    expect(page.locator("#problems")).to_contain_text("Kopie nach iCloud Drive ist fehlgeschlagen")


@pytest.mark.parametrize("trigger", ["a minute passes", "the window gets the focus"])
def test_an_open_page_shows_a_tick_made_elsewhere(
    page: Page, site: tuple[World, Server], trigger: str
) -> None:
    world, server = site
    world.home.add(maintenance("Heizung", "2027-01-08", every=(1, "months")))
    world.run()
    page.clock.install()
    visit(page, server)
    expect(entry(page, "Heizung").locator(".day")).to_have_text("8")
    page.evaluate("window.notReloaded = true")
    entry(page, "Heizung").click()
    expect(panel_field(page, "title")).to_have_value("Heizung")
    world.fake.tick_item(world.reminder("Heizung")["id"], date(2027, 1, 3))
    world.run()
    if trigger == "a minute passes":
        page.clock.fast_forward(61_000)
    else:
        page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(entry(page, "Heizung").locator(".day")).to_have_text("3")
    expect(page.locator("#panel-message")).to_contain_text("inzwischen abgehakt")
    expect(page.get_by_role("button", name="Speichern")).to_be_disabled()
    assert page.evaluate("window.notReloaded")
