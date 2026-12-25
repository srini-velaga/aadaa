"""The signed-in Overview and Investments, with two synthetic owners."""

import re
from datetime import UTC, date, datetime
from decimal import Decimal
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import pytest
from financial_core.accounts import Money
from financial_core.investments import HoldingsSnapshot, Position, Security
from playwright.sync_api import Page, Request, Route, expect, sync_playwright
from postgres import (  # noqa: F401
    add_account,
    admin,
    assert_stable_layout,
    observe_layout_shifts,
)
from postgres_ledger import CARD, CHECKING, record
from postgres_sign_in_browser import USERS, PretendAuth, auth, running, sign_in  # noqa: F401
from sqlalchemy import Engine, text

from database.balances import record_balance
from database.holdings import record_holdings
from database.ledger import set_left_out
from database.sync import (
    Gap,
    SourcePage,
    SyncChanges,
    add_connection,
    link_account,
    save_sync,
)

FIRST, SECOND = UUID(int=11), UUID(int=12)
BROKERAGE, UNREPORTED, CLOSED = UUID(int=703), UUID(int=704), UUID(int=705)
DAY = date(2026, 3, 1)


def fill(admin: Engine) -> None:  # noqa: F811
    """Give the first owner known, unknown and archived accounts, the second none."""
    fund = Position(
        Security(uuid4(), "Birch fund", None), Decimal(3), Money(Decimal(100), "USD")
    )
    note = Position(Security(uuid4(), "Private note", None), Decimal(1), None)
    with admin.begin() as conn:
        for table in ("transactions", "accounts"):
            conn.execute(
                text(f"DELETE FROM {table} WHERE owner_id = :owner"), {"owner": SECOND}
            )
        for account, name in ((BROKERAGE, "Maple"), (UNREPORTED, "Willow")):
            add_account(conn, FIRST, account.int, name=name, kind="investment")
        add_account(conn, FIRST, CLOSED.int, name="Closed", kind="investment")
        for account, amount in ((CHECKING, 1000), (BROKERAGE, 500), (CLOSED, 900)):
            record_balance(conn, FIRST, account, "USD", Decimal(amount), DAY)
        conn.execute(
            text("UPDATE accounts SET archived_at = now() WHERE id = :id"),
            {"id": CLOSED},
        )
        record_holdings(
            conn,
            HoldingsSnapshot(
                owner_id=FIRST,
                account_id=BROKERAGE,
                as_of=datetime(2026, 2, 28, 21, tzinfo=UTC),
                currency="USD",
                positions=(fund, note),
                cash=None,
                complete=True,
            ),
        )
        record(conn, FIRST, "second", "-5.50", account_id=CARD)
        assert set_left_out(conn, FIRST, record(conn, FIRST, "third", "-20"), True)


def fits(page: Page) -> bool:
    return bool(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))


def test_browser_private_reports(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, issuer = auth
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        fill(admin)
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 360, "height": 800})
        page = context.new_page()
        first, second = USERS
        main = page.get_by_role("main")
        prompt = main.get_by_label("Email address")
        balances = main.get_by_role("region", name="Balances", exact=True)
        flow = main.get_by_role("region", name="Cash flow", exact=True)
        costs = main.get_by_role("region", name="Spending", exact=True)
        accounts = main.get_by_role("region", name="Accounts", exact=True)
        headline = balances.locator(".scene")

        for path in ("/investments", "/overview"):
            page.goto(url + path)
            expect(prompt).to_be_visible()
            expect(main).not_to_contain_text("$")
            expect(page.get_by_text("made-up data")).to_have_count(0)
        sign_in(page, first)

        # Nothing but the owner's own figures shows, before and after they arrive.
        held: list[Route] = []
        page.route("**/api/private/v1/overview", held.append)
        page.goto(url + "/overview")
        expect(flow).to_contain_text("$80.50")
        expect(main.get_by_text("Loading net worth…")).to_be_visible()
        expect(main.locator(".scene")).not_to_contain_text("$")
        held[0].abort()
        retry = main.get_by_role("button", name="Try again: Net worth")
        expect(retry).to_be_visible()
        page.unroute("**/api/private/v1/overview")
        retry.press("Enter")
        expect(headline).to_contain_text("$1,500.00")
        summary = headline.locator("summary").first
        expect(summary).to_have_text("Partial: 2 of 4 accounts included")
        summary.press("Enter")
        expect(headline).to_contain_text("2 accounts have no known balance")
        expect(headline).to_contain_text("Accounts: Synthetic manual 702, Willow")
        expect(headline.locator("strong").first).to_have_text("Change unavailable")
        expect(accounts).to_contain_text("DebtsUnavailable", ignore_case=True)
        for tile in (balances, accounts):
            expect(tile).not_to_contain_text("$0.00")
        expect(costs).to_contain_text(
            "You left 1 transaction out of income and spending."
        )
        # An address that names a filter would show what the owner looked at.
        expect(costs.get_by_role("link")).to_have_count(1)
        expect(flow.get_by_role("link")).to_have_count(0)
        assert fits(page)
        assert page.url == url + "/overview"
        assert "80.50" not in page.evaluate("JSON.stringify(sessionStorage)")

        costs.get_by_role("link", name="See transactions").click()
        expect(main.locator("[data-transaction-id]")).to_have_count(3)
        assert page.url == url + "/transactions"

        page.get_by_role("link", name="Investments").click()
        maple = main.get_by_role("region", name="Maple", exact=True)
        willow = main.get_by_role("region", name="Willow", exact=True)
        expect(maple).to_contain_text("$500.00")
        expect(maple).to_contain_text("$300.00 of the $500.00 that was reported")
        expect(maple).to_contain_text("Cash was not reported.")
        note = maple.get_by_role("row").filter(has_text="Private note")
        expect(note.get_by_role("cell", name="Unavailable")).to_have_count(3)
        expect(willow).to_contain_text("Unavailable")
        expect(willow).to_contain_text("Holdings are unknown")
        expect(willow).not_to_contain_text("$")
        expect(main.get_by_role("region", name="Closed")).to_have_count(0)
        assert fits(page)
        assert page.url == url + "/investments"

        # Each figure is asked for once, also when a click opens the page.
        for link, figure, expected in (
            (
                "Investments",
                "$500.00",
                "accounts connections holdings holdings".split(),
            ),
            (
                "Overview",
                "$1,500.00",
                "accounts cash-flow overview transactions".split(),
            ),
        ):
            page.goto(url + "/settings")
            expect(page.get_by_role("link", name="Signed in")).to_be_visible()
            asked: list[str] = []

            def note_request(request: Request, asked: list[str] = asked) -> None:
                if "/api/private/" in request.url:
                    asked.append(urlsplit(request.url).path.split("/")[-1])

            page.on("request", note_request)
            page.get_by_role("link", name=link).click()
            expect(main).to_contain_text(figure)
            page.wait_for_timeout(1000)
            page.remove_listener("request", note_request)
            assert sorted(asked) == expected
        page.get_by_role("link", name="Investments").click()
        expect(maple).to_contain_text("$500.00")

        # Signing out in one tab clears both pages, also one that is still loading.
        copy = page.evaluate("JSON.stringify(sessionStorage)")
        tabs: list[Page] = []
        for path in ("/overview", "/overview", "/settings"):
            tab = context.new_page()
            tab.goto(url + "/settings")
            tab.evaluate(
                "copy => Object.entries(JSON.parse(copy))"
                ".forEach(([key, value]) => sessionStorage.setItem(key, value))",
                copy,
            )
            if len(tabs) == 1:
                tab.route("**/api/private/v1/overview", held.append)
            observe_layout_shifts(tab)
            tab.goto(url + path)
            tabs.append(tab)
        ready, waiting, leaving = tabs
        expect(ready.locator(".scene")).to_contain_text("$1,500.00")
        assert_stable_layout(ready)
        expect(waiting.get_by_text("$80.50").first).to_be_visible()
        expect(maple).to_contain_text("$500.00")
        leaving.get_by_role("link", name="Signed in").click()
        leaving.get_by_role("button", name="Sign out").click()
        leaving.get_by_role("button", name="Confirm sign out").click()
        for tab in (page, ready, waiting):
            expect(tab.get_by_label("Email address")).to_be_visible()
            expect(tab.get_by_role("main")).not_to_contain_text("$")
        held[-1].continue_()
        waiting.wait_for_load_state("networkidle")
        expect(waiting.get_by_role("main")).not_to_contain_text("$")
        expect(waiting.get_by_role("main").get_by_role("alert")).to_have_count(0)

        # A new owner gets a first step, and nothing of the owner before.
        sign_in(page, second)
        page.goto(url + "/overview")
        step = main.get_by_role("link", name="Add an account")
        expect(step).to_be_visible()
        expect(flow).to_have_count(0)
        expect(main).not_to_contain_text(re.compile(r"\$|Unavailable"))
        assert fits(page)
        page.get_by_role("link", name="Investments").click()
        expect(main).to_contain_text("No investment accounts")
        expect(main).not_to_contain_text("$")
        main.get_by_role("link", name="Add an investment account").click()
        expect(main.get_by_role("button", name="Add account")).to_be_visible()

        # The server ending the session clears the page on the next request.
        with admin.begin() as conn:
            conn.execute(text("DELETE FROM auth.sessions"))
        page.get_by_role("link", name="Overview").click()
        expect(prompt).to_be_visible()
        expect(main.get_by_role("alert")).to_have_count(0)
        browser.close()


def test_browser_marks_what_could_not_be_saved(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, issuer = auth
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        fill(admin)
        linked = UUID(int=706)
        with admin.begin() as conn:
            add_account(
                conn, FIRST, linked.int, name="Birch", kind="checking", source="plaid"
            )
            record_balance(conn, FIRST, linked, "USD", Decimal(40), DAY)
            bank = add_connection(conn, FIRST, "plaid", "synthetic-bank")
            link_account(conn, FIRST, bank, "known", linked)
            link_account(conn, FIRST, bank, "unknown", None)
            gaps = [
                Gap("private-1", "known", DAY),
                Gap("private-2", "known", None),
                Gap("private-3", "unknown", DAY),
            ]
            changes = SyncChanges("next", True, [SourcePage([], gaps, [])])
            assert save_sync(conn, FIRST, bank, None, changes)

        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 360, "height": 800})
        main = page.get_by_role("main")
        page.goto(url + "/sign-in")
        sign_in(page, next(iter(USERS)))
        page.goto(url + "/overview")
        flow = main.get_by_role("region", name="Cash flow", exact=True)
        net_worth = main.get_by_role("region", name="Balances", exact=True)
        for section, position, message in (
            (net_worth, 0, "1 account has bank transactions that could not be saved."),
            (flow, 1, "3 bank transactions could not be saved"),
        ):
            summary = section.locator("summary").nth(position)
            expect(summary).to_contain_text("Partial: ")
            expect(summary).to_contain_text("some transactions missing")
            summary.press("Enter")
            warning = section.locator("p").filter(has_text=message)
            expect(warning).to_contain_text("Accounts: Birch")
        silent = flow.locator("p").filter(has_text="have no transactions")
        expect(silent).not_to_contain_text("Birch")
        assert fits(page)

        page.goto(url + "/transactions")
        notice = main.get_by_text("Some transactions may be missing").locator("..")
        expect(notice.get_by_role("listitem")).to_have_text(
            [
                "Birch: 2 bank transactions could not be saved",
                "An account that was not added here: "
                "1 bank transaction could not be saved",
            ]
        )
        assert fits(page)

        page.goto(url + "/accounts")
        marked = main.get_by_role("article").get_by_text("Partial: ")
        expect(marked).to_have_count(1)
        birch = main.get_by_role("article", name="Birch")
        expect(birch).to_contain_text(
            "Partial: 2 bank transactions could not be saved."
        )
        expect(birch).to_contain_text("$40.00")
        assert fits(page)
        browser.close()
