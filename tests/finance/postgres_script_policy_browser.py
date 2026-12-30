"""What the browser refuses to load or contact, on the demo and signed in.

Plaid's script is a stand-in. The real one was tried by hand, see ADR 0035.
"""

import json
import os
import re
import sys
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import BrowserContext, Page, Route, expect, sync_playwright
from postgres import admin, demo, server, web_server  # noqa: F401
from postgres_sign_in_browser import (  # noqa: F401
    USERS,
    PretendAuth,
    auth,
    profile,
    running,
    sign_in,
)
from sqlalchemy import Engine

from database.history import seed_history
from database.portfolio import seed_portfolio
from database.seed import seed

PAGES = {
    "/overview": "Overview",
    "/overview/recurring": "Recurring payments",
    "/transactions": "Transactions",
    "/transactions/import": None,
    "/accounts": "Accounts",
    "/investments": "Investments",
    "/settings": "Settings",
}
LINK_SCRIPT = "https://cdn.plaid.com/link/v2/stable/link-initialize.js"
LINK_WINDOW = "https://cdn.plaid.com/link/v2/stable/link.html"
ROBOT_CHECK = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit"
# Asks once, and shows its question in a frame of its own address.
ROBOT_CHECK_STAND_IN = """window.turnstile = {
    render: (place, options) => {
        const frame = document.createElement("iframe");
        frame.src = "https://challenges.cloudflare.com/question";
        frame.title = "Robot check " + options.sitekey;
        place.append(frame);
        options["before-interactive-callback"]();
        window.answer = () => options.callback("synthetic-token");
        return "check-1";
    },
    remove: () => {},
};"""
ELSEWHERE = "https://elsewhere.example.test"

# Each tries one thing as an injected script would, and says whether it worked.
INLINE = """() => {
    const script = document.createElement("script");
    script.textContent = "window.injected = true";
    document.head.append(script);
    return window.injected === true;
}"""
HANDLER = """() => {
    const button = document.createElement("button");
    button.setAttribute("onclick", "window.handled = true");
    button.click();
    return window.handled === true;
}"""
SCRIPT = """(src) => new Promise((resolve) => {
    const script = document.createElement("script");
    script.src = src;
    script.onload = () => resolve(true);
    script.onerror = () => resolve(false);
    document.head.append(script);
})"""
CONTACT = "(url) => fetch(url, { mode: 'no-cors' }).then(() => true, () => false)"
IMAGE = """(src) => new Promise((resolve) => {
    const image = new Image();
    image.onload = () => resolve(true);
    image.onerror = () => resolve(false);
    image.src = src;
})"""
FRAME = """(src) => new Promise((resolve) => {
    let refused = false;
    document.addEventListener("securitypolicyviolation", (event) => {
        refused ||= event.effectiveDirective === "frame-src";
    });
    const frame = document.createElement("iframe");
    frame.onload = () => setTimeout(() => resolve(!refused), 100);
    frame.src = src;
    document.body.append(frame);
})"""


def answer_for_others(context: BrowserContext) -> None:
    """Every other site would answer, so only the browser can be what refuses."""
    picture = '<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>'

    def answer(route: Route) -> None:
        path = urlsplit(route.request.url).path
        if path.endswith(".js"):
            route.fulfill(content_type="text/javascript", body="")
        elif path.endswith(".svg"):
            route.fulfill(content_type="image/svg+xml", body=picture)
        else:
            route.fulfill(content_type="text/html", body="")

    context.route(re.compile(r"^https://"), answer)


def watch(page: Page) -> list[str]:
    """What the browser refused, as it says in the console."""
    refused: list[str] = []
    page.on(
        "console",
        lambda message: (
            refused.append(message.text)
            if "Content Security Policy" in message.text
            else None
        ),
    )
    return refused


def policy(page: Page, address: str) -> str:
    opened = page.goto(address, wait_until="networkidle")
    assert opened
    return opened.headers["content-security-policy"]


def assert_injected_code_is_stopped(page: Page) -> None:
    assert not page.evaluate(INLINE)
    assert not page.evaluate(HANDLER)
    for address in (f"{ELSEWHERE}/a.js", "https://cdn.plaid.com/other.js"):
        assert not page.evaluate(SCRIPT, address), address
    for address in (ELSEWHERE, "https://other.supabase.co/auth/v1/user"):
        assert not page.evaluate(CONTACT, address), address
    assert not page.evaluate(IMAGE, f"{ELSEWHERE}/a.svg?stolen")
    assert not page.evaluate(FRAME, ELSEWHERE)


def assert_opener_has_no_hold(context: BrowserContext, url: str) -> None:
    """A page that opened ours can't send our tab to another address later."""
    other = context.new_page()
    other.goto(ELSEWHERE)
    with other.expect_popup() as popup:
        other.evaluate("(url) => { window.ours = window.open(url); }", url)
    ours = popup.value
    ours.wait_for_load_state()
    assert ours.evaluate("window.opener") is None
    assert other.evaluate("window.ours.closed")
    ours.close()
    other.close()


def assert_bank_page_reaches_plaid(page: Page) -> None:
    """Plaid's window opens the bank's own page, which must be able to answer it."""
    [plaid] = [frame for frame in page.frames if frame.url == LINK_WINDOW]
    plaid.evaluate(
        "addEventListener('message', (event) => { window.heard = event.data })"
    )
    with page.expect_popup() as popup:
        plaid.evaluate("(url) => { window.bank = window.open(url); }", ELSEWHERE)
    popup.value.wait_for_load_state()
    popup.value.evaluate("window.opener.postMessage('done', '*')")
    for _ in range(50):
        if plaid.evaluate("window.heard === 'done'"):
            break
        page.wait_for_timeout(100)
    assert plaid.evaluate("window.heard === 'done' && !window.bank.closed")
    popup.value.close()


def test_browser_demo_loads_only_its_own_code(demo: Engine) -> None:  # noqa: F811
    seed(demo)
    seed_history(demo)
    seed_portfolio(demo)
    api = [sys.executable, "-m", "uvicorn", "finance_api:app", "--host", "127.0.0.1"]
    with (
        server(api, dict(os.environ)) as api_url,
        web_server(api_url) as url,
        sync_playwright() as playwright,
    ):
        context = playwright.chromium.launch().new_context()
        answer_for_others(context)
        page = context.new_page()
        refused = watch(page)
        for path, title in PAGES.items():
            sent = policy(page, url + path)
            assert "plaid.com" not in sent and "supabase" not in sent
            if title:
                expect(page.get_by_role("heading", level=1)).to_have_text(title)
        # The menu only works once the page's scripts have run.
        page.get_by_role("link", name="Overview").first.click()
        expect(page.get_by_role("heading", level=1)).to_have_text("Overview")
        expect(page.get_by_role("main")).to_contain_text("$26,929.52")
        assert refused == []

        # The pages that Next.js could build ahead of time get their nonce too.
        for path in ("/", "/privacy", "/does-not-exist"):
            nonces = {
                re.findall(r"'nonce-([^']+)'", policy(page, url + path))[0]
                for _ in range(2)
            }
            assert len(nonces) == 2
            assert refused == []
        for address in (LINK_SCRIPT, LINK_WINDOW):
            assert not page.evaluate(CONTACT, address)
        assert not page.evaluate(SCRIPT, LINK_SCRIPT)
        assert not page.evaluate(FRAME, LINK_WINDOW)
        assert_injected_code_is_stopped(page)
        assert_opener_has_no_hold(context, url + "/overview")
        # Opened as pages of their own, these would be ours, but without any limits.
        code = page.locator("script[src]").first.get_attribute("src")
        for path in ("/api/private/v1/accounts", str(code)):
            sent = page.request.get(url + path).headers["content-security-policy"]
            assert sent == "default-src 'none'; frame-ancestors 'none'", path


def test_browser_private_pages_load_only_known_code(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, issuer = auth
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        context = playwright.chromium.launch().new_context()
        answer_for_others(context)
        page = context.new_page()
        refused = watch(page)
        page.goto(url + "/sign-in")
        sign_in(page, next(iter(USERS)))
        for path in PAGES:
            policy(page, url + path)
            expect(profile(page)).to_be_visible()
        # Someone who is signed in leaves the homepage before it is drawn.
        page.goto(url)
        page.wait_for_url("**/overview")
        assert page.evaluate(SCRIPT, LINK_SCRIPT)
        assert page.evaluate(FRAME, LINK_WINDOW)
        assert_bank_page_reaches_plaid(page)
        for host in ("sandbox", "production"):
            assert page.evaluate(CONTACT, f"https://{host}.plaid.com/link/heartbeat")
        assert page.evaluate(CONTACT, issuer + "/user")
        assert page.evaluate(IMAGE, "https://cdn.plaid.com/a.svg?size=1")
        assert refused == []
        assert_injected_code_is_stopped(page)
        # So the lists above were empty for the right reason.
        assert len(refused) >= 6


def test_browser_asks_for_a_person_before_a_code(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, issuer = auth
    site_key = "1x00000000000000000000AA"
    monkeypatch.setenv("TURNSTILE_SITE_KEY", site_key)
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        context = playwright.chromium.launch().new_context()
        answer_for_others(context)
        page = context.new_page()
        refused = watch(page)
        loaded: list[str] = []
        page.on("request", lambda request: loaded.append(request.url))
        # The homepage already loads the sign-in code when an old session is left.
        page.goto(url)
        page.evaluate("localStorage.setItem('aadaa-session', '{}')")
        page.reload()
        page.get_by_role("link", name="Sign in").first.click()
        button = page.get_by_role("button", name="Email me a code")
        page.get_by_label("Email address").fill(next(iter(USERS)))
        # Nothing comes from Cloudflare before somebody signs in.
        assert ROBOT_CHECK not in loaded
        context.route(ROBOT_CHECK, lambda route: route.abort())
        button.click()
        expect(page.get_by_role("alert").first).to_contain_text("not a robot")
        assert not [x for x in loaded if x.endswith("/otp")]

        context.unroute(ROBOT_CHECK)
        context.route(
            ROBOT_CHECK,
            lambda route: route.fulfill(
                content_type="text/javascript", body=ROBOT_CHECK_STAND_IN
            ),
        )
        button.click()
        question = page.get_by_title(f"Robot check {site_key}")
        expect(question).to_be_visible()
        expect(page.get_by_role("status").first).to_contain_text("not a robot")

        busy = page.locator("[aria-busy=true]")
        expect(busy).to_have_count(0)
        # Whoever reads the privacy page first can start again afterwards.
        page.get_by_role("link", name="privacy policy").click()
        page.wait_for_url("**/privacy")
        page.go_back()
        expect(page.get_by_label("Email address")).to_be_enabled()
        expect(page.locator("main [role=alert]")).to_have_count(0)
        page.get_by_label("Email address").fill(next(iter(USERS)))
        expect(button).to_be_enabled()
        button.click()
        expect(question).to_be_visible()
        with page.expect_request("**/otp") as asked:
            page.evaluate("window.answer()")
        sent = json.loads(asked.value.post_data or "{}")
        assert sent["gotrue_meta_security"] == {"captcha_token": "synthetic-token"}
        expect(question).to_be_hidden()
        expect(page.get_by_label("Code from the email")).to_be_visible()
        assert refused == []
