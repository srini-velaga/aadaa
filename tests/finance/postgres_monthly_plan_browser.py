"""The monthly plan in Forecast, as a signed-in owner. See ADR 0058."""

import re
from datetime import timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from financial_core.accounts import Money
from financial_core.goals import Goal
from financial_core.paydays import Calendar, Payday, PayRhythm
from playwright.sync_api import Page, Route, expect, sync_playwright
from postgres import admin  # noqa: F401
from postgres_ledger import CHECKING, record
from postgres_monthly_plan import fill, now
from postgres_sign_in_browser import (  # noqa: F401
    USERS,
    PretendAuth,
    auth,
    running,
    sign_in,
)
from sqlalchemy import Engine

from database.balances import record_balance
from database.goals import save_goal
from database.monthly_plan import load_plan
from database.paydays import save_payday

FIRST = UUID(int=11)
PLAN = "**/api/private/v1/monthly-plan"


def fits(page: Page) -> bool:
    return bool(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))


@pytest.mark.parametrize("width", [360, 1280])
def test_the_plan_is_set_up_read_and_turned_off(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    tmp_path_factory: pytest.TempPathFactory,
    width: int,
) -> None:
    _, issuer = auth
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
                    path=pictures / f"plan-{name}-{width}-{look}.png", full_page=True
                )
            page.emulate_media(color_scheme="light", reduced_motion="reduce")

        page.goto(url + "/sign-in")
        sign_in(page, next(iter(USERS)))
        tile = page.get_by_role("region", name="Monthly plan")

        def planning() -> None:
            """Open the part of the forecast that is closed at first."""
            page.get_by_role("button", name="Forecast", exact=True).click()
            page.get_by_text("Optional · Savings goals").click()

        # An older API does not have it, so there is nothing to show.
        page.route(
            PLAN, lambda route: route.fulfill(status=404, json={"detail": "Not Found"})
        )
        page.goto(url + "/trends")
        planning()
        expect(page.get_by_role("region", name="Upcoming")).to_be_visible()
        expect(tile).to_have_count(0)
        page.unroute(PLAN)
        page.route(PLAN, lambda route: route.abort())
        page.goto(url + "/trends")
        planning()
        again = tile.get_by_role("button", name=re.compile("Try again"))
        expect(again).to_be_visible()
        page.unroute(PLAN)
        again.click()

        # Pay from a file has no category yet, so it is not found.
        income = page.get_by_role("region", name="Paydays")
        expect(income).to_contain_text("after three similar deposits")
        income.get_by_role("link", name="See those without a category").click()
        page.wait_for_url(url + "/transactions")
        if width == 360:
            page.get_by_role("button", name=re.compile("^Filters")).click()
        chosen = page.get_by_label("Category", exact=True)
        expect(chosen).to_have_value("uncategorized")
        page.goto(url + "/trends")
        planning()

        # Without a payday, the owner has to say that none is expected.
        start = tile.get_by_role("button", name="Set up a plan")
        start.press("Enter")
        form = tile.get_by_role("form", name="Is anything missing?")
        expect(form.get_by_role("heading")).to_be_focused()
        expect(form).to_contain_text("None confirmed")
        turn_on = form.get_by_role("button", name="It is complete, turn it on")
        turn_on.click()
        expect(form.get_by_role("alert")).to_contain_text("Confirm a payday first")
        form.get_by_role("button", name="Cancel").click()
        expect(start).to_be_focused()
        with admin.connect() as conn:
            assert load_plan(conn, FIRST) is None

        with admin.begin() as conn:
            record_balance(conn, FIRST, CHECKING, "USD", Decimal(50), now())
            rows = fill(conn, FIRST)
            for n in range(12):
                record(conn, FIRST, f"cup {n}", "-5", merchant="Cafe", posted_on=now())
            calendar = Calendar(PayRhythm.EVERY_TWO_WEEKS, now() + timedelta(days=14))
            save_payday(conn, FIRST, Payday(uuid4(), calendar, False, frozenset(rows)))
            nine = Money(Decimal(9000), "USD")
            goal = Goal(
                uuid4(),
                "Emergency fund",
                nine,
                Money(Decimal(0), "USD"),
                now().replace(day=1),
                monthly=Money(Decimal(700), "USD"),
            )
            save_goal(conn, FIRST, goal)
        page.reload()
        planning()
        start.click()
        for each in ("ACME CORP PAYROLL", "Oak Homes", "Emergency fund"):
            expect(form).to_contain_text(each)
        expect(form.get_by_role("checkbox")).to_have_count(0)
        assert fits(page)
        picture("review")

        # An answer that is lost can be asked for again.
        def lose(route: Route) -> None:
            if route.request.method == "PUT":
                route.fetch()
                route.abort()
            else:
                route.continue_()

        page.route(PLAN, lose)
        turn_on.click()
        expect(form.get_by_role("alert")).to_contain_text("could not confirm")
        page.unroute(PLAN)
        turn_on.click()
        expect(tile.get_by_text("The plan is on.")).to_be_focused()
        expect(tile).to_contain_text("Remaining in plan")
        expect(tile).not_to_contain_text(re.compile("safe", re.IGNORECASE))
        lines = tile.get_by_role("list", name="What it is made of")
        spent = lines.get_by_role("button", name=re.compile("^Spent so far"))
        # On the first, the rent of yesterday is due, and that of this month too.
        rents = 2 if now().day == 1 else 1
        expect(lines.get_by_role("button", name=re.compile("^Bills"))).to_contain_text(
            f"-${rents}00.00"
        )
        savings = lines.get_by_role("button", name=re.compile("^Savings"))
        expect(savings).to_contain_text("-$700.00")

        # Each line opens what it adds up.
        lines.get_by_role("button", name=re.compile("^Planned")).press("Enter")
        expect(lines).to_contain_text("Posted")
        expect(lines).to_contain_text("Still expected")
        spent.click()
        more = lines.get_by_role("button", name=re.compile("^Show all"))
        more.press("Enter")
        expect(more).to_have_count(0)
        expect(lines.get_by_text("Synthetic shop")).to_be_visible()
        assert fits(page)
        picture("on")

        # A change of a goal above is taken over, and an account below zero is named.
        goals = page.get_by_role("region", name="Savings goals")
        goals.get_by_role("button", name=re.compile("^Emergency fund")).click()
        goals.get_by_role("button", name="Pause").click()
        expect(savings).to_contain_text("$0.00")
        ahead = page.get_by_role("region", name="Upcoming")
        ahead.get_by_role("button", name="Plan a payment or transfer").click()
        plan = ahead.get_by_role("form")
        plan.get_by_label("Amount").fill("400")
        plan.get_by_label("Day").fill(f"{now() + timedelta(days=3)}")
        plan.get_by_role("button", name="Save plan").click()
        expect(tile).to_contain_text("is expected to fall below zero")
        with admin.begin() as conn:
            record(conn, FIRST, "car", "-90000", merchant="Cars", posted_on=now())
        page.reload()
        planning()
        expect(tile).to_contain_text("Over plan by")
        assert fits(page)
        picture("over")

        # Without a payday again, there is no figure, and the lines stay.
        income.get_by_role("button", name=re.compile("ACME CORP")).click()
        income.get_by_role("button", name="Remove").first.click()
        expect(tile).to_contain_text("There is no amount yet")
        expect(tile).to_contain_text("No payday is confirmed")
        expect(spent).to_be_visible()
        picture("missing")
        tile.get_by_role("button", name="Check again").press("Enter")
        form.get_by_role("checkbox").check()
        form.get_by_role("button", name="Yes, this is complete").click()
        expect(tile.get_by_text("The plan is checked.")).to_be_focused()
        expect(tile).to_contain_text("Over plan by")

        tile.get_by_role("button", name="Turn off").press("Enter")
        expect(tile.get_by_text("The plan is off.")).to_be_focused()
        expect(lines).to_have_count(0)
        expect(goals).to_contain_text("Emergency fund")
        with admin.connect() as conn:
            assert load_plan(conn, FIRST) is None
        browser.close()
