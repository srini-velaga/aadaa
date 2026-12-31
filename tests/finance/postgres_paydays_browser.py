"""Confirm and change paydays in Forecast, as a signed-in owner. See ADR 0055."""

import re
from datetime import timedelta
from uuid import UUID

import pytest
from financial_core.ledger import Category
from playwright.sync_api import Route, expect, sync_playwright
from postgres import admin  # noqa: F401
from postgres_ledger import record
from postgres_paydays import now, paychecks
from postgres_sign_in_browser import (  # noqa: F401
    USERS,
    PretendAuth,
    assert_fits,
    auth,
    running,
    sign_in,
)
from sqlalchemy import Engine

FIRST = UUID(int=11)
LIST = "**/api/private/v1/paydays"


def shown(days: int) -> str:
    day = now() + timedelta(days=days)
    return f"{day:%b} {day.day}"


@pytest.mark.parametrize("width", [360, 1280])
def test_paydays_are_confirmed_and_changed(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    tmp_path_factory: pytest.TempPathFactory,
    width: int,
) -> None:
    _, issuer = auth
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        with admin.begin() as conn:
            # With fewer, it could also be twice a month on some days of the year.
            paychecks(conn, FIRST, times=5)
            record(
                conn,
                FIRST,
                "side job",
                "420",
                merchant="LAKE STUDIO",
                posted_on=now() - timedelta(days=3),
                provider_category=Category.INCOME,
            )
        browser = playwright.chromium.launch()
        context = browser.new_context(
            viewport={"width": width, "height": 800}, reduced_motion="reduce"
        )
        page = context.new_page()
        page.goto(url + "/sign-in")
        sign_in(page, next(iter(USERS)))
        tile = page.get_by_role("region", name="Forecast", exact=True)
        known = page.get_by_role("region", name="Paydays")
        forecast = page.get_by_role("button", name="Forecast")

        # An older API does not have them, so there is nothing to show.
        def missing(route: Route) -> None:
            route.fulfill(status=404, json={"detail": "Not Found"})

        def fail(route: Route) -> None:
            route.abort()

        page.route(LIST, missing)
        page.goto(url + "/trends")
        forecast.click()
        expect(page.get_by_role("region", name="Upcoming")).to_be_visible()
        expect(known).to_have_count(0)
        page.unroute(LIST)
        page.route(LIST, fail)
        page.goto(url + "/trends")
        forecast.click()
        again = tile.get_by_role("button", name=re.compile("Try again"))
        expect(again).to_be_visible()
        page.unroute(LIST)
        again.click()

        # Nothing is expected until it is confirmed.
        offered = tile.get_by_role("list", name="Suggested paydays")
        expect(offered).to_contain_text("Every two weeks, $1,500")
        expect(offered).to_contain_text(f"Next {shown(7)}")
        offered.get_by_text("From 5 deposits").click()
        expect(offered.locator("details li:visible")).to_have_count(5)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        offered.get_by_role("button", name=re.compile("^Dismiss")).click()
        undo = tile.get_by_role("button", name="Undo")
        expect(undo).to_be_focused()
        expect(offered).to_have_count(0)
        expect(tile).to_contain_text("is not suggested any more")
        # One other deposit is income, and more could still lack a category.
        expect(tile).to_contain_text("No regular pay found")
        expect(tile.get_by_role("link", name="without a category")).to_be_visible()
        undo.press("Enter")
        expect(tile.get_by_text("Undone.")).to_be_focused()
        confirm = offered.get_by_role("button", name=re.compile("^Confirm"))

        # A form stays when another change takes what it was opened from off the list.
        def without_sources(route: Route) -> None:
            answer = route.fetch()
            route.fulfill(response=answer, json=answer.json() | {"sources": []})

        form = tile.get_by_role("form", name="Payday")
        page.route("**/v1/payday-suggestions/*", without_sources)
        tile.get_by_role("button", name="Add another payday").click()
        tile.get_by_role("button", name=re.compile("^Lake Studio", re.I)).click()
        form.get_by_label("Next amount").fill("450")
        offered.get_by_role("button", name=re.compile("^Dismiss")).click()
        expect(tile).to_contain_text("is not suggested any more")
        expect(form.get_by_label("Next amount")).to_have_value("450")
        page.unroute("**/v1/payday-suggestions/*")
        form.get_by_role("button", name="Cancel").click()
        undo.click()
        expect(tile.get_by_text("Undone.")).to_be_focused()
        tile.get_by_role("button", name="Add another payday").click()

        # A save whose answer is lost is looked up, so it can't be saved twice.
        def lose(route: Route) -> None:
            if route.request.method == "PUT":
                route.fetch()
                route.abort()
            else:
                route.continue_()

        page.route("**/api/private/v1/paydays/*", lose)
        confirm.click()
        expect(tile.get_by_role("alert")).to_contain_text("could not confirm")
        page.unroute("**/api/private/v1/paydays/*")
        row = tile.get_by_role("button", name=re.compile("^Acme", re.I))
        expect(row).to_contain_text(f"Next {shown(7)}")
        expect(row).to_contain_text("$1,500")
        row.click()
        tile.get_by_role("button", name="Remove").click()
        expect(tile).to_contain_text("is removed")
        confirm.click()
        expect(undo).to_be_focused()
        expect(tile.get_by_role("alert")).to_have_count(0)
        if row.get_attribute("aria-expanded") == "false":
            row.click()

        # One day can be left out, and all of them for a while.
        tile.get_by_role("button", name=f"Skip {shown(7)}").click()
        expect(row).to_contain_text(f"Next {shown(21)}")
        tile.get_by_role("button", name=f"Expect {shown(7)} again").click()
        expect(row).to_contain_text(f"Next {shown(7)}")
        tile.get_by_role("button", name="Pause").click()
        expect(row).to_contain_text("Paused")
        expect(row).not_to_contain_text("$1,500")
        tile.get_by_role("button", name="Change").click()
        expect(form.get_by_role("status")).to_contain_text("nothing is expected")
        form.get_by_role("button", name="Cancel").click()
        tile.get_by_role("button", name="Resume").click()
        expect(row).to_contain_text(f"Next {shown(7)}")

        # The form has all of it, and the line above the button says what follows.
        tile.get_by_role("button", name="Change").click()
        rhythm = form.get_by_label("How often")
        expect(rhythm).to_be_focused()
        # The form would save what it was opened with, so the undo waits for it.
        expect(tile.get_by_text("goes on.")).to_be_visible()
        expect(undo).to_have_count(0)
        expect(rhythm).to_have_value("every_two_weeks")
        rhythm.select_option("twice_a_month")
        other = form.get_by_label("Other payday of the month")
        expect(other).to_be_visible()
        picked = other.locator("option").first.get_attribute("value") or ""
        other.select_option(picked)
        expect(form.get_by_role("status")).to_contain_text("Twice a month, on the")
        rhythm.select_option("every_two_weeks")
        expect(other).to_have_count(0)
        amount = form.get_by_label("Next amount")
        amount.fill("lots")
        expect(form.get_by_text("Enter an amount")).to_be_visible()
        amount.fill("1650")
        due = form.get_by_label("Next payday")
        due.fill("")
        expect(form.get_by_text("Enter a whole date.")).to_be_visible()
        due.fill(f"{now() - timedelta(days=9)}")
        expect(form.get_by_role("alert")).to_contain_text("after the last deposit")
        due.fill(f"{now() + timedelta(days=8)}")
        expect(form.get_by_role("status")).to_contain_text(
            f"Every two weeks. Next {shown(8)}, $1,650"
        )
        assert_fits(page, "payday")
        page.screenshot(
            path=tmp_path_factory.getbasetemp() / f"payday-form-{width}.png",
            full_page=True,
        )
        form.get_by_role("button", name="Save payday").click()
        expect(undo).to_be_focused()
        expect(row).to_contain_text("$1,650")
        undo.press("Enter")
        expect(row).to_contain_text(f"Next {shown(7)}")
        expect(row).to_contain_text("$1,500")

        # Income without a pattern can be set up by hand.
        tile.get_by_role("button", name="Add another payday").click()
        choices = tile.get_by_role("list", name="Choose a deposit")
        choices.get_by_role("button", name=re.compile("Lake Studio", re.I)).click()
        form.get_by_label("How often").select_option("monthly")
        expect(form.get_by_role("status")).to_contain_text("Monthly, on the")
        form.get_by_role("button", name="Cancel").click()
        chosen = choices.get_by_role("button", name=re.compile("Lake Studio", re.I))
        expect(chosen).to_be_focused()
        chosen.press("Enter")
        form.get_by_role("button", name="Save payday").click()
        side = tile.get_by_role("button", name=re.compile("^Lake Studio", re.I))
        expect(side).to_contain_text("$420")
        expect(tile.get_by_role("button", name="Add another payday")).to_have_count(0)
        page.screenshot(
            path=tmp_path_factory.getbasetemp() / f"paydays-{width}.png",
            full_page=True,
        )
        # It is no income, and stays after a reload.
        page.reload()
        forecast.click()
        expect(side).to_be_visible()
        expect(row).to_be_visible()
        browser.close()
