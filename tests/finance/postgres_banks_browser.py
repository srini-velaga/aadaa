"""Connecting, repairing and disconnecting a bank, through Next.js and the private API.

Plaid's API and its sign-in window are both stand-ins. They cannot show how the real
window behaves. See ADR 0021.
"""

import base64
import os
import re
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from typing import Any

import httpx
import postgres_sign_in_browser
import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from playwright.sync_api import Browser, Page, Route, expect, sync_playwright
from postgres import admin, web_server  # noqa: F401
from postgres_linking import (  # noqa: F401
    CARD,
    CHECKING,
    SECRET,
    FakePlaid,
    bank,
    deliver,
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
    running,
    sign_in,
)
from sqlalchemy import Engine

from database.credentials import KeyRing
from database.models import BankConsent, ProviderConnection

BANK = "Synthetic Harbor Bank"
CDN = "https://cdn.plaid.com/**"
LINK_SCRIPT = "https://cdn.plaid.com/link/v2/stable/link-initialize.js"
# Before the API starts, send Plaid's requests to the pretend server.
TO_PRETEND_PLAID = """
import os, providers.plaid_http
providers.plaid_http.SANDBOX = os.environ["PRETEND_PLAID"]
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
    page.goto(url + "/sign-in")
    sign_in(page, next(iter(USERS)))
    page.goto(url + "/accounts")
    return page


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
        main = page.get_by_role("main")
        section = main.get_by_role("region", name="Your banks")
        connect = section.get_by_role("button", name="Connect a bank")
        panel = main.get_by_role("region", name="Connect a bank")
        agree = panel.get_by_role("button", name="I agree")
        alert = section.get_by_role("alert")
        done = section.get_by_role("status").first
        window = page.get_by_role("dialog", name="Pretend Plaid")
        card = section.get_by_role("article", name=BANK)

        def at_plaid(choice: str) -> None:
            window.get_by_role("button", name=choice).click()

        # Reading the terms loads nothing from Plaid and stores nothing.
        expect(section).to_contain_text("No bank is connected")
        connect.click()
        expect(panel.get_by_role("heading")).to_be_focused()
        expect(panel).to_contain_text("aadaa can only read")
        shot(page, f"terms-{width}")
        assert not any("plaid.com" in address for address in addresses)
        assert rows(admin, BankConsent) == []
        panel.get_by_role("button", name="Cancel").click()
        expect(connect).to_be_focused()

        # Each way to stop says that nothing was connected, and offers another try.
        connect.click()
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
        expect(card).to_contain_text("Everyday Checking, Rewards Card")
        account = main.get_by_role("article", name="Everyday Checking")
        expect(account).to_contain_text("Unavailable")
        expect(account.get_by_role("button", name="Archive")).to_have_count(0)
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
        page.route("**/api/private/v1/connections", held.append, times=1)
        page.reload()
        expect(account).to_contain_text("$10.50")
        deliver()
        held[0].continue_()
        expect(card).to_contain_text("Connected")
        expect(account).to_contain_text("$12.25")

        # Connecting it again names the connection and needs a separate choice.
        connect.click()
        agree.click()
        at_plaid("Finish")
        expect(alert).to_contain_text(f"{BANK} seems to be connected already")
        shot(page, f"duplicate-{width}")
        assert len(stored()) == 1
        panel.get_by_role("button", name="Don’t connect it").click()
        expect(connect).to_be_focused()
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
        expect(card.get_by_role("button")).to_have_count(0)
        deliver()
        expect(card).to_contain_text("Access to this bank has ended", timeout=15_000)
        assert not plaid.items
        expect(account).to_contain_text("$12.25")
        shot(page, f"disconnected-{width}")

        # Its accounts still count, so connecting it as new first asks to archive them.
        connect.click()
        agree.click()
        at_plaid("Finish")
        expect(alert).to_contain_text("Archive those accounts first")
        panel.get_by_role("button", name="Don’t connect it").click()
        for name in ("Everyday Checking", "Rewards Card"):
            row = main.get_by_role("article", name=name)
            row.get_by_role("button", name="Archive").click()
            row.get_by_role("button", name="Confirm archive").click()
            expect(row).to_have_count(0)
        expect(card).to_have_count(0)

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
        main = page.get_by_role("main")
        cards = main.get_by_role("article", name=BANK)
        window = page.get_by_role("dialog", name="Pretend Plaid")
        connect = main.get_by_role("button", name="Connect a bank")

        def connect_again() -> None:
            connect.click()
            main.get_by_role("button", name="I agree").click()
            window.get_by_role("button", name="Finish").click()

        connect_again()
        expect(cards).to_have_count(1)
        set_state(admin, "reauth_required")
        page.reload()
        connect_again()
        expect(main.get_by_role("alert")).to_contain_text("needs your attention")
        main.get_by_role("region", name="Connect a bank").get_by_role(
            "button", name=f"Reconnect {BANK}"
        ).click()
        expect(main).to_contain_text("is connected again")
        assert len(rows(admin, ProviderConnection)) == 1

        connect_again()
        main.get_by_role("button", name="Connect it anyway").click()
        expect(cards).to_have_count(2)
        assert len(plaid.items) == 2

        # Whoever leaves the page in the middle leaves Plaid too.
        connect.click()
        main.get_by_role("button", name="I agree").click()
        expect(window).to_be_visible()
        page.evaluate("history.back()")
        expect(window).to_have_count(0)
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
        page.clock.install()
        page.reload()
        main = page.get_by_role("main")
        section = main.get_by_role("region", name="Your banks")
        card = main.get_by_role("article", name=BANK)
        alert = main.get_by_role("alert")
        window = page.get_by_role("dialog", name="Pretend Plaid")
        connect = main.get_by_role("button", name="Connect a bank")
        agree = main.get_by_role("button", name="I agree")

        def until(done: Callable[[], object]) -> None:
            for _ in range(60):
                if done():
                    return
                page.clock.run_for(2_000)
                page.wait_for_timeout(50)

        # Plaid's script never arrives, and stopping does not wait for it.
        held: list[Route] = []
        page.route(CDN, held.append, times=1)
        connect.click()
        agree.click()
        main.get_by_role("button", name="Stop connecting").click()
        expect(alert).to_contain_text("Nothing was connected")
        held[0].fulfill(body=PRETEND_LINK, content_type="text/javascript")
        page.wait_for_function("window.Plaid")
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
        expect(section).to_contain_text("This can take a minute")
        until(alert.count)
        expect(alert).to_contain_text("We don’t know yet")
        shot(page, "unsure")
        assert stored == [201] and len(asked) > 1
        main.get_by_role("button", name="Close").click()
        expect(section).to_contain_text("may still finish")
        silent = False
        until(card.count)
        expect(card).to_contain_text("First update in progress")
        assert len(rows(admin, ProviderConnection)) == len(plaid.items) == 1

        # It is named as a duplicate on a page that did not know about it.
        page.route(connections, lambda route: route.fulfill(json=[]), times=1)
        page.reload()
        expect(section).to_contain_text("No bank is connected")
        connect.click()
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
        until(alert.count)
        expect(alert).to_contain_text("this may still work")
        # Another try that fails at once does not end the wait for the first one.
        page.route("**/connections/*/resume", lambda r: r.abort(), times=1)
        card.get_by_role("button", name=f"Try again: {BANK}").click()
        expect(alert).to_contain_text("could not be reached")
        set_state(admin, "active")
        until(lambda: "is connected again" in done.inner_text())
        expect(done).to_be_focused()
        expect(alert).to_have_count(0)

        page.route("**/connections/*?confirmation_id=*", cut_off, times=1)
        card.get_by_role("button", name=f"Disconnect {BANK}").click()
        code = card.get_by_label("New code from your authenticator app")
        code.fill(MFA_CODE)
        page.keyboard.press("Enter")
        until(card.get_by_text("may still be disconnected").count)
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
        until(lambda: "its access is being ended" in done.inner_text())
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
        until(lambda: slow)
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
        for path in ("/", "/accounts", "/investments", "/transactions", "/settings"):
            page.goto(url + path, wait_until="networkidle")
            expect(page.get_by_text("Demo", exact=True)).to_be_visible()
        assert scripts and not any("cdn.plaid.com" in script for script in scripts)
        assert not any("plaid" in address for address in addresses)
        browser.close()
