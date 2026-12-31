"""The first visit to Overview, in a real browser against a real API and database.

It starts without an account and follows each way to add one: a pretend bank whose
balances arrive one after the other, a file without a balance, and an entry by hand.
Every name, amount and bank is made up.
"""

import os
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

import pytest
from playwright.sync_api import Browser, Locator, Page, Route, expect, sync_playwright
from postgres import admin  # noqa: F401
from postgres_banks_browser import (  # noqa: F401
    BANK,
    CDN,
    LIST,
    PRETEND_LINK,
    banks,
    running,
    sheet_of,
)
from postgres_import_browser import check, match_columns, upload
from postgres_linking import (  # noqa: F401
    CARD,
    CHECKING,
    FakePlaid,
    bank,
    deliver,
    keys,
    make_due,
    plaid,
)
from postgres_sign_in_browser import (  # noqa: F401
    USERS,
    PretendAuth,
    assert_fits,
    auth,
    sign_in,
    sign_out,
)
from sqlalchemy import Engine

FIRST, SECOND = USERS
WAYS = ["Connect a bank", "Upload a file", "Enter by hand"]
SKIPPED = "Your balances and activity will appear here"
SOON = 15_000


@contextmanager
def new_owner(
    admin: Engine,  # noqa: F811
    issuer: str,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[tuple[Browser, str]]:
    """Two owners who have nothing yet."""
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        with admin.begin() as conn:
            for table in ("transactions", "balance_observations", "accounts"):
                conn.exec_driver_sql(f"DELETE FROM {table}")
        browser = playwright.chromium.launch()
        yield browser, url
        browser.close()


def arrive(browser: Browser, url: str, width: int = 1280, who: str = FIRST) -> Page:
    page = browser.new_page(viewport={"width": width, "height": 800})
    page.goto(url + "/sign-in")
    sign_in(page, who)
    page.goto(url + "/overview")
    return page


def shot(page: Page, name: str) -> None:
    """Check that everything fits, and with SCREENSHOTS set keep how it looks."""
    assert_fits(page, name)
    if not (folder := os.environ.get("SCREENSHOTS")):
        return
    root = "document.documentElement.style.fontSize"
    for end, text, scheme in (("", "", "light"), ("-large", "200%", "dark")):
        page.emulate_media(color_scheme="dark" if scheme == "dark" else "light")
        page.evaluate(f"{root} = '{text}'")
        page.wait_for_timeout(700)
        page.screenshot(path=f"{folder}/{name}{end}.png", full_page=True)
    page.emulate_media(color_scheme="light")
    page.evaluate(f"{root} = ''")


def rows_of(page: Page) -> Locator:
    tile = page.get_by_role("region", name="Accounts", exact=True)
    return tile.get_by_role("listitem").get_by_role("link")


def way(page: Page, name: str) -> Locator:
    return page.get_by_role("main").get_by_role("button", name=name, exact=True)


@pytest.mark.parametrize("width", [360, 1280])
def test_browser_first_visit(
    width: int,
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    banks: None,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The welcome, leaving it for later, and what never looks like a first visit."""
    with new_owner(admin, auth[1], monkeypatch) as (browser, url):
        page = arrive(browser, url, width)
        main = page.get_by_role("main")
        welcome = main.get_by_role("heading", name="Welcome to aadaa")
        sheet = sheet_of(page)
        expect(welcome).to_be_visible()
        expect(main.get_by_role("listitem").get_by_role("button")).to_have_count(3)
        for name in WAYS:
            expect(way(page, name)).to_be_visible()
        expect(main).to_contain_text("aadaa can’t move your money")
        expect(main).not_to_contain_text("$")
        shot(page, f"welcome-{width}")

        # Nobody is new before their banks are known, and not when that fails.
        held: list[Route] = []
        page.route(LIST, held.append, times=1)
        page.reload()
        with page.expect_request(LIST):
            pass
        page.wait_for_timeout(300)
        expect(welcome).to_have_count(0)
        expect(main).to_contain_text("Loading net worth")
        held[0].abort()
        expect(main).to_contain_text("No active accounts")
        expect(main.get_by_role("button", name="Add account")).to_be_visible()
        page.route("**/api/private/v1/accounts", lambda r: r.abort(), times=1)
        page.reload()
        expect(main.get_by_text("Accounts could not be loaded")).to_be_visible()
        expect(welcome).to_have_count(0)

        # Without the part that knows the banks there is still a way to add an account.
        def without_banks(route: Route) -> None:
            script = route.fetch()
            missing = "Nothing was connected" in script.text()
            route.abort() if missing else route.fulfill(response=script)

        page.route("**/_next/static/**/*.js", without_banks)
        page.reload()
        expect(main.get_by_role("button", name="Add account")).to_be_visible()
        expect(welcome).to_have_count(0)
        page.unroute("**/_next/static/**/*.js")
        page.reload()

        # Each way opens at once, and leaving it changes nothing.
        for name in WAYS:
            way(page, name).click()
            expect(sheet.get_by_role("heading", name=name)).to_be_visible()
            expect(sheet.locator(":focus")).to_have_count(1)
            page.keyboard.press("Escape")
            expect(sheet).to_have_count(0)
            expect(way(page, name)).to_be_focused()
        way(page, WAYS[2]).click()
        sheet.get_by_role("button", name="All ways to add").click()
        expect(sheet.get_by_role("button", name=WAYS[0])).to_be_visible()
        page.keyboard.press("Escape")

        # Later means a quiet page that stays while the rest of the app is used.
        main.get_by_role("button", name="Maybe later").press("Enter")
        expect(welcome).to_have_count(0)
        expect(main).to_contain_text(SKIPPED)
        expect(main.get_by_role("heading", name="Nothing here yet")).to_be_focused()
        shot(page, f"later-{width}")
        page.get_by_role("link", name="Transactions", exact=True).first.click()
        page.wait_for_url(url + "/transactions")
        page.get_by_role("link", name="Overview", exact=True).first.click()
        expect(main).to_contain_text(SKIPPED)
        main.get_by_role("button", name="Add account").click()
        expect(sheet.get_by_role("heading", name="Add account")).to_be_focused()
        page.keyboard.press("Escape")

        # It was that person's choice, not one for whoever signs in next.
        sign_out(page)
        page.goto(url + "/sign-in")
        sign_in(page, SECOND)
        page.goto(url + "/overview")
        expect(welcome).to_be_visible()


@pytest.mark.parametrize("width", [360, 1280])
def test_browser_first_bank(
    width: int,
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    banks: None,  # noqa: F811
    plaid: FakePlaid,  # noqa: F811
    deliver: Callable[[], None],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Connected, waiting, one balance of two, then both. Nothing counts too early."""
    unknown = {"current": None, "available": None, "iso_currency_code": "USD"}
    shapes: list[dict[str, Any]] = [
        CHECKING | {"balances": unknown | {"current": 4850.5}},
        CARD | {"balances": unknown},
    ]
    with new_owner(admin, auth[1], monkeypatch) as (browser, url):
        page = arrive(browser, url, width)
        page.route(
            CDN, lambda r: r.fulfill(body=PRETEND_LINK, content_type="text/javascript")
        )

        def finish_at_bank() -> dict[str, Any]:
            done = plaid.sign_in(*shapes)
            name = {"name": BANK, "institution_id": done.pop("institution_id")}
            return done | {"institution": name}

        page.expose_function("finishAtBank", finish_at_bank)
        main = page.get_by_role("main")
        sheet = sheet_of(page)
        window = page.get_by_role("dialog", name="Pretend Plaid")
        agree = sheet.get_by_role("button", name="I agree")
        rows = rows_of(page)

        # An interruption connects nothing, and the welcome is still there.
        way(page, WAYS[0]).click()
        expect(sheet).to_contain_text("aadaa can only read")
        agree.click()
        window.get_by_role("button", name="Close").click()
        expect(sheet.get_by_role("alert")).to_contain_text("Nothing was connected")
        page.keyboard.press("Escape")
        expect(way(page, WAYS[0])).to_be_focused()

        # A sign-in that is refused while nobody looks leads back to the welcome too.
        held: list[Route] = []
        page.route(
            LIST,
            lambda r: held.append(r) if r.request.method == "POST" else r.fallback(),
        )
        way(page, WAYS[0]).click()
        agree.click()
        window.get_by_role("button", name="Finish").click()
        expect(sheet).to_contain_text("Connecting your bank")
        page.keyboard.press("Escape")
        expect(main).to_contain_text("Finishing your bank connection")
        expect(main).not_to_contain_text("Welcome")
        page.unroute(LIST)
        held[0].fulfill(status=422, json={"detail": "synthetic"})
        expect(main).to_contain_text("Welcome to aadaa")

        way(page, WAYS[0]).click()
        agree.click()
        window.get_by_role("button", name="Finish").click()
        expect(sheet).to_contain_text(f"{BANK} is connected")
        page.keyboard.press("Escape")

        def waiting() -> None:
            expect(main).to_contain_text(f"{BANK} connected")
            expect(main).to_contain_text("Your first balances are on the way")
            expect(rows).to_have_count(2)
            for row in rows.all():
                expect(row).to_contain_text("Updating…")
            expect(main).not_to_contain_text("$")
            expect(main).not_to_contain_text("Net worth")
            expect(main).not_to_contain_text("Welcome")
            expect(main.get_by_role("slider")).to_have_count(0)

        waiting()
        expect(page.get_by_role("status").first).to_contain_text("on the way")
        shot(page, f"waiting-{width}")
        # Leaving and coming back finds the same. Someone else sees nothing of it.
        page.reload()
        waiting()
        other = arrive(browser, url, width, SECOND)
        expect(other.get_by_role("main")).to_contain_text("Welcome to aadaa")
        other.close()
        # Signing out in between takes it away, and it is there again afterwards.
        sign_out(page)
        expect(main).not_to_contain_text(BANK)
        page.goto(url + "/sign-in")
        sign_in(page, FIRST)
        page.goto(url + "/overview")
        waiting()

        # The first update ends halfway, with one of the two balances.
        plaid.down = {"/transactions/sync"}
        deliver()
        scene = main.get_by_role("region", name="Balances").locator(".scene")
        expect(scene).to_contain_text("$4,850.50", timeout=SOON)
        expect(scene.get_by_role("heading")).to_have_text("Known balance")
        expect(scene).to_contain_text("1 of 2 accounts included")
        expect(scene).to_contain_text("Rewards Card balance pending")
        expect(rows.nth(1)).to_contain_text("Updating…")
        expect(main).not_to_contain_text("$0.00")
        shot(page, f"partial-{width}")

        plaid.down = set()
        plaid.item().accounts[1]["balances"] = unknown | {"current": 430}
        make_due(admin)
        deliver()
        expect(scene).to_contain_text("$4,420.50", timeout=SOON)
        expect(scene.get_by_role("heading")).to_have_text("Net worth")
        expect(rows.nth(1)).to_contain_text("Owed")
        expect(rows.nth(1)).to_contain_text("$430.00")
        expect(main).not_to_contain_text("Updating…")
        expect(main).to_contain_text("Your balances are up to date.")
        expect(scene.get_by_role("slider")).to_have_count(0)
        shot(page, f"arrived-{width}")

        # A bank that has shown no account yet is no first visit either.
        page.route("**/api/private/v1/accounts", lambda r: r.fulfill(json=[]))
        page.route(
            re.compile("/api/private/v1/overview"),
            lambda r: r.fulfill(json=r.fetch().json() | NOTHING),
        )
        page.reload()
        expect(main).to_contain_text(f"{BANK} connected")
        expect(main).to_contain_text("It has not shown aadaa any account yet")


NOTHING = {
    "net_worth": None,
    "coverage": {"included": 0, "total": 0, "unavailable": [], "unsupported": []},
}


def test_browser_first_file(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    banks: None,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """What was spent is not what is in the account."""
    day = datetime.now(UTC).date()
    lines = [f"{day:%m/%d/%Y},Maple Market,48.20", f"{day:%m/%d/%Y},Birch Café,5.40"]
    file = "\n".join(["Posted,Payee,Value", *lines]).encode()
    with new_owner(admin, auth[1], monkeypatch) as (browser, url):
        page = arrive(browser, url, 360)
        main = page.get_by_role("main")
        sheet = sheet_of(page)
        way(page, WAYS[1]).click()
        sheet.get_by_label("Account name").fill("Checking")
        sheet.get_by_role("button", name="Save and choose the file").click()
        page.wait_for_url(url + "/transactions/import")
        upload(page, file, "Checking", "Checking.csv")
        match_columns(page)
        check(page)
        main.get_by_role("button", name=re.compile("^Add 2 ")).click()
        expect(main).to_contain_text("2 transactions")
        page.goto(url + "/overview")
        expect(main.get_by_role("heading", name="Imported spending")).to_be_visible()
        expect(main).to_contain_text("$53.60")
        expect(main).to_contain_text("2 transactions · No balance supplied")
        expect(rows_of(page)).to_contain_text("Balance unknown")
        activity = main.get_by_role("list", name="Recent activity")
        expect(activity.get_by_role("listitem")).to_have_count(2)
        expect(main).not_to_contain_text("Net worth")
        shot(page, "file")


def test_browser_first_entry_by_hand(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    banks: None,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One balance, without a history that nobody entered."""
    with new_owner(admin, auth[1], monkeypatch) as (browser, url):
        page = arrive(browser, url, 360)
        main = page.get_by_role("main")
        sheet = sheet_of(page)
        way(page, WAYS[2]).click()
        sheet.get_by_label("Account name").fill("Cash at home")
        sheet.get_by_label("Account type").select_option("cash")
        sheet.get_by_label("Amount").fill("250")
        sheet.get_by_role("button", name="Save account").click()
        expect(sheet).to_contain_text("Cash at home")
        page.keyboard.press("Escape")
        expect(main.get_by_role("heading", name="Cash balance")).to_be_visible()
        expect(main).to_contain_text("$250.00")
        expect(main).to_contain_text("Updated by hand · Today")
        expect(main.get_by_role("slider")).to_have_count(0)
        expect(main.get_by_role("group", name="Period", exact=True)).to_have_count(0)
        expect(main).not_to_contain_text("Welcome")
        shot(page, "by-hand")

        # With everything put away it offers to add or to bring back, not a welcome.
        with admin.begin() as conn:
            conn.exec_driver_sql("UPDATE accounts SET archived_at = now()")
        page.reload()
        expect(main).to_contain_text("Your accounts are archived")
        expect(main.get_by_role("link", name="Restore an account")).to_be_visible()
        expect(main).not_to_contain_text("Welcome")
