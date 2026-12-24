"""Sign-in through Next.js, the real API and a pretend Supabase Auth server."""

import json
import os
import re
import sys
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from secrets import token_hex
from threading import Thread
from typing import Any
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from playwright.sync_api import Page, Request, Response, expect, sync_playwright
from postgres import admin, invite_two_owners, server, web_server  # noqa: F401
from postgres_ledger import add_accounts, record
from sqlalchemy import Engine, text

from database.private import private_engine
from database.provision_private import provision_private

USERS = {"alex.mercer@example.test": 1, "sam.rivera@example.test": 2}
EMAIL_CODE, MFA_CODE = "24681012", "135791"
# The API only trusts supabase.co, so send its sign-out request to the pretend server.
API = """
import os, httpx, uvicorn
post = httpx.post
def local(url, **options):
    prefix = os.environ["SUPABASE_ISSUER"]
    return post(url.replace(prefix, os.environ["PRETEND_AUTH"]), **options)
httpx.post = local
uvicorn.main()
"""


class PretendAuth:
    """The few Supabase Auth endpoints that sign-in uses, with made-up users."""

    def __init__(self, admin: Engine, token: Callable[..., str]) -> None:  # noqa: F811
        self.admin, self.token = admin, token
        self.refresh_tokens: list[str] = []
        self.sent: list[dict[str, Any]] = []
        self.sessions: dict[str, tuple[int, str]] = {}
        self.logout_status = 204

    def session(self, user: int, aal: str, session: str) -> dict[str, Any]:
        access = self.token(user, aal=aal, session_id=session)
        self.sessions[access] = (user, session)
        self.refresh_tokens.append("refresh-" + token_hex(8))
        return {
            "access_token": access,
            "refresh_token": self.refresh_tokens[-1],
            "token_type": "bearer",
            "expires_in": 300,
            "user": self.user(user),
        }

    def user(self, user: int) -> dict[str, Any]:
        [email] = [email for email, i in USERS.items() if i == user]
        factor = {"id": f"factor-{user}", "factor_type": "totp", "status": "verified"}
        return {"id": str(UUID(int=user)), "email": email, "factors": [factor]}

    def answer(self, path: str, access: str, body: dict[str, Any]) -> tuple[int, Any]:
        if path == "/otp":
            self.sent.append(body)
            if body["email"] in USERS:
                return 200, {}
            return 422, {"error_code": "otp_disabled", "msg": "Signups not allowed"}
        if path == "/verify":
            if body["token"] != EMAIL_CODE or body["email"] not in USERS:
                return 403, {"error_code": "otp_expired", "msg": "Token has expired"}
            user, session = USERS[body["email"]], str(uuid4())
            with self.admin.begin() as conn:
                conn.execute(
                    text("INSERT INTO auth.sessions VALUES (:id, :user)"),
                    {"id": session, "user": UUID(int=user)},
                )
            return 200, self.session(user, "aal1", session)
        if access not in self.sessions:
            return 403, {"error_code": "session_not_found", "msg": "Session missing"}
        user, session = self.sessions[access]
        if path == "/user":
            return 200, self.user(user)
        if path == f"/factors/factor-{user}/challenge":
            return 200, {"id": "challenge", "type": "totp", "expires_at": 1}
        if path == f"/factors/factor-{user}/verify":
            if body["code"] != MFA_CODE:
                return 422, {"error_code": "mfa_verification_failed", "msg": "Invalid"}
            return 200, self.session(user, "aal2", session)
        assert path == "/logout?scope=local", path
        if self.logout_status == 204:
            with self.admin.begin() as conn:
                conn.execute(
                    text("DELETE FROM auth.sessions WHERE id = :id"), {"id": session}
                )
        return self.logout_status, {}


@pytest.fixture
def auth(
    admin: Engine,  # noqa: F811
    token: Callable[..., str],
) -> Iterator[tuple[PretendAuth, str]]:
    pretend = PretendAuth(admin, token)

    class Handler(BaseHTTPRequestHandler):
        def reply(self, status: int, body: object = None) -> None:
            self.send_response(status)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "*, Authorization")
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            if status != 204:
                self.wfile.write(json.dumps(body).encode())

        def do_OPTIONS(self) -> None:
            self.reply(204)

        def do_GET(self) -> None:
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length) or b"{}")
            access = self.headers.get("Authorization", "").removeprefix("Bearer ")
            path = self.path.removeprefix("/auth/v1")
            self.reply(*pretend.answer(path, access, body))

        do_POST = do_GET

        def log_message(self, format: str, *args: object) -> None:
            pass

    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    Thread(target=http.serve_forever, daemon=True).start()
    try:
        yield pretend, f"http://127.0.0.1:{http.server_port}/auth/v1"
    finally:
        http.shutdown()


def sign_in(page: Page, email: str) -> None:
    page.get_by_label("Email address").fill(email)
    page.get_by_role("button", name="Email me a code").click()
    page.get_by_label("Code from the email").fill(EMAIL_CODE)
    page.get_by_role("button", name="Continue", exact=True).click()
    page.get_by_label("6-digit authenticator code").fill(MFA_CODE)
    page.get_by_role("button", name="Verify code").click()
    expect(page.get_by_role("heading", name="You are signed in")).to_be_focused()


def test_browser_sign_in(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    pretend, issuer = auth
    command.upgrade(Config("database/alembic.ini"), "head")
    with admin.begin() as conn:
        for user, owner in invite_two_owners(conn).items():
            add_accounts(conn, owner)
            record(conn, owner, "row", merchant=f"Synthetic shop of owner {user}")
    monkeypatch.setenv("PRIVATE_DB_PASSWORD", token_hex(16))
    monkeypatch.setenv("PRETEND_AUTH", issuer)
    provision_private()
    private_engine.cache_clear()
    api_env = dict(os.environ)
    monkeypatch.setenv("SUPABASE_ISSUER", issuer)
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_synthetic")

    api = [sys.executable, "-c", API, "finance_api:app", "--host", "127.0.0.1"]
    with (
        server(api, api_env) as api_url,
        web_server(api_url) as url,
        sync_playwright() as playwright,
    ):
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 390, "height": 844})
        page = context.new_page()
        console: list[str] = []
        ours: list[Request] = []
        private: list[Response] = []
        page.on("console", lambda message: console.append(message.text))
        page.on("request", lambda r: ours.append(r) if r.url.startswith(url) else None)
        page.on(
            "response", lambda r: private.append(r) if "/api/private" in r.url else None
        )
        alert = page.locator("main [role=alert]")
        rows = page.locator("[data-transaction-id]")

        # Another tab hears when a session ends, but never sees its tokens.
        listener = context.new_page()
        listener.goto(url + "/transactions")
        listener.evaluate("""() => {
            window.heard = [];
            const channel = new BroadcastChannel("aadaa-session");
            channel.onmessage = ({ data }) => window.heard.push(JSON.stringify(data));
        }""")

        page.goto(url + "/transactions")
        page.get_by_role("main").get_by_role("link", name="Sign in").click()
        page.get_by_label("Email address").fill("nobody@example.test")
        page.get_by_role("button", name="Email me a code").click()
        expect(page.get_by_text("If this address has an account")).to_be_visible()
        page.get_by_role("button", name="Use a different email").click()

        page.get_by_label("Email address").fill("alex.mercer@example.test")
        page.keyboard.press("Enter")
        code = page.get_by_label("Code from the email")
        code.fill("999999")
        page.keyboard.press("Enter")
        expect(alert).to_contain_text("wrong or has expired")
        code.fill(EMAIL_CODE)
        page.keyboard.press("Enter")
        mfa = page.get_by_label("6-digit authenticator code")
        expect(mfa).to_be_focused()
        # An unfinished sign-in survives a reload and still opens nothing.
        page.reload()
        mfa.fill("000000")
        page.keyboard.press("Enter")
        expect(alert).to_contain_text("did not match")
        assert not private
        mfa.fill(MFA_CODE)
        page.keyboard.press("Enter")
        expect(page.get_by_role("heading", name="You are signed in")).to_be_focused()
        assert all(sent["create_user"] is False for sent in pretend.sent)

        page.get_by_role("link", name="See your transactions").click()
        expect(rows).to_have_count(1)
        expect(rows).to_contain_text("Synthetic shop of owner 1")
        expect(page.get_by_text("Demo", exact=True)).to_have_count(0)
        page.goto(url + "/settings")
        expect(page.get_by_role("link", name="Signed in")).to_be_visible()
        page.get_by_role("link", name="Transactions").click()
        rows.click()
        detail = page.get_by_role("dialog")
        detail.get_by_label("Your category").select_option(label="Travel")
        detail.get_by_role("button", name="Save category").click()
        expect(detail).to_contain_text("Category saved")
        page.reload()
        rows.click()
        expect(detail.get_by_label("Your category")).to_have_value("travel")
        expect(detail).to_contain_text("Shopping")
        page.keyboard.press("Escape")
        page.get_by_role("searchbox").fill("shop of")
        expect(rows).to_have_count(1)
        expect(page).to_have_url(url + "/transactions")

        assert listener.evaluate("window.heard") == []

        # A new tab is not signed in. A duplicated one is, and ends with this one.
        other = context.new_page()
        other.goto(url + "/transactions")
        expect(other.get_by_text("to see your transactions")).to_be_visible()
        copy = page.evaluate("JSON.stringify(sessionStorage)")
        other.evaluate(
            "copy => Object.entries(JSON.parse(copy))"
            ".forEach(([key, value]) => sessionStorage.setItem(key, value))",
            copy,
        )
        other.reload()
        expect(other.locator("[data-transaction-id]")).to_have_count(1)

        page.get_by_role("link", name="Signed in").click()
        pretend.logout_status = 500
        page.get_by_role("button", name="Sign out").click()
        page.get_by_role("button", name="Confirm sign out").click()
        expect(alert).to_contain_text("did not confirm that the session ended")
        assert page.evaluate("sessionStorage.length") == 0
        expect(other.get_by_text("to see your transactions")).to_be_visible()
        expect(other.locator("[data-transaction-id]")).to_have_count(0)
        with admin.connect() as conn:
            left = text("SELECT count(*) FROM auth.sessions WHERE id NOT IN (:a, :b)")
            seeded = {"a": UUID(int=101), "b": UUID(int=102)}
            assert conn.scalar(left, seeded) == 1
            pretend.logout_status = 204
            page.get_by_role("button", name="Retry").click()
            expect(alert).to_have_count(0)
            expect(page.get_by_text("You have signed out")).to_be_visible()
            assert conn.scalar(left, seeded) == 0

        page.go_back()
        expect(page.get_by_text("to see your transactions")).to_be_visible()
        expect(rows).to_have_count(0)
        page.get_by_role("main").get_by_role("link", name="Sign in").click()
        sign_in(page, "sam.rivera@example.test")
        page.get_by_role("link", name="See your transactions").click()
        expect(rows).to_have_count(1)
        expect(rows).to_contain_text("Synthetic shop of owner 2")

        # The server ending the session clears the page on the next request.
        with admin.begin() as conn:
            conn.execute(text("DELETE FROM auth.sessions"))
        page.get_by_role("searchbox").fill("shop")
        expect(page.get_by_text("to see your transactions")).to_be_visible()
        assert page.evaluate("sessionStorage.length") == 0

        assert private
        for response in private:
            assert response.headers["cache-control"] == "private, no-store"
        for request in ours:
            shown = request.url + str(request.all_headers()) + (request.post_data or "")
            assert not any(secret in shown for secret in pretend.refresh_tokens)
            assert "/api/private/" in request.url or "eyJ" not in shown
        browser.close()
    logs = "".join(capfd.readouterr()) + "".join(console)
    assert "/v1/transactions" in logs
    assert not re.search(rf"eyJ|refresh-|{EMAIL_CODE}|{MFA_CODE}", logs)


def test_browser_sign_in_says_when_it_cannot_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SUPABASE_ISSUER", "https://synthetic.supabase.co/auth/v1")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_synthetic")
    with web_server("http://127.0.0.1:1") as url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        # As when a browser is set to block all site data.
        page.add_init_script("""Object.defineProperty(window, "sessionStorage", {
            get() { throw new DOMException("denied", "SecurityError"); }
        })""")
        for path in ("/sign-in", "/transactions"):
            page.goto(url + path)
            alert = page.get_by_role("main").get_by_role("alert")
            expect(alert).to_contain_text("Sign-in could not start")
            expect(alert.get_by_role("button", name="Reload")).to_be_visible()
        browser.close()


def test_browser_demo_has_no_sign_in() -> None:
    with web_server("http://127.0.0.1:1") as url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        scripts: list[str] = []
        page.on(
            "response",
            lambda r: (
                scripts.append(r.text())
                if r.request.resource_type == "script"
                else None
            ),
        )
        for path in ("/transactions", "/settings"):
            page.goto(url + path, wait_until="networkidle")
            expect(page.get_by_text("Demo", exact=True)).to_be_visible()
            expect(page.get_by_role("link", name="Sign in")).to_have_count(0)
        assert scripts and not any("GoTrueClient" in script for script in scripts)
        for path in ("/sign-in", "/api/private/v1/accounts"):
            response = page.goto(url + path)
            assert response and response.status == 404
        browser.close()
