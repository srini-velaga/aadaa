"""Exercise the forecast with synthetic data. The four scenarios are of RKI-253."""

import re
from collections.abc import Iterator

import pytest
from playwright.sync_api import Browser, Locator, Page, expect, sync_playwright

from tests.finance.postgres import web_server


@pytest.fixture(scope="module")
def preview_url() -> Iterator[str]:
    with web_server("http://127.0.0.1:1") as url:
        yield url + "/preview/forecast"


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        chromium = playwright.chromium.launch()
        yield chromium
        chromium.close()


@pytest.fixture
def page(browser: Browser) -> Iterator[Page]:
    # Which plans can still be made depends on the day.
    tab = browser.new_page(timezone_id="America/New_York")
    tab.clock.set_fixed_time("2026-12-31T17:00:00Z")
    errors: list[str] = []
    tab.on("pageerror", lambda error: errors.append(str(error)))
    yield tab
    tab.close()
    assert not errors


def visit(page: Page, url: str, name: str) -> None:
    page.goto(f"{url}?fixture={name}", wait_until="networkidle")


def fits(page: Page) -> None:
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def tile(page: Page, name: str) -> Locator:
    return page.get_by_role("region", name=name, exact=True)


def day(page: Page, name: str) -> Locator:
    return tile(page, "Upcoming").get_by_role("button", name=re.compile(name))


def names(page: Page) -> list[str]:
    """The tiles in the order in which they are read."""
    tiles = page.get_by_role("region", name="Forecast").get_by_role("region")
    return tiles.evaluate_all("els => els.map(e => e.getAttribute('aria-label'))")


@pytest.mark.parametrize("width", [360, 1280])
def test_limited_history(page: Page, preview_url: str, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    visit(page, preview_url, "limited")
    assert names(page) == ["Projected balance", "January 2027", "Upcoming", "Paydays"]
    note = tile(page, "January 2027")
    expect(note).to_contain_text(
        "There isn’t enough spending history to estimate January yet."
    )
    expect(note).not_to_contain_text("$")
    upcoming = tile(page, "Upcoming")
    expect(upcoming).to_contain_text("No scheduled payments or confirmed paydays yet.")
    expect(upcoming.get_by_role("button", name="Plan a payment")).to_be_visible()
    expect(upcoming.get_by_role("link", name="Missing a bill?")).to_be_visible()
    # A flat line says nothing.
    expect(page.get_by_role("slider")).to_have_count(0)
    expect(tile(page, "Projected balance")).to_contain_text(
        "Starting balance $1,850.00 · Dec 31"
    )
    fits(page)


@pytest.mark.parametrize("width", [360, 1280])
def test_suggested_payday(page: Page, preview_url: str, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    visit(page, preview_url, "suggested")
    estimate = tile(page, "Estimated January costs")
    expect(estimate.locator(".figure")).to_have_text("$2,460")
    expect(estimate).to_contain_text("No scheduled bills identified yet.")
    expect(estimate.locator("[style*=flex-grow]")).to_have_count(0)
    expect(estimate).not_to_contain_text("Expected income")
    asked = tile(page, "Is this your payday?")
    # Nothing else is known about pay, so there is no empty tile for it.
    expect(tile(page, "Paydays")).to_have_count(0)
    expect(asked).to_contain_text(
        "Twice a month, on the 5th and 20th, $2,400.00 into Checking"
    )
    expect(asked).to_contain_text("Next Jan 5")
    expect(asked).to_contain_text("Excluded from projections until confirmed.")
    asked.get_by_text("From 6 deposits").click()
    expect(asked.get_by_text("Oct 5")).to_be_visible()

    # Dismissed, and back.
    asked.get_by_role("button", name="Dismiss Harbor Books").click()
    expect(asked).to_have_count(0)
    undo = page.get_by_role("button", name="Undo")
    expect(undo).to_be_focused()
    undo.press("Enter")
    expect(asked).to_be_visible()
    expect(day(page, "Harbor Books")).to_have_count(0)

    asked.get_by_role("button", name="Confirm Harbor Books").click()
    expect(day(page, "Harbor Books")).to_have_count(2)
    expect(day(page, "Harbor Books").first).to_contain_text("Expected income")
    expect(day(page, "Harbor Books").first).to_contain_text("+$2,400.00")
    expect(estimate).to_contain_text("Expected income$4,800")
    expect(estimate).to_contain_text("Estimated difference+$2,340")
    expect(tile(page, "Paydays")).to_contain_text("Harbor Books")
    # It moves nothing twice, and all of it goes away again.
    expect(undo).to_be_focused()
    undo.press("Enter")
    expect(asked).to_be_visible()
    expect(day(page, "Harbor Books")).to_have_count(0)
    expect(estimate).not_to_contain_text("Expected income")
    fits(page)


@pytest.mark.parametrize("width", [360, 1280])
def test_scheduled_activity(page: Page, preview_url: str, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    visit(page, preview_url, "scheduled")
    assert names(page) == [
        "Estimated January costs",
        "Projected balance",
        "Upcoming",
        "Paydays",
    ]
    estimate = tile(page, "Estimated January costs")
    for text in (
        "January 2027 · Based on past spending",
        "Scheduled bills$1,400",
        "Other spendingAbout $1,060",
        "Expected income$4,800",
        "Estimated difference+$2,340",
    ):
        expect(estimate).to_contain_text(text)
    expect(estimate.locator("[style*=flex-grow]")).to_have_count(2)
    balance = tile(page, "Projected balance")
    expect(balance).to_contain_text("Checking · Next 30 days")
    expect(balance).to_contain_text("Starting balance $1,850.00 · Dec 31")
    expect(balance).to_contain_text("$600.00")
    expect(balance).to_contain_text("Lowest projected balance · Jan 2")
    expect(balance).to_contain_text("Everyday spending is excluded.")
    expect(page.get_by_role("list", name="Below zero")).to_have_count(0)

    rows = tile(page, "Upcoming").get_by_role("button", expanded=False)
    expect(rows).to_have_text(
        [
            re.compile("Jan 2.*Rent.*Scheduled bill.*-\\$1,250.00"),
            re.compile("Jan 5.*Harbor Books.*Expected income.*\\+\\$2,400.00"),
            re.compile("Jan 10.*Electricity.*Scheduled bill.*about -\\$90.00"),
            re.compile("Jan 15.*Internet.*-\\$60.00"),
            re.compile("Jan 20.*Harbor Books.*\\+\\$2,400.00"),
        ]
    )
    rent = day(page, "Rent")
    rent.focus()
    page.keyboard.press("Enter")
    expect(rent).to_have_attribute("aria-expanded", "true")
    upcoming = tile(page, "Upcoming")
    expect(upcoming).to_contain_text("Checking before$1,850.00")
    expect(upcoming).to_contain_text("Projected after$600.00")
    expect(upcoming.get_by_role("link", name="Open Rent")).to_be_visible()
    fits(page)

    slider = page.get_by_role("slider")
    expect(slider).to_have_attribute("aria-valuetext", "Jan 2, $600.00")
    slider.press("End")
    expect(slider).to_have_attribute("aria-valuetext", "Jan 30, $5,250.00")
    # The estimate stays the same, whatever the balance does.
    expect(estimate.locator(".figure")).to_have_text("$2,460")


@pytest.mark.parametrize("width", [360, 1280])
def test_low_balance(page: Page, preview_url: str, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    visit(page, preview_url, "low")
    warning = page.get_by_role("list", name="Below zero")
    expect(warning).to_have_text(
        "Checking may fall $150.00 below zero on Jan 2. "
        "Its projected balance returns above zero on Jan 5."
    )
    expect(warning).to_be_in_viewport()
    expect(tile(page, "Estimated January costs")).to_contain_text("+$2,340")
    expect(day(page, "Rent")).to_contain_text("Below zero after this")
    expect(page.get_by_role("slider")).to_have_attribute(
        "aria-valuetext", "Jan 2, -$150.00, below zero"
    )
    fits(page)


def test_a_warning_stays_for_an_account_that_is_not_shown(
    page: Page, preview_url: str
) -> None:
    visit(page, preview_url, "accounts&account=savings")
    warning = page.get_by_role("list", name="Below zero")
    balance = tile(page, "Projected balance")
    upcoming = tile(page, "Upcoming")
    expect(upcoming).to_contain_text("Vacation savings · Next 30 days")
    expect(upcoming).to_contain_text("Nothing is scheduled for this account.")
    upcoming.get_by_text("3 bills from other accounts").click()
    bill = upcoming.get_by_role("link", name=re.compile("Rent"))
    expect(bill).to_have_attribute("href", "/overview/recurring")
    expect(warning).to_contain_text("Checking may fall $150.00 below zero")
    page.get_by_label("Account").select_option("Checking")
    expect(tile(page, "Upcoming")).to_contain_text("Checking · Next 30 days")
    expect(day(page, "Rent")).to_be_visible()
    expect(balance).to_contain_text("-$150.00")


def test_without_a_recent_balance_the_activity_stays(
    page: Page, preview_url: str
) -> None:
    visit(page, preview_url, "withheld")
    expect(tile(page, "Projected balance")).to_contain_text(
        "Its last balance is from Oct 2"
    )
    expect(page.get_by_role("slider")).to_have_count(0)
    upcoming = tile(page, "Upcoming")
    pay = upcoming.get_by_role("listitem").filter(has_text="Harbor Books")
    expect(pay).to_have_count(2)
    # Without a balance there is nothing to open for it.
    expect(pay.get_by_role("button")).to_have_count(0)
    day(page, "Rent").click()
    expect(upcoming.get_by_role("link", name="Open Rent")).to_be_visible()
    expect(upcoming).not_to_contain_text("before")
    expect(tile(page, "Estimated January costs")).to_contain_text("+$2,340")


@pytest.mark.parametrize("width", [360, 1280])
def test_a_transfer_is_planned_and_undone(
    page: Page, preview_url: str, width: int
) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    visit(page, preview_url, "accounts")
    upcoming = tile(page, "Upcoming")
    upcoming.get_by_role("button", name="Plan a payment or transfer").click()
    upcoming.get_by_label("Amount").fill("200")
    upcoming.get_by_label("From").select_option("Vacation savings")
    upcoming.get_by_label("To").select_option("Checking")
    upcoming.get_by_label("Day", exact=True).fill("2027-01-02")
    fits(page)
    upcoming.get_by_role("button", name="Save").click()
    # Two on one day are one row, with both amounts.
    both = day(page, "Rent")
    expect(both).to_contain_text("From Vacation savings")
    expect(both).to_contain_text("+$200.00")
    # Savings is $200 lower, and Checking stays above zero.
    expect(page.get_by_role("list", name="Below zero")).to_have_count(0)
    both.click()
    expect(upcoming.get_by_role("button", name=re.compile("^Remove"))).to_be_visible()
    upcoming.get_by_role("button", name="Undo").click()
    expect(both).not_to_contain_text("From Vacation savings")
    expect(page.get_by_role("list", name="Below zero")).to_be_visible()


def test_a_bill_that_is_being_paid_is_of_no_other_account(
    page: Page, preview_url: str
) -> None:
    visit(page, preview_url, "card")
    upcoming = tile(page, "Upcoming")
    expect(day(page, "Electricity")).to_be_visible()
    upcoming.get_by_text("1 bill from another account").click()
    expect(upcoming.get_by_role("link", name=re.compile("Internet"))).to_be_visible()
    expect(upcoming).not_to_contain_text("Rent")
    expect(upcoming).not_to_contain_text("Water")


def test_what_another_account_has_is_no_first_start(
    page: Page, preview_url: str
) -> None:
    visit(page, preview_url, "savings")
    upcoming = tile(page, "Upcoming")
    first = "No scheduled payments or confirmed paydays yet."
    expect(upcoming).to_contain_text(first)
    upcoming.get_by_role("button", name="Plan a payment or transfer").click()
    upcoming.get_by_label("Amount").fill("200")
    upcoming.get_by_label("From").select_option("Vacation savings")
    upcoming.get_by_label("Day", exact=True).fill("2027-01-02")
    upcoming.get_by_role("button", name="Save").click()
    expect(upcoming).to_contain_text("Nothing is scheduled for this account.")
    expect(upcoming).not_to_contain_text(first)


def test_several_on_one_day(page: Page, preview_url: str) -> None:
    visit(page, preview_url, "busy")
    rows = tile(page, "Upcoming").get_by_role("button", expanded=False)
    expect(rows).to_have_text(
        [
            re.compile("Jan 5.*Rent.*Electricity.*Internet.*Harbor Books"),
            re.compile("Jan 20"),
        ]
    )


def test_pay_that_stopped_gives_no_difference(page: Page, preview_url: str) -> None:
    visit(page, preview_url, "late")
    expect(tile(page, "Estimated January costs")).not_to_contain_text("difference")
    expect(page.get_by_role("list", name="Below zero")).to_contain_text(
        "It stays below zero for the rest of the 30 days."
    )


def test_planning_waits_until_it_is_opened(page: Page, preview_url: str) -> None:
    visit(page, preview_url, "scheduled")
    goals = tile(page, "Savings goals")
    expect(goals).to_have_count(0)
    summary = page.get_by_text("Optional · Savings goals and a monthly plan")
    summary.click()
    expect(goals).to_be_visible()
    summary.click()
    expect(goals).to_be_hidden()


@pytest.mark.parametrize("name", ["demo", "outdated"])
def test_the_bills_stay_without_accounts(
    page: Page, preview_url: str, name: str
) -> None:
    visit(page, preview_url, name)
    shown = names(page)
    assert shown == ["Estimated January costs", "Upcoming"]
    rows = tile(page, "Upcoming").get_by_role("listitem")
    expect(rows).to_have_count(3)
    expect(rows.first).to_contain_text("Jan 2")
    expect(rows.first).to_contain_text("-$1,250.00")
    # The demo ends in December, so its 30 days do too, whatever day it is now.
    expect(tile(page, "Upcoming")).not_to_contain_text("Gym")
    if name == "demo":
        expect(page.get_by_text("Planning", exact=True)).to_have_count(0)
        expect(
            tile(page, "Upcoming").get_by_role("link", name="Missing")
        ).to_have_count(0)


def test_bills_and_estimate_fail_apart(page: Page, preview_url: str) -> None:
    visit(page, preview_url, "no-estimate")
    expect(page.get_by_role("button", name="Try again: Estimate")).to_be_visible()
    expect(day(page, "Rent")).to_be_visible()
    visit(page, preview_url, "no-bills")
    expect(tile(page, "Estimated January costs")).to_contain_text("$2,460")
    # The estimate stays while the bills are asked for again.
    page.evaluate(
        """new MutationObserver(() => {
            window.gone ||= !document.querySelector('[aria-label^="Estimated"]')
        }).observe(document.body, { childList: true, subtree: true })"""
    )
    again = page.get_by_role("button", name="Try again: Scheduled bills")
    again.click()
    expect(again).to_be_visible()
    assert not page.evaluate("window.gone")


def test_each_part_fails_by_itself(page: Page, preview_url: str) -> None:
    visit(page, preview_url, "failing")
    again = page.get_by_role("button", name=re.compile("^Try again"))
    expect(again).to_have_count(4)
    page.clock.run_for(2000)
    page.get_by_role("button", name="Try again: Projected balance").click()
    expect(day(page, "Rent")).to_be_visible()
    expect(again).to_have_count(3)
    page.get_by_role("button", name="Try again: Estimate").click()
    expect(again).to_have_count(2)
    expect(tile(page, "Estimated January costs")).to_contain_text("$2,460")
    page.get_by_role("button", name="Try again: Paydays").click()
    expect(tile(page, "Paydays")).to_contain_text("Harbor Books")
    page.get_by_role("button", name="Try again: Scheduled bills").click()
    expect(again).to_have_count(0)


@pytest.mark.parametrize("width", [360, 1280])
def test_what_the_estimate_is_made_of(page: Page, preview_url: str, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 800})
    visit(page, preview_url, "scheduled")
    row = page.get_by_role("button", name=re.compile("^Scheduled bills"))
    row.focus()
    page.keyboard.press("Enter")
    due = page.get_by_role("dialog", name="Due in January")
    expect(due.get_by_role("listitem")).to_have_count(3)
    expect(due).to_contain_text("about $90.00")
    fits(page)
    page.keyboard.press("Escape")
    expect(due).to_have_count(0)
    expect(row).to_be_focused()
    page.get_by_role("button", name=re.compile("^Other spending")).click()
    other = page.get_by_role("dialog", name="Other spending")
    expect(other.get_by_text("Middle", exact=True)).to_have_count(1)
    other.get_by_text("October 2026").click()
    expect(other).to_contain_text("Groceries")
    fits(page)
    page.add_style_tag(content="html { font-size: 200% }")
    fits(page)


@pytest.mark.parametrize("width", [320, 700, 1280])
def test_large_text(page: Page, preview_url: str, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 800})
    for name in ("limited", "suggested", "scheduled", "low", "accounts", "long"):
        visit(page, preview_url, name)
        fits(page)
        page.add_style_tag(content="html { font-size: 200% }")
        fits(page)
