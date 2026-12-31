"""Correct a recurring bill from a transaction, as a signed-in owner. See ADR 0048."""

import re
from datetime import timedelta
from uuid import UUID

import pytest
from financial_core.breakdown import month_shift
from financial_core.ledger import Category
from playwright.sync_api import Route, expect, sync_playwright
from postgres import admin  # noqa: F401
from postgres_bill_schedules import bills, day
from postgres_ledger import record
from postgres_sign_in_browser import (  # noqa: F401
    USERS,
    PretendAuth,
    auth,
    running,
    sign_in,
)
from sqlalchemy import Engine

FIRST = UUID(int=11)


@pytest.mark.parametrize("width", [360, 1280])
def test_a_bill_is_corrected_from_a_transaction(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    width: int,
) -> None:
    _, issuer = auth
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        with admin.begin() as conn:
            rows = bills(conn, FIRST)
            # Of the same kind, but from someone else.
            record(
                conn,
                FIRST,
                "water",
                "-61",
                merchant="LAKE WATER",
                posted_on=day(1),
                provider_category=Category.UTILITIES,
            )
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": width, "height": 800})
        page.goto(url + "/sign-in")
        sign_in(page, next(iter(USERS)))
        page.goto(url + "/transactions")
        row = page.locator(f'[data-transaction-id="{rows[2]}"]')
        row.click()
        details = page.get_by_role("dialog")

        # The first try to read the schedule fails.
        def fail(route: Route) -> None:
            route.abort()

        preview = "**/api/private/v1/bill-schedules/preview"
        page.route(preview, fail)
        details.get_by_role("button", name="Make recurring").click()
        expect(details.get_by_role("alert")).to_contain_text("could not work out")
        page.unroute(preview)
        details.get_by_role("button", name="Try again").click()
        form = details.get_by_role("form", name="Schedule")
        rhythm = form.get_by_label("How often")
        expect(rhythm).to_be_focused()
        expect(rhythm).to_have_value("monthly")
        paid = form.get_by_role("list", name="Payments of this bill")
        expect(paid.get_by_role("checkbox", checked=True)).to_have_count(2)

        # The one whose description says something else is one press away.
        form.get_by_text(re.compile("more that could belong")).click()
        more = form.get_by_role("list", name="More that could belong")
        more.get_by_role("checkbox", name=re.compile("CTY PWR")).check()
        expect(form.get_by_text(", 1 added")).to_be_visible()
        expect(form.get_by_text("about $140.00")).to_be_visible()
        expect(
            more.get_by_role("checkbox", name=re.compile("LAKE"))
        ).not_to_be_checked()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert form.evaluate("form => form.scrollWidth <= form.clientWidth")

        due = form.get_by_label("Next payment")
        due.fill("")
        expect(form.get_by_text("Enter a whole date.")).to_be_visible()
        due.fill(f"{day(3)}")
        expect(form.get_by_role("alert")).to_contain_text("after the last payment")
        due.fill(f"{month_shift(day(0), 1) + timedelta(days=1)}")
        expect(form.get_by_role("alert")).to_have_count(0)
        # Offline, neither the save nor the list arrives, and the form stays.
        save = form.get_by_role("button", name="Save schedule")
        expect(save).to_have_attribute("aria-disabled", "false")
        page.route("**/api/private/v1/**", fail)
        save.click()
        expect(form.get_by_role("alert")).to_contain_text("could not confirm")
        page.unroute("**/api/private/v1/**")

        # Then it is stored, but the answer does not arrive. It can still be changed.
        def lose(route: Route) -> None:
            if route.request.method == "PUT":
                route.fetch()
                route.abort()
            else:
                route.continue_()

        page.route("**/api/private/v1/bill-schedules/*", lose)
        save.click()
        expect(form.get_by_role("alert")).to_contain_text("could not confirm")
        page.unroute("**/api/private/v1/bill-schedules/*")
        due.fill(f"{month_shift(day(0), 1) + timedelta(days=2)}")
        expect(form.get_by_role("alert")).to_have_count(0)
        expect(save).to_have_attribute("aria-disabled", "false")
        form.get_by_role("button", name="Save schedule").click()
        undo = details.get_by_role("button", name="Undo")
        expect(undo).to_be_focused()
        expect(details).to_contain_text("Schedule saved.")
        expect(details).to_contain_text("about $140.00")
        undo.press("Enter")
        expect(details).to_contain_text("Undone.")
        again = details.get_by_role("button", name="Make recurring")
        expect(again).to_be_visible()

        # Saved for good, with the same amount each time.
        again.click()
        form.get_by_text("Same each time").click()
        amount = form.get_by_label("Next amount")
        expect(amount).to_have_value("140.00")
        amount.fill("lots")
        expect(form.get_by_text("Enter an amount")).to_be_visible()
        amount.fill("142.80")
        expect(form.get_by_role("status")).to_contain_text("$142.80")
        # Although the list can't be read again, the answer to the save is known.
        page.route("**/api/private/v1/recurring-payments", fail)
        form.get_by_role("button", name="Save schedule").click()
        expect(undo).to_be_focused()
        change = details.get_by_role("button", name="Change schedule")
        expect(change).to_be_visible()
        details.get_by_role("button", name="Close details").click()
        repeating = page.get_by_role("group", name="Transaction views")
        repeating.get_by_role("button", name="Recurring").click()
        page.unroute("**/api/private/v1/recurring-payments")
        page.get_by_role("button", name="Try again").click()
        repeating.get_by_role("button", name="All").click()
        marked = page.locator("tr", has=row).get_by_text("Monthly")
        expect(marked.locator("visible=true").first).to_be_visible()

        # The forecast has it once, and leads to where it is changed or stopped.
        page.goto(url + "/trends")
        page.get_by_role("button", name="Forecast").click()
        tile = page.get_by_role("region", name="Forecast")
        missing = tile.get_by_role("link", name=re.compile("Missing a bill"))
        expect(missing).to_have_attribute("href", "/transactions")
        coming = tile.get_by_role("button", name=re.compile("City Power 90044", re.I))
        expect(coming).to_have_count(1)
        expect(coming).to_contain_text("$142.80")
        coming.click()
        tile.get_by_role("link", name=re.compile("^Open City Power", re.I)).click()
        expect(page).to_have_url(url + "/overview/recurring")
        bill = page.get_by_role("button", name=re.compile("^City Power", re.I))
        expect(bill).to_be_focused()
        expect(page.get_by_role("button", name="Not recurring")).to_have_count(0)
        page.get_by_role("button", name="Change schedule").press("Enter")
        expect(rhythm.or_(page.get_by_label("How often"))).to_be_focused()
        # A save that seems lost is looked up when the form is closed.
        page.route("**/api/private/v1/bill-schedules/*", lose)
        page.get_by_label("How often").select_option("yearly")
        page.get_by_role("button", name="Save schedule").click()
        expect(page.get_by_text("could not confirm")).to_be_visible()
        page.unroute("**/api/private/v1/bill-schedules/*")
        bill.click()
        expect(bill).to_contain_text("Yearly")
        bill.click()
        page.get_by_role("button", name="Change schedule").click()
        page.get_by_label("How often").select_option("quarterly")
        page.get_by_role("button", name="Save schedule").click()
        expect(bill).to_be_focused()
        expect(bill).to_contain_text("Quarterly")
        page.get_by_role("button", name="Stop", exact=True).click()
        expect(undo_below := page.get_by_role("button", name="Undo")).to_be_focused()
        expect(bill).to_contain_text("Stopped")
        undo_below.press("Enter")
        expect(bill).to_be_focused()
        expect(bill).to_contain_text("Quarterly")
        page.get_by_role("button", name="Remove schedule").click()
        expect(page.get_by_text("No recurring payments yet.")).to_be_visible()
        page.reload()
        expect(page.get_by_text("No recurring payments yet.")).to_be_visible()
        browser.close()
