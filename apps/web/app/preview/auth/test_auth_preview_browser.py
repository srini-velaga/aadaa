"""Playwright Chromium regression tests for the sign-in screens, with made-up answers.

Run against the built Next.js app (no backend or database required):
    .venv/bin/python -m pytest -q apps/web/app/preview/auth/test_auth_preview_browser.py
"""

from __future__ import annotations

import os
import re
import socket
import subprocess
import time
import urllib.request
from collections.abc import Generator
from pathlib import Path

import pytest
from playwright.sync_api import Browser, Locator, Page, expect, sync_playwright

WEB_DIR = Path(__file__).resolve().parents[3]
NEXT_BIN = WEB_DIR / "node_modules" / ".bin" / "next"
CODE = "246810"
SCENES = (
    "returning",
    "first",
    "no-passkey",
    "signed-out",
    "expired",
    "canceled",
    "offline",
)
VIEWPORTS: list[tuple[int, int]] = [
    (320, 800),
    (360, 800),
    (390, 844),
    (768, 1024),
    (1440, 900),
]


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_for_server(url: str, timeout: float = 20.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if response.status == 200:
                    return
        except OSError:
            time.sleep(0.25)
    raise RuntimeError(f"Preview server did not become ready at {url}")


def _native_paste(page: Page, text: str) -> None:
    """Trigger a trusted browser paste event via the clipboard and shortcut."""
    page.evaluate(
        "async (value) => { await navigator.clipboard.writeText(value); }",
        text,
    )
    page.keyboard.press("ControlOrMeta+v")


def _server_env() -> dict[str, str]:
    """Return a copy of the environment without database credential variables."""
    blocked_prefixes = ("POSTGRES_", "DEMO_DB_", "PRIVATE_DB_")
    return {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(blocked_prefixes)
    }


def _start_preview_server(port: int) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        [str(NEXT_BIN), "start", "-H", "127.0.0.1", "-p", str(port)],
        cwd=str(WEB_DIR),
        env=_server_env(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


@pytest.fixture(scope="module")
def preview_base_url() -> Generator[str]:
    if not (WEB_DIR / ".next").exists():
        pytest.fail("apps/web/.next not found; run next build before browser tests")
    port = _pick_free_port()
    base_url = f"http://127.0.0.1:{port}"
    server = _start_preview_server(port)
    try:
        _wait_for_server(f"{base_url}/preview/auth")
        yield base_url
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()


@pytest.fixture(scope="module")
def chromium_browser() -> Generator[Browser]:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            yield browser
        finally:
            browser.close()


@pytest.fixture
def page(chromium_browser: Browser) -> Generator[Page]:
    context = chromium_browser.new_context(
        viewport={"width": 390, "height": 844},
        permissions=["clipboard-read", "clipboard-write"],
    )
    try:
        yield context.new_page()
    finally:
        context.close()


def _open(page: Page, base_url: str, scene: str) -> None:
    page.goto(f"{base_url}/preview/auth?scene={scene}", wait_until="networkidle")


def _heading(page: Page, name: str) -> Locator:
    """The only heading of the screen."""
    heading = page.get_by_role("heading")
    expect(heading).to_have_count(1)
    expect(heading).to_have_text(name)
    return heading


def _button(page: Page, name: str) -> Locator:
    return page.get_by_role("button", name=name, exact=True)


def _enter(page: Page, label: str, code: str) -> None:
    field = page.get_by_label(label, exact=True)
    expect(field).to_be_focused()
    field.fill(code)
    page.keyboard.press("Enter")


def test_returning_with_email(page: Page, preview_base_url: str) -> None:
    _open(page, preview_base_url, "returning")
    _heading(page, "Sign in")
    expect(page.get_by_text("By invitation", exact=True)).to_be_visible()
    expect(page.get_by_role("link", name="Privacy policy")).to_be_visible()
    # One choice to make, and no form or list of steps yet.
    expect(page.get_by_role("textbox")).to_have_count(0)
    expect(page.locator("[aria-current=step]")).to_have_count(0)
    expect(_button(page, "Sign in with a passkey")).to_be_enabled()

    _button(page, "Continue with email").press("Enter")
    _heading(page, "Sign in with email")
    email = page.get_by_label("Email address")
    expect(email).to_be_focused()
    assert email.get_attribute("autocomplete") == "email"
    assert email.get_attribute("name") is None
    page.keyboard.press("Enter")
    problem = page.locator("main [role=alert]")
    expect(problem).to_have_text("Enter an email address to continue.")
    expect(email).to_be_focused()
    expect(email).to_have_accessible_description(
        re.compile("Enter an email address to continue.")
    )
    email.fill("alex@example.test")
    page.keyboard.press("Enter")

    _heading(page, "Check your email")
    expect(page.get_by_text("a•••@example.test")).to_be_visible()
    expect(page.get_by_text("alex@example.test")).to_have_count(0)
    _enter(page, "Email code", "000000")
    code = page.get_by_label("Email code", exact=True)
    expect(problem).to_contain_text("wrong or has expired")
    expect(code).to_be_focused()
    expect(code).to_have_accessible_description(re.compile("wrong or has expired"))

    # Another code is asked for, and starts with an empty field.
    _button(page, "Send another code").click()
    notice = page.get_by_role("status").filter(has_text="New code requested")
    expect(notice).to_be_visible()
    expect(code).to_have_value("")
    expect(problem).to_have_count(0)

    # The address stays for whoever mistyped it.
    _button(page, "Change email").dblclick()
    _heading(page, "Sign in with email")
    expect(email).to_have_value("alex@example.test")
    _button(page, "Back").click()
    expect(_heading(page, "Sign in")).to_be_focused()
    _button(page, "Continue with email").click()
    _button(page, "Email me a code").click()
    _enter(page, "Email code", CODE)

    _heading(page, "Open your authenticator")
    field = page.get_by_label("Authenticator code", exact=True)
    assert field.get_attribute("autocomplete") == "one-time-code"
    assert field.get_attribute("inputmode") == "numeric"
    page.get_by_text("Can’t access your app?").click()
    expect(page.get_by_text("contact the person who invited you")).to_be_visible()
    field.click()
    # A digit too many is refused instead of cut off, and spaces are fine.
    _native_paste(page, "2468109")
    assert field.input_value() == "2468109"
    page.keyboard.press("Enter")
    expect(problem).to_contain_text("6 digits")
    expect(field).to_be_focused()
    field.fill("")
    _native_paste(page, "246 810")
    page.keyboard.press("Enter")
    expect(page.get_by_text("Overview opens here.")).to_be_visible()


def test_first_sign_in(page: Page, preview_base_url: str) -> None:
    _open(page, preview_base_url, "first")
    _button(page, "First time here?").click()
    _heading(page, "Welcome to aadaa")
    expect(page.get_by_text("invited email address")).to_be_visible()
    expect(page.get_by_role("link", name="Privacy policy")).to_be_visible()
    page.get_by_label("Email address").fill("alex@example.test")
    _button(page, "Email me a code").click()
    _enter(page, "Email code", CODE)
    expect(_heading(page, "Set up your authenticator")).to_be_focused()
    expect(page.get_by_role("img", name="QR code")).to_have_count(0)
    _button(page, "Show my QR code").click()
    expect(_heading(page, "Set up your authenticator")).to_be_focused()
    expect(page.get_by_role("img", name="QR code")).to_be_visible()
    page.get_by_label("Authenticator code", exact=True).fill(CODE)
    _button(page, "Verify and continue").click()
    expect(_heading(page, "You’re ready")).to_be_focused()
    overview = page.get_by_role("link", name="Go to Overview")
    expect(overview).to_have_attribute("href", "/overview")
    methods = page.get_by_role("link", name="Review sign-in methods")
    expect(methods).to_have_attribute("href", "/settings#sign-in-methods")
    _button(page, "Sign out").click()
    expect(page.get_by_text("You’re signed out.")).to_be_visible()
    expect(_heading(page, "Sign in")).to_be_focused()


def test_passkey_is_canceled(page: Page, preview_base_url: str) -> None:
    _open(page, preview_base_url, "signed-out")
    # The second press of a double click does not cancel it again.
    _button(page, "Sign in with a passkey").dblclick()
    page.wait_for_timeout(200)
    _heading(page, "Use your passkey")
    expect(page.get_by_text("You’re signed out.")).to_have_count(0)
    _button(page, "Cancel").click()
    _heading(page, "Sign in")
    notice = page.get_by_role("alert").filter(has_text="Passkey sign-in was canceled.")
    expect(notice).to_be_focused()
    expect(_button(page, "Try passkey again")).to_be_enabled()
    _button(page, "Continue with email").click()
    expect(page.get_by_label("Email address")).to_be_focused()
    expect(notice).to_have_count(0)
    # The next one is said again.
    _button(page, "Back").click()
    expect(notice).to_have_count(0)
    _button(page, "Sign in with a passkey").click()
    expect(_heading(page, "Use your passkey")).to_be_focused()
    _button(page, "Cancel").click()
    expect(notice).to_be_focused()

    # The device's own prompt can be closed too, which ends in the same place.
    _open(page, preview_base_url, "canceled")
    _heading(page, "Sign in")
    expect(notice).to_be_visible()
    expect(_button(page, "Try passkey again")).to_be_enabled()


def test_passkey_is_unavailable(page: Page, preview_base_url: str) -> None:
    _open(page, preview_base_url, "no-passkey")
    _heading(page, "Sign in with email")
    expect(page.get_by_label("Email address")).to_be_visible()
    tile = page.get_by_role("region", name="Sign in with email")
    expect(tile).not_to_contain_text("passkey")
    # There is nothing to go back to.
    expect(_button(page, "Back")).to_have_count(0)


def test_expired_email_code(page: Page, preview_base_url: str) -> None:
    _open(page, preview_base_url, "expired")
    _heading(page, "This code expired")
    expect(page.get_by_role("textbox")).to_have_count(0)
    _button(page, "Send a new code").click()
    _heading(page, "Check your email")
    expect(page.get_by_label("Email code", exact=True)).to_be_focused()
    _open(page, preview_base_url, "expired")
    _button(page, "Change email").click()
    _heading(page, "Sign in with email")


def test_failure_can_be_tried_again(page: Page, preview_base_url: str) -> None:
    _open(page, preview_base_url, "offline")
    page.get_by_label("Email address").fill("alex@example.test")
    submit = _button(page, "Email me a code")
    submit.click()
    problem = page.locator("main [role=alert]")
    expect(problem).to_contain_text("not available right now")
    expect(problem).to_be_focused()
    # The form is still there, so its own button is the way to try again.
    expect(_button(page, "Retry")).to_have_count(0)
    expect(page.get_by_label("Email address")).to_have_value("alex@example.test")
    submit.click()
    _heading(page, "Check your email")


def test_every_screen_fits(page: Page, preview_base_url: str) -> None:
    """Phones, a desktop, and text twice as large on the smallest phone."""
    long_email = f"a@{'a' * 60}.test"

    def assert_fits(name: str) -> None:
        for width, height in VIEWPORTS:
            page.set_viewport_size({"width": width, "height": height})
            for size in ("100%", "200%") if width == 320 else ("100%",):
                page.evaluate("s => document.documentElement.style.fontSize = s", size)
                # The frame hides what sticks out, so ask the part with the tile too.
                parts = page.evaluate("""() =>
                    [document.documentElement, document.querySelector("main")]
                        .map(part => part.scrollWidth - part.clientWidth)""")
                assert max(parts) <= 0, f"{name} at {width}px and {size}: {parts}"
                small = page.evaluate("""() => [...document.querySelectorAll(
                    "main :is(button, input, a, summary)")]
                    .filter(e => e.getBoundingClientRect().height < 44)
                    .map(e => e.textContent)""")
                assert small == [], f"{name} at {width}px and {size}"
        page.evaluate("document.documentElement.style.fontSize = ''")

    for scheme in ("light", "dark"):
        page.emulate_media(color_scheme=scheme)  # type: ignore[arg-type]
        for scene in SCENES:
            _open(page, preview_base_url, scene)
            assert_fits(scene)
    _open(page, preview_base_url, "first")
    _button(page, "First time here?").click()
    assert_fits("welcome")
    page.get_by_label("Email address").fill(long_email)
    _button(page, "Email me a code").click()
    _heading(page, "Check your email")
    assert_fits("code")
    _enter(page, "Email code", CODE)
    _button(page, "Show my QR code").click()
    assert_fits("setup")
    page.get_by_label("Authenticator code", exact=True).fill(CODE)
    _button(page, "Verify and continue").click()
    _heading(page, "You’re ready")
    assert_fits("ready")


def test_preview_keeps_to_itself(page: Page, preview_base_url: str) -> None:
    problems: list[str] = []
    elsewhere: list[str] = []
    page.on("console", lambda m: problems.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda error: problems.append(str(error)))
    page.on(
        "request",
        lambda r: elsewhere.append(r.url) if "/api/" in r.url else None,
    )
    page.on(
        "request",
        lambda r: (
            None if r.url.startswith(preview_base_url) else elsewhere.append(r.url)
        ),
    )
    _open(page, preview_base_url, "no-passkey")
    page.get_by_label("Email address").fill("alex@example.test")
    _button(page, "Email me a code").click()
    _enter(page, "Email code", CODE)
    _enter(page, "Authenticator code", CODE)
    expect(page.get_by_text("Overview opens here.")).to_be_visible()
    stored = "localStorage.length + sessionStorage.length + document.cookie.length"
    assert page.evaluate(stored) == 0
    assert (problems, elsewhere) == ([], [])


def test_preview_server_env_strips_db_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("POSTGRES_PASSWORD", "synthetic-postgres-secret")
    monkeypatch.setenv("PRIVATE_DB_PASSWORD", "synthetic-private-secret")
    monkeypatch.setenv("DEMO_DB_PASSWORD", "synthetic-demo-secret")
    monkeypatch.setenv("SYNTHETIC_KEEP_VAR", "keep-me")

    captured: dict[str, object] = {}

    class FakeProcess:
        def terminate(self) -> None:
            pass

        def wait(self, timeout: float | None = None) -> int:
            return 0

        def kill(self) -> None:
            pass

    def fake_popen(*args: object, **kwargs: object) -> FakeProcess:
        captured["kwargs"] = kwargs
        return FakeProcess()

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    _start_preview_server(0)

    kwargs = captured["kwargs"]
    assert isinstance(kwargs, dict)
    env = kwargs.get("env")
    assert isinstance(env, dict)
    assert "POSTGRES_PASSWORD" not in env
    assert "PRIVATE_DB_PASSWORD" not in env
    assert "DEMO_DB_PASSWORD" not in env
    assert env.get("SYNTHETIC_KEEP_VAR") == "keep-me"
