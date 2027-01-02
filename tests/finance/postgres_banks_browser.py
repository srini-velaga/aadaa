"""Connecting, repairing and disconnecting a bank, through Next.js and the private API.

Plaid's API and its sign-in window are both stand-ins. They cannot show how the real
window behaves. See ADR 0021.
"""

import base64
import os
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from typing import Any
from uuid import UUID

import httpx
import postgres_sign_in_browser
import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from playwright.sync_api import (
    Browser,
    Locator,
    Page,
    Request,
    Route,
    expect,
    sync_playwright,
)
from postgres import admin, wait_until, web_server  # noqa: F401
from postgres_linking import (  # noqa: F401
    BROKERAGE,
    CARD,
    CHECKING,
    SECRET,
    FakePlaid,
    account,
    bank,
    deliver,
    holding,
    keys,
    make_due,
    plaid,
    rows,
    set_state,
)
from postgres_sign_in_browser import (  # noqa: F401
    MFA_CODE,
    USERS,
    PretendAuth,
    auth,
    sign_in,
)
from sqlalchemy import Engine

from database.credentials import KeyRing
from database.models import BankConsent, PossibleCopy, ProviderConnection

BANK = "Synthetic Harbor Bank"
CDN = "https://cdn.plaid.com/**"
LINK_SCRIPT = "https://cdn.plaid.com/link/v2/stable/link-initialize.js"
# Before the API starts, send Plaid's requests to the pretend server.
TO_PRETEND_PLAID = """
import os, providers.plaid_http
providers.plaid_http.HOSTS["sandbox"] = os.environ["PRETEND_PLAID"]
"""
# The interface at https://plaid.com/docs/link/web/, with a button for each outcome.
PRETEND_LINK = """
window.Plaid = { create(options) {
    const dialog = document.createElement("dialog");
    dialog.setAttribute("aria-label", "Pretend Plaid");
    window.linkTokens = [...(window.linkTokens ?? []), options.token];
    const add = (name, act) => {
        const button = document.createElement("button");
        button.textContent = name;
        button.onclick = async () => { dialog.close(); await act(); };
        dialog.append(button);
    };
    const exit = (error, status) => () => options.onExit(error, { status });
    add("Finish", async () => {
        const { public_token, ...metadata } = await window.finishAtBank();
        options.onSuccess(public_token, metadata);
        options.onSuccess(public_token, metadata);
    });
    add("Close", exit(null, "requires_credentials"));
    add("Leave the bank's page", exit(null, "requires_oauth"));
    add("Bank is down", exit(
        { error_type: "INSTITUTION_ERROR", error_code: "INSTITUTION_DOWN" }, ""));
    return {
        open() { document.body.append(dialog); dialog.showModal(); },
        destroy() { dialog.remove(); },
    };
} };
"""


@pytest.fixture
def banks(
    admin: Engine,  # noqa: F811
    plaid: FakePlaid,  # noqa: F811
    keys: KeyRing,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[None]:
    """Lets the API reach the pretend Plaid that the worker's fixture also uses."""
    command.upgrade(Config("database/alembic.ini"), "head")

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["Content-Length"]))
            url = "https://sandbox.plaid.com" + self.path
            headers = {"PLAID-SECRET": self.headers["PLAID-SECRET"]}
            answer = plaid.answer(
                httpx.Request("POST", url, content=body, headers=headers)
            )
            self.send_response(answer.status_code)
            self.end_headers()
            self.wfile.write(answer.content)

        def log_message(self, format: str, *args: object) -> None:
            pass

    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    Thread(target=http.serve_forever, daemon=True).start()
    [(key_id, key)] = keys.keys.items()
    for name, value in {
        "PRETEND_PLAID": f"http://127.0.0.1:{http.server_port}",
        "PLAID_ENV": "sandbox",
        "PLAID_CLIENT_ID": "synthetic-client",
        "PLAID_SECRET": SECRET,
        "BANK_TOKEN_KEYS": f"{key_id}:{base64.b64encode(key).decode()}",
    }.items():
        monkeypatch.setenv(name, value)
    api = TO_PRETEND_PLAID + postgres_sign_in_browser.API
    monkeypatch.setattr(postgres_sign_in_browser, "API", api)
    yield
    http.shutdown()


@contextmanager
def running(
    admin: Engine,  # noqa: F811
    issuer: str,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[str]:
    with postgres_sign_in_browser.running(admin, issuer, monkeypatch) as url:
        with admin.begin() as conn:
            # Unlike what a bank brings, or the page would ask about each one.
            conn.exec_driver_sql(
                "UPDATE accounts SET kind = CASE kind "
                "WHEN 'credit_card' THEN 'other_debt' ELSE 'other_asset' END"
            )
        yield url


def open_accounts(
    browser: Browser,
    url: str,
    plaid: FakePlaid,  # noqa: F811
    width: int,
    shapes: list[dict[str, Any]],
) -> Page:
    page = browser.new_page(viewport={"width": width, "height": 800})
    page.route(
        CDN, lambda r: r.fulfill(body=PRETEND_LINK, content_type="text/javascript")
    )

    def finish_at_bank() -> dict[str, Any]:
        done = plaid.sign_in(*shapes)
        institution = {"name": BANK, "institution_id": done.pop("institution_id")}
        return done | {"institution": institution}

    page.expose_function("finishAtBank", finish_at_bank)
    # On an open page it would read 1970 for a moment, which signs people out.
    page.clock.install()
    page.goto(url + "/sign-in")
    sign_in(page, next(iter(USERS)))
    page.goto(url + "/accounts")
    return page


def sheet_of(page: Page) -> Locator:
    """Where accounts are added and managed. Plaid's window is a dialog too."""
    return page.get_by_role(
        "dialog", name=re.compile("^(Manage accounts|Add account)$")
    )


def pick(page: Page, way: str) -> None:
    """Choose a way to add an account."""
    sheet = sheet_of(page)
    sheet.get_by_role("button", name="Add account").click()
    sheet.get_by_role("button", name=way, exact=True).click()


def expect_managing(page: Page) -> None:
    """Leaving the ways to add leads back to the accounts, and tells so."""
    title = sheet_of(page).get_by_role("heading", name="Manage accounts")
    expect(title).to_be_focused()


def until(page: Page, done: Callable[[], object]) -> None:
    """Let the page's clock run, which must be installed, until it is so."""
    for _ in range(60):
        if done():
            return
        page.clock.run_for(2_000)
        page.wait_for_timeout(50)


def shot(page: Page, name: str) -> None:
    wide = "document.documentElement.scrollWidth > innerWidth"
    assert not page.evaluate(wide), name
    if folder := os.environ.get("SCREENSHOTS"):
        page.screenshot(path=f"{folder}/{name}.png", full_page=True)


@pytest.mark.parametrize("width", [360, 1280])
def test_browser_bank_connections(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    banks: None,
    plaid: FakePlaid,  # noqa: F811
    deliver: Callable[[], None],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    width: int,
) -> None:
    pretend, issuer = auth
    shapes = [CHECKING, CARD]

    def stored() -> list[Any]:
        return rows(admin, ProviderConnection)

    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = open_accounts(browser, url, plaid, width, shapes)
        console: list[str] = []
        addresses: list[str] = []
        page.on("console", lambda message: console.append(message.text))
        page.on("request", lambda request: addresses.append(request.url))
        main = sheet_of(page)
        section = main.get_by_role("region", name="Your banks", exact=True)
        connect = main.get_by_role("button", name="Connect a bank")
        opener = main.get_by_role("button", name="Add account")
        ways = main.get_by_role("heading", name="Add account")
        panel = main.get_by_role("region", name="Connect a bank")
        agree = panel.get_by_role("button", name="I agree")
        alert = panel.get_by_role("alert")
        done = section.get_by_role("status").first
        window = page.get_by_role("dialog", name="Pretend Plaid")
        card = section.get_by_role("article", name=BANK)

        def at_plaid(choice: str) -> None:
            window.get_by_role("button", name=choice).click()

        # Without a bank, only the question which way to pick speaks of one.
        loading: list[Route] = []
        page.route(LIST, loading.append, times=1)
        with page.expect_request(LIST):
            page.reload()
        expect(opener).to_be_visible()
        expect(section).to_have_count(0)
        loading[0].abort()
        expect(section).to_be_visible()
        opener.click()
        expect(connect).to_have_accessible_description(
            re.compile("could not be loaded")
        )
        main.get_by_role("button", name="Try again").click()
        expect(main.get_by_role("button", name="Try again")).to_have_count(0)
        main.get_by_role("button", name="Manage accounts").click()
        expect(main.get_by_text(re.compile("Connect a bank|Plaid"))).to_have_count(0)
        opener.click()
        expect(ways).to_be_focused()
        expect(opener).to_have_count(0)
        shot(page, f"ways-{width}")
        # Reading the terms loads nothing from Plaid and stores nothing.
        connect.click()
        expect(panel.get_by_role("heading")).to_be_focused()
        expect(main.get_by_label("Account name")).to_be_hidden()
        expect(panel).to_contain_text("aadaa can only read")
        shot(page, f"terms-{width}")
        assert not any("plaid.com" in address for address in addresses)
        assert rows(admin, BankConsent) == []
        panel.get_by_role("button", name="Cancel").click()
        expect_managing(page)
        opener.click()
        connect.click()
        panel.get_by_role("button", name="All ways to add").click()
        expect(ways).to_be_focused()
        expect(panel).to_have_count(0)
        connect.click()

        # Each way to stop says that nothing was connected, and offers another try.
        page.route(CDN, lambda route: route.abort(), times=1)
        agree.click()
        expect(alert).to_contain_text("Plaid could not open")
        expect(alert).to_be_focused()
        for choice, words in (
            ("Close", "You closed the sign-in. Nothing was connected."),
            ("Leave the bank's page", "allow pop-ups"),
            ("Bank is down", "has a problem right now"),
        ):
            agree.click()
            expect(panel).to_contain_text("Continue in Plaid’s window")
            at_plaid(choice)
            expect(alert).to_contain_text(words)
        shot(page, f"stopped-{width}")
        plaid.down = {"/link/token/create"}
        agree.click()
        expect(alert).to_contain_text("not available right now")
        plaid.down = set()
        assert stored() == [] and not plaid.items

        # The answer is lost after the bank was stored. The page asks again.
        def lose_reply(route: Route) -> None:
            assert route.fetch().status == 201
            route.abort()

        page.route("**/api/private/v1/connections", lose_reply, times=1)
        agree.click()
        at_plaid("Finish")
        expect(panel).to_contain_text("This can take a minute")
        expect(done).to_contain_text(f"{BANK} is connected")
        expect(done).to_be_focused()
        assert len(stored()) == len(plaid.items) == 1
        expect(card).to_contain_text("First update in progress")
        names = card.get_by_role("article").get_by_role("heading")
        expect(names).to_have_text(["Everyday Checking", "Rewards Card"])
        account = card.get_by_role("article", name="Everyday Checking")
        expect(account).to_contain_text("Unavailable")
        expect(account.get_by_role("button", name="Archive")).to_have_count(0)
        # No account here holds investments, so nothing asks about them.
        expect(main.get_by_role("button", name="Share investments")).to_have_count(0)
        shot(page, f"connected-{width}")

        # An update that fails halfway still shows the balances that it saved.
        plaid.down = {"/transactions/sync"}
        deliver()
        expect(card).to_contain_text("Last update failed", timeout=15_000)
        expect(account).to_contain_text("$10.50")

        # The next one shows up without a reload.
        plaid.down = set()
        make_due(admin)
        deliver()
        expect(card).to_contain_text("Last updated", timeout=15_000)
        expect(account).to_contain_text("$10.50")

        # An update can end after the page read the accounts, but before the banks.
        plaid.item().accounts[0]["balances"]["current"] = 12.25
        make_due(admin)
        held: list[Route] = []
        page.route(LIST, held.append, times=1)
        page.reload()
        # The accounts have been read, but they get their place with the banks.
        expect(page.locator(".scene")).to_contain_text("2 of 4 accounts included")
        expect(section).to_be_visible()
        expect(account).to_have_count(0)
        deliver()
        held[0].continue_()
        expect(card).to_contain_text("Connected")
        expect(account).to_contain_text("$12.25")

        # Connecting it again names the connection and needs a separate choice.
        pick(page, "Connect a bank")
        agree.click()
        at_plaid("Finish")
        expect(alert).to_contain_text(f"{BANK} seems to be connected already")
        shot(page, f"duplicate-{width}")
        assert len(stored()) == 1
        panel.get_by_role("button", name="Don’t connect it").click()
        expect_managing(page)
        assert len(stored()) == len(plaid.items) == 1

        # An expired sign-in is repaired in place. Closing Plaid changes nothing.
        [before] = stored()
        [item] = plaid.items.values()
        item.error = "ITEM_LOGIN_REQUIRED"
        make_due(admin)
        deliver()
        page.reload()
        expect(card).to_contain_text("Sign-in needed")
        shot(page, f"reconnect-{width}")
        reconnect = card.get_by_role("button", name=f"Reconnect {BANK}")
        reconnect.click()
        at_plaid("Close")
        expect(card.get_by_role("alert")).to_contain_text("Nothing changed")
        expect(card.get_by_role("alert")).to_be_focused()
        reconnect.click()
        expect(window).to_be_visible()
        assert page.evaluate("window.linkTokens").pop() == "link-sandbox-update"
        item.error = None
        at_plaid("Finish")
        expect(done).to_contain_text(f"{BANK} is connected again")
        expect(card).to_contain_text("Update in progress")
        [after] = stored()
        assert after.id == before.id and len(plaid.items) == 1
        plaid.waiting.clear()

        # A paused connection only needs another try, and no sign-in.
        set_state(admin, "paused")
        page.reload()
        expect(card).to_contain_text("Updates paused")
        plaid.down = {"/item/get"}
        card.get_by_role("button", name=f"Try again: {BANK}").click()
        expect(card.get_by_role("alert")).to_contain_text("could not be reached")
        plaid.down = set()
        card.get_by_role("button", name=f"Try again: {BANK}").click()
        expect(done).to_contain_text(f"{BANK} is connected again")
        expect(window).to_have_count(0)

        # Disconnecting takes a new code, then shows its progress.
        card.get_by_role("button", name=f"Disconnect {BANK}").click()
        expect(card.get_by_role("heading", name="Disconnect")).to_be_focused()
        expect(card).to_contain_text("What stops")
        expect(card).to_contain_text("What stays")
        shot(page, f"disconnect-{width}")
        code = card.get_by_label("New code from your authenticator app")
        code.fill("000000")
        page.keyboard.press("Enter")
        expect(card.get_by_role("alert")).to_contain_text("did not match")
        expect(code).to_be_focused()
        [kept] = stored()
        assert kept.withdrawn_at is None
        code.fill(MFA_CODE)
        page.keyboard.press("Enter")
        expect(done).to_contain_text("its access is being ended")
        expect(done).to_be_focused()
        expect(card).to_contain_text("Disconnecting")
        expect(card.get_by_role("button", name=BANK)).to_have_count(0)
        deliver()
        expect(card).to_contain_text("Access to this bank has ended", timeout=15_000)
        assert not plaid.items
        expect(account).to_contain_text("$12.25")
        shot(page, f"disconnected-{width}")

        # Its accounts still count, so connecting it as new first asks to archive them.
        pick(page, "Connect a bank")
        agree.click()
        at_plaid("Finish")
        expect(alert).to_contain_text("Archive those accounts first")
        panel.get_by_role("button", name="Don’t connect it").click()
        for name in ("Everyday Checking", "Rewards Card"):
            row = card.get_by_role("article", name=name)
            row.get_by_role("button", name="Archive").click()
            row.get_by_role("button", name="Archive account").click()
            expect(main.get_by_text(f"{name} archived.")).to_be_focused()
            expect(row).to_have_count(0)
        expect(card).to_have_count(0)
        archived = main.get_by_role("region", name="Archived accounts")
        archived.get_by_role("button", name="Archived accounts").click()
        expect(archived.get_by_role("article", name="Rewards Card")).to_contain_text(
            BANK
        )

        # Once the bank is read again, an account from before could count twice.
        pick(page, "Connect a bank")
        agree.click()
        at_plaid("Finish")
        expect(names).to_have_text(["Everyday Checking", "Rewards Card"])
        old = archived.get_by_role("article", name="Everyday Checking")
        restore = old.get_by_role("button", name="Restore", exact=True)
        restore.click()
        warning = old.get_by_role("alertdialog")
        expect(warning).to_contain_text("its money counts twice")
        shot(page, f"restore-{width}")
        page.keyboard.press("Escape")
        expect(restore).to_be_focused()
        restore.click()
        warning.get_by_role("button", name="Restore anyway").click()
        expect(main.get_by_text("Everyday Checking is back.")).to_be_focused()
        # It is with its old bank again, where it can be archived once more.
        expect(
            section.get_by_role("article", name="Everyday Checking").get_by_role(
                "button", name="Archive"
            )
        ).to_have_count(1)

        # Tokens are in memory only. The pretend Plaid is the one place that saw them.
        tokens = re.compile("link-sandbox|public-sandbox|access-sandbox")
        kept_here = page.evaluate(
            "JSON.stringify([{...sessionStorage}, {...localStorage}, document.cookie])"
        )
        assert not tokens.search(kept_here + "".join(addresses))
        browser.close()
    logs = "".join(capfd.readouterr()) + "".join(console)
    assert "/v1/connections" in logs and not tokens.search(logs)


def test_browser_duplicate_choices(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    banks: None,
    plaid: FakePlaid,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Going ahead links both. One that needs a sign-in can be repaired instead."""
    _, issuer = auth
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = open_accounts(browser, url, plaid, 390, [CHECKING])
        main = sheet_of(page)
        cards = main.get_by_role("article", name=BANK)
        window = page.get_by_role("dialog", name="Pretend Plaid")

        def connect_again() -> None:
            pick(page, "Connect a bank")
            main.get_by_role("button", name="I agree").click()
            window.get_by_role("button", name="Finish").click()

        connect_again()
        expect(cards).to_have_count(1)
        set_state(admin, "reauth_required")
        page.reload()
        connect_again()
        expect(main.get_by_role("alert")).to_contain_text("needs your attention")
        # The sign-in is not lost with a look at the page behind the sheet.
        page.keyboard.press("Escape")
        expect(main).to_have_count(0)
        fix = page.get_by_role("link", name=f"Reconnect {BANK}")
        expect(fix).to_be_visible()
        page.get_by_role("link", name="Manage banks & accounts").click()
        expect(main.get_by_role("alert")).to_contain_text("needs your attention")
        main.get_by_role("region", name="Connect a bank").get_by_role(
            "button", name=f"Reconnect {BANK}"
        ).click()
        expect(main).to_contain_text("is connected again")
        assert len(rows(admin, ProviderConnection)) == 1
        page.keyboard.press("Escape")
        expect(main).to_have_count(0)
        expect(fix).to_have_count(0)
        page.get_by_role("link", name="Manage banks & accounts").click()

        connect_again()
        main.get_by_role("button", name="Connect it anyway").click()
        expect(cards).to_have_count(2)
        assert len(plaid.items) == 2

        # Whoever leaves the page in the middle leaves Plaid too.
        pick(page, "Connect a bank")
        main.get_by_role("button", name="I agree").click()
        expect(window).to_be_visible()
        # Back closes the sheet first.
        page.evaluate("history.go(-2)")
        expect(window).to_have_count(0)
        browser.close()


@pytest.mark.parametrize("width", [360, 1280])
def test_browser_free_bank_links(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    banks: None,
    plaid: FakePlaid,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    width: int,
) -> None:
    """Three in total. People read that first, and see how many are left."""
    _, issuer = auth
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = open_accounts(browser, url, plaid, width, [CHECKING, CARD])
        main = sheet_of(page)
        section = main.get_by_role("region", name="Your banks", exact=True)
        panel = main.get_by_role("region", name="Connect a bank")
        agree = panel.get_by_role("button", name="I agree")
        card = section.get_by_role("article", name=BANK)
        connect = main.get_by_role("button", name="Connect a bank", exact=True)
        reads = "**/api/private/v1/connections/links"

        # Nobody can agree without having seen it.
        pick(page, "Enter by hand")
        page.route(reads, lambda route: route.abort(), times=1)
        main.get_by_role("button", name="All ways to add").click()
        connect.click()
        expect(panel.get_by_role("button", name="Try again")).to_be_visible()
        expect(agree).to_have_count(0)
        panel.get_by_role("button", name="Try again").click()
        expect(agree).to_be_visible()
        for words in (
            "You can link 3 banks in total, for free.",
            "Disconnecting a bank does not free up a link.",
            "0 of 3 free bank links used",
        ):
            expect(panel).to_contain_text(words)
        shot(page, f"free-links-{width}")
        agree.click()
        page.get_by_role("dialog").get_by_role("button", name="Finish").click()
        expect(card).to_have_count(1)
        expect(section).to_contain_text("1 of 3 free bank links used")
        card.get_by_role("button", name=f"Disconnect {BANK}").click()
        expect(card).to_contain_text("disconnecting does not give one back")
        shot(page, f"free-links-disconnect-{width}")
        card.get_by_role("button", name="Keep it connected").click()

        # The others are linked in another window while this one shows the terms.
        pick(page, "Connect a bank")
        expect(panel).to_contain_text("1 of 3 free bank links used")
        with admin.begin() as conn:
            [first] = conn.execute(sa.select(ProviderConnection.owner_id)).all()
            for number in (2, 3):
                other = sa.insert(ProviderConnection).values(
                    id=UUID(int=number),
                    owner_id=first.owner_id,
                    provider="plaid",
                    source_id=f"item-{number}",
                    institution_name=f"Synthetic Bank {number}",
                )
                conn.execute(other)
        agree.click()
        alert = panel.get_by_role("alert")
        expect(alert).to_contain_text("You have used all your free bank links.")
        expect(alert).to_contain_text("Nothing was connected.")
        expect(alert).to_be_focused()
        expect(agree).to_have_count(0)
        shot(page, f"free-links-refused-{width}")

        panel.get_by_role("button", name="All ways to add").click()
        expect(connect).to_have_accessible_description(
            re.compile("You have used all your free bank links")
        )
        connect.click(force=True)
        expect(panel).to_have_count(0)
        shot(page, f"free-links-none-{width}")
        page.reload()
        expect(section).to_contain_text("You can still add accounts by hand")
        pick(page, "Upload a file")
        expect(main).to_contain_text("Which account is the file from?")
        main.get_by_role("button", name="Cancel").click()
        card.get_by_role("button", name=f"Disconnect {BANK}").click()
        expect(card).to_contain_text("you can’t connect this bank again later")

        # The banks ended the access themselves, and one was archived.
        with admin.begin() as conn:
            ended = sa.update(ProviderConnection)
            conn.execute(ended.values(state="disconnected", next_attempt_at=None))
        page.reload()
        expect(card).to_contain_text("You have no free bank link left")
        expect(card).not_to_contain_text("connect the bank as new")
        for name in ("Everyday Checking", "Rewards Card"):
            row = card.get_by_role("article", name=name)
            row.get_by_role("button", name="Archive").click()
            row.get_by_role("button", name="Archive account").click()
            expect(row).to_have_count(0)
        expect(section).to_have_count(0)
        page.reload()
        expect(main).to_contain_text("3 of 3 free bank links used")
        expect(section).to_have_count(0)
        shot(page, f"free-links-over-{width}")
        browser.close()


def test_browser_late_answers(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    banks: None,
    plaid: FakePlaid,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Slow or lost answers never leave the page stuck, or showing what is over."""
    _, issuer = auth
    connections = "**/api/private/v1/connections"
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = open_accounts(browser, url, plaid, 390, [CHECKING])
        # Without an open account, the page starts with the question.
        with admin.begin() as conn:
            conn.execute(sa.text("UPDATE accounts SET archived_at = now()"))
        page.reload()
        main = sheet_of(page)
        section = main.get_by_role("region", name="Your banks", exact=True)
        card = main.get_by_role("article", name=BANK)
        alert = main.get_by_role("alert")
        window = page.get_by_role("dialog", name="Pretend Plaid")
        agree = main.get_by_role("button", name="I agree")

        # Plaid's script never arrives, and stopping does not wait for it.
        held: list[Route] = []
        page.route(CDN, held.append, times=1)
        pick(page, "Connect a bank")
        agree.click()
        main.get_by_role("button", name="Stop connecting").click()
        expect(alert).to_contain_text("Nothing was connected")
        held[0].fulfill(body=PRETEND_LINK, content_type="text/javascript")
        wait_until(page, "Boolean(window.Plaid)")
        expect(window).to_have_count(0)

        # The bank is stored, but neither an answer nor the list says so for a while.
        asked: list[Route] = []
        stored: list[int] = []
        silent = True

        def keep_silent(route: Route) -> None:
            if not silent:
                route.fallback()
            elif route.request.method == "GET":
                route.fulfill(json=[])
            else:
                asked.append(route)
                if len(asked) == 1:
                    stored.append(route.fetch().status)
                route.fulfill(status=503, json={"detail": "Try again later."})

        page.route(connections, keep_silent)
        agree.click()
        window.get_by_role("button", name="Finish").click()
        expect(main).to_contain_text("This can take a minute")
        until(page, alert.count)
        expect(alert).to_contain_text("We don’t know yet")
        shot(page, "unsure")
        assert stored == [201] and len(asked) > 1
        # The panel speaks for its own sign-in.
        expect(section).to_have_count(0)
        main.get_by_role("button", name="Check later").click()
        expect(section).to_contain_text("may still finish")
        expect_managing(page)
        silent = False
        until(page, card.count)
        expect(card).to_contain_text("First update in progress")
        expect_managing(page)
        assert len(rows(admin, ProviderConnection)) == len(plaid.items) == 1

        # It is named as a duplicate on a page that did not know about it.
        page.route(connections, lambda route: route.fulfill(json=[]), times=1)
        page.reload()
        expect(section).to_have_count(0)
        pick(page, "Connect a bank")
        agree.click()
        window.get_by_role("button", name="Finish").click()
        expect(alert).to_contain_text(f"{BANK} seems to be connected already")
        main.get_by_role("button", name="Don’t connect it").click()

        # A repair and a disconnect are cut off, and go through after the page gave up.
        def cut_off(route: Route) -> None:
            page.clock.run_for(10_000)
            route.fulfill(status=503, json={"detail": "Try again later."})

        done = section.get_by_role("status").first
        set_state(admin, "paused")
        page.reload()
        page.route("**/connections/*/resume", cut_off, times=1)
        card.get_by_role("button", name=f"Try again: {BANK}").click()
        # Only the bank's own message. Other reads may time out in these ten seconds.
        problem = card.get_by_role("alert").filter(has_not_text="History for")
        until(page, problem.count)
        expect(problem).to_contain_text("this may still work")
        # Another try that fails at once does not end the wait for the first one.
        page.route("**/connections/*/resume", lambda r: r.abort(), times=1)
        card.get_by_role("button", name=f"Try again: {BANK}").click()
        expect(problem).to_contain_text("could not be reached")
        set_state(admin, "active")
        until(page, lambda: "is connected again" in done.inner_text())
        expect(done).to_be_focused()
        expect(problem).to_have_count(0)

        page.route("**/connections/*?confirmation_id=*", cut_off, times=1)
        card.get_by_role("button", name=f"Disconnect {BANK}").click()
        code = card.get_by_label("New code from your authenticator app")
        code.fill(MFA_CODE)
        page.keyboard.press("Enter")
        until(page, card.get_by_text("may still be disconnected").count)
        code.fill("000000")
        page.keyboard.press("Enter")
        expect(card.get_by_role("alert")).to_contain_text("did not match")
        expect(code).to_be_focused()
        with admin.begin() as conn:
            conn.execute(
                sa.update(ProviderConnection).values(
                    state="disconnecting", withdrawn_at=sa.func.now()
                )
            )
        until(page, lambda: "its access is being ended" in done.inner_text())
        expect(done).to_be_focused()
        expect(code).to_have_count(0)
        with admin.begin() as conn:
            conn.execute(sa.update(ProviderConnection).values(withdrawn_at=None))
        set_state(admin, "active")
        page.reload()
        expect(card).to_contain_text("First update in progress")

        # A list that was read before a disconnect arrives after it.
        slow: list[Any] = []
        page.route(connections, lambda r: slow.append((r, r.fetch())), times=1)
        until(page, lambda: slow)
        card.get_by_role("button", name=f"Disconnect {BANK}").click()
        card.get_by_label("New code from your authenticator app").fill(MFA_CODE)
        page.keyboard.press("Enter")
        expect(card).to_contain_text("Disconnecting")
        [(route, response)] = slow
        with page.expect_response(connections):
            route.fulfill(response=response)
        page.wait_for_timeout(300)
        expect(card).to_contain_text("Disconnecting")
        browser.close()


@pytest.mark.parametrize("closed_first", [False, True])
def test_browser_late_bank_with_investments(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    banks: None,
    plaid: FakePlaid,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    closed_first: bool,
) -> None:
    """The page asks about investments also when the bank's answer was lost."""
    _, issuer = auth
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        shapes = [BROKERAGE]
        page = open_accounts(browser, url, plaid, 390, shapes)
        main = sheet_of(page)
        offer = main.get_by_role("article", name="see what your investments hold")
        silent = True

        def lose(route: Route) -> None:
            if not silent:
                route.fallback()
            elif route.request.method == "GET":
                route.fulfill(json=[])
            else:
                route.fetch()
                route.fulfill(status=503, json={"detail": "Try again later."})

        page.route("**/api/private/v1/connections", lose)
        pick(page, "Connect a bank")
        main.get_by_role("button", name="I agree").click()
        window = page.get_by_role("dialog", name="Pretend Plaid")
        window.get_by_role("button", name="Finish").click()
        until(page, main.get_by_role("alert").count)
        if closed_first:
            main.get_by_role("button", name="Check later").click()
        silent = False
        if not closed_first:
            until(page, main.get_by_text(f"{BANK} is connected now.").count)
            expect(offer).to_have_count(0)
            main.get_by_role("button", name="Check later").click()
        until(page, offer.count)
        expect(offer).to_contain_text("only the value of Synthetic IRA.")
        offer.get_by_role("button", name="Not now").click()
        expect(offer).to_have_count(0)

        # Another bank brings no question about one that was there before.
        page.reload()
        shapes[:] = [CHECKING]
        pick(page, "Connect a bank")
        main.get_by_role("button", name="I agree").click()
        window.get_by_role("button", name="Finish").click()
        section = main.get_by_role("region", name="Your banks", exact=True)
        expect(section.get_by_role("status").first).to_contain_text("is connected.")
        expect(main.get_by_role("article", name=BANK)).to_have_count(2)
        expect(offer).to_have_count(0)
        browser.close()


@pytest.mark.parametrize("width", [360, 768, 1280])
def test_browser_share_investments(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    banks: None,
    plaid: FakePlaid,  # noqa: F811
    deliver: Callable[[], None],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    width: int,
) -> None:
    _, issuer = auth
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = open_accounts(browser, url, plaid, width, [BROKERAGE, CHECKING])
        main = sheet_of(page)
        section = main.get_by_role("region", name="Your banks", exact=True)
        card = main.get_by_role("article", name=BANK)
        alert = card.get_by_role("alert")
        done = section.get_by_role("status").first
        window = page.get_by_role("dialog", name="Pretend Plaid")
        share = card.get_by_role("button", name=f"Share investments from {BANK}")
        agree = card.get_by_role("button", name="I agree")
        holdings = page.get_by_role("region", name="Synthetic IRA")
        offer = main.get_by_role("article", name="see what your investments hold")

        def at_plaid(choice: str) -> None:
            window.get_by_role("button", name=choice).click()

        def update() -> None:
            make_due(admin)
            deliver()

        pick(page, "Connect a bank")
        main.get_by_role("button", name="I agree").click()
        at_plaid("Finish")
        expect(card).to_be_visible()
        # The page asks right away, and shares nothing before the person agrees.
        expect(done).to_be_focused()
        expect(offer).to_contain_text("only the value of Synthetic IRA.")
        shot(page, f"offer-{width}")
        # The question stays gone, whichever button answers it.
        if width == 360:
            share.click()
            expect(offer).to_have_count(0)
            card.get_by_role("button", name="Not now").click()
            expect(card.get_by_role("heading", name=BANK)).to_be_focused()
        elif width == 768:
            offer.get_by_role("button", name="Not now").click()
            expect(card.get_by_role("heading", name=BANK)).to_be_focused()
        else:
            offer.get_by_role("button", name="Share investments").click()
            expect(
                card.get_by_role("heading", name="Share investments")
            ).to_be_focused()
            card.get_by_role("button", name="Not now").click()
        expect(offer).to_have_count(0)
        expect(share).to_be_visible()
        assert len(rows(admin, BankConsent)) == 1
        deliver()
        # What the account is worth does not wait for the banks to be read.
        held: list[Route] = []
        page.route(LIST, held.append, times=1)
        page.goto(url + "/investments")
        expect(holdings).to_contain_text("without a list of holdings")
        expect(holdings).not_to_contain_text("shares only")
        held[0].continue_()
        expect(holdings).to_contain_text("shares only the account’s value")
        holdings.get_by_role("link", name="See your banks").click()
        card.get_by_role("button", name=f"Disconnect {BANK}").click()
        expect(card).to_contain_text("new balances and transactions at once")
        card.get_by_role("button", name="Keep it connected").click()

        # Every way to stop leaves the bank as it was, with another try.
        expect(card).to_contain_text("Its investments are not shared")
        share.click()
        expect(card.get_by_role("heading", name="Share investments")).to_be_focused()
        expect(card).to_contain_text("It cannot trade")
        shot(page, f"share-{width}")
        card.get_by_role("button", name="Not now").click()
        expect(card.get_by_role("heading", name=BANK)).to_be_focused()
        share.click()
        # The consent is sent only after Plaid's window reports success.
        sent: list[str] = []

        def note_consent(request: Request) -> None:
            if request.method == "POST" and request.url.endswith("/investments"):
                sent.append(request.url)

        page.on("request", note_consent)
        for choice, words in (
            ("Close", "You closed the sign-in."),
            ("Leave the bank's page", "allow pop-ups"),
            ("Bank is down", "has a problem right now"),
        ):
            agree.click()
            expect(card).to_contain_text("Continue in Plaid’s window")
            at_plaid(choice)
            expect(alert).to_contain_text(words)
            expect(alert).to_contain_text("are not affected")
            expect(alert).to_be_focused()
        assert not sent
        shot(page, f"share-stopped-{width}")
        plaid.down = {"/link/token/create"}
        agree.click()
        expect(alert).to_contain_text("not available right now")
        plaid.down = set()

        # New terms are read again before the owner can agree to them.
        page.route("**/link-token", lambda r: r.fulfill(status=422, json={}), times=1)
        with page.expect_response("**/consent/investments"):
            agree.click()
        expect(alert).to_contain_text("The terms have changed")
        [before] = rows(admin, ProviderConnection)
        [item] = plaid.items.values()

        # Whoever skips the approval at the bank can share them again.
        agree.click()
        assert not sent
        at_plaid("Finish")
        expect(done).to_contain_text(f"Investments from {BANK} are shared")
        expect(done).to_be_focused()
        assert len(sent) == 1
        expect(card).to_contain_text("on the way")
        expect(share).to_have_count(0)
        page.goto(url + "/investments")
        expect(holdings).to_contain_text("are on the way")
        page.goto(url + "/accounts")
        expect(card).to_contain_text("on the way")
        update()
        expect(card).to_contain_text("found no investments", timeout=15_000)
        expect(card).to_contain_text("Connected")
        item.consented.add("investments")
        item.holdings = [holding("fund", 2.0, 4.0), holding("usd", 2.5, 1.0)]
        share.click()
        agree.click()
        at_plaid("Finish")
        expect(done).to_contain_text(f"Investments from {BANK} are shared")

        # The Investments page says that they are on the way, then shows them.
        page.goto(url + "/investments")
        expect(holdings).to_contain_text("are on the way")
        expect(holdings).to_contain_text("without a list of holdings")
        shot(page, f"holdings-waiting-{width}")
        update()
        page.reload()
        expect(holdings).to_contain_text("Synthetic Index Fund")
        expect(holdings).to_contain_text("$10.50")
        expect(holdings).not_to_contain_text("on the way")
        page.goto(url + "/accounts")
        expect(card).to_contain_text("Investments last updated")
        shot(page, f"shared-{width}")
        [after] = rows(admin, ProviderConnection)
        assert after.id == before.id and len(plaid.items) == 1
        card.get_by_role("button", name=f"Disconnect {BANK}").click()
        both = "balances, transactions and investments"
        expect(card).to_contain_text(f"stops reading new {both}")
        expect(card).to_contain_text(f"with all {both} read so far")
        browser.close()


LIST = "**/api/private/v1/connections"


def send_late(answer: Request) -> None:
    """Let an answer through after the page has given up on it."""
    reply = httpx.request(
        answer.method, answer.url, headers=answer.headers, content=answer.post_data
    )
    assert reply.status_code == 200


@pytest.mark.parametrize(("width", "at_once"), [(360, False), (1280, True)])
def test_browser_possible_copies(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    banks: None,
    plaid: FakePlaid,  # noqa: F811
    deliver: Callable[[], None],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    width: int,
    at_once: bool,
) -> None:
    """The bank gives two accounts new IDs. One is the same, the other is not."""
    _, issuer = auth
    plaid.history = []
    renamed = CHECKING | {"account_id": "chk-2", "name": "Main Checking"}
    rollover = BROKERAGE | {"account_id": "ira-2", "name": "Rollover IRA"}
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = open_accounts(browser, url, plaid, width, [CHECKING, BROKERAGE])
        main = sheet_of(page)
        done = (
            main.get_by_role("region", name="Your banks", exact=True)
            .get_by_role("status")
            .first
        )
        card = main.get_by_role("article", name=BANK)
        checking = main.get_by_role("article", name="Is Main Checking an account")
        ira = main.get_by_role("article", name="Is Rollover IRA an account")
        confirm = main.get_by_role("group", name="Confirm your answer")
        ask = "Answer the question"

        def worth(amount: str, warned: bool) -> None:
            page.goto(url + "/overview")
            headline = page.locator(".scene")
            expect(headline).to_contain_text(amount)
            expect(headline.get_by_role("link", name=ask)).to_have_count(int(warned))
            page.goto(url + "/trends")
            trends = page.get_by_role("main")
            expect(trends).to_contain_text("accounts included")
            expect(trends.get_by_role("link", name=ask)).to_have_count(int(warned))
            page.goto(url + "/overview")
            expect(headline).to_contain_text(amount)

        pick(page, "Connect a bank")
        main.get_by_role("button", name="I agree").click()
        page.get_by_role("dialog").get_by_role("button", name="Finish").click()
        expect(card).to_be_visible()
        deliver()
        worth("$21.00", False)
        plaid.item().accounts = [account(renamed), account(rollover)]
        set_state(admin, "paused")
        page.goto(url + "/accounts")
        card.get_by_role("button", name=f"Try again: {BANK}").click()
        expect(checking).to_be_visible()
        deliver()

        # Every total says that money is missing, and leads to the question.
        worth("$21.00", True)
        shot(page, f"copies-overview-{width}")
        page.goto(url + "/investments")
        investments = page.get_by_role("main")
        expect(investments).to_contain_text(re.compile("1 account is left out"))
        shot(page, f"copies-investments-{width}")
        investments.get_by_role("link", name="See your banks").first.click()

        expect(checking).to_contain_text("Number ends in 0001")
        expect(checking).to_contain_text("Everyday Checking")
        expect(checking).to_contain_text("Last balance $10.50")
        expect(checking.get_by_text("Number ends in 0001")).to_have_count(2)
        everyday = main.get_by_role("article", name="Everyday Checking", exact=True)
        expect(everyday).to_contain_text("Checking · Ends in 0001")
        shot(page, f"copies-{width}")
        checking.get_by_role("button", name="Same as Everyday Checking").click()
        expect(confirm).to_be_focused()
        expect(confirm).to_contain_text("you can usually change it")
        shot(page, f"copies-confirm-{width}")
        confirm.get_by_role("button", name="Go back").click()
        expect(checking.get_by_role("heading")).to_be_focused()
        assert len(rows(admin, PossibleCopy)) == 2

        # An answer that never arrived can be given again.
        copies = "**/possible-copies/*"
        slow: list[Request] = []

        def hold(route: Route) -> None:
            slow.append(route.request)
            route.fulfill(status=503, json={})

        page.route(copies, hold, times=1)
        checking.get_by_role("button", name="Same as Everyday Checking").click()
        confirm.get_by_role("button", name="Confirm: same account").click()
        expect(checking.get_by_role("alert")).to_contain_text("could not confirm")
        expect(checking.get_by_role("alert")).to_be_focused()
        if at_once:
            # It gets through late, and the page learns so with the next answer.
            page.route(LIST, lambda route: route.abort())
            send_late(slow[0])
        else:
            checking.get_by_role("button", name="Same as Everyday Checking").click()
            confirm.get_by_role("button", name="Confirm: same account").click()
            expect(done).to_contain_text("Everyday Checking goes on with the new")
            expect(done).to_be_focused()
            expect(checking).to_have_count(0)

        # One that got through is not asked again, although its answer was lost.
        def lose_reply(route: Route) -> None:
            assert route.fetch().status == 200
            route.abort()

        if not at_once:
            page.route(copies, lose_reply, times=1)
        ira.get_by_role("button", name="A different account").click()
        expect(confirm).to_contain_text("its money counts twice")
        confirm.get_by_role("button", name="Confirm: different account").click()
        expect(done).to_contain_text("Added Rollover IRA as a different account")
        if at_once:
            expect(done).to_contain_text("Everyday Checking goes on with the new")
            expect(done).not_to_contain_text("Also added")
            expect(done).to_be_focused()
            expect(checking).to_have_count(0)
            page.unroute(LIST)
        expect(ira).to_have_count(0)
        added = main.get_by_role("article", name="Rollover IRA")
        expect(added).to_be_visible()
        deliver()
        expect(added).to_contain_text("$10.50", timeout=15_000)
        assert all(copy.answered_at for copy in rows(admin, PossibleCopy))
        worth("$31.50", False)

        # Both answers were wrong. The page says so until the worker has changed them.
        page.goto(url + "/accounts")
        # Its account shows the bank's new name by now.
        expect(card).to_contain_text(
            "You said that Main Checking is the same account as one you had."
        )
        change = card.get_by_role("button", name=re.compile("about Main Checking"))
        again = main.get_by_role("article", name=re.compile("answer about"))
        change.click()
        expect(again.get_by_role("heading")).to_be_focused()
        expect(again.get_by_role("button", name=re.compile("Same as"))).to_have_count(0)
        shot(page, f"answer-again-{width}")
        again.get_by_role("button", name="Keep my answer").click()
        expect(card.get_by_role("heading", name=BANK)).to_be_focused()
        change.click()
        again.get_by_role("button", name="A different account").click()
        expect(confirm).to_contain_text("becomes an account of its own")
        shot(page, f"answer-again-confirm-{width}")
        confirm.get_by_role("button", name="Confirm: different account").click()
        expect(done).to_contain_text("Your answer about Main Checking is changed")
        expect(done).to_be_focused()
        expect(card).to_contain_text("aadaa is changing it now")
        shot(page, f"answer-changing-{width}")
        # The worker failed each time, so the owner asks once more.
        with admin.begin() as conn:
            conn.exec_driver_sql(
                "UPDATE possible_copies SET change_asked_at = now() - interval '2 h' "
                "WHERE change_asked_at IS NOT NULL"
            )
        page.reload()
        expect(card).to_contain_text("aadaa could not change it yet")
        shot(page, f"answer-late-{width}")
        change.click()
        page.route(copies, hold, times=1)
        again.get_by_role("button", name="A different account").click()
        confirm.get_by_role("button", name="Confirm: different account").click()
        # The list shows the answer from before, which says nothing about this one.
        expect(again.get_by_role("alert")).to_contain_text("could not confirm")
        pick(page, "Enter by hand")
        expect(main.get_by_text("Connect a bank")).to_have_count(0)
        name = main.get_by_label("Account name")
        name.focus()
        with page.expect_response(LIST):
            send_late(slow[-1])
        expect(name).to_be_focused()
        main.get_by_role("button", name="Cancel").click()
        expect(done).to_contain_text("answer about Main Checking is changed")
        expect(again).to_have_count(0)
        expect(card).to_contain_text("aadaa is changing it now")
        main_checking = main.get_by_role("article", name="Main Checking", exact=True)
        # Until then the one account goes by the bank's new name. Then there are two.
        expect(main_checking).to_have_count(1)
        expect(everyday).to_have_count(0)
        deliver()
        expect(everyday).to_contain_text("$10.50", timeout=15_000)
        expect(main_checking).to_contain_text("$10.50")
        expect(card).not_to_contain_text("aadaa is changing it now")
        worth("$42.00", False)

        page.goto(url + "/accounts")
        card.get_by_role("button", name=re.compile("about Rollover IRA")).click()
        page.route(copies, lose_reply, times=1)
        again.get_by_role("button", name="Same as Synthetic IRA").click()
        expect(confirm).to_contain_text("The separate account for Rollover IRA is")
        confirm.get_by_role("button", name="Confirm: same account").click()
        expect(done).to_contain_text("Your answer about Rollover IRA is changed")
        before = main.get_by_role("article", name="Synthetic IRA")
        expect(before).to_be_visible()
        expect(added).to_be_visible()
        deliver()
        # One is left, by the bank's new name.
        expect(before).to_have_count(0, timeout=15_000)
        expect(added).to_have_count(1)
        shot(page, f"answers-changed-{width}")
        worth("$31.50", False)
        browser.close()


@pytest.mark.parametrize("width", [360, 1280])
def test_browser_typed_in_account(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    banks: None,
    plaid: FakePlaid,  # noqa: F811
    deliver: Callable[[], None],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    width: int,
) -> None:
    """Two banks bring an account that may be the one that the owner typed in."""
    _, issuer = auth
    plaid.history = []
    shapes = [CHECKING]
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = open_accounts(browser, url, plaid, width, shapes)
        main = sheet_of(page)
        section = main.get_by_role("region", name="Your banks", exact=True)
        done = section.get_by_role("status").first
        confirm = main.get_by_role("group", name="Confirm your answer")
        mine = main.get_by_role("article", name="My checking")
        question = main.get_by_role("article", name="Is Everyday Checking an account")
        other = main.get_by_role("article", name="Is Joint Checking an account")
        cards = section.get_by_role("article", name=BANK)

        def worth(amount: str, warned: bool) -> None:
            page.goto(url + "/overview")
            headline = page.locator(".scene")
            expect(headline).to_contain_text(amount)
            ask = "Answer the question"
            expect(headline.get_by_role("link", name=ask)).to_have_count(int(warned))

        pick(page, "Enter by hand")
        main.get_by_label("Account name").fill("My checking")
        main.get_by_label("Amount").fill("100")
        main.get_by_role("button", name="Save account").click()
        expect(mine).to_contain_text("$100.00")
        for number in (1, 2):
            pick(page, "Connect a bank")
            main.get_by_role("button", name="I agree").click()
            page.get_by_role("dialog").get_by_role("button", name="Finish").click()
            expect(cards).to_have_count(number)
            shapes[:] = [
                CHECKING
                | {"account_id": "joint", "name": "Joint Checking", "mask": "0009"}
            ]
        deliver()
        worth("$100.00", True)

        page.goto(url + "/accounts")
        expect(other).to_be_visible()
        expect(question).to_contain_text("it looks like one you typed in")
        expect(question).to_contain_text("Already here, typed in")
        shot(page, f"typed-in-{width}")
        question.get_by_role("button", name="Same as My checking").click()
        expect(confirm).to_contain_text("My checking is archived and keeps its history")
        expect(confirm).to_contain_text("a different account is left for Joint")
        shot(page, f"typed-in-confirm-{width}")
        confirm.get_by_role("button", name="Confirm: same account").click()
        expect(done).to_contain_text("which takes over from My checking")
        expect(done).to_contain_text("Also added as a different account: Joint")
        expect(done).to_be_focused()
        expect(question).to_have_count(0)
        # The answer settled the question of the other bank too.
        expect(other).to_have_count(0)
        expect(mine.get_by_role("button", name="Archive")).to_have_count(0)
        # The bank's balance is still on its way, and the page's parts still add up.
        main.get_by_role("button", name="Archived accounts").click()
        expect(mine).to_contain_text("counts until your bank’s first balance arrives")
        expect(page.locator(".scene")).to_contain_text("$100.00")
        expect(main).not_to_contain_text("do not match")
        deliver()
        everyday = main.get_by_role("article", name="Everyday Checking")
        expect(everyday).to_contain_text("$10.50", timeout=15_000)
        expect(mine).to_contain_text("does not count in your totals")
        shot(page, f"typed-in-answered-{width}")
        worth("$21.00", False)

        # It was another account after all, so all of them count, without a wait.
        page.goto(url + "/accounts")
        section.get_by_role(
            "button", name=re.compile("about Everyday Checking")
        ).click()
        again = main.get_by_role("article", name=re.compile("answer about"))
        expect(again).to_contain_text("is the same account as My checking")
        again.get_by_role("button", name="A different account").click()
        expect(confirm).to_contain_text("My checking counts again")
        shot(page, f"typed-in-change-{width}")
        confirm.get_by_role("button", name="Confirm: different account").click()
        expect(done).to_contain_text("totals follow it now")
        expect(mine).to_contain_text("$100.00")
        expect(mine.get_by_role("button", name="Archive")).to_be_visible()
        worth("$121.00", False)
        browser.close()


def test_browser_copies_of_one_account(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    banks: None,
    plaid: FakePlaid,  # noqa: F811
    deliver: Callable[[], None],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two accounts share a name, and one answer settles another question."""
    _, issuer = auth
    plaid.history = []
    balances = {"current": 99, "available": None, "iso_currency_code": "USD"}
    twin = CHECKING | {"account_id": "twin", "mask": "0002", "balances": balances}
    new = [
        CHECKING | {"account_id": f"new-{name}", "name": name, "mask": mask}
        for name, mask in (("Main", "0003"), ("Side", "0004"), ("Third", "0005"))
    ]
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = open_accounts(browser, url, plaid, 360, [CHECKING, twin])
        main = sheet_of(page)
        done = (
            main.get_by_role("region", name="Your banks", exact=True)
            .get_by_role("status")
            .first
        )
        confirm = main.get_by_role("group", name="Confirm your answer")

        def question(name: str) -> Locator:
            return main.get_by_role("article", name=f"Is {name} an account")

        pick(page, "Connect a bank")
        main.get_by_role("button", name="I agree").click()
        page.get_by_role("dialog").get_by_role("button", name="Finish").click()
        expect(main.get_by_role("article", name=BANK)).to_be_visible()
        deliver()
        plaid.item().accounts = [account(row) for row in new]
        set_state(admin, "paused")
        page.goto(url + "/accounts")
        main.get_by_role("button", name=f"Try again: {BANK}").click()
        expect(question("Third")).to_be_visible()
        # The bank asks for a new sign-in before the owner has answered.
        set_state(admin, "reauth_required")
        page.goto(url + "/accounts")

        same = question("Main").get_by_role("button", name="Same as Everyday Checking")
        expect(same).to_have_count(2)
        same.filter(has_text="(ends in 0002)").click()
        expect(confirm).to_contain_text("Everyday Checking (ends in 0002)")
        expect(confirm).not_to_contain_text("Third")
        confirm.get_by_role("button", name="Confirm: same account").click()
        expect(done).to_contain_text("start once the bank below works again")

        question("Side").get_by_role("button", name="Same as").click()
        expect(confirm).to_contain_text("only a different account is left for Third")
        shot(page, "copies-settled-too-360")

        # The answer gets through only after the page could not confirm it.
        slow: list[Request] = []

        def hold(route: Route) -> None:
            slow.append(route.request)
            route.fulfill(status=503, json={})

        page.route("**/possible-copies/*", hold, times=1)
        confirm.get_by_role("button", name="Confirm: same account").click()
        problem = question("Side").get_by_role("alert")
        expect(problem).to_contain_text("could not confirm")
        expect(problem).to_be_focused()
        send_late(slow[0])
        # It waits for the owner to finish something else first, and leaves the focus.
        pick(page, "Connect a bank")
        agree = main.get_by_role("button", name="I agree")
        expect(agree).to_be_visible()
        page.wait_for_timeout(5_000)
        expect(agree).to_be_visible()
        main.get_by_role("button", name="Cancel").click()
        expect(done).to_contain_text("start once the bank below works again")
        expect_managing(page)
        expect(question("Side")).to_have_count(0)
        expect(done).to_contain_text("Also added as a different account: Third.")
        expect(question("Third")).to_have_count(0)
        assert all(copy.answered_at for copy in rows(admin, PossibleCopy))
        browser.close()


@pytest.mark.parametrize(
    ("since", "says"),
    [
        ({}, "are shared, and an update is on its way"),
        ({"holdings_state": "unsupported"}, "its last update found none"),
        (
            {
                "state": "disconnected",
                "next_attempt_at": None,
                "withdrawn_at": sa.func.now(),
            },
            "stopped reading",
        ),
    ],
)
def test_browser_unclear_sharing(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    banks: None,
    plaid: FakePlaid,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    since: dict[str, object],
    says: str,
) -> None:
    """The same consent is sent again, and the page finds out what became of it."""
    _, issuer = auth
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = open_accounts(browser, url, plaid, 390, [BROKERAGE])
        card = sheet_of(page).get_by_role("article", name=BANK)
        window = page.get_by_role("dialog", name="Pretend Plaid")
        pick(page, "Connect a bank")
        page.get_by_role("button", name="I agree").click()
        window.get_by_role("button", name="Finish").click()
        expect(card).to_be_visible()

        sent: list[str | None] = []
        silent = True

        def keep_silent(route: Route) -> None:
            if not silent or "/consent/" in route.request.url:
                return route.fallback()
            if route.request.method == "POST":
                sent.append(route.request.post_data)
                if len(sent) == 1:
                    assert route.fetch().status == 200
            route.fulfill(status=503, json={})

        page.route(LIST, keep_silent)
        page.route("**/api/private/v1/connections/*/investments", keep_silent)
        card.get_by_role("button", name="Share investments").click()
        card.get_by_role("button", name="I agree").click()
        window.get_by_role("button", name="Finish").click()
        expect(card).to_contain_text("Confirming with your bank")
        alert = card.get_by_role("alert")
        until(page, alert.count)
        expect(alert).to_contain_text("we don’t know yet")
        expect(alert).to_be_focused()
        asked = len(sent)
        card.get_by_role("button", name="Check again").click()
        expect(alert).to_have_count(0)
        until(page, alert.count)
        assert len(sent) > asked and len(set(sent)) == 1

        # The page finds out by itself once answers arrive again.
        expect(card).to_contain_text("are not shared")
        if since:
            with admin.begin() as conn:
                conn.execute(sa.update(ProviderConnection).values(**since))
        silent = False
        done = page.get_by_role("status").filter(has_text=says)
        until(page, done.count)
        expect(done).to_be_focused()
        expect(card.get_by_role("button", name="Check again")).to_have_count(0)
        again = card.get_by_role("button", name="Share investments")
        expect(again).to_have_count(1 if "holdings_state" in since else 0)
        assert len(plaid.items) == 1
        browser.close()


def test_browser_demo_loads_no_plaid_code() -> None:
    with web_server("http://127.0.0.1:1") as url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        scripts: list[str] = []
        addresses: list[str] = []
        page.on("request", lambda request: addresses.append(request.url))
        page.on(
            "response",
            lambda r: (
                scripts.append(r.text())
                if r.request.resource_type == "script"
                else None
            ),
        )
        for path in (
            "/overview",
            "/overview/recurring",
            "/accounts",
            "/investments",
            "/transactions",
            "/settings",
        ):
            page.goto(url + path, wait_until="networkidle")
            expect(page.get_by_text("Demo", exact=True)).to_be_visible()
        for ours in (
            "cdn.plaid.com",
            "connections/link-token",
            "To see what is in it",
        ):
            assert scripts and not any(ours in script for script in scripts)
        assert not any("plaid" in address for address in addresses)
        browser.close()
