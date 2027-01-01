"""The signed-in Overview and Investments, with two synthetic owners."""

import re
from datetime import UTC, date, datetime
from decimal import Decimal
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import pytest
from financial_core.accounts import Money
from financial_core.investments import HoldingsSnapshot, Position, Security
from financial_core.ledger import Category
from playwright.sync_api import Page, Request, Route, expect, sync_playwright
from postgres import (  # noqa: F401
    add_account,
    admin,
    assert_stable_layout,
    observe_layout_shifts,
)
from postgres_alerts import break_bank
from postgres_ledger import CARD, CHECKING, record
from postgres_recurring import subscribe
from postgres_sign_in_browser import (  # noqa: F401
    USERS,
    PretendAuth,
    auth,
    opening_recorded,
    profile,
    running,
    sign_in,
    sign_out,
)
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
        view_all = main.get_by_text("View all alerts")
        headline = balances.locator(".scene")

        for path in ("/investments", "/overview"):
            page.goto(url + path)
            expect(prompt).to_be_visible()
            expect(main).not_to_contain_text("$")
            expect(page.get_by_text("made-up data")).to_have_count(0)
        sign_in(page, first)

        # Nothing but the owner's own figures shows, before and after they arrive.
        held: list[Route] = []
        page.route("**/api/private/v1/overview*", held.append)
        page.goto(url + "/overview")
        net_worth = take(page, held)
        expect(main.get_by_text("Loading questions…")).to_have_count(0)
        expect(main.get_by_text("Loading net worth…")).to_be_visible()
        expect(main.locator(".scene")).not_to_contain_text("$")
        net_worth.abort()
        retry = main.get_by_role("button", name="Try again: Net worth")
        expect(retry).to_be_visible()
        page.unroute("**/api/private/v1/overview*")
        retry.press("Enter")
        expect(headline).to_contain_text("$1,500.00")
        summary = headline.locator("summary").first
        expect(headline).to_contain_text("2 of 4 accounts included")
        expect(summary).to_have_text("2 accounts are not included")
        summary.press("Enter")
        expect(headline).to_contain_text("2 accounts have no known balance")
        expect(headline).to_contain_text("Accounts: Synthetic manual 702, Willow")
        expect(view_all).to_have_count(0)
        expect(balances).not_to_contain_text("$0.00")
        assert fits(page)
        assert page.url == url + "/overview"
        page.get_by_role("link", name="Trends", exact=True).click()
        main.get_by_role("button", name="History", exact=True).click()
        main.get_by_text("Period totals", exact=True).click()
        expect(flow).to_contain_text("$80.50")
        expect(costs).to_contain_text(
            "You left 1 transaction out of income and spending."
        )
        # An address that names a filter would show what the owner looked at.
        for opener in costs.get_by_role("link").all():
            expect(opener).to_have_attribute("href", "/transactions")
        assert fits(page)
        assert page.url == url + "/trends"
        stored = "JSON.stringify([sessionStorage, localStorage])"
        flow.get_by_role("button", name="Expand cash flow").click()
        dialog = page.get_by_role("dialog", name="Cash flow")
        expect(dialog).to_contain_text("$80.50")
        dialog.get_by_role("button", name="Back to Trends").click()
        expect(dialog).to_be_hidden()
        assert "80.50" not in page.evaluate(stored)

        costs.get_by_role("link", name="See transactions").click()
        expect(main.locator("[data-transaction-id]")).to_have_count(3)
        assert page.url == url + "/transactions"

        page.get_by_role("link", name="Overview", exact=True).click()
        main.get_by_role("link", name="All investments").click()
        together = main.get_by_role("region", name="All investments", exact=True)
        expect(together).to_contain_text("$500.00")
        expect(together).to_contain_text("1 of 2 accounts · Reported balances")
        expect(together).to_contain_text("Willow has no reported value")
        expect(together).to_contain_text("Maple did not report its cash.")
        note = together.get_by_role("listitem").filter(has_text="Private note")
        expect(note).to_contain_text("Unpriced")
        expect(note).not_to_contain_text("%")
        expect(main).not_to_contain_text("Closed")
        assert fits(page)
        assert page.url == url + "/investments"

        # Each figure is asked for once, also when a click opens the page.
        for link, figure, expected in (
            (
                re.compile("^Maple"),
                "$500.00",
                "accounts connections holdings".split(),
            ),
            (
                "All investments",
                "$500.00",
                "accounts connections portfolio".split(),
            ),
            (
                "Overview",
                "$1,500.00",
                (
                    "accounts alerts breakdown cash-flow categories overview"
                    " recaps review transactions"
                ).split(),
            ),
        ):
            # Only Overview links to Investments, so that one starts there.
            start = "/settings" if link == "Overview" else "/overview"
            page.goto(url + start)
            expect(profile(page)).to_be_visible()
            page.wait_for_load_state("networkidle")
            asked: list[str] = []

            def note_request(request: Request, asked: list[str] = asked) -> None:
                if "/api/private/" in request.url:
                    asked.append(urlsplit(request.url).path.split("/")[-1])

            page.on("request", note_request)
            page.get_by_role("link", name=link).click()
            expect(main).to_contain_text(figure)
            page.wait_for_timeout(1000)
            page.remove_listener("request", note_request)
            # The record of the opened page may come within that second, or later.
            asked = [name for name in asked if name != "page-openings"]
            # The latest synthetic month is long ago, so its year is asked for after it.
            if asked.count("overview") == 2:
                asked.remove("overview")
            assert sorted(asked) == expected
        page.get_by_role("link", name="Overview", exact=True).click()
        main.get_by_role("link", name="All investments").click()
        expect(together).to_contain_text("$500.00")

        # Signing out in one tab clears both pages, also one that is still loading.
        tabs: list[Page] = []
        for path in ("/overview", "/overview", "/settings"):
            tab = context.new_page()
            if len(tabs) == 1:
                tab.route("**/api/private/v1/overview*", held.append)
            observe_layout_shifts(tab)
            tab.goto(url + path)
            tabs.append(tab)
        ready, waiting, leaving = tabs
        expect(ready.locator(".scene")).to_contain_text("$1,500.00")
        assert_stable_layout(ready)
        expect(waiting.get_by_text("Loading net worth…")).to_be_visible()
        expect(together).to_contain_text("$500.00")
        sign_out(leaving)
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
        step = main.get_by_role("button", name="Enter by hand")
        expect(step).to_be_visible()
        expect(main.get_by_role("group", name="Period")).to_have_count(0)
        expect(flow).to_have_count(0)
        expect(main.get_by_role("region", name="Looking ahead")).to_have_count(0)
        expect(view_all).to_have_count(0)
        expect(main).not_to_contain_text(re.compile(r"\$|Unavailable"))
        assert fits(page)
        page.goto(url + "/investments")
        expect(main).to_contain_text("No investment accounts")
        expect(main).not_to_contain_text("$")
        with opening_recorded(page, "accounts"):
            main.get_by_role("link", name="Add an investment account").click()
        by_hand = page.get_by_role("dialog").get_by_role("button", name="Enter by hand")
        expect(by_hand).to_be_visible()

        # The server ending the session clears the page on the next request.
        with admin.begin() as conn:
            conn.execute(text("DELETE FROM auth.sessions"))
        page.keyboard.press("Escape")
        page.get_by_role("link", name="Trends").click()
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
        costs = main.get_by_role("region", name="Spending", exact=True)
        net_worth = main.get_by_role("region", name="Balances", exact=True)
        for section, position, message in (
            (net_worth, 0, "1 account has bank transactions that could not be saved."),
            (costs, 0, "3 bank transactions could not be saved"),
        ):
            if section is costs:
                page.get_by_role("link", name="Trends", exact=True).click()
                main.get_by_role("button", name="History", exact=True).click()
                main.get_by_text("Period totals", exact=True).click()
            summary = section.locator("summary").nth(position)
            expect(section).to_contain_text(
                re.compile("some transactions missing", re.I)
            )
            summary.press("Enter")
            warning = section.locator("p").filter(has_text=message)
            expect(warning).to_contain_text("Accounts: Birch")
        silent = costs.locator("p").filter(has_text="have no transactions")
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
        sheet = page.get_by_role("dialog")
        marked = sheet.get_by_role("article").get_by_text("Partial: ")
        expect(marked).to_have_count(1)
        birch = sheet.get_by_role("article", name="Birch")
        expect(birch).to_contain_text(
            "Partial: 2 bank transactions could not be saved."
        )
        expect(birch).to_contain_text("$40.00")
        assert fits(page)
        browser.close()


def test_browser_estimates_what_a_new_bank_did_not_report(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, issuer = auth
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        savings, broker = UUID(int=711), UUID(int=712)
        with admin.begin() as conn:
            for table in ("transactions", "accounts"):
                conn.execute(
                    text(f"DELETE FROM {table} WHERE owner_id = :owner"),
                    {"owner": FIRST},
                )
            for account, name, kind, amount in (
                (savings, "Alder", "savings", "1000"),
                (broker, "Maple", "investment", "9000"),
            ):
                add_account(
                    conn, FIRST, account.int, name=name, kind=kind, source="plaid"
                )
                record_balance(conn, FIRST, account, "USD", Decimal(amount), DAY)
            for source, amount, day in (
                ("first", "1", date(2025, 12, 4)),
                ("pay", "300", date(2026, 1, 9)),
                ("rent", "-150", date(2026, 2, 3)),
            ):
                record(conn, FIRST, source, amount, account_id=savings, posted_on=day)

        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 360, "height": 800})
        main = page.get_by_role("main")
        page.goto(url + "/sign-in")
        sign_in(page, next(iter(USERS)))
        page.goto(url + "/overview")
        # The year is asked for once more, and that answer drops a month picked before.
        page.wait_for_load_state("networkidle")
        balances = main.get_by_role("region", name="Balances", exact=True)
        expect(balances).to_contain_text("Net worth$10,000.00")
        # Cash minus cards is another figure, so it is only drawn when asked for.
        balances.get_by_role("button", name="Cash minus cards").press("Enter")
        expect(balances).to_contain_text(
            "+$150.00 (+17.65%) in cash minus cards since Dec 31, 2025, estimated"
        )
        # Those speak of the reported balances alone.
        balances.locator("summary").first.press("Enter")
        expect(balances).to_contain_text("Mar 1, 2026 · 2 accounts")
        expect(balances).to_contain_text("past balances are not known: Maple.")
        expect(balances).not_to_contain_text("The change is left out")
        hills = balances.get_by_role("slider", name="Cash minus cards by month")
        hills.press("ArrowLeft")
        hills.press("ArrowLeft")
        expect(balances.get_by_role("heading", level=2)).to_have_text("Net worth")
        expect(balances.locator("[data-part=picked]")).to_contain_text(
            "Jan 2026 (estimated):"
        )
        expect(balances).to_contain_text("$1,150.00")
        assert fits(page)
        browser.close()


def test_browser_follows_a_period(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, issuer = auth
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        with admin.begin() as conn:
            for source, amount, day, category in (
                ("dinner", "-30", date(2026, 2, 10), Category.DINING),
                ("lunch", "-12", date(2026, 3, 1), Category.DINING),
                ("old", "-400", date(2025, 6, 5), Category.DINING),
                ("pay", "900", date(2026, 1, 9), Category.INCOME),
            ):
                record(
                    conn,
                    FIRST,
                    source,
                    amount,
                    posted_on=day,
                    merchant=f"Synthetic {source}",
                    provider_category=category,
                )
            for day, balance in (
                (date(2025, 11, 30), 700),
                (date(2026, 2, 28), 800),
                (DAY, 1000),
            ):
                record_balance(conn, FIRST, CHECKING, "USD", Decimal(balance), day)
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 360, "height": 800})
        page = context.new_page()
        main = page.get_by_role("main")
        flow = main.get_by_role("region", name="Cash flow", exact=True)
        costs = main.get_by_role("region", name="Spending", exact=True)
        headline = main.locator(".scene")
        rows = main.locator("[data-transaction-id]")
        period = main.get_by_role("group", name="Period")
        page.goto(url + "/sign-in")
        sign_in(page, next(iter(USERS)))
        page.goto(url + "/overview")
        expect(headline).to_contain_text("since Nov 2025")
        page.wait_for_load_state("networkidle")

        # By keyboard, and with the old figures until the new ones arrive.
        held: list[Route] = []
        page.route("**/v1/overview*", held.append)
        page.evaluate("scrollTo(0, 60)")
        period.get_by_role("button", name="All").focus()
        page.keyboard.press("Shift+Tab")
        page.keyboard.press("Enter")
        quarter = period.get_by_role("button", name="3M")
        expect(quarter).to_be_focused()
        expect(quarter).to_have_attribute("aria-pressed", "true")
        asked = take(page, held)
        assert urlsplit(asked.request.url).query == "start=2026-01-01"
        expect(headline).to_contain_text("since Nov 2025")
        expect(main.get_by_text(re.compile("^Loading net"))).to_have_count(0)
        asked.continue_()
        page.unroute("**/v1/overview*")
        expect(headline).to_contain_text("+$300.00 (+42.86%) since Dec 31, 2025")
        assert page.evaluate("scrollY") == 60
        assert fits(page)

        # The totals have a choice of their own.
        def open_totals() -> None:
            page.get_by_role("link", name="Trends", exact=True).click()
            main.get_by_role("button", name="History", exact=True).click()
            main.get_by_text("Period totals", exact=True).click()

        open_totals()
        year = "Apr 1, 2025 to Mar 31, 2026"
        for tile in (costs, flow):
            expect(tile).to_contain_text(year)
        expect(costs).to_contain_text("$517.00")
        rolling = main.get_by_role("group", name="Rolling period")
        rolling.get_by_role("button", name="3M").press("Enter")
        for tile in (costs, flow):
            expect(tile).to_contain_text("Jan 1, 2026 to Mar 31, 2026")
        expect(costs).to_contain_text("$117.00")
        assert fits(page)

        # The transactions behind a figure, without a word in the address.
        page.evaluate("window.sameDocument = true")
        addresses: list[str] = []
        page.on("request", lambda request: addresses.append(request.url))
        costs.get_by_role("link", name=re.compile("^Dining")).press("Enter")
        expect(rows).to_have_count(2)
        expect(main).to_contain_text("Synthetic dinner")
        assert page.url == url + "/transactions"
        assert (
            page.evaluate("history.state && JSON.stringify(history.state)").count(
                "dining"
            )
            == 0
        )
        stored = "JSON.stringify([sessionStorage, localStorage])"
        assert "dining" not in page.evaluate(stored)
        pages = [a for a in addresses if "/api/private/" not in a]
        assert pages and not [a for a in pages if "dining" in a or "2026" in a]
        # Only once: the menu opens every transaction again, also for an owner who went
        # to another page before the filtered one opened.
        for leave in (False, True):
            open_totals()
            expect(costs).to_contain_text(year)
            if leave:
                dining = costs.get_by_role("link", name=re.compile("^Dining"))
                dining.evaluate(
                    "link => { link.click();"
                    " document.querySelector('nav a[href=\"/overview\"]').click() }"
                )
                expect(page).to_have_url(url + "/overview")
            page.get_by_role("link", name="Transactions", exact=True).click()
            expect(rows).to_have_count(5)
        open_totals()
        flow.get_by_role("link", name="$900.00").click()
        expect(rows).to_have_count(1)
        expect(main).to_contain_text("Synthetic pay")
        assert page.url == url + "/transactions"
        assert page.evaluate("window.sameDocument")

        # One month is drawn day by day, and a failure is for the chosen period.
        page.get_by_role("link", name="Overview").click()
        expect(headline).to_contain_text("since Nov 2025")
        page.route("**/v1/overview*", lambda route: route.abort())
        period.get_by_role("button", name="1M").press("Enter")
        again = main.get_by_role("button", name="Try again: Net worth", exact=True)
        expect(again).to_be_visible()
        page.unroute("**/v1/overview*")
        again.click()
        expect(headline).to_contain_text("+$200.00 (+25.00%) since Feb 28, 2026")
        # One day alone has no history to draw.
        expect(headline.get_by_role("slider")).to_have_count(0)
        assert fits(page)

        page.get_by_role("link", name="Trends", exact=True).click()
        main.get_by_role("button", name="History", exact=True).click()
        period.get_by_role("button", name="Quarter").click()
        result = main.get_by_role("region", name="Amount spent")
        expect(result).to_contain_text("Q1 2026")
        expect(result).to_contain_text("$117.00")
        main.get_by_role("button", name="Earlier", exact=True).click()
        expect(result).to_contain_text("Q4 2025")
        expect(result).to_contain_text("No transactions")
        main.get_by_role("button", name="Later").click()
        dining = main.get_by_role("button", name=re.compile("^Dining"))
        dining.click()
        detail = main.get_by_role("region", name="Dining")
        expect(detail).to_contain_text("$42.00")
        expect(detail).to_contain_text(re.compile("dinner", re.I))
        expect(page).to_have_url(url + "/trends")
        assert fits(page)
        ledger = detail.get_by_role("link")
        expect(ledger).to_have_attribute("href", "/transactions")
        ledger.press("Enter")
        expect(rows).to_have_count(2)
        expect(main).to_contain_text("Synthetic dinner")
        expect(page).to_have_url(url + "/transactions")
        page.go_back()
        expect(detail.get_by_role("slider")).to_have_attribute(
            "aria-valuetext", re.compile("^Q1 2026")
        )
        assert "dining" not in page.evaluate("JSON.stringify(history.state)")
        assert "dining" not in page.evaluate(stored)
        detail.get_by_role("button", name="Back", exact=True).click()
        expect(dining).to_be_focused()
        main.get_by_role("button", name="Cash flow", exact=True).click()
        flow = main.get_by_role("region", name="Cash flow", exact=True)
        expect(main.get_by_role("combobox", name="Period shown")).to_have_value(
            "2026-Q1"
        )
        expect(flow).to_contain_text("$117.00")
        expect(page).to_have_url(url + "/trends")

        # The report reuses the same loader when the failed read is retried.
        path = "**/api/private/v1/looking-ahead*"
        page.route(path, lambda route: route.fulfill(status=503))
        main.get_by_role("button", name="Forecast", exact=True).click()
        retry = main.get_by_role("button", name="Try again: Estimate", exact=True)
        expect(retry).to_be_visible()
        page.unroute(path)
        with page.expect_request(path):
            retry.click()
        expect(
            main.get_by_role("heading", name=re.compile("^Estimated .* costs"))
        ).to_be_visible()
        browser.close()


def take(page: Page, held: list[Route]) -> Route:
    """The next request that a route holds back, once the page has sent it."""
    for _ in range(100):
        if held:
            return held.pop(0)
        page.wait_for_timeout(50)
    raise AssertionError("The page sent no request")


def test_browser_answers_transfers(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, issuer = auth
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        moved = {"provider_category": Category.TRANSFER}
        paid = {"provider_category": Category.CARD_PAYMENT}
        with admin.begin() as conn:
            record(conn, FIRST, "out", "-40", merchant="Sent", **moved)
            for source in ("in", "again"):
                record(
                    conn,
                    FIRST,
                    source,
                    "40",
                    merchant=f"Received {source}",
                    account_id=CARD,
                    provider_category=Category.INCOME,
                )
            record(conn, FIRST, "pay", "-20", merchant="Card bill", **paid)
            record(conn, FIRST, "paid", "20", account_id=CARD, **paid)
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 360, "height": 800})
        main = page.get_by_role("main")
        queue = main.get_by_role("region", name=re.compile("^Needs review"))
        # The queue itself folds away, which makes it a group as well.
        asked = queue.get_by_role("listitem").get_by_role("group")
        pairs = asked.filter(has_text="Received Mar 1, 2026")
        first = pairs.filter(has_text="Received in")
        second = pairs.filter(has_text="Received again")
        yes = "Same money, moved"
        no = "Not a transfer"
        page.goto(url + "/sign-in")
        sign_in(page, next(iter(USERS)))
        # Overview asks nothing itself. It leads to the questions.
        page.goto(url + "/overview")
        actions = main.get_by_role("region", name="Outstanding actions")
        link = actions.get_by_role("link", name="2 items need review")
        expect(link).to_be_visible()
        expect(main.get_by_role("button", name=yes)).to_have_count(0)
        assert fits(page)
        link.click()
        page.wait_for_url(url + "/transactions#review")
        expect(pairs).to_have_count(2)
        expect(queue).to_be_in_viewport()
        assert fits(page)
        page.evaluate("window.sameDocument = true")

        # While an answer is saved and the questions are read, the old ones stay.
        held: list[Route] = []
        page.route("**/api/private/v1/transfers/**", held.append)
        page.route("**/api/private/v1/review", held.append)
        button = first.get_by_role("button", name=yes)
        button.focus()
        page.keyboard.press("Enter")
        expect(first.get_by_role("status")).to_have_text("Saving your answer…")
        page.keyboard.press("Enter")
        put = take(page, held)
        assert put.request.method == "PUT"
        with page.expect_request("**/api/private/v1/review"):
            put.continue_()
        expect(first.get_by_role("status")).to_have_text("Answer saved.")
        expect(button).to_have_attribute("aria-pressed", "true")
        expect(button).to_be_focused()
        expect(main.get_by_text(re.compile("^Loading"))).to_have_count(0)
        read = take(page, held)
        assert (read.request.method, held) == ("GET", [])
        read.continue_()
        page.unroute("**/api/private/v1/transfers/**")
        page.unroute("**/api/private/v1/review")
        # Its other possible partner is gone, and the answer can still be changed.
        expect(second).to_have_count(0)
        expect(first).to_contain_text("You said this is the same money, moved.")
        expect(button).to_be_focused()
        assert fits(page)
        first.get_by_role("button", name="Take back").press("Enter")
        expect(first.get_by_role("status")).to_have_text("Answer taken back.")
        expect(first.get_by_role("button", name=no)).to_be_focused()
        expect(second).to_have_count(1)

        # Read the questions again after a lost response.
        page.route(
            "**/api/private/v1/transfers/**",
            lambda route: (route.fetch(), route.abort())[1],
        )
        for choice, words in ((yes, "the same money, moved."), (no, "not a transfer.")):
            second.get_by_role("button", name=choice).click()
            # What the API read again is right, whatever became of the response.
            expect(second).to_contain_text(words)
            expect(second.get_by_role("status")).to_have_text("Answer saved.")
            expect(second.get_by_role("alert")).to_have_count(0)
            pressed = second.get_by_role("button", name=choice)
            expect(pressed).to_have_attribute("aria-pressed", "true")
            expect(pressed).to_be_focused()
        page.unroute("**/api/private/v1/transfers/**")

        # The questions for one answer can arrive while the next one is saved.
        page.route("**/api/private/v1/transfers/**", held.append)
        page.route("**/api/private/v1/review", held.append)
        button.click()
        take(page, held).continue_()
        early = take(page, held)
        expect(first.get_by_role("status")).to_have_text("Answer saved.")
        first.get_by_role("button", name="Take back").click()
        put = take(page, held)
        expect(first).to_contain_text("You said this is the same money, moved.")
        with page.expect_response("**/api/private/v1/review") as answered:
            early.continue_()
        answered.value.finished()
        put.continue_()
        expect(first.get_by_role("status")).to_have_text("Answer taken back.")
        expect(first).to_contain_text("Until you answer")
        take(page, held).continue_()
        page.unroute("**/api/private/v1/transfers/**")
        page.unroute("**/api/private/v1/review")

        # The questions can't be read after a saved answer. Focus moves to "Try again".
        page.route("**/api/private/v1/review", lambda route: route.abort())
        button.focus()
        page.keyboard.press("Enter")
        again = main.get_by_role("button", name="Try again: Questions to review")
        expect(again).to_be_focused()
        page.unroute("**/api/private/v1/review")
        again.click()
        expect(first).to_contain_text("You said this is the same money, moved.")
        with page.expect_response("**/api/private/v1/review"):
            first.get_by_role("button", name="Take back").click()
        expect(first.get_by_role("status")).to_have_text("Answer taken back.")

        # Without a connection the questions stay, and so does the reason.
        page.route("**/api/private/**", lambda route: route.abort())
        first.get_by_role("button", name=yes).click()
        expect(first.get_by_role("alert")).to_contain_text("could not confirm")
        page.wait_for_timeout(500)
        expect(first.get_by_role("alert")).to_be_visible()
        expect(first.get_by_role("button", name=yes)).to_be_focused()
        page.unroute("**/api/private/**")
        second.get_by_role("button", name=no).click()
        expect(second.get_by_role("alert")).to_have_count(0)
        expect(second.get_by_role("status")).to_have_text("Answer saved.")
        expect(second).to_contain_text("You said this is not a transfer.")
        assert page.evaluate("window.sameDocument")

        # Reopen the same queue from the list, without a link or navigation.
        page.goto(url + "/transactions")
        expect(queue).to_have_count(0)
        main.get_by_role("button", name="Needs review").press("Enter")
        expect(pairs).to_have_count(1)
        rows = main.locator("[data-transaction-id]")
        expect(rows).to_have_count(5)
        sent = main.get_by_role("row").filter(has_text="Sent")
        expect(sent).to_contain_text("Own transfer")
        received = main.get_by_role("row").filter(has_text="Received in")
        expect(received).to_contain_text("Money in +$40.00")
        merged = main.get_by_role("row").filter(has_text="Moved $40.00")
        detail = page.get_by_role("dialog")

        def open_side(merchant: str, partner: str) -> None:
            # Both rows have the same date. Either id can sort first.
            button = main.get_by_role("button", name=merchant, exact=True)
            if button.count():
                button.click()
            else:
                main.get_by_role("button", name=partner, exact=True).click()
                detail.get_by_role("button", name="See the other side").click()
            expect(detail.get_by_role("heading", level=2)).to_have_text(merchant)

        # Its first response is lost. The answer is sent again for what else changed.
        page.route("**/api/private/v1/transfers/**", held.append)
        first.get_by_role("button", name=yes).click()
        lost = take(page, held)
        lost.fetch()
        lost.abort()
        take(page, held).continue_()
        expect(merged).to_contain_text("Synthetic manual 701 to Synthetic manual 702")
        page.unroute("**/api/private/v1/transfers/**")
        expect(queue).to_contain_text("Needs review · 0")

        # An answer in the list replaces one that failed in the details.
        page.route("**/api/private/v1/transfers/**", lambda route: route.abort())
        open_side("Received in", "Sent")
        detail.get_by_role("button", name=no).click()
        expect(detail.get_by_role("alert")).to_contain_text("could not confirm")
        page.keyboard.press("Escape")
        unsaved = main.get_by_text("may not have been saved")
        expect(unsaved).to_have_count(1)
        page.unroute("**/api/private/v1/transfers/**")
        first.get_by_role("button", name=yes).click()
        expect(unsaved).to_have_count(0)

        # A category rules a pair out and brings it back. The list above follows.
        first.get_by_role("button", name="Take back").click()
        expect(first).to_contain_text("Until you answer")
        main.get_by_role("button", name="Received in", exact=True).click()
        for category, listed in (("Groceries", 0), ("Use original (Income)", 1)):
            detail.get_by_label("Your category").select_option(label=category)
            detail.get_by_role("button", name="Save category").click()
            expect(
                detail.get_by_role("status").filter(has_text=" moved to ")
            ).to_be_visible()
            expect(pairs.filter(has_text="Until you answer")).to_have_count(listed)
        page.keyboard.press("Escape")
        first.get_by_role("button", name=yes).click()
        expect(merged).to_contain_text("Synthetic manual 701 to Synthetic manual 702")

        # A match that nobody answered can be rejected from the details, and back.
        bill = (
            main.get_by_role("row")
            .filter(has_text="Moved $20.00")
            .get_by_role("button")
        )
        open_side("Card bill", "Synthetic shop")
        expect(detail).to_contain_text("Matched automatically")
        expect(detail.get_by_role("button", name=yes)).to_have_count(0)
        assert fits(page)
        detail.get_by_role("button", name=no).click()
        expect(detail).to_contain_text("You said this is not a transfer.")
        # So its card may not be linked, and nothing counts without an answer.
        expect(detail).to_contain_text("This card isn’t linked")
        expect(detail.get_by_role("button", name=no)).to_be_focused()
        detail.get_by_role("button", name="Take back").click()
        expect(detail).to_contain_text("Matched automatically")
        page.keyboard.press("Escape")
        expect(bill).to_be_focused()
        # A category parts the two, and the other side says so without a reload.
        for category, matched in (
            ("Groceries", 0),
            ("Use original (Card payment)", 1),
        ):
            open_side("Card bill", "Synthetic shop")
            detail.get_by_label("Your category").select_option(label=category)
            detail.get_by_role("button", name="Save category").click()
            expect(
                detail.get_by_role("status").filter(has_text=" moved to ")
            ).to_be_visible()
            page.keyboard.press("Escape")
            open_side("Synthetic shop", "Card bill")
            expect(detail).to_contain_text("Your category")
            expect(detail.get_by_text("Matched automatically")).to_have_count(matched)
            page.keyboard.press("Escape")

        # A pair that was rejected is on no list, but its details still have it.
        main.get_by_role("button", name="Received again", exact=True).click()
        expect(detail).to_contain_text("You said this is not a transfer.")
        # Two answers for one transaction go back to review, and no longer count.
        detail.get_by_role("button", name=yes).click()
        expect(detail).to_contain_text("Two answers claim the same transaction")
        page.keyboard.press("Escape")
        expect(pairs).to_have_count(2)
        expect(first).to_contain_text("Two answers claim the same transaction")
        expect(second).to_contain_text("Two answers claim the same transaction")
        first.get_by_role("button", name=no).click()
        expect(first).to_contain_text("You said this is not a transfer.")
        expect(received).to_contain_text("Money in +$40.00")
        assert fits(page)

        # Two pairs of one transaction can be answered without waiting.
        open_side("Sent", "Received again")
        held.clear()
        page.route("**/api/private/v1/transfers/**", held.append)
        for source in ("Received in", "Received again"):
            pair = detail.get_by_role("group").filter(has_text=source)
            pair.get_by_role("button", name="Take back").click()
            expect(pair.get_by_role("status")).to_have_text("Saving your answer…")
        page.unroute("**/api/private/v1/transfers/**", held.append)
        for source in ("Received in", "Received again"):
            pair = detail.get_by_role("group").filter(has_text=source)
            expect(pair.get_by_role("status")).to_have_text("Answer taken back.")
            expect(pair).to_contain_text("Until you answer")
        page.keyboard.press("Escape")

        # After one side changes, the answer no longer holds and can only go.
        first.get_by_role("button", name=yes).click()
        expect(merged).to_contain_text("Synthetic manual 701 to Synthetic manual 702")
        with admin.begin() as conn:
            conn.execute(
                text("UPDATE transactions SET amount = 41 WHERE merchant = :name"),
                {"name": "Received in"},
            )
        page.reload()
        main.get_by_role("button", name="Received in", exact=True).click()
        expect(detail).to_contain_text("One side changed after you answered")
        expect(detail.get_by_role("button", name=yes)).to_have_count(0)
        expect(detail.get_by_role("button", name=no)).to_have_count(0)
        pair = detail.get_by_role("group").filter(has_text="With")
        pair.get_by_role("button", name="Take back").click()
        expect(pair.get_by_role("status")).to_have_text("Answer taken back.")
        expect(pair).to_be_focused()
        assert page.url == url + "/transactions"
        browser.close()


def test_private_alerts(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, issuer = auth
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        with admin.begin() as conn:
            break_bank(conn, FIRST, datetime(2026, 3, 1, tzinfo=UTC))
        browser = playwright.chromium.launch()
        page = browser.new_page()
        page.goto(url + "/overview")
        sign_in(page, next(iter(USERS)))
        tile = page.get_by_role("region", name="Alerts", exact=True)
        view_all = page.get_by_role("main").get_by_text("View all alerts")
        fix = page.get_by_role("link", name="Reconnect Synthetic Bank")
        expect(fix).to_have_attribute("href", "/overview#accounts")
        view_all.click()
        bank = tile.get_by_role("link", name="Synthetic Bank needs a new sign-in")
        expect(bank).to_have_attribute("href", "/overview#accounts")
        with page.expect_response("**/api/private/v1/alerts/read") as saved:
            tile.get_by_role("button", name="Mark as read").click()
        assert saved.value.ok
        read = tile.get_by_role("button", name="Read", exact=True)
        expect(read).to_be_visible()
        # Reading it does not reconnect the bank.
        expect(fix).to_be_visible()
        page.reload()
        expect(fix).to_be_visible()
        view_all.click()
        expect(read).to_be_visible()
        tile.get_by_role("button", name="Restore alerts").click()
        expect(tile.get_by_role("button", name="Mark as read")).to_be_visible()
        for link in (bank, fix):
            if link is fix:
                page.goto(url + "/overview")
            link.press("Enter")
            expect(page).to_have_url(url + "/overview#accounts")
            expect(
                page.get_by_role("heading", name="Synthetic Bank", exact=True)
            ).to_be_focused()
        page.goto(url + "/overview")
        view_all.click()
        expect(read).to_be_visible()
        browser.close()


def test_private_recurring(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, issuer = auth
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        with admin.begin() as conn:
            subscribe(conn, FIRST)
        browser = playwright.chromium.launch()
        page = browser.new_page()
        page.goto(url + "/sign-in")
        sign_in(page, next(iter(USERS)))
        page.goto(url + "/transactions")
        page.get_by_role("button", name="Recurring", exact=True).press("Enter")
        rows = page.locator("[data-transaction-id]")
        expect(rows).to_have_count(3)
        expect(rows.filter(has_text="Streamly")).to_have_count(3)
        # A ticked payment that is no longer recurring leaves the list and the count.
        page.get_by_role("button", name="More", exact=True).click()
        page.get_by_role("button", name="Select multiple").click()
        bar = page.get_by_role("group", name="Selected transactions")
        for tick in page.get_by_role("checkbox").all()[:2]:
            tick.check()
        expect(bar).to_contain_text("2 selected")
        rows.first.click()
        detail = page.get_by_role("dialog")
        detail.get_by_label("Your category").select_option(label="Transfer")
        detail.get_by_role("button", name="Save category").click()
        expect(
            detail.get_by_role("status").filter(has_text=" moved to ")
        ).to_be_visible()
        page.keyboard.press("Escape")
        expect(rows).to_have_count(0)
        expect(bar).to_contain_text("0 selected")
        bar.get_by_role("button", name="Cancel").click()
        with admin.begin() as conn:
            conn.exec_driver_sql("DELETE FROM category_overrides")
        page.reload()
        page.get_by_role("button", name="Recurring", exact=True).press("Enter")
        expect(rows).to_have_count(3)
        page.get_by_role("searchbox").fill("unrelated")
        expect(page.get_by_text("No matching recurring payments")).to_be_visible()
        expect(page).to_have_url(url + "/transactions")
        page.goto(url + "/trends")
        page.get_by_role("button", name="Forecast", exact=True).click()
        tile = page.get_by_role("region", name="Forecast", exact=True)
        tile.get_by_role("button", name=re.compile("Streamly")).first.click()
        tile.get_by_role("link", name="Open Streamly").click()
        expect(page).to_have_url(url + "/overview/recurring")
        row = page.get_by_role("button", name=re.compile("^Streamly"))
        expect(row).to_be_focused()
        expect(row).to_have_attribute("aria-expanded", "true")
        page.get_by_role("button", name="Not recurring").click()
        undo = page.get_by_role("button", name="Bring back Streamly")
        expect(undo).to_be_focused()
        page.reload()
        expect(undo).to_be_visible()
        expect(row).to_have_count(0)
        undo.press("Enter")
        expect(row).to_be_focused()
        page.reload()
        expect(row).to_be_visible()
        browser.close()
