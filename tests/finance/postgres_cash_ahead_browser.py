"""The next 30 days in Forecast, as a signed-in owner. See ADR 0056."""

import re
from datetime import timedelta
from decimal import Decimal
from uuid import UUID

import pytest
import sqlalchemy as sa
from financial_core.ledger import Category
from playwright.sync_api import Page, Route, expect, sync_playwright
from postgres import add_account, admin  # noqa: F401
from postgres_cash_ahead import now
from postgres_ledger import CARD, CHECKING, record
from postgres_paydays import paychecks
from postgres_sign_in_browser import (  # noqa: F401
    USERS,
    PretendAuth,
    assert_fits,
    auth,
    running,
    sign_in,
)
from sqlalchemy import Engine

from database.balances import record_balance
from database.models import AccountRow

FIRST = UUID(int=11)
SAVINGS = UUID(int=703)
LIST = "**/api/private/v1/cash-projections"


def shown(days: int) -> str:
    day = now() + timedelta(days=days)
    return f"{day:%b} {day.day}"


def fits(page: Page) -> bool:
    return bool(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))


@pytest.mark.parametrize("width", [360, 1280])
def test_the_next_30_days_of_one_account(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    tmp_path_factory: pytest.TempPathFactory,
    width: int,
) -> None:
    _, issuer = auth
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        with admin.begin() as conn:
            add_account(conn, FIRST, SAVINGS.int, kind="savings")
            for account, name in (
                (CHECKING, "Checking"),
                (CARD, "Card"),
                (SAVINGS, "Savings"),
            ):
                conn.execute(
                    sa.update(AccountRow)
                    .where(AccountRow.owner_id == FIRST, AccountRow.id == account)
                    .values(name=name)
                )
            record_balance(conn, FIRST, CHECKING, "USD", Decimal(3200), now())
            for months in (3, 2, 1):
                # Due in about three days, well before the pay.
                due = now() + timedelta(days=3)
                record(
                    conn,
                    FIRST,
                    f"rent {months}",
                    "-2200",
                    merchant="Oak Homes",
                    posted_on=due - timedelta(days=round(30.44 * months)),
                    provider_category=Category.HOUSING,
                )
            record_balance(conn, FIRST, SAVINGS, "USD", Decimal(10_000), now())
            # With fewer, it could also be twice a month on some days of the year.
            paychecks(conn, FIRST, times=5)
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
                page.screenshot(
                    path=pictures / f"cash-{name}-{width}-{look}.png", full_page=True
                )
            page.emulate_media(color_scheme="light", reduced_motion="reduce")

        page.goto(url + "/sign-in")
        sign_in(page, next(iter(USERS)))
        tile = page.get_by_role("region", name="Projected balance")
        upcoming = page.get_by_role("region", name="Upcoming")
        warning = page.get_by_role("list", name="Below zero")
        forecast = page.get_by_role("button", name="Forecast")

        # An older API does not have it, so there is nothing to show.
        def missing(route: Route) -> None:
            route.fulfill(status=404, json={"detail": "Not Found"})

        def fail(route: Route) -> None:
            route.abort()

        page.route(LIST, missing)
        page.goto(url + "/trends")
        forecast.click()
        expect(page.get_by_role("region", name="Forecast")).to_be_visible()
        expect(upcoming).to_contain_text("Scheduled bill")
        expect(tile).to_have_count(0)
        page.unroute(LIST)
        page.route(LIST, fail)
        page.goto(url + "/trends")
        forecast.click()
        again = tile.get_by_role("button", name=re.compile("Try again"))
        expect(again).to_be_visible()
        page.unroute(LIST)
        again.click()
        expect(tile.get_by_role("slider")).to_be_visible()

        # A cash account leads to its own days.
        page.goto(url + "/overview#accounts")
        savings = page.get_by_role("dialog").get_by_role("article", name="Savings")
        link = savings.get_by_role("link", name="Next 30 days")
        link.click()
        picker = tile.get_by_label("Account")
        expect(picker.locator("option:checked")).to_have_text("Savings")
        expect(tile).to_contain_text("$10,000")
        expect(tile).to_contain_text("Nothing with a date is known")
        expect(tile).to_be_in_viewport()
        # That was for once, and not for each time that Forecast is opened.
        picker.select_option(label="Checking")
        page.get_by_role("button", name="Spending", exact=True).click()
        forecast.click()
        expect(picker.locator("option:checked")).not_to_have_text("Savings")

        # Savings do not hide what checking lacks.
        picker.select_option(label="Checking")
        expect(tile).to_contain_text("$3,200")
        days = upcoming.get_by_role("list", name="Days with movements")
        row = days.get_by_role("button", name=re.compile("Oak Homes", re.I))
        expect(row).to_contain_text("-$2,200")
        words = " ".join(row.inner_text().split())
        rent = next(day for day in range(1, 7) if words.startswith(f"{shown(day)} "))
        expect(tile).to_contain_text("$1,000")
        expect(tile).to_contain_text(f"Lowest projected balance · {shown(rent)}")
        tile.get_by_text(re.compile("^What counts")).click()
        expect(tile).to_contain_text(re.compile("Acme.* is not confirmed", re.I))

        # What is wrong is said before anything is sent.
        plan = upcoming.get_by_role("button", name="Plan a payment or transfer")
        plan.press("Enter")
        form = upcoming.get_by_role("form", name="Planned payment")
        expect(form.get_by_label("From")).to_be_focused()
        assert_fits(page, "planned payment")
        form.get_by_label("To").select_option(label="Checking")
        form.get_by_role("button", name="Save plan").click()
        expect(form.get_by_text("Choose two different accounts.")).to_be_visible()
        expect(form.get_by_label("To")).to_be_focused()
        expect(form.get_by_text("Enter an amount")).to_be_visible()
        expect(form.get_by_text("Enter a whole date.")).to_be_visible()
        assert fits(page)
        picture("form")
        form.get_by_label("To").select_option(label="Card")
        form.get_by_label("Amount").fill("1400")
        form.get_by_label("Day").fill(f"{now() + timedelta(days=rent + 1)}")

        # A save whose answer is lost can be repeated, and nothing is planned twice.
        def lose(route: Route) -> None:
            if route.request.method == "PUT":
                route.fetch()
                route.abort()
            else:
                route.continue_()

        page.route("**/api/private/v1/planned-payments/*", lose)
        form.get_by_role("button", name="Save plan").click()
        expect(form.get_by_role("alert")).to_contain_text("could not confirm")
        page.unroute("**/api/private/v1/planned-payments/*")
        form.get_by_role("button", name="Save plan").click()
        undo = upcoming.get_by_role("button", name="Undo")
        expect(undo).to_be_focused()
        card = days.get_by_role("button", name=re.compile("To Card"))
        expect(card).to_have_count(1)
        expect(card).to_contain_text("Below zero")
        expect(tile).to_contain_text(f"Lowest projected balance · {shown(rent + 1)}")
        expect(warning).to_contain_text("Checking may fall $400.00 below zero on")
        expect(warning).to_contain_text("for the rest of the 30 days")

        # Pay counts as soon as it is confirmed, on the same page.
        income = page.get_by_role("region", name="Is this your payday?")
        page.route(LIST, fail)
        income.get_by_role("button", name=re.compile("^Confirm")).click()
        # Without an answer, it says that its figures are from before.
        old = "This may be out of date."
        expect(upcoming).to_contain_text(old)
        expect(page.get_by_role("region", name="Projected balance")).to_contain_text(
            old
        )
        page.unroute(LIST)
        upcoming.get_by_role("button", name="Try again").click()
        expect(upcoming.get_by_text("Up to date.")).to_be_focused()
        expect(warning).to_contain_text("returns above zero on")
        assert fits(page)

        # Looking at a day keeps what is typed for a new plan.
        plan.click()
        form.get_by_label("Amount").fill("12")
        card.click()
        expect(form.get_by_label("Amount")).to_have_value("12")
        card.click()
        form.get_by_role("button", name="Cancel").click()

        # The chart can be read with the keyboard, day by day.
        slider = tile.get_by_role("slider")
        lowest = slider.get_attribute("aria-valuetext") or ""
        assert lowest.startswith(shown(rent + 1)) and "below zero" in lowest
        slider.press("ArrowLeft")
        expect(slider).to_have_attribute(
            "aria-valuetext", re.compile(rf"^{shown(rent)}, \$1,000")
        )
        slider.press("Home")
        expect(slider).to_have_attribute(
            "aria-valuetext", re.compile(rf"^{shown(0)}, \$3,200")
        )

        # Every day shows how it gets to its figure, and a plan can be changed there.
        card.press("Enter")
        opened = days.get_by_role("listitem").filter(has_text="To Card")
        expect(opened).to_contain_text("Checking before")
        expect(opened).to_contain_text("Projected after")
        picture("day")
        opened.get_by_role("button", name=re.compile("^Change")).click()
        form.get_by_label("Amount").fill("900")
        form.get_by_role("button", name="Save plan").click()
        expect(undo).to_be_focused()
        expect(card).not_to_contain_text("Below zero")
        undo.press("Enter")
        expect(upcoming.get_by_text("Undone.")).to_be_focused()
        expect(card).to_contain_text("Below zero")
        opened.get_by_role("button", name=re.compile("^Remove")).click()
        expect(card).to_have_count(0)
        expect(undo).to_be_focused()

        # A transfer later than these days waits in a list of its own.
        plan.click()
        form.get_by_label("From").select_option(label="Savings")
        form.get_by_label("To").select_option(label="Checking")
        form.get_by_label("Amount").fill("250.50")
        form.get_by_label("Day").fill(f"{now() + timedelta(days=60)}")
        form.get_by_role("button", name="Save plan").click()
        upcoming.get_by_text("1 planned for later").click()
        expect(upcoming).to_contain_text("Savings to Checking")
        expect(upcoming).to_contain_text("$250.50")

        # It is all there after a reload.
        page.reload()
        forecast.click()
        expect(upcoming.get_by_text("1 planned for later")).to_be_visible()
        picture("reload")

        # Without an open account, what is planned can still be removed.
        def archived(route: Route) -> None:
            answer = route.fetch()
            route.fulfill(response=answer, json=answer.json() | {"accounts": []})

        page.route(LIST, archived)
        page.reload()
        forecast.click()
        expect(tile).to_contain_text("Add a checking, savings or cash account")
        upcoming.get_by_text("1 planned for later").click()
        expect(
            upcoming.get_by_role("button", name=re.compile("^Remove"))
        ).to_be_visible()
        page.unroute(LIST)

        # Without a recent balance there is no figure to trust.
        with admin.begin() as conn:
            conn.execute(sa.text("DELETE FROM balance_observations"))
        page.reload()
        forecast.click()
        expect(tile).to_contain_text("Its balance is not known")
        expect(tile.get_by_role("slider")).to_have_count(0)
        browser.close()
