"""Savings goals in Forecast, as a signed-in owner. See ADR 0057."""

import re
from datetime import timedelta
from uuid import UUID

import pytest
from financial_core.breakdown import month_shift
from playwright.sync_api import Page, Route, expect, sync_playwright
from postgres import admin  # noqa: F401
from postgres_goals import now
from postgres_sign_in_browser import (  # noqa: F401
    USERS,
    PretendAuth,
    assert_fits,
    auth,
    running,
    sign_in,
)
from sqlalchemy import Engine

from database.goals import load_goals

FIRST = UUID(int=11)
LIST = "**/api/private/v1/savings-goals"


def fits(page: Page) -> bool:
    return bool(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))


@pytest.mark.parametrize("width", [360, 1280])
def test_a_goal_from_the_first_to_the_last_step(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    tmp_path_factory: pytest.TempPathFactory,
    width: int,
) -> None:
    _, issuer = auth
    first = now().replace(day=1)
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(
            viewport={"width": width, "height": 800},
            reduced_motion="reduce",
            timezone_id="America/New_York",  # As in now().
        )
        page = context.new_page()
        pictures = tmp_path_factory.getbasetemp()

        def picture(name: str) -> None:
            for look in ("light", "dark"):
                page.emulate_media(
                    color_scheme="dark" if look == "dark" else "light",
                    reduced_motion="reduce",
                )
                page.wait_for_timeout(300)
                page.screenshot(
                    path=pictures / f"goals-{name}-{width}-{look}.png", full_page=True
                )
            page.emulate_media(color_scheme="light", reduced_motion="reduce")

        page.goto(url + "/sign-in")
        sign_in(page, next(iter(USERS)))
        tile = page.get_by_role("region", name="Savings goals")

        def planning() -> None:
            """Open the part of the forecast that is closed at first."""
            page.get_by_role("button", name="Forecast", exact=True).click()
            page.get_by_text("Optional · Savings goals").click()

        # An older API does not have them, so there is nothing to show.
        def missing(route: Route) -> None:
            route.fulfill(status=404, json={"detail": "Not Found"})

        def fail(route: Route) -> None:
            route.abort()

        page.route(LIST, missing)
        page.goto(url + "/trends")
        planning()
        expect(page.get_by_role("region", name="Upcoming")).to_be_visible()
        expect(tile).to_have_count(0)
        page.unroute(LIST)
        page.route(LIST, fail)
        page.goto(url + "/trends")
        planning()
        again = tile.get_by_role("button", name=re.compile("Try again"))
        expect(again).to_be_visible()
        page.unroute(LIST)
        again.click()

        # What is wrong is said before anything is sent.
        add = tile.get_by_role("button", name="Add a goal")
        add.press("Enter")
        form = tile.get_by_role("form", name="Savings goal")
        expect(form.get_by_label("Name")).to_be_focused()
        form.get_by_role("button", name="Save goal").click()
        expect(form.get_by_text("Enter a name")).to_be_visible()
        expect(form.get_by_label("Name")).to_be_focused()
        expect(form.get_by_text("Enter an amount")).to_be_visible()
        assert_fits(page, "goal form")
        picture("form")
        form.get_by_label("Name").fill("Emergency fund")
        form.get_by_label("Target").fill("6,000")
        form.get_by_label("Have so far").fill("3000")
        due = month_shift(first, 6) - timedelta(days=1)
        # Half a date is not no date.
        date = form.get_by_label(re.compile("^Date"))
        date.press("1")
        form.get_by_role("button", name="Save goal").click()
        expect(form.get_by_text("Enter a whole date.")).to_be_visible()
        expect(date).to_be_focused()
        date.fill(f"{due}")
        expect(form.get_by_text("Enter a whole date.")).to_have_count(0)
        form.get_by_label("First month").select_option(f"{first}")

        # A save whose answer is lost can be repeated, and is still one goal.
        def lose(route: Route) -> None:
            if route.request.method == "PUT":
                route.fetch()
                route.abort()
            else:
                route.continue_()

        page.route("**/api/private/v1/savings-goals/*", lose)
        form.get_by_role("button", name="Save goal").click()
        expect(form.get_by_role("alert")).to_contain_text("could not confirm")
        page.unroute("**/api/private/v1/savings-goals/*")
        form.get_by_role("button", name="Save goal").click()
        undo = tile.get_by_role("button", name="Undo")
        expect(undo).to_be_focused()
        row = tile.get_by_role("button", name=re.compile("^Emergency fund"))
        expect(row).to_have_count(1)
        expect(row).to_contain_text("$3,000.00 of $6,000.00")
        expect(row).to_contain_text("$500.00")
        expect(tile).to_contain_text("6 months count")

        # A contribution counts once: the month is done, and five are left.
        tile.get_by_role("button", name="Update progress").press("Enter")
        step = tile.get_by_role("form", name=re.compile("^Progress of"))
        expect(step.get_by_label("What happened")).to_be_focused()
        step.get_by_label("What happened").select_option("out")
        step.get_by_label("Amount").fill("5000")
        step.get_by_role("button", name="Save progress").click()
        expect(step.get_by_text("There is only $3,000.00 in it.")).to_be_visible()
        step.get_by_label("What happened").select_option("in")
        step.get_by_label("Amount").fill("200")
        step.get_by_role("button", name="Save progress").click()
        expect(undo).to_be_focused()
        expect(tile).to_contain_text("$200.00 added this month, $300.00 to go.")
        expect(tile).to_contain_text("5 more months count")
        expect(tile).to_contain_text("$560.00 a month if you add nothing else")
        tile.get_by_text("1 update").click()
        assert fits(page)
        picture("open")

        undo.press("Enter")
        expect(tile.get_by_text("Undone.")).to_be_focused()
        expect(tile).to_contain_text("$500.00 to set aside this month.")

        # While a change is saved, no other one can send what was there before.
        held: list[Route] = []
        page.route("**/api/private/v1/savings-goals/*", held.append)
        change = tile.get_by_role("button", name="Edit")
        change.click()
        form.get_by_label("Target").fill("8000")
        form.get_by_role("button", name="Save goal").click()
        row.click()
        row.click()
        pause = tile.get_by_role("button", name="Pause")
        expect(pause).to_have_attribute("aria-disabled", "true")
        held[0].continue_()
        page.unroute("**/api/private/v1/savings-goals/*")
        expect(row).to_contain_text("of $8,000.00")
        expect(pause).to_have_attribute("aria-disabled", "false")
        undo.click()
        expect(row).to_contain_text("of $6,000.00")
        # One whose answer was lost is looked up, also when another form opens.
        page.route("**/api/private/v1/savings-goals/*", lose)
        change.click()
        form.get_by_label("Target").fill("7000")
        form.get_by_role("button", name="Save goal").click()
        expect(form.get_by_role("alert")).to_contain_text("could not confirm")
        page.unroute("**/api/private/v1/savings-goals/*")
        add.click()
        expect(row).to_contain_text("of $7,000.00")
        form.get_by_role("button", name="Cancel").click()
        change.click()
        form.get_by_label("Target").fill("6000")
        form.get_by_role("button", name="Save goal").click()
        expect(row).to_contain_text("of $6,000.00")

        # Paused, resumed, changed and reached.
        tile.get_by_role("button", name="Pause").click()
        expect(row).to_contain_text("paused")
        expect(row).not_to_contain_text("a month")
        tile.get_by_role("button", name="Resume").click()
        expect(row).to_contain_text("a month")
        tile.get_by_role("button", name="Edit").click()
        expect(form.get_by_label("Name")).to_have_value("Emergency fund")
        form.get_by_label("Target").fill("3000")
        form.get_by_role("button", name="Save goal").click()
        expect(row).to_contain_text("reached")
        expect(tile.get_by_role("button", name="Pause")).to_have_count(0)
        undo.press("Enter")
        expect(row).to_contain_text("a month")

        # It is there after a reload, and goes only after a question.
        page.reload()
        planning()
        row.click()
        tile.get_by_role("button", name="Remove").click()
        yes = tile.get_by_role("button", name="Remove")
        expect(yes).to_be_focused()
        expect(tile).to_contain_text("Your transactions stay.")
        tile.get_by_role("button", name="Keep it").click()
        remove = tile.get_by_role("button", name="Remove")
        expect(remove).to_be_focused()
        remove.press("Enter")
        yes.press("Enter")
        expect(tile.get_by_text("Emergency fund is removed.")).to_be_focused()
        expect(row).to_have_count(0)
        with admin.connect() as conn:
            assert load_goals(conn, FIRST) == []
        browser.close()
