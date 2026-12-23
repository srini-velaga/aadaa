"""Playwright Chromium regression tests for the standalone RKI-30 auth preview.

Run against the built Next.js app (no backend or database required):
    .venv/bin/python -m pytest -q apps/web/app/preview/auth/test_auth_preview_browser.py
"""

from __future__ import annotations

import os
import socket
import subprocess
import time
import urllib.request
from collections.abc import Generator
from pathlib import Path

import pytest
from playwright.sync_api import Browser, Page, Route, sync_playwright

WEB_DIR = Path(__file__).resolve().parents[3]
NEXT_BIN = WEB_DIR / "node_modules" / ".bin" / "next"
LONG_DOMAIN_EMAIL = f"a@{'a' * 60}.test"
MASKED_LONG_DOMAIN_EMAIL = f"a••••@{'a' * 60}.test"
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


def _advance_to_mfa(page: Page, email: str = "alex.mercer@example.test") -> None:
    page.get_by_label("Email address (synthetic)").fill(email)
    page.get_by_role("button", name="Continue to verification").click()
    page.get_by_role("heading", name="Verify your identity").wait_for()
    page.get_by_role("button", name="Simulate verified & continue").click()
    page.get_by_role("heading", name="Multi-factor verification").wait_for()


def test_no_js_form_submission_is_inert(
    chromium_browser: Browser, preview_base_url: str
) -> None:
    preview_url = f"{preview_base_url}/preview/auth"
    context = chromium_browser.new_context(java_script_enabled=False)
    try:
        page = context.new_page()
        post_load_requests: list[str] = []
        page.goto(preview_url, wait_until="load")
        page.on(
            "request",
            lambda req: post_load_requests.append(f"{req.method} {req.url}"),
        )

        email_input = page.get_by_label("Email address (synthetic)")
        assert email_input.get_attribute("name") is None
        email_input.fill("review@example.test")
        email_input.press("Enter")
        page.wait_for_timeout(400)

        assert page.url == preview_url
        assert "review@" not in page.url
        assert "review%40" not in page.url
        assert "demo-identifier" not in page.url
        assert post_load_requests == []
        submit_btn = page.get_by_role("button", name="Continue to verification")
        assert submit_btn.is_disabled()
    finally:
        context.close()

    # Probe cloned MFA form with disabled submit button (matching SSR markup) and no JS.
    js_context = chromium_browser.new_context()
    try:
        js_page = js_context.new_page()
        js_page.goto(preview_url, wait_until="networkidle")
        js_page.get_by_role("button", name="MFA challenge").click()
        mfa_form_html = str(
            js_page.evaluate(
                """() => {
                  const form = document.querySelector("form").cloneNode(true);
                  const btn = form.querySelector('button[type="submit"]');
                  btn.setAttribute("disabled", "");
                  return form.outerHTML;
                }"""
            )
        )
    finally:
        js_context.close()

    mfa_no_js_context = chromium_browser.new_context(java_script_enabled=False)
    try:
        mfa_page = mfa_no_js_context.new_page()
        probe_url = f"{preview_base_url}/__mfa_no_js_probe"

        def handle_probe(route: Route) -> None:
            if route.request.url == probe_url:
                route.fulfill(
                    status=200,
                    content_type="text/html",
                    body=f"<!doctype html><html><body>{mfa_form_html}</body></html>",
                )
            else:
                route.abort()

        mfa_page.route("**/*", handle_probe)
        mfa_requests: list[str] = []
        mfa_page.goto(probe_url, wait_until="load")
        mfa_page.on(
            "request", lambda req: mfa_requests.append(f"{req.method} {req.url}")
        )

        mfa_input = mfa_page.locator("input")
        assert mfa_input.get_attribute("name") is None
        mfa_input.fill("246810")
        mfa_input.press("Enter")
        mfa_page.wait_for_timeout(400)

        assert mfa_page.url == probe_url
        assert "246810" not in mfa_page.url
        assert mfa_requests == []
        assert mfa_page.locator('button[type="submit"]').is_disabled()
    finally:
        mfa_no_js_context.close()


def test_stale_email_retry_invalidated_on_edit_and_sample_button(
    chromium_browser: Browser, preview_base_url: str
) -> None:
    context = chromium_browser.new_context()
    try:
        page = context.new_page()
        page.goto(f"{preview_base_url}/preview/auth", wait_until="networkidle")

        # Editing the email input invalidates stale sign-in retry.
        email_input = page.get_by_label("Email address (synthetic)")
        email_input.fill("first@example.test")
        page.get_by_label("Simulate next error").check()
        page.get_by_role("button", name="Continue to verification").click()
        page.get_by_role("alert").filter(
            has_text="Action could not be completed"
        ).wait_for()
        assert page.get_by_role("button", name="Retry", exact=True).count() == 1

        email_input.fill("second@example.test")
        page.wait_for_timeout(100)
        assert page.get_by_role("button", name="Retry", exact=True).count() == 0
        assert (
            page.get_by_role("alert")
            .filter(has_text="Action could not be completed")
            .count()
            == 0
        )
        page.get_by_role("button", name="Continue to verification").click()
        page.get_by_role("heading", name="Verify your identity").wait_for()
        assert "se••••@example.test" in page.inner_text("main")
        assert "fi••••@example.test" not in page.inner_text("main")

        # Clicking the sample-email button also invalidates stale sign-in retry.
        page.get_by_role("button", name="Use a different email").click()
        email_input = page.get_by_label("Email address (synthetic)")
        email_input.fill("first@example.test")
        page.get_by_label("Simulate next error").check()
        page.get_by_role("button", name="Continue to verification").click()
        page.get_by_role("alert").filter(
            has_text="Action could not be completed"
        ).wait_for()

        page.get_by_role("button", name="alex.mercer@example.test").click()
        page.wait_for_timeout(100)
        assert page.get_by_role("button", name="Retry", exact=True).count() == 0
        page.get_by_role("button", name="Continue to verification").click()
        page.get_by_role("heading", name="Verify your identity").wait_for()
        assert "al••••@example.test" in page.inner_text("main")
        assert "fi••••@example.test" not in page.inner_text("main")
    finally:
        context.close()


def test_native_mfa_paste_accepts_spaced_six_and_rejects_seven_digits(
    chromium_browser: Browser, preview_base_url: str
) -> None:
    context = chromium_browser.new_context(
        permissions=["clipboard-read", "clipboard-write"]
    )
    try:
        page = context.new_page()
        page.goto(f"{preview_base_url}/preview/auth", wait_until="networkidle")

        # Seven digits must NOT be truncated to 246810 and must be rejected.
        _advance_to_mfa(page)
        code_input = page.get_by_label("6-digit authenticator code (synthetic)")
        code_input.click()
        _native_paste(page, "2468109")
        assert code_input.input_value() == "2468109"
        page.get_by_role("button", name="Verify code").click()
        page.get_by_role("alert").filter(
            has_text="Verification code must be exactly 6 digits"
        ).wait_for()
        assert page.get_by_role(
            "heading", name="Multi-factor verification"
        ).is_visible()

        # Spaced 6 digits must normalize to 246810 and succeed.
        code_input.fill("")
        code_input.click()
        _native_paste(page, "246 810")
        assert code_input.input_value() == "246810"
        page.get_by_role("button", name="Verify code").click()
        page.get_by_role("heading", name="Preview session active").wait_for()
    finally:
        context.close()


def test_long_synthetic_domain_does_not_overflow_responsive_viewports(
    chromium_browser: Browser, preview_base_url: str
) -> None:
    context = chromium_browser.new_context()
    try:
        page = context.new_page()
        page.goto(f"{preview_base_url}/preview/auth", wait_until="networkidle")

        page.get_by_label("Email address (synthetic)").fill(LONG_DOMAIN_EMAIL)
        page.get_by_role("button", name="Continue to verification").click()
        page.get_by_role("heading", name="Verify your identity").wait_for()

        def assert_no_overflow(stage: str) -> None:
            assert MASKED_LONG_DOMAIN_EMAIL in page.inner_text("main")
            for width, height in VIEWPORTS:
                page.set_viewport_size({"width": width, "height": height})
                page.wait_for_timeout(50)
                metrics = page.evaluate(
                    """() => ({
                      innerWidth: window.innerWidth,
                      docScrollWidth: document.documentElement.scrollWidth,
                      bodyScrollWidth: document.body.scrollWidth,
                    })"""
                )
                assert metrics["docScrollWidth"] <= metrics["innerWidth"], (
                    f"{stage} overflowed document at {width}px: {metrics}"
                )
                assert metrics["bodyScrollWidth"] <= metrics["innerWidth"], (
                    f"{stage} overflowed body at {width}px: {metrics}"
                )

        assert_no_overflow("verification_required")

        page.get_by_role("button", name="Simulate verified & continue").click()
        page.get_by_role("heading", name="Multi-factor verification").wait_for()
        assert_no_overflow("mfa_challenge")

        page.get_by_label("6-digit authenticator code (synthetic)").fill("246810")
        page.get_by_role("button", name="Verify code").click()
        page.get_by_role("heading", name="Preview session active").wait_for()
        assert_no_overflow("authenticated")
    finally:
        context.close()


def test_preserves_sign_out_mfa_retry_and_isolation_boundaries(
    chromium_browser: Browser, preview_base_url: str
) -> None:
    context = chromium_browser.new_context()
    try:
        page = context.new_page()
        console_errors: list[str] = []
        page_errors: list[str] = []
        external_requests: list[str] = []
        page.on(
            "console",
            lambda msg: (
                console_errors.append(msg.text) if msg.type == "error" else None
            ),
        )
        page.on("pageerror", lambda err: page_errors.append(str(err)))
        page.on(
            "request",
            lambda req: (
                external_requests.append(req.url)
                if not req.url.startswith(preview_base_url)
                else None
            ),
        )

        page.goto(f"{preview_base_url}/preview/auth", wait_until="networkidle")
        _advance_to_mfa(page)

        # MFA edit clears stale retry and does not replay 246810.
        code_input = page.get_by_label("6-digit authenticator code (synthetic)")
        code_input.fill("246810")
        page.get_by_label("Simulate next error").check()
        page.get_by_role("button", name="Verify code").click()
        page.get_by_role("alert").filter(
            has_text="Action could not be completed"
        ).wait_for()
        code_input.fill("000000")
        page.wait_for_timeout(100)
        assert page.get_by_role("button", name="Retry", exact=True).count() == 0
        page.get_by_role("button", name="Verify code").click()
        page.get_by_role("alert").filter(has_text="did not match").wait_for()

        # Switching MFA method clears stale retry.
        code_input.fill("246810")
        page.get_by_label("Simulate next error").check()
        page.get_by_role("button", name="Verify code").click()
        page.get_by_role("alert").filter(
            has_text="Action could not be completed"
        ).wait_for()
        page.get_by_role("button", name="Use a recovery code instead").click()
        page.wait_for_timeout(100)
        assert page.get_by_role("button", name="Retry", exact=True).count() == 0

        # Sign-out Cancel clears stale retry and restores focus to Sign out.
        page.get_by_role("button", name="Sign-out dialog").click()
        page.get_by_role("alertdialog").wait_for()
        page.get_by_label("Simulate next error").check()
        page.get_by_role("button", name="Confirm sign out").click()
        page.get_by_role("alert").filter(
            has_text="Action could not be completed"
        ).wait_for()
        page.get_by_role("button", name="Cancel").click()
        page.wait_for_timeout(100)
        assert page.get_by_role("button", name="Retry", exact=True).count() == 0
        assert (
            page.evaluate("document.activeElement?.textContent?.trim()") == "Sign out"
        )

        # Sign-out Escape (error alert focused) clears stale retry and restores focus.
        page.get_by_role("button", name="Sign out").click()
        page.get_by_role("alertdialog").wait_for()
        page.get_by_label("Simulate next error").check()
        page.get_by_role("button", name="Confirm sign out").click()
        page.get_by_role("alert").filter(
            has_text="Action could not be completed"
        ).wait_for()
        page.keyboard.press("Escape")
        page.wait_for_timeout(100)
        assert page.get_by_role("button", name="Retry", exact=True).count() == 0
        assert (
            page.evaluate("document.activeElement?.textContent?.trim()") == "Sign out"
        )

        # Normal sign-out Retry without Cancel still succeeds.
        page.get_by_role("button", name="Sign out").click()
        page.get_by_role("alertdialog").wait_for()
        page.get_by_label("Simulate next error").check()
        page.get_by_role("button", name="Confirm sign out").click()
        page.get_by_role("button", name="Retry", exact=True).click()
        page.get_by_role("heading", name="Sign in to Folio").wait_for()

        assert (
            page.evaluate(
                "localStorage.length === 0 && sessionStorage.length === 0 "
                "&& document.cookie === ''"
            )
            is True
        )
        assert external_requests == []
        assert console_errors == []
        assert page_errors == []
    finally:
        context.close()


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
