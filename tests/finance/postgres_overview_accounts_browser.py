"""Overview from one balance to a full year, and the accounts that open over it."""

import os
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import pytest
from financial_core.ledger import Category
from playwright.sync_api import Browser, Locator, Page, expect, sync_playwright
from postgres import add_account, admin  # noqa: F401
from postgres_ledger import record
from postgres_sign_in_browser import (  # noqa: F401
    USERS,
    PretendAuth,
    assert_fits,
    auth,
    running,
    sign_in,
)
from sqlalchemy import Connection, Engine, text

from database.balances import record_balance

OWNER = UUID(int=11)
EVERYDAY, SAVINGS, CARD, BROKERAGE, RESERVE, OLD_CARD = (
    UUID(int=n) for n in range(901, 907)
)


def today() -> date:
    return datetime.now(UTC).date()


def before(days: int) -> date:
    return today() - timedelta(days=days)


def add(
    conn: Connection, account: UUID, name: str, kind: str, *balances: tuple[date, str]
) -> None:
    add_account(conn, OWNER, account.int, name=name, kind=kind)
    for day, amount in balances:
        record_balance(conn, OWNER, account, "USD", Decimal(amount), day)


def buy(conn: Connection, account: UUID, count: int, every: int) -> None:
    """Groceries on earlier days, the latest first, and pay in each month."""
    for n in range(count):
        record(
            conn,
            OWNER,
            f"buy-{n}",
            "-40.25",
            account_id=account,
            posted_on=before(n * every),
            merchant=f"Synthetic market {n}",
            provider_category=Category.GROCERIES,
        )
    for month in range(count * every // 30 + 1):
        record(
            conn,
            OWNER,
            f"pay-{month}",
            "3000",
            account_id=account,
            posted_on=before(month * 30),
            merchant="Synthetic employer",
            provider_category=Category.INCOME,
        )


def new(conn: Connection) -> None:
    add(conn, EVERYDAY, "Everyday checking", "checking", (today(), "4850.50"))
    add(conn, CARD, "Rewards card", "credit_card")
    buy(conn, EVERYDAY, 2, 1)


def growing(conn: Connection) -> None:
    days = [3, 2, 1, 0]
    for account, name, kind, amounts in (
        (EVERYDAY, "Everyday checking", "checking", "6700 6750 6800.50 6850.50"),
        (BROKERAGE, "Brokerage", "investment", "13900 13950 13980 14000"),
        (CARD, "Rewards card", "credit_card", "400 400 430 430"),
        # Not read since yesterday.
        (SAVINGS, "Savings", "savings", "4000 4000 4000"),
    ):
        entries = zip(days, amounts.split(), strict=False)
        add(conn, account, name, kind, *((before(d), a) for d, a in entries))
    add(conn, OLD_CARD, "Old travel card", "credit_card", (before(20), "75"))
    conn.execute(
        text("UPDATE accounts SET archived_at = now() WHERE id = :id"),
        {"id": OLD_CARD},
    )
    buy(conn, EVERYDAY, 30, 4)


def established(conn: Connection) -> None:
    ends = [today()]
    while len(ends) < 14:
        ends.append(ends[-1].replace(day=1) - timedelta(days=1))
    for account, name, kind, amount, step in (
        (EVERYDAY, "Everyday checking", "checking", "4850.50", 60),
        (SAVINGS, "Savings", "savings", "10000", 250),
        (RESERVE, "Rainy day", "savings", "2000", 0),
        (BROKERAGE, "Brokerage", "investment", "20000", 400),
        (CARD, "Rewards card", "credit_card", "430", 0),
    ):
        entries = [(day, str(Decimal(amount) - n * step)) for n, day in enumerate(ends)]
        add(conn, account, name, kind, *entries)
    buy(conn, EVERYDAY, 60, 6)


def joined(conn: Connection) -> None:
    """The same, with an account that came in the middle of the year."""
    established(conn)
    conn.execute(
        text(
            "DELETE FROM balance_observations "
            "WHERE account_id = :id AND as_of < current_date - 100"
        ),
        {"id": SAVINGS},
    )


def abroad(conn: Connection) -> None:
    """The latest purchase is in a currency that the month cannot count."""
    add(conn, EVERYDAY, "Everyday checking", "checking", (today(), "4850.50"))
    add_account(conn, OWNER, SAVINGS.int, name="Travel money", currency="EUR")
    buy(conn, EVERYDAY, 1, 1)
    record(
        conn,
        OWNER,
        "abroad",
        "-9.50",
        account_id=SAVINGS,
        currency="EUR",
        posted_on=today(),
        merchant="Synthetic bakery",
    )


def ended_early(conn: Connection) -> None:
    """The file of the latest month stops before its last week."""
    add(conn, EVERYDAY, "Everyday checking", "checking")
    last = today().replace(day=1) - timedelta(days=1)
    earlier = last.replace(day=1) - timedelta(days=1)
    for day in (
        earlier.replace(day=2),
        earlier,
        last.replace(day=2),
        last.replace(day=10),
    ):
        for name, amount in (("pay", "3000"), ("buy", "-40.25")):
            record(
                conn,
                OWNER,
                f"{name}-{day}",
                amount,
                account_id=EVERYDAY,
                posted_on=day,
                merchant=f"Synthetic {name}",
                provider_category=(
                    Category.INCOME if name == "pay" else Category.GROCERIES
                ),
            )


STAGES = {"new": new, "growing": growing, "established": established, "joined": joined}
TOTALS = {
    "new": "$4,850.50",
    "growing": "$24,420.50",
    "established": "$36,420.50",
    "joined": "$36,420.50",
}
ROWS = {
    "new": ["Everyday checking", "Rewards card"],
    "growing": ["Everyday checking", "Savings", "Brokerage", "Rewards card"],
    "established": [
        "Everyday checking",
        "Savings",
        "Rainy day",
        "Brokerage",
        "Rewards card",
    ],
}
ROWS["joined"] = ROWS["established"]


@contextmanager
def owner_with(
    admin: Engine,  # noqa: F811
    issuer: str,
    monkeypatch: pytest.MonkeyPatch,
    fill: Callable[[Connection], None],
) -> Iterator[tuple[Browser, str]]:
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        with admin.begin() as conn:
            for table in ("transactions", "balance_observations", "accounts"):
                conn.execute(
                    text(f"DELETE FROM {table} WHERE owner_id = :owner"),
                    {"owner": OWNER},
                )
            fill(conn)
        browser = playwright.chromium.launch()
        yield browser, url
        browser.close()


def shot(page: Page, name: str) -> None:
    if folder := os.environ.get("SCREENSHOTS"):
        page.wait_for_timeout(700)
        page.screenshot(path=f"{folder}/{name}.png", full_page=True)


def open_overview(
    browser: Browser, url: str, width: int, path: str = "/overview"
) -> Page:
    page = browser.new_page(viewport={"width": width, "height": 800})
    page.goto(url + "/sign-in")
    sign_in(page, next(iter(USERS)))
    page.goto(url + path, wait_until="networkidle")
    return page


def sheet_of(page: Page, name: str) -> Locator:
    return page.get_by_role("dialog", name=name, exact=True)


def rows_of(page: Page) -> Locator:
    tile = page.get_by_role("region", name="Accounts", exact=True)
    return tile.get_by_role("listitem").get_by_role("link")


def sum_of(rows: Locator) -> Decimal:
    """What the rows on screen come to, with what is owed taken away."""
    total = Decimal(0)
    for words in rows.all_inner_texts():
        if amount := re.search(r"\$([\d,]+\.\d\d)", words):
            value = Decimal(amount[1].replace(",", ""))
            total += -value if "Owed" in words else value
    return total


def test_browser_overview_other_currency(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The month says what it leaves out, also while a purchase from there shows."""
    with owner_with(admin, auth[1], monkeypatch, abroad) as (browser, url):
        main = open_overview(browser, url, 1280).get_by_role("main")
        activity = main.get_by_role("region", name="Recent activity")
        expect(activity).to_contain_text("Synthetic bakery")
        expect(activity).not_to_contain_text("Everyday checking only")
        month = main.get_by_role("region", name=re.compile(" so far$"))
        expect(month).to_contain_text("Everyday checking only")


def test_browser_overview_month_that_ends_early(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """What was kept is left open while the rest of a finished month is missing."""
    with owner_with(admin, auth[1], monkeypatch, ended_early) as (browser, url):
        main = open_overview(browser, url, 360).get_by_role("main")
        last = today().replace(day=1) - timedelta(days=1)
        month = main.get_by_role("region", name=re.compile(f"^{last:%B %Y}"))
        expect(month).to_contain_text("$80.50")
        expect(month).to_contain_text("Income$6,000.00")
        expect(month).to_contain_text("KeptUnavailable")
        shot(main.page, "ended-early")


@pytest.mark.parametrize("stage", STAGES)
def test_browser_overview_stages(
    stage: str,
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One known balance, a few days, a year, and an account that came later."""
    with owner_with(admin, auth[1], monkeypatch, STAGES[stage]) as (browser, url):
        for width in (360, 1280):
            page = open_overview(browser, url, width)
            main = page.get_by_role("main")
            scene = main.get_by_role("region", name="Balances").locator(".scene")
            expect(scene).to_contain_text(TOTALS[stage])
            expect(scene).to_contain_text("Updated today")
            rows = rows_of(page)
            expect(rows).to_have_count(len(ROWS[stage]))
            for row, name in zip(rows.all(), ROWS[stage], strict=True):
                expect(row).to_contain_text(name)
            assert f"${sum_of(rows):,}" == TOTALS[stage]
            expect(main.get_by_text("Stale")).to_have_count(0)
            expect(
                main.get_by_role("heading", name=re.compile(" so far$"))
            ).to_be_visible()
            expect(main.get_by_role("list", name="Recent activity")).to_contain_text(
                "Synthetic market 0"
            )
            chart = scene.get_by_role("slider")
            period = main.get_by_role("group", name="Period", exact=True)
            if stage == "new":
                expect(scene.get_by_role("heading")).to_have_text("Known balance")
                expect(scene).to_contain_text("1 of 2 accounts included")
                expect(scene.locator("summary")).to_have_text(
                    "Rewards card unavailable"
                )
                expect(rows.last).to_contain_text("Balance unknown")
                expect(main).not_to_contain_text("$0.00")
                expect(main).to_contain_text("Everyday checking only")
            if stage == "growing":
                expect(scene.get_by_role("heading")).to_have_text("Net worth")
                expect(scene).to_contain_text("4 accounts")
                expect(scene).to_contain_text("Tracking balances since")
                expect(rows.nth(1)).to_contain_text("As of ")
                expect(main).not_to_contain_text("Old travel card")
            if stage in ("new", "growing"):
                expect(chart).to_have_count(0)
                expect(period).to_have_count(0)
                expect(scene.locator("strong")).to_have_count(0)
            else:
                expect(chart).to_have_attribute("aria-label", "Net worth by month")
                expect(chart).to_have_attribute("aria-valuemax", "12")
                expect(period.get_by_role("button")).to_have_count(3)
                change = scene.locator("[data-part=change] strong")
                line = scene.locator("[data-part=line]").get_attribute("d")
                assert line
                if stage == "established":
                    expect(change).to_have_text(re.compile(r"^\+\$[\d,.]+ \(\+"))
                    assert line.count("M") == 1
                else:
                    # The savings of another month are not money that was earned.
                    assert line.count("M") == 2
                    said = change.inner_text()
                    assert Decimal(re.sub(r"[^\d.].*", "", said[2:])) < 5000
                # The choice stays in place while the whole year is read again.
                page.evaluate(
                    """() => {
                        const gone = () => !document.querySelector(
                            '[role=group][aria-label=Period]');
                        window.lost = false;
                        new MutationObserver(() => { window.lost ||= gone(); })
                            .observe(document.body, {childList: true, subtree: true});
                    }"""
                )
                for button in (period.get_by_role("button").nth(n) for n in (0, 2)):
                    button.press("Enter")
                    expect(button).to_have_attribute("aria-pressed", "true")
                    expect(
                        period.locator(".motion-safe\\:animate-pulse")
                    ).to_have_count(0)
                    expect(button).to_be_focused()
                assert not page.evaluate("window.lost")
            assert_fits(page, stage)
            shot(page, f"{stage}-{width}")
            page.close()


@pytest.mark.parametrize("width", [360, 1280])
def test_browser_accounts_sheet(
    width: int,
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Managing, restoring and adding an account without leaving Overview."""
    with owner_with(admin, auth[1], monkeypatch, growing) as (browser, url):
        page = open_overview(browser, url, width)
        main = page.get_by_role("main")
        scene = main.get_by_role("region", name="Balances").locator(".scene")
        rows = rows_of(page)
        manage = main.get_by_role("link", name="Manage banks & accounts")
        sheet = sheet_of(page, "Manage accounts")
        adding = sheet_of(page, "Add account")

        # It opens over the page, takes the focus and gives it back.
        manage.scroll_into_view_if_needed()
        place = page.evaluate("scrollY")
        manage.press("Enter")
        expect(sheet.get_by_role("heading", name="Manage accounts")).to_be_focused()
        assert page.url == url + "/overview#accounts"
        # Tab goes round in it, both ways.
        first = sheet.get_by_role("button", name="Add account")
        last = sheet.get_by_role("button", name="Archived accounts")
        expect(last).to_be_visible()
        page.keyboard.press("Shift+Tab")
        expect(last).to_be_focused()
        page.keyboard.press("Tab")
        expect(first).to_be_focused()
        page.keyboard.press("Shift+Tab")
        expect(last).to_be_focused()
        page.keyboard.press("Tab")
        for _ in range(40):
            page.keyboard.press("Tab")
            assert page.evaluate("!!document.activeElement.closest('[role=dialog]')")
        # Plaid's window lies over the sheet, outside it, and can be reached.
        page.evaluate(
            """() => {
              const frame = document.createElement("iframe");
              frame.title = "Bank window";
              frame.srcdoc = "<button>Continue</button>";
              frame.style.cssText = "position:fixed;inset:0;z-index:9999";
              document.body.append(frame);
            }"""
        )
        expect(
            page.frame_locator("iframe[title='Bank window']").get_by_role("button")
        ).to_be_visible()
        last.focus()
        page.keyboard.press("Tab")
        expect(last).not_to_be_focused()
        expect(first).not_to_be_focused()
        page.evaluate(
            "document.querySelector('iframe[title=\"Bank window\"]').remove()"
        )
        first.focus()
        page.keyboard.press("Escape")
        expect(sheet).to_have_count(0)
        expect(manage).to_be_focused()
        assert page.url == url + "/overview"
        assert page.evaluate("scrollY") == place

        # An archived account is folded away here, and nowhere else.
        manage.click()
        archived = sheet.get_by_role("region", name="Archived accounts")
        expect(sheet.get_by_role("article")).to_have_count(4)
        archived.get_by_role("button", name="Archived accounts").click()
        old = archived.get_by_role("article", name="Old travel card")
        expect(old).to_contain_text("does not count in your totals")
        shot(page, f"archived-{width}")
        old.get_by_role("button", name="Restore").click()
        expect(sheet.get_by_text(re.compile("is back"))).to_be_visible()
        expect(archived).to_have_count(0)
        sheet.get_by_role("button", name="Close").click()
        expect(rows).to_have_count(5)
        expect(scene).to_contain_text("$24,345.50")
        assert sum_of(rows) == Decimal("24345.50")
        manage.click()
        card = sheet.get_by_role("article", name="Old travel card")
        card.get_by_role("button", name="Archive").click()
        card.get_by_role(
            "button", name=re.compile("^(Confirm|Yes|Archive)")
        ).last.click()
        expect(archived).to_be_visible()

        # What is typed for one account is not lost while another one is added.
        cash = sheet.get_by_role("article", name="Everyday checking")
        cash.get_by_role("button", name="History").click()
        cash.get_by_role("button", name="Add nickname").click()
        field = cash.get_by_role("textbox", name="Nickname")
        field.fill("x" * 101)
        cash.get_by_role("button", name="Save nickname").click()
        expect(cash.get_by_role("alert")).to_contain_text("100 characters")
        cash.get_by_role("button", name="Cancel").click()
        cash.get_by_role("button", name="Add nickname").click()
        expect(field).to_have_value("")
        field.fill("  Daily spending  ")
        page.route("**/nickname", lambda route: route.abort())
        cash.get_by_role("button", name="Save nickname").click()
        expect(cash.get_by_role("alert")).to_be_visible()
        expect(field).to_have_value("  Daily spending  ")
        page.unroute("**/nickname")
        cash.get_by_role("button", name="Save nickname").click()
        renamed = sheet.get_by_role("article", name="Daily spending")
        renamed.get_by_role("button", name="Edit nickname").click()
        expect(renamed).to_contain_text("Original name: Everyday checking")
        renamed.get_by_role("button", name="Remove nickname").click()
        expect(cash).to_contain_text("Nickname removed.")
        cash.get_by_role("button", name="Update balance").click()
        amount = cash.get_by_label(re.compile("^Amount|^Balance")).first
        amount.fill("5200")
        sheet.get_by_role("button", name="Add account").click()
        adding.get_by_role("button", name="Manage accounts").click()
        expect(amount).to_have_value("5200")
        page.go_back()
        expect(sheet).to_have_count(0)
        expect(rows).to_have_count(4)
        expect(scene).to_contain_text("$24,420.50")

        # One press leads to the three ways, and leaving one of them asks again.
        opener = main.get_by_role("button", name="Add account")
        opener.click()
        expect(adding.get_by_role("heading", name="Add account")).to_be_focused()
        ways = adding.get_by_role("button", name=re.compile("^(Connect|Upload|Enter)"))
        expect(ways).to_have_count(3)
        for way, name in zip(
            ways.all(),
            ("Connect a bank", "Upload a file", "Enter by hand"),
            strict=True,
        ):
            expect(way).to_contain_text(name)
        assert_fits(page, "ways")
        ways.last.click()
        adding.get_by_role("button", name="All ways to add").click()
        ways.last.click()
        form = adding.get_by_role("region", name="Enter by hand")
        save = form.get_by_role("button", name="Save account")
        save.click()
        expect(form.get_by_label("Account name")).to_be_focused()
        form.get_by_label("Account name").fill("Wallet")
        form.get_by_label("Type").select_option("cash")
        form.get_by_label("Amount").fill("250")
        assert_fits(page, "form")
        shot(page, f"by-hand-{width}")
        save.click()
        expect(rows).to_have_count(5)
        expect(scene).to_contain_text("$24,670.50")
        shot(page, f"added-{width}")
        page.keyboard.press("Escape")
        expect(page.get_by_role("dialog")).to_have_count(0)
        page.reload(wait_until="networkidle")
        expect(rows).to_have_count(5)

        # The old address, with the keyboard and with the browser's own Back.
        page.goto(url + "/accounts", wait_until="networkidle")
        assert page.url == url + "/overview#accounts"
        expect(sheet).to_be_visible()
        sheet.get_by_role("button", name="Close").click()
        assert page.url == url + "/overview"
        page.goto(url + "/overview#add-account", wait_until="networkidle")
        expect(adding).to_be_visible()
        page.keyboard.press("Escape")

        # A row leads to its own transactions, which no address names, and back.
        checking = rows.filter(has_text="Everyday checking")
        checking.click()
        page.wait_for_url(url + "/transactions")
        expect(main).to_contain_text("Everyday checking")
        page.go_back()
        expect(checking).to_be_focused()
        rows.filter(has_text="Brokerage").click()
        page.wait_for_url(url + "/investments")
        expect(main.get_by_role("region", name="Brokerage")).to_be_visible()
        page.go_back()
        expect(rows.filter(has_text="Brokerage")).to_be_focused()


def test_browser_zero_is_a_balance(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def nothing_left(conn: Connection) -> None:
        add(conn, EVERYDAY, "Everyday checking", "checking", (today(), "0"))

    with owner_with(admin, auth[1], monkeypatch, nothing_left) as (browser, url):
        page = open_overview(browser, url, 360)
        main = page.get_by_role("main")
        expect(main.get_by_role("region", name="Balances")).to_contain_text("$0.00")
        expect(rows_of(page)).to_contain_text("$0.00")
        expect(main).not_to_contain_text("Unavailable")
        # Nothing was bought, which is no zero and no failure. A file can fill it.
        activity = main.get_by_role("region", name="Recent activity", exact=True)
        expect(activity).to_contain_text("New payments and deposits will appear here")
        activity.get_by_role("link", name="Import transactions").click()
        page.wait_for_url(url + "/transactions/import")
        expect(page.get_by_role("heading", level=1)).to_be_visible()
        page.go_back()

        # What the sheet finds out later is not kept from the page behind it.
        with admin.begin() as conn:
            record_balance(conn, OWNER, EVERYDAY, "USD", Decimal("12"), today())
        page.get_by_role("link", name="Manage banks & accounts").click()
        expect(sheet_of(page, "Manage accounts")).to_contain_text("$12.00")
        page.keyboard.press("Escape")
        expect(rows_of(page)).to_contain_text("$12.00")
        expect(main.get_by_role("region", name="Balances")).to_contain_text("$12.00")
