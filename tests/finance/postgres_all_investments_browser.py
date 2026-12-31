"""Several investment accounts as one portfolio, signed in (RKI-254)."""

import os
import re
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

import pytest
from financial_core.accounts import Money
from financial_core.investments import HoldingsSnapshot, Position, Security
from playwright.sync_api import Page, Route, expect, sync_playwright
from postgres import add_account, admin  # noqa: F401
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
from database.holdings import record_holdings

SHOTS = os.getenv("SCREENSHOTS")
FIRST = UUID(int=11)
BROKERAGE, RETIREMENT, OLD = UUID(int=703), UUID(int=704), UUID(int=705)
DAY = date(2026, 3, 2)
NAMES = (
    "US stocks",
    "International stocks",
    "Bonds",
    "Real estate",
    "Target date fund",
)
STOCKS, ABROAD, BONDS, ESTATE, TARGET = (
    Security(UUID(int=900 + number), name, None) for number, name in enumerate(NAMES)
)


def save(
    admin: Engine,  # noqa: F811
    account: UUID,
    cash: str | None,
    *held: tuple[Security, int, int | None],
    hour: int = 21,
) -> None:
    positions = tuple(
        Position(
            security,
            Decimal(units),
            None if price is None else Money(Decimal(price), "USD"),
        )
        for security, units, price in held
    )
    money = None if cash is None else Money(Decimal(cash), "USD")
    as_of = datetime(2026, 3, 2, hour, tzinfo=UTC)
    snapshot = HoldingsSnapshot(
        FIRST, account, as_of, "USD", positions, money, complete=True
    )
    with admin.begin() as conn:
        record_holdings(conn, snapshot)


def shot(page: Page, name: str) -> None:
    if not SHOTS:
        return
    page.evaluate("document.activeElement.blur()")
    for scheme in ("light", "dark"):
        page.emulate_media(
            color_scheme="dark" if scheme == "dark" else "light",
            reduced_motion="reduce",
        )
        page.screenshot(path=f"{SHOTS}/{name}-{scheme}.png", full_page=True)
    page.emulate_media(color_scheme="light")


def test_browser_all_investments(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, issuer = auth
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        with admin.begin() as conn:
            for number, name, worth in (
                (BROKERAGE, "Brokerage", 12000),
                (RETIREMENT, "Retirement", 21000),
                (OLD, "Closed one", 5000),
            ):
                add_account(conn, FIRST, number.int, name=name, kind="investment")
                record_balance(conn, FIRST, number, "USD", Decimal(worth), DAY)
            conn.exec_driver_sql(
                "UPDATE accounts SET archived_at = now() WHERE id = %s", (OLD,)
            )
        shares = ((STOCKS, 60, 100), (ABROAD, 40, 60), (BONDS, 30, 60))
        save(admin, BROKERAGE, "600", *shares, (ESTATE, 15, 80))
        save(admin, RETIREMENT, "600", (TARGET, 200, 90), (BONDS, 40, 60))
        save(admin, OLD, "0", (BONDS, 9, 60))

        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 360, "height": 780})
        page.goto(url + "/sign-in")
        sign_in(page, next(iter(USERS)))
        page.goto(url + "/overview")
        main = page.get_by_role("main")
        main.get_by_role("link", name="View investments").click()

        together = main.get_by_role("region", name="All investments", exact=True)
        # React keeps what failed in the page, hidden, while it tries again.
        scene = together.locator(".scene:visible")
        expect(scene).to_contain_text("Portfolio value$33,000.00")
        expect(scene).to_contain_text("2 accounts · Reported balances · Mar 2, 2026")
        rows = main.get_by_role("region", name="Holdings").get_by_role("listitem")
        expect(rows).to_have_count(6)
        bonds = rows.filter(has_text="Bonds")
        expect(bonds).to_contain_text("2 accounts · 70 units")
        expect(bonds).to_contain_text("$4,200.00")
        assert_fits(page, "all investments")
        shot(page, "all-phone")
        bonds.locator("summary").focus()
        page.keyboard.press("Enter")
        for name, units, value in (
            ("Brokerage", 30, "$1,800.00"),
            ("Retirement", 40, "$2,400.00"),
        ):
            expect(bonds).to_contain_text(
                f"{name}{units} units at $60.00 · Mar 2, 2026{value}"
            )
        cash = rows.filter(has_text="Cash")
        expect(cash).to_have_count(1)
        expect(cash).to_contain_text("$1,200.00")
        expect(main).not_to_contain_text("Closed one")
        page.set_viewport_size({"width": 1280, "height": 900})
        assert_fits(page, "all investments on desktop")
        shot(page, "all-desktop")

        # One account and back, by the cards, the picker and the browser's own button.
        cards = together.get_by_role("list", name="Investment accounts")
        picker = main.get_by_label("Investment account", exact=True)
        cards.get_by_role("button", name=re.compile(r"^Retirement\s*\$21,000")).click()
        retirement = main.get_by_role("region", name="Retirement", exact=True)
        expect(retirement).to_contain_text("Retirement value$21,000.00")
        expect(picker).to_be_focused()
        expect(picker).to_have_value(str(RETIREMENT))
        expect(together).to_have_count(0)
        expect(rows).to_have_count(3)
        # What someone looks at never goes into the address.
        assert page.url == url + "/investments"
        page.go_back()
        expect(scene).to_contain_text("$33,000.00")
        expect(picker).to_have_value("")
        page.go_forward()
        expect(retirement).to_contain_text("$21,000.00")
        # The link that jumps to the content stays on the account.
        page.get_by_role("link", name="Skip to main content").press("Enter")
        page.wait_for_url("**/investments#main-content")
        expect(retirement).to_contain_text("$21,000.00")
        expect(picker).to_have_value(str(RETIREMENT))
        picker.select_option(label="All investments")
        expect(scene).to_contain_text("$33,000.00")
        assert page.url == url + "/investments"
        page.evaluate("window.sameDocument = true")
        page.go_back()
        expect(retirement).to_contain_text("$21,000.00")
        page.wait_for_timeout(500)
        assert page.evaluate("window.sameDocument === true")
        page.go_forward()
        expect(scene).to_contain_text("$33,000.00")

        # A page that was opened with that link's address starts on all of them.
        page.goto(url + "/overview")
        page.goto(url + "/investments#main-content")
        expect(scene).to_contain_text("$33,000.00")
        picker.select_option(label="Retirement")
        expect(retirement).to_contain_text("$21,000.00")
        page.go_back()
        expect(scene).to_contain_text("$33,000.00")
        expect(picker).to_have_value("")
        # The same when the link was used before the accounts were there.
        page.goto(url + "/overview")
        waiting: list[Route] = []
        page.route("**/v1/accounts", waiting.append)
        page.goto(url + "/investments")
        page.get_by_role("link", name="Skip to main content").press("Enter")
        page.wait_for_url("**/investments#main-content")
        expect(together).to_have_count(0)
        for route in waiting:
            route.continue_()
        page.unroute("**/v1/accounts")
        expect(scene).to_contain_text("$33,000.00")
        picker.select_option(label="Retirement")
        expect(retirement).to_contain_text("$21,000.00")
        page.go_back()
        expect(scene).to_contain_text("$33,000.00")
        page.goto(url + "/overview")
        page.goto(url + "/investments")

        # A price goes missing. The gap is told, and never given to the holding.
        save(admin, BROKERAGE, "600", *shares, (ESTATE, 15, None), hour=22)
        page.reload()
        picker.select_option(label="Brokerage")
        account = main.get_by_role("region", name="Brokerage", exact=True)
        expect(account.locator(".scene")).to_contain_text("Brokerage value$12,000.00")
        expect(account).to_contain_text("The chart covers $10,800.00 of priced")
        account.get_by_text("Why do the amounts differ?").click()
        expect(account).to_contain_text("The $1,200.00 between them is not an estimate")
        estate = rows.filter(has_text="Real estate")
        expect(estate).to_contain_text("Unpriced")
        expect(estate).not_to_contain_text(re.compile(r"[$%]"))
        shot(page, "missing-desktop")

        # What was tried again stays when someone comes back to it.
        page.evaluate("history.replaceState(null, '')")
        page.route("**/v1/portfolio", lambda route: route.abort())
        page.reload()
        retry = main.get_by_role("button", name="Try again: All investments")
        expect(retry).to_be_visible()
        page.unroute("**/v1/portfolio")
        retry.press("Enter")
        expect(scene).to_contain_text("$33,000.00")
        picker.select_option(label="Brokerage")
        expect(account).to_contain_text("$12,000.00")
        picker.select_option(label="All investments")
        expect(scene).to_contain_text("$33,000.00")
        picker.select_option(label="Brokerage")

        # One account fails, and later all together do. The rest stays in reach.
        page.reload()
        expect(account).to_contain_text("$12,000.00")
        picker.select_option(label="All investments")
        expect(scene).to_contain_text("$33,000.00")
        page.route("**/v1/accounts/*/holdings", lambda route: route.abort())
        picker.select_option(label="Retirement")
        again = main.get_by_role("button", name="Try again: Holdings for Retirement")
        expect(again).to_be_visible()
        picker.select_option(label="All investments")
        expect(scene).to_contain_text("$33,000.00")
        page.unroute("**/v1/accounts/*/holdings")
        # An API from before this page answers 404.
        page.route("**/v1/portfolio", lambda route: route.fulfill(status=404))
        page.reload()
        expect(retry).to_be_visible()
        expect(main).not_to_contain_text("$33,000.00")
        expect(cards.get_by_role("button")).to_have_count(2)
        cards.get_by_role("button", name=re.compile("^Retirement")).click()
        expect(retirement).to_contain_text("Target date fund")
        page.unroute("**/v1/portfolio")
        # What failed is read again when someone comes back to it.
        page.go_back()
        expect(scene).to_contain_text("$33,000.00")

        page.set_viewport_size({"width": 320, "height": 780})
        page.add_style_tag(content="html { font-size: 200% }")
        assert_fits(page, "all investments in large text")

        # Only one account is left, so there is no view of all of them to go back to.
        picker.select_option(label="Retirement")
        expect(retirement).to_contain_text("$21,000.00")
        with admin.begin() as conn:
            conn.exec_driver_sql(
                "UPDATE accounts SET archived_at = now() WHERE id = %s", (RETIREMENT,)
            )
        page.reload()
        expect(account).to_contain_text("Brokerage value$12,000.00")
        expect(together).to_have_count(0)
        browser.close()
