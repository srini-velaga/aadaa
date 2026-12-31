"""Sign-in through Next.js, the real API and a pretend Supabase Auth server."""

import json
import os
import re
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from secrets import token_hex
from threading import Thread
from typing import Any
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from playwright.sync_api import (
    Locator,
    Page,
    Request,
    Response,
    Route,
    expect,
    sync_playwright,
)
from postgres import (  # noqa: F401
    admin,
    invite_two_owners,
    server,
    wait_until,
    web_server,
)
from postgres_ledger import add_accounts, record
from sqlalchemy import Engine, text

from database.private import private_engine
from database.provision_private import provision_private

USERS = {"alex.mercer@example.test": 1, "sam.rivera@example.test": 2}
EMAIL_CODE, MFA_CODE = "24681012", "135791"
SETUP_KEY = "JBSWY3DPEHPK3PXP"
HOME = "Your money, in one clear view."
STORED = "localStorage.length + sessionStorage.length"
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
        # Whose each one is, and when it was used.
        self.refreshes: dict[str, tuple[int, str, str]] = {}
        self.used: list[str] = []
        self.sent: list[dict[str, Any]] = []
        self.sessions: dict[str, tuple[int, str, str]] = {}
        self.logout_status = self.delete_status = 204
        self.user_status = self.user_status_after_delete = 200
        self.first_method = "otp"
        self.began: dict[str, int] = {}
        self.codes = {f"factor-{i}": MFA_CODE for i in USERS.values()}
        self.factors = {
            i: [self.factor(f"factor-{i}", "Authenticator 1", "verified")]
            for i in USERS.values()
        }

    @staticmethod
    def factor(factor_id: str, name: str, status: str) -> dict[str, str]:
        return {
            "id": factor_id,
            "friendly_name": name,
            "factor_type": "totp",
            "status": status,
            "created_at": "2026-12-04T12:00:00Z",
        }

    def session(self, user: int, aal: str, session: str) -> dict[str, Any]:
        now = int(time.time())
        # How the person signed in, with the time of the latest code of each kind.
        began = self.began.setdefault(session, now)
        methods = [{"method": self.first_method, "timestamp": began}]
        if aal == "aal2":
            methods.append({"method": "totp", "timestamp": now})
        access = self.token(user, aal=aal, session_id=session, amr=methods)
        self.sessions[access] = (user, session, aal)
        self.refresh_tokens.append("refresh-" + token_hex(8))
        self.refreshes[self.refresh_tokens[-1]] = (user, session, aal)
        return {
            "access_token": access,
            "refresh_token": self.refresh_tokens[-1],
            "token_type": "bearer",
            "expires_in": 300,
            "user": self.user(user),
        }

    def user(self, user: int) -> dict[str, Any]:
        [email] = [email for email, i in USERS.items() if i == user]
        factors = self.factors[user]
        return {"id": str(UUID(int=user)), "email": email, "factors": factors}

    def end(self, user: int, which: Callable[[str, str], bool]) -> None:
        for access, (owner, session, aal) in list(self.sessions.items()):
            if owner == user and which(session, aal):
                del self.sessions[access]
        kept = [UUID(session) for _, session, _ in self.sessions.values()]
        kept += [UUID(int=101), UUID(int=102)]
        with self.admin.begin() as conn:
            conn.execute(
                text(
                    "DELETE FROM auth.sessions "
                    "WHERE user_id = :user AND id <> ALL(:kept)"
                ),
                {"user": UUID(int=user), "kept": kept},
            )

    def change_factors(
        self, method: str, path: str, access: str, body: dict[str, Any]
    ) -> tuple[int, Any]:
        """The rules of Supabase's own server, from its mfa.go."""
        user, session, aal = self.sessions[access]
        factors = self.factors[user]
        verified = [f for f in factors if f["status"] == "verified"]
        if path == "/factors":
            if verified and aal != "aal2":
                return 403, {"error_code": "insufficient_aal", "msg": "AAL2 required"}
            if body["friendly_name"] in [f["friendly_name"] for f in factors]:
                return 422, {"error_code": "mfa_factor_name_conflict", "msg": "Name"}
            new = f"factor-{len(self.codes) + 1}"
            self.codes[new] = f"{len(self.codes) + 1}" * 6
            added = self.factor(new, body["friendly_name"], "unverified")
            added["created_at"] = datetime.now(UTC).isoformat()
            factors.append(added)
            uri = f"otpauth://totp/aadaa?secret={SETUP_KEY}&issuer={body['issuer']}"
            # Supabase sends a fixed size, no viewBox and an XML header.
            picture = '<?xml version="1.0"?><!-- Generated by SVGo -->'
            picture += '<svg width="9" height="9" xmlns="http://www.w3.org/2000/svg">'
            picture += '<path d="M1 1h3v3h-3zM5 1h3v3h-3zM1 5h3v3h-3z"/></svg>'
            totp = {"qr_code": picture, "secret": SETUP_KEY, "uri": uri}
            return 200, {"id": new, "type": "totp", "totp": totp}
        [factor] = [f for f in factors if f["id"] == path.split("/")[2]]
        if method == "DELETE" and self.delete_status != 204:
            return self.delete_status, {"error_code": "unexpected_failure", "msg": ""}
        if method == "DELETE":
            if factor["status"] == "verified" and aal != "aal2":
                return 422, {"error_code": "insufficient_aal", "msg": "AAL2 required"}
            factors.remove(factor)
            self.user_status = self.user_status_after_delete
            return 200, {"id": factor["id"]}
        if path.endswith("/challenge"):
            return 200, {"id": "challenge", "type": "totp", "expires_at": 1}
        assert path.endswith("/verify"), path
        if body["code"] != self.codes[factor["id"]]:
            return 422, {"error_code": "mfa_verification_failed", "msg": "Invalid"}
        # An accepted code ends every session that has only the email step.
        self.end(user, lambda s, level: s != session and level == "aal1")
        factor["status"] = "verified"
        factors[:] = [f for f in factors if f["status"] == "verified"]
        with self.admin.begin() as conn:
            conn.execute(
                text("UPDATE auth.sessions SET factor_id = :factor WHERE id = :id"),
                {"factor": UUID(int=200 + user), "id": UUID(session)},
            )
        return 200, self.session(user, "aal2", session)

    def answer(
        self, method: str, path: str, access: str, body: dict[str, Any]
    ) -> tuple[int, Any]:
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
        if path == "/token?grant_type=refresh_token":
            refresh = body["refresh_token"]
            self.used.append(refresh)
            owner, session, aal = self.refreshes[refresh]
            alive = session in [s for _, s, _ in self.sessions.values()]
            if not alive or self.used.count(refresh) > 1:
                return 400, {"error_code": "refresh_token_not_found", "msg": "Used"}
            return 200, self.session(owner, aal, session)
        if access not in self.sessions:
            return 403, {"error_code": "session_not_found", "msg": "Session missing"}
        user, session, _ = self.sessions[access]
        if path == "/user" and self.user_status != 200:
            return self.user_status, {"error_code": "unexpected_failure", "msg": ""}
        if path == "/user":
            return 200, self.user(user)
        if path.startswith("/factors"):
            return self.change_factors(method, path, access, body)
        if (method, path) == ("GET", "/passkeys"):
            return 200, []
        assert path in ("/logout?scope=local", "/logout?scope=others"), path
        if self.logout_status == 204:
            local = path.endswith("local")
            self.end(user, lambda s, _: (s == session) == local)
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
            self.send_header("Access-Control-Allow-Methods", "*")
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
            self.reply(*pretend.answer(self.command, path, access, body))

        do_POST = do_DELETE = do_GET

        def log_message(self, format: str, *args: object) -> None:
            pass

    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    Thread(target=http.serve_forever, daemon=True).start()
    try:
        yield pretend, f"http://127.0.0.1:{http.server_port}/auth/v1"
    finally:
        http.shutdown()


@contextmanager
def running(
    admin: Engine,  # noqa: F811
    issuer: str,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[str]:
    """The web app and the real API, with one transaction for each of two owners."""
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
    with server(api, api_env) as api_url, web_server(api_url) as url:
        yield url


def menu(page: Page) -> Locator:
    return page.get_by_role("navigation", name="Main")


def profile(page: Page) -> Locator:
    """The button of the person who is signed in."""
    return page.get_by_role("button", name="Profile")


def choose_settings(page: Page) -> None:
    profile(page).click()
    page.get_by_role("link", name="Settings").click()


def open_section(page: Page, title: str) -> None:
    """Opens a section of Settings, unless it is open."""
    heading = page.get_by_role("heading", name=title, exact=True, level=2)
    section = page.locator("details").filter(has=heading)
    expect(section).to_be_visible()
    if not section.evaluate("section => section.open"):
        heading.click()


def sign_out(page: Page) -> None:
    profile(page).click()
    page.get_by_role("button", name="Sign out", exact=True).click()


def opening_recorded(page: Page, name: str) -> AbstractContextManager[object]:
    """Waits for the last request that a page sends by itself, a second after it opens.

    After it, only what the test does can find out that the server ended the session.
    """
    return page.expect_response(
        lambda response: (
            response.url.endswith("/v1/page-openings")
            and response.request.post_data_json == {"page": name}
        )
    )


def email_code(page: Page, email: str) -> None:
    page.get_by_label("Email address").fill(email)
    page.get_by_role("button", name="Email me a code").click()
    page.get_by_label("Email code").fill(EMAIL_CODE)
    page.get_by_role("button", name="Continue", exact=True).click()


def sign_in(page: Page, email: str) -> None:
    email_code(page, email)
    page.get_by_label("Authenticator code").fill(MFA_CODE)
    page.get_by_role("button", name="Sign in", exact=True).click()
    expect(profile(page)).to_be_visible()


def assert_fits(page: Page, name: str) -> None:
    """Also with text twice as large on a very small phone."""
    # The frame hides what sticks out, so ask the part with the steps too.
    wide = """() => [document.documentElement, document.querySelector("main")]
        .some((part) => part.scrollWidth > part.clientWidth)"""
    size = page.viewport_size
    assert size and not page.evaluate(wide), name
    page.set_viewport_size({"width": 320, "height": 800})
    page.evaluate("document.documentElement.style.fontSize = '200%'")
    assert not page.evaluate(wide), name
    page.evaluate("document.documentElement.style.fontSize = ''")
    page.set_viewport_size(size)


def test_browser_sign_in(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    pretend, issuer = auth
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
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
        email = page.get_by_label("Email address")

        # Another tab hears when a session ends, but never sees its tokens.
        listener = context.new_page()
        listener.goto(url + "/transactions")
        listener.evaluate("""() => {
            window.heard = [];
            const channel = new BroadcastChannel("aadaa-session");
            channel.onmessage = ({ data }) => window.heard.push(JSON.stringify(data));
        }""")

        # Signing in takes the place of the page that was asked for.
        page.goto(url + "/transactions")
        email.fill("nobody@example.test")
        expect(menu(page)).to_have_count(0)
        page.get_by_role("button", name="Email me a code").click()
        # An address that nobody invited looks like any other.
        expect(page.get_by_role("heading", name="Check your email")).to_be_visible()
        expect(page.get_by_text("n•••@example.test. If none comes")).to_be_visible()
        page.get_by_role("button", name="Change email").click()

        email.fill("alex.mercer@example.test")
        # Two quick presses ask for one code.
        page.get_by_role("button", name="Email me a code").dblclick()
        code = page.get_by_label("Email code")
        expect(code).to_be_focused()
        assert len(pretend.sent) == 2
        code.fill("999999")
        page.keyboard.press("Enter")
        expect(alert).to_contain_text("wrong or has expired")
        assert_fits(page, "emailed code")
        code.fill(EMAIL_CODE)
        page.keyboard.press("Enter")
        mfa = page.get_by_label("Authenticator code")
        expect(mfa).to_be_focused()
        # An unfinished sign-in survives a reload and still opens nothing.
        page.reload()
        mfa.fill("000000")
        page.keyboard.press("Enter")
        expect(alert).to_contain_text("did not match")
        assert not private
        mfa.fill(MFA_CODE)
        page.keyboard.press("Enter")
        expect(page.get_by_role("main")).to_be_focused()
        assert all(sent["create_user"] is False for sent in pretend.sent)

        expect(page).to_have_url(url + "/transactions")
        expect(menu(page)).to_be_visible()
        expect(rows).to_have_count(1)
        expect(rows).to_contain_text("Synthetic shop of owner 1")
        expect(page.get_by_text("Demo", exact=True)).to_have_count(0)
        page.goto(url + "/settings")
        expect(profile(page)).to_be_visible()
        page.get_by_role("link", name="Transactions").click()
        rows.click()
        detail = page.get_by_role("dialog")
        detail.get_by_label("Your category").select_option(label="Travel")
        detail.get_by_role("button", name="Save category").click()
        expect(detail).to_contain_text("Synthetic shop of owner 1 moved to Travel.")
        page.reload()
        rows.click()
        expect(detail.get_by_label("Your category")).to_have_value("travel")
        expect(detail).to_contain_text("Shopping")

        # Leaving it out survives a reload, and so does bringing it back.
        expect(page.get_by_role("row").filter(has=rows)).to_contain_text("-$75.00")
        detail.get_by_role("button", name="Don’t count in spending").click()
        expect(detail).to_contain_text("No longer in spending.")
        page.reload()
        expect(page.get_by_role("row").filter(has=rows)).to_contain_text(
            "Not in spending, your choice"
        )
        rows.click()
        detail.get_by_role("button", name="Count in spending").click()
        expect(detail).to_contain_text("Counted in spending again.")
        page.reload()
        rows.click()
        expect(
            detail.get_by_role("button", name="Don’t count in spending")
        ).to_be_visible()
        expect(detail).not_to_contain_text(
            "You chose not to count this transaction in spending"
        )
        page.keyboard.press("Escape")
        page.get_by_role("searchbox").fill("shop of")
        expect(rows).to_have_count(1)
        expect(page).to_have_url(url + "/transactions")

        assert listener.evaluate("window.heard") == []

        # A new tab is signed in too, and ends with this one.
        other = context.new_page()
        other.goto(url + "/transactions")
        expect(other.locator("[data-transaction-id]")).to_have_count(1)

        pretend.logout_status = 500
        sign_out(page)
        expect(alert).to_contain_text("did not confirm that the session ended")
        assert page.evaluate(STORED) == 0
        expect(other.get_by_label("Email address")).to_be_visible()
        expect(other.locator("[data-transaction-id]")).to_have_count(0)
        expect(menu(other)).to_have_count(0)
        # It stays on the page, which offers to try again.
        expect(page).to_have_url(url + "/transactions")
        with admin.connect() as conn:
            left = text("SELECT count(*) FROM auth.sessions WHERE id NOT IN (:a, :b)")
            seeded = {"a": UUID(int=101), "b": UUID(int=102)}
            assert conn.scalar(left, seeded) == 1
            pretend.logout_status = 204
            page.get_by_role("button", name="Retry").click()
            expect(page).to_have_url(url + "/sign-in")
            expect(page.get_by_text("You’re signed out.")).to_be_visible()
            assert conn.scalar(left, seeded) == 0

        page.goto(url + "/transactions")
        expect(email).to_be_visible()
        expect(rows).to_have_count(0)
        # The other tabs would sign in too, and send requests of their own.
        listener.close()
        other.close()
        with opening_recorded(page, "transactions"):
            sign_in(page, "sam.rivera@example.test")
        expect(rows).to_have_count(1)
        expect(rows).to_contain_text("Synthetic shop of owner 2")

        # The server ending the session clears the page on the next request.
        with admin.begin() as conn:
            conn.execute(text("DELETE FROM auth.sessions"))
        page.get_by_role("searchbox").fill("shop")
        expect(email).to_be_visible()
        expect(page.get_by_role("main")).to_be_focused()
        assert page.evaluate(STORED) == 0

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


def signed_out(page: Page, why: str) -> None:
    expect(page.get_by_label("Email address")).to_be_visible()
    expect(page.get_by_role("status").filter(has_text=why)).to_be_visible()
    expect(page.locator("[data-transaction-id]")).to_have_count(0)
    expect(menu(page)).to_have_count(0)
    assert page.evaluate(STORED) == 0


def open_sessions(admin: Engine) -> int:  # noqa: F811
    """How many the server knows, without the two that the setup adds."""
    with admin.connect() as conn:
        count = conn.scalar(text("SELECT count(*) FROM auth.sessions"))
    assert count is not None
    return int(count) - 2


def test_browser_sign_out_leads_to_sign_in(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pretend, issuer = auth
    alex, sam = USERS
    shots = os.environ.get("SCREENSHOTS")
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 390, "height": 844})
        page = context.new_page()
        email = page.get_by_label("Email address")
        rows = page.locator("[data-transaction-id]")
        main = page.get_by_role("main")
        notice = page.get_by_text("You’re signed out.")
        leaving = page.get_by_role("status").filter(has_text="Signing out…")

        # Neither a visit nor a sign-in that someone gives up says it.
        page.goto(url + "/sign-in")
        expect(email).to_be_visible()
        expect(notice).to_have_count(0)
        email_code(page, alex)
        page.get_by_role("button", name="Cancel sign-in").click()
        expect(email).to_be_visible()
        expect(page.get_by_role("heading", level=1)).to_be_focused()
        page.wait_for_timeout(300)
        expect(notice).to_have_count(0)

        sign_in(page, alex)
        page.wait_for_url(url + "/overview")
        with opening_recorded(page, "transactions"):
            menu(page).get_by_role("link", name="Transactions").click()
        expect(rows).to_contain_text("owner 1")
        other = context.new_page()
        other.goto(url + "/transactions")
        expect(other.locator("[data-transaction-id]")).to_have_count(1)

        # Two quick presses ask once. Nothing private stays while the answer is awaited.
        held: list[Route] = []
        page.route("**/auth/sign-out", held.append)
        profile(page).click()
        with page.expect_request("**/auth/sign-out"):
            page.get_by_role("button", name="Sign out", exact=True).dblclick()
        expect(leaving).to_be_visible()
        expect(page.get_by_role("alertdialog")).to_have_count(0)
        for gone in (rows, menu(page), profile(page), email, notice):
            expect(gone).to_have_count(0)
        expect(main).not_to_contain_text("example")
        expect(page).to_have_url(url + "/transactions")
        assert page.evaluate(STORED) == 0
        page.wait_for_timeout(500)
        assert len(held) == 1
        # Another tab can't know whether the server has confirmed it.
        signed_out(other, "You signed out in another tab")
        expect(other.get_by_text("You’re signed out.")).to_have_count(0)

        # A failure never claims success, and stays where it can be tried again.
        held.pop().fulfill(status=503, json={})
        alert = page.locator("main [role=alert]")
        expect(alert).to_contain_text("did not confirm that the session ended")
        expect(notice).to_have_count(0)
        expect(page).to_have_url(url + "/transactions")
        assert open_sessions(admin) == 1
        expect(alert).to_be_focused()
        page.get_by_role("button", name="Retry").press("Enter")
        expect(leaving).to_be_visible()
        held.pop().fulfill(status=503, json={})
        expect(alert).to_be_focused()
        page.get_by_role("button", name="Retry").click()
        expect(leaving).to_be_visible()
        expect(alert).to_have_count(0)
        held.pop().continue_()
        page.wait_for_url(url + "/sign-in")
        expect(notice).to_be_visible()
        expect(email).to_be_visible()
        expect(email).to_have_value("")
        heading = main.get_by_role("heading", level=1)
        expect(heading).to_be_focused()
        expect(heading).to_have_accessible_description("You’re signed out.")
        assert open_sessions(admin) == 0
        assert_fits(page, "signed out")
        if shots:
            page.screenshot(path=f"{shots}/signed-out-phone.png")

        # Someone who never needed the sign-in steps, and whose connection fails.
        away = browser.new_context()
        lost = away.new_page()
        lost.goto(url + "/transactions")
        sign_in(lost, sam)
        expect(lost.locator("[data-transaction-id]")).to_have_count(1)
        lost.reload(wait_until="networkidle")
        away.set_offline(True)
        sign_out(lost)
        problem = lost.locator("main [role=alert]")
        expect(problem).to_contain_text("did not confirm that the session ended")
        away.set_offline(False)
        lost.get_by_role("button", name="Retry").click()
        lost.wait_for_url(url + "/sign-in")
        expect(lost.get_by_text("You’re signed out.")).to_be_visible()
        assert open_sessions(admin) == 0
        away.close()

        # Back, forward and a reload bring nothing back, nor the notice.
        for move, path in (
            (page.go_back, "/overview"),
            (page.go_forward, "/sign-in"),
            (page.reload, "/sign-in"),
        ):
            move()
            expect(page).to_have_url(url + path)
            expect(email).to_be_visible()
            expect(notice).to_have_count(0)
            expect(rows).to_have_count(0)
            expect(main).not_to_contain_text("$")

        # Whoever signs in next sees only their own, also when going back.
        sign_in(page, sam)
        page.wait_for_url(url + "/overview")
        menu(page).get_by_role("link", name="Transactions").click()
        expect(rows).to_contain_text("owner 2")
        expect(main).not_to_contain_text("owner 1")

        # A slow answer still leads there after someone went back to another page.
        choose_settings(page)
        expect(page).to_have_url(url + "/settings")
        sign_out(page)
        expect(leaving).to_be_visible()
        page.go_back()
        expect(page).to_have_url(url + "/transactions")
        expect(leaving).to_be_visible()
        expect(rows).to_have_count(0)
        held.pop().continue_()
        page.wait_for_url(url + "/sign-in")
        expect(notice).to_be_visible()

        # Leaving the page for the homepage and coming back is an ordinary visit.
        page.get_by_role("link", name="aadaa", exact=True).click()
        expect(page.get_by_role("heading", level=1)).to_have_text(HOME)
        page.get_by_role("link", name="Sign in").first.click()
        expect(email).to_be_visible()
        expect(notice).to_have_count(0)
        assert pretend.logout_status == 204
        browser.close()


def test_browser_tabs_share_one_sign_in(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pretend, issuer = auth
    alex, sam = USERS
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 390, "height": 844})
        context.clock.install()
        page = context.new_page()
        page.goto(url + "/transactions")
        email_code(page, alex)
        code = page.get_by_label("Authenticator code")
        expect(code).to_be_focused()

        # Half a sign-in opens nothing in another tab.
        other = context.new_page()
        other.goto(url + "/transactions")
        expect(other.get_by_label("Email address")).to_be_visible()
        other.goto(url)
        expect(other.get_by_role("heading", level=1)).to_have_text(HOME)
        other.goto(url + "/transactions")
        landing = context.new_page()
        landing.goto(url)
        expect(landing.get_by_role("heading", level=1)).to_have_text(HOME)

        # Finishing it opens the tabs that wait, and every new one.
        code.fill(MFA_CODE)
        page.keyboard.press("Enter")
        for tab in (page, other):
            expect(tab.locator("[data-transaction-id]")).to_contain_text("owner 1")
        landing.wait_for_url(url + "/overview")
        landing.close()
        home = context.new_page()
        home.goto(url)
        home.wait_for_url(url + "/overview")
        expect(home.get_by_role("heading", level=1)).to_have_text("Overview")
        assert len(pretend.sent) == 1

        # An export still asks for a new code there.
        home.goto(url + "/settings")
        open_section(home, "Privacy & data")
        home.get_by_role("button", name="Download my data").click()
        expect(
            home.get_by_label("New code from your authenticator app")
        ).to_be_visible()

        # Another browser or a private window shares nothing.
        elsewhere = browser.new_page()
        elsewhere.goto(url + "/transactions")
        expect(elsewhere.get_by_label("Email address")).to_be_visible()
        assert elsewhere.evaluate(STORED) == 0

        # Well past one token's life, using one tab keeps them all.
        stored = "JSON.parse(localStorage.getItem('aadaa-session'))"
        refresh_token = stored + ".refresh_token"
        for _ in range(9):
            issued = len(pretend.refresh_tokens)
            context.clock.fast_forward("04:00")
            # The clock would cut off a renewal that is still under way, after the
            # server has used its token. Supabase forgives that, this server doesn't.
            deadline = time.monotonic() + 10
            while len(pretend.refresh_tokens) == issued or (
                page.evaluate(refresh_token) != pretend.refresh_tokens[-1]
            ):
                assert time.monotonic() < deadline, "The tokens were not renewed"
                page.wait_for_timeout(50)
            page.keyboard.press("Shift")
            page.get_by_role("searchbox").fill("")
            for tab in (page, other):
                expect(tab.locator("[data-transaction-id]")).to_have_count(1)
        other.reload()
        expect(other.locator("[data-transaction-id]")).to_contain_text("owner 1")
        assert len(pretend.used) >= 9
        assert len(set(pretend.used)) == len(pretend.used)
        assert open_sessions(admin) == 1

        # Signing out in one tab ends all of them.
        sign_out(home)
        for tab in (page, other):
            signed_out(tab, "You signed out in another tab")
        expect(home).to_have_url(url + "/sign-in")
        assert open_sessions(admin) == 0

        # The next person's sign-in opens in every tab, with nothing of the first.
        sign_in(other, sam)
        for tab in (page, other):
            expect(tab.locator("[data-transaction-id]")).to_contain_text("owner 2")
            expect(tab.get_by_role("main")).not_to_contain_text("owner 1")

        # Also when it replaces a session that is still open.
        second = browser.new_context()
        third = second.new_page()
        third.goto(url + "/transactions")
        sign_in(third, alex)
        fourth = second.new_page()
        fourth.goto(url + "/preview/none")
        fourth.evaluate(
            "value => localStorage.setItem('aadaa-session', value)",
            page.evaluate("localStorage.getItem('aadaa-session')"),
        )
        expect(third.locator("[data-transaction-id]")).to_contain_text("owner 2")
        expect(third.get_by_role("main")).not_to_contain_text("owner 1")
        browser.close()


def test_browser_signs_out_without_activity(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, issuer = auth
    alex = next(iter(USERS))
    shots = os.environ.get("SCREENSHOTS")
    why = "You were signed out"
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 390, "height": 844})
        context.clock.install()
        page = context.new_page()
        page.goto(url + "/accounts")
        sign_in(page, alex)
        other = context.new_page()
        other.goto(url + "/sign-in")

        # Someone stops half-way through a form.
        sheet = page.get_by_role("dialog", name=re.compile("account"))
        sheet.get_by_role("button", name="Add account").click()
        sheet.get_by_role("button", name="Enter by hand").click()
        name = page.get_by_label("Account name")
        name.fill("Synthetic half-typed name")
        context.clock.fast_forward("27:00")
        page.wait_for_timeout(1200)
        warning = page.get_by_role("alertdialog", name="Are you still there?")
        expect(warning).to_have_count(0)
        context.clock.fast_forward("01:05")
        stay = warning.get_by_role("button", name="Stay signed in")
        expect(stay).to_be_focused()
        expect(warning).to_have_accessible_description(
            re.compile(r"signed out at \d+:\d\d [AP]M.*did not save will be lost")
        )
        elsewhere = other.get_by_role("alertdialog", name="Are you still there?")
        expect(elsewhere).to_be_visible()
        assert_fits(page, "warning")
        box = stay.bounding_box()
        assert box and box["height"] >= 44
        if shots:
            page.screenshot(path=f"{shots}/inactivity-warning.png")
        page.keyboard.press("Enter")
        expect(warning).to_have_count(0)
        expect(elsewhere).to_have_count(0)
        expect(name).to_have_value("Synthetic half-typed name")
        expect(name).to_be_focused()
        context.clock.fast_forward("28:05")
        page.keyboard.press("Escape")
        expect(warning).to_have_count(0)
        # Only the warning closes, not the form behind it.
        expect(name).to_have_value("Synthetic half-typed name")
        expect(name).to_be_visible()

        # Nobody answers. Renewing tokens in the background has not kept it open.
        context.clock.fast_forward("28:05")
        expect(warning).to_be_visible()
        context.clock.fast_forward("02:00")
        for tab in (page, other):
            signed_out(tab, why)
        if shots:
            page.screenshot(path=f"{shots}/signed-out-inactive.png", full_page=True)
        page.wait_for_timeout(500)
        assert open_sessions(admin) == 0

        # A computer sleeps through the limit. Being used again does not extend it.
        sign_in(page, alex)
        context.clock.pause_at(time.time() + 3 * 60 * 60)
        page.keyboard.press("Shift")
        signed_out(page, why)

        # The browser is closed meanwhile, with everything it stored kept.
        context.close()
        for later, path in ((5, ""), (31, ""), (31, "/transactions")):
            before = browser.new_context()
            page = before.new_page()
            page.goto(url + "/transactions")
            sign_in(page, alex)
            state = before.storage_state()
            before.close()
            after = browser.new_context(storage_state=state)
            after.clock.install(time=time.time() + later * 60)
            page = after.new_page()
            asked: list[str] = []

            def note_request(request: Request, asked: list[str] = asked) -> None:
                asked.append(request.url)

            page.on("request", note_request)
            page.goto(url + path)
            if later < 30:
                page.wait_for_url(url + "/overview")
                expect(menu(page)).to_be_visible()
                continue
            if path:
                signed_out(page, why)
            else:
                expect(page.get_by_role("heading", level=1)).to_have_text(HOME)
                wait_until(page, f"{STORED} === 0")
            page.wait_for_timeout(500)
            # Only the one that was opened again after five minutes stays.
            assert open_sessions(admin) == 1
            private = [r for r in asked if "/api/private" in r]
            assert all(r.endswith("/v1/auth/sign-out") for r in private), private
        browser.close()


def test_browser_says_when_someone_has_no_access_yet(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pretend, issuer = auth
    pretend.factors[1].clear()
    # The page then looks for them right after the first code.
    monkeypatch.setenv("PASSKEYS", "on")
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        with admin.begin() as conn:
            conn.execute(
                text("DELETE FROM identities WHERE subject = :id"), {"id": UUID(int=1)}
            )
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 360, "height": 800})
        page.goto(url + "/sign-in")
        page.get_by_role("button", name="First time here?").click()
        email_code(page, next(iter(USERS)))
        page.get_by_role("button", name="Show my QR code").click()
        code = page.get_by_label("Authenticator code")
        expect(code).to_be_visible()
        [first] = pretend.factors[1]
        code.fill(pretend.codes[first["id"]])
        page.keyboard.press("Enter")
        # The first setup stays open until they are let in.
        welcome = page.get_by_role("heading", name="You’re ready")
        expect(welcome).to_be_visible()
        page.wait_for_timeout(1000)
        expect(welcome).to_be_visible()
        page.reload()
        expect(welcome).to_be_visible()
        assert open_sessions(admin) == 1
        # Whoever goes on after a sign-out that failed still hears that it worked later.
        pretend.logout_status = 500
        page.get_by_role("button", name="Sign out", exact=True).click()
        retry = page.get_by_role("button", name="Retry")
        expect(retry).to_be_visible()
        page.get_by_role("button", name="Continue with email").click()
        pretend.logout_status = 204
        retry.click()
        expect(page.get_by_text("You’re signed out.")).to_be_visible()
        assert open_sessions(admin) == 0
        # Then they sign in like everyone, which leads to Overview.
        page.get_by_role("button", name="Continue with email").click()
        page.wait_for_timeout(1100)
        email_code(page, next(iter(USERS)))
        code.fill(pretend.codes[first["id"]])
        page.keyboard.press("Enter")
        expect(page.get_by_text("You don't have access yet")).to_be_visible()
        expect(menu(page)).to_have_count(0)
        assert_fits(page, "no-access")
        if shots := os.environ.get("SCREENSHOTS"):
            page.screenshot(path=f"{shots}/no-access.png", full_page=True)
        assert open_sessions(admin) == 0
        assert page.evaluate(STORED) == 0
        # The next screen no longer says it.
        page.get_by_role("button", name="Continue with email").click()
        expect(page.get_by_label("Email address")).to_be_focused()
        expect(page.get_by_text("You don't have access yet")).to_have_count(0)
        # Giving up half-way that fails can be tried again, whatever they press first.
        email_code(page, next(iter(USERS)))
        pretend.logout_status = 500
        page.get_by_role("button", name="Cancel sign-in").click()
        expect(retry).to_be_visible()
        page.get_by_role("button", name="Continue with email").click()
        expect(retry).to_be_visible()
        assert open_sessions(admin) == 1
        pretend.logout_status = 204
        retry.click()
        expect(retry).to_have_count(0)
        expect(page.get_by_role("heading", level=1)).to_be_focused()
        assert open_sessions(admin) == 0
        browser.close()


@pytest.mark.parametrize("refused", ["too old", "without an emailed code"])
def test_browser_says_when_the_api_refuses_a_session(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],
    monkeypatch: pytest.MonkeyPatch,
    refused: str,
) -> None:
    pretend, issuer = auth
    alex = next(iter(USERS))
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context()
        page = context.new_page()
        asked: list[str] = []
        context.on("request", lambda request: asked.append(request.url))
        page.goto(url + "/transactions")
        if refused == "too old":
            sign_in(page, alex)
            other = context.new_page()
            other.goto(url + "/transactions")
            expect(other.locator("[data-transaction-id]")).to_have_count(1)
            with admin.begin() as conn:
                conn.execute(
                    text(
                        "UPDATE auth.sessions SET created_at = now() - interval"
                        " '7 days' WHERE id <> ALL(:setup)"
                    ),
                    {"setup": [UUID(int=101), UUID(int=102)]},
                )
            asked.clear()
            page.get_by_role("searchbox").fill("synthetic")
        else:
            other = context.new_page()
            other.goto(url + "/transactions")
            pretend.first_method = "password"
            email_code(page, alex)
            page.get_by_label("Authenticator code").fill(MFA_CODE)
            asked.clear()
            page.keyboard.press("Enter")

        # Every tab says so, and none of them tries the session again.
        for tab in (page, other):
            signed_out(tab, "Your session ended")
        page.wait_for_timeout(3000)
        for tab in (page, other):
            signed_out(tab, "Your session ended")
        assert open_sessions(admin) == 0
        # A tab that is refused before it hears from the other ends the session too.
        private = [a for a in asked if "/api/private" in a]
        ends = [a for a in private if a.endswith("/v1/auth/sign-out")]
        assert len(ends) in (1, 2), asked
        # What each tab asks first at most, and nothing after the answer. That is its
        # accounts, categories, recurring payments and questions to review.
        assert len(private) - len(ends) <= 8, asked

        # Signing in again opens both.
        pretend.first_method = "otp"
        sign_in(page, alex)
        for tab in (page, other):
            expect(tab.locator("[data-transaction-id]")).to_contain_text("owner 1")
        browser.close()


def test_browser_private_homepage(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pretend, issuer = auth
    monkeypatch.setenv("DEMO_URL", "https://demo.example")
    with (
        running(admin, issuer, monkeypatch) as url,
        sync_playwright() as playwright,
    ):
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 360, "height": 800})
        asked: list[str] = []
        page.on("request", lambda r: asked.append(r.url))
        # Note what the browser is about to draw, in every frame of every page.
        page.expose_function("drew", (drawn := set[str]()).add)
        page.add_init_script("""
            const seen = selector => [...document.querySelectorAll(selector)]
                .some(e => e.checkVisibility({ visibilityProperty: true }));
            (function look() {
                if (seen("#demo")) drew("homepage");
                if (seen("nav.main-menu")) drew("menu");
                requestAnimationFrame(look);
            })();
        """)
        title = page.get_by_role("heading", level=1)
        page.goto(url, wait_until="networkidle")
        expect(title).to_have_text(HOME)
        assert drawn == {"homepage"}
        assert page.locator("meta[property^='og:']").count() == 0
        demo = page.get_by_role("link", name="Try the demo").first
        expect(demo).to_have_attribute("href", "https://demo.example/overview")
        assert all(r.startswith((url, "data:")) for r in asked), asked
        assert not any("/api/" in r for r in asked)
        assert page.evaluate("document.documentElement.scrollWidth") <= 360

        # Giving up half-way stays here, also when that needs a second try.
        page.get_by_role("link", name="Sign in").first.click()
        email_code(page, next(iter(USERS)))
        pretend.logout_status = 500
        page.get_by_role("button", name="Cancel sign-in").click()
        retry = page.get_by_role("button", name="Retry")
        expect(retry).to_be_visible()
        pretend.logout_status = 204
        retry.click()
        expect(retry).to_have_count(0)
        expect(page.get_by_label("Email address")).to_be_visible()
        expect(page).to_have_url(url + "/sign-in")

        # The homepage's sign-in ends on Overview.
        email_code(page, next(iter(USERS)))
        assert drawn == {"homepage"}
        page.get_by_label("Authenticator code").fill(MFA_CODE)
        page.get_by_role("button", name="Sign in", exact=True).click()
        expect(title).to_have_text("Overview")
        expect(page).to_have_url(url + "/overview")
        expect(page.get_by_role("main")).to_be_focused()

        # Someone who is signed in never sees the homepage, however they come.
        drawn.clear()
        page.go_back()
        page.wait_for_url(url + "/overview")
        expect(title).to_have_text("Overview")
        page.goto(url)
        page.wait_for_url(url + "/overview")
        expect(title).to_have_text("Overview")
        choose_settings(page)
        open_section(page, "Sign-in methods")
        expect(page.get_by_role("heading", name="Authenticator apps")).to_be_visible()
        page.get_by_role("link", name="Overview", exact=True).click()
        expect(title).to_have_text("Overview")
        expect(menu(page)).to_be_visible()
        assert drawn == {"menu"}

        sign_out(page)
        expect(page).to_have_url(url + "/sign-in")
        assert page.evaluate(STORED) == 0

        # Without a session no page draws the menu, not even for a moment.
        drawn.clear()
        for path in ("/overview", "/accounts", "/settings"):
            page.goto(url + path)
            expect(page.get_by_label("Email address")).to_be_visible()
        assert "menu" not in drawn
        browser.close()


def test_browser_authenticator_setup_backup_and_reset(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    pretend, issuer = auth
    email = "alex.mercer@example.test"
    pretend.factors[1].clear()
    shots = os.environ.get("SCREENSHOTS")
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 360, "height": 800})
        console: list[str] = []
        ours: list[Request] = []
        page.on("console", lambda message: console.append(message.text))
        page.on("request", lambda r: ours.append(r) if r.url.startswith(url) else None)

        def fits(name: str) -> None:
            assert_fits(page, name)
            if shots:
                page.screenshot(path=f"{shots}/{name}.png", full_page=True)

        # A first sign-in opens nothing until the new app has given a code.
        page.goto(url + "/sign-in")
        email_code(page, email)
        heading = heading_on(page)
        expect(heading).to_be_focused()
        assert pretend.factors[1] == []
        fits("setup-intro")
        page.get_by_role("button", name="Show my QR code").click()
        expect(heading).to_be_focused()
        expect(page.get_by_role("heading")).to_have_count(1)
        picture = page.get_by_role("img", name="QR code")
        assert picture.evaluate("image => image.complete && image.naturalWidth > 0")
        expect(page.get_by_text(SETUP_KEY)).to_be_visible()
        fits("setup")
        assert SETUP_KEY not in page.evaluate("JSON.stringify({...sessionStorage})")
        assert SETUP_KEY not in page.evaluate("JSON.stringify({...localStorage})")

        # Leaving the page hides the key, also when coming back.
        page.get_by_role("link", name="aadaa", exact=True).click()
        # Half a sign-in is not one, so the homepage shows.
        expect(page.get_by_role("heading", level=1)).to_have_text(HOME)
        page.go_back()
        expect(heading).to_be_visible()
        expect(page.get_by_text(SETUP_KEY)).to_have_count(0)
        page.get_by_role("button", name="Show my QR code").click()
        expect(page.get_by_text(SETUP_KEY)).to_be_visible()

        # A reload drops the key, and an unfinished setup can start again.
        page.reload()
        expect(heading).to_be_visible()
        expect(page.get_by_text(SETUP_KEY)).to_have_count(0)
        page.get_by_role("button", name="Show my QR code").click()
        code = page.get_by_label("Authenticator code")
        code.fill("000000")
        page.keyboard.press("Enter")
        expect(page.locator("main [role=alert]")).to_contain_text("did not match")
        expect(code).to_be_focused()
        [first] = pretend.factors[1]
        code.fill(pretend.codes[first["id"]])
        page.keyboard.press("Enter")
        expect(page.get_by_role("heading", name="You’re ready")).to_be_focused()
        expect(page.get_by_text(SETUP_KEY)).to_have_count(0)
        fits("ready")

        # A backup is added in Settings, and needs a code from the first one.
        page.get_by_role("link", name="Review sign-in methods").click()
        expect(page).to_have_url(url + "/settings#sign-in-methods")
        code = page.get_by_label("6-digit code from the app")
        page.get_by_role("button", name="Add a backup").click()
        current = page.get_by_label("Code from your current authenticator")
        current.fill("000000")
        page.keyboard.press("Enter")
        expect(page.locator("main [role=alert]")).to_contain_text("did not match")
        assert len(pretend.factors[1]) == 1
        current.fill(pretend.codes[first["id"]])
        page.keyboard.press("Enter")
        expect(code).to_be_visible()
        fits("backup")

        # Cancelling drops the unfinished one, so its key is worth nothing.
        pretend.delete_status = 503
        page.get_by_role("button", name="Cancel").click()
        expect(page.locator("main [role=alert]")).to_contain_text("still works")
        expect(code).to_be_visible()
        fits("cancel-failed")
        pretend.delete_status = 204
        # If the list can't be read back after a change, the old one is not offered.
        pretend.user_status_after_delete = 503
        page.get_by_role("button", name="Cancel").click()
        expect(page.get_by_role("heading", name="Authenticator apps")).to_be_focused()
        expect(page.locator("main [role=alert]")).to_contain_text("could not be loaded")
        expect(page.get_by_text(first["friendly_name"])).to_have_count(0)
        expect(page.get_by_role("button", name="Add a backup")).to_have_count(0)
        pretend.user_status = pretend.user_status_after_delete = 200
        page.get_by_role("button", name="Try again").click()
        expect(page.get_by_text(first["friendly_name"])).to_be_visible()
        expect(page.get_by_text(SETUP_KEY)).to_have_count(0)
        page.get_by_role("button", name="Add a backup").click()
        expect(current).to_be_focused()
        assert pretend.factors[1] == [first]
        current.fill(pretend.codes[first["id"]])
        page.keyboard.press("Enter")
        expect(code).to_be_visible()
        second = pretend.factors[1][1]
        code.fill(pretend.codes[second["id"]])
        page.keyboard.press("Enter")
        expect(page.get_by_text("Your backup is ready")).to_be_visible()
        expect(page.get_by_role("button", name="Remove")).to_have_count(2)
        fits("two-authenticators")

        # The first device is lost, still signed in. The backup signs in here,
        # and removing the first one ends the session on the lost device.
        lost = page.context
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.goto(url + "/sign-in")
        email_code(page, email)
        page.get_by_text("Can’t access your app?").click()
        expect(page.get_by_text("contact the person who invited you")).to_be_visible()
        fits("lost")
        page.get_by_label("Authenticator code").fill(pretend.codes[second["id"]])
        page.get_by_role("button", name="Sign in", exact=True).click()
        choose_settings(page)
        open_section(page, "Sign-in methods")
        page.get_by_role("button", name=f"Remove {first['friendly_name']}").click()
        keep = page.get_by_label("Code from the one you are keeping")
        expect(keep).to_be_focused()
        keep.fill(pretend.codes[first["id"]])
        page.keyboard.press("Enter")
        expect(page.locator("main [role=alert]")).to_contain_text("you are keeping")
        fits("remove")
        # If the lost device can't be signed out, the page keeps offering to.
        pretend.logout_status = 500
        keep.fill(pretend.codes[second["id"]])
        page.keyboard.press("Enter")
        expect(page.locator("main [role=alert]")).to_contain_text("nothing was removed")
        assert len(pretend.factors[1]) == 2
        pretend.logout_status = 204
        keep.fill(pretend.codes[second["id"]])
        # The old list is not offered while the new one is on its way.
        removals: list[str] = []
        slow: list[Route] = []

        def hold_new_list(route: Route) -> None:
            if route.request.method == "DELETE":
                removals.append(route.request.url)
            if removals and route.request.url.endswith("/user"):
                slow.append(route)
            else:
                route.continue_()

        page.route("**/auth/v1/**", hold_new_list)
        page.keyboard.press("Enter")
        expect(page.get_by_text("Authenticator 1 was removed")).to_be_visible()
        expect(page.get_by_text(first["friendly_name"], exact=True)).to_have_count(0)
        expect(page.get_by_role("button", name="Add a backup")).to_have_count(0)
        removals.clear()
        while slow:
            slow.pop().continue_()
        expect(page.get_by_role("button", name="Add a backup")).to_be_visible()
        assert pretend.factors[1] == [second]
        old = lost.pages[0]
        menu(old).get_by_role("link", name="Overview", exact=True).click()
        expect(old.get_by_label("Email address")).to_be_visible()
        page.get_by_role("link", name="Overview", exact=True).click()
        with opening_recorded(page, "transactions"):
            page.get_by_role("link", name="Transactions", exact=True).click()
        rows = page.locator("[data-transaction-id]")
        expect(rows).to_have_count(1)

        # After losing both, the owner's reset ends every session at once.
        pretend.factors[1].clear()
        with admin.begin() as conn:
            conn.execute(text("DELETE FROM auth.sessions"))
        page.get_by_role("searchbox").fill("shop")
        expect(page.get_by_label("Email address")).to_be_visible()
        page.goto(url + "/sign-in")
        email_code(page, email)
        expect(heading_on(page)).to_be_visible()

        for request in ours:
            shown = request.url + str(request.all_headers()) + (request.post_data or "")
            assert SETUP_KEY not in shown
        browser.close()
    logs = "".join(capfd.readouterr()) + "".join(console)
    assert SETUP_KEY not in logs and "otpauth" not in logs


def heading_on(page: Page) -> Locator:
    return page.get_by_role("heading", name="Set up your authenticator")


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
        # In a window too low for the whole sun, it is left out.
        page.emulate_media(reduced_motion="reduce")
        for height, shown in ((860, True), (850, False)):
            page.set_viewport_size({"width": 2560, "height": height})
            sun = page.locator(".home-landscape circle")
            expect(sun).to_be_visible(visible=shown)
            box = sun.bounding_box()
            assert (box is not None and box["y"] >= 0) == shown
        page.goto(url)
        expect(page.get_by_role("heading", level=1)).to_have_text(HOME)
        browser.close()


def test_browser_sign_in_scene(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SUPABASE_ISSUER", "https://synthetic.supabase.co/auth/v1")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_synthetic")
    with web_server("http://127.0.0.1:1") as url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 360, "height": 800})
        page.route("https://synthetic.supabase.co/**", lambda r: r.abort())
        hills = page.locator(".home-landscape")
        page.goto(url + "/transactions")
        email = page.get_by_label("Email address")
        email.fill("alex.mercer@example.test")
        assert_fits(page, "email address")
        before = hills.bounding_box()
        page.get_by_role("button", name="Email me a code").click()
        expect(page.locator("main [role=alert]")).to_be_visible()
        after = hills.bounding_box()
        assert before and after and before["height"] == after["height"]

        # A phone on its side, with the camera on the left.
        page.set_viewport_size({"width": 844, "height": 390})
        page.context.new_cdp_session(page).send(
            "Emulation.setSafeAreaInsetsOverride",
            {"insets": {"left": 59, "right": 59, "bottom": 21}},
        )
        logo = page.get_by_role("img", name="aadaa")
        for path in ("/transactions", "/sign-in"):
            page.goto(url + path)
            expect(email).to_be_visible()
            sky, name = hills.bounding_box(), logo.bounding_box()
            assert sky and (sky["x"], sky["width"]) == (0, 844)
            assert name and name["x"] >= 59
            fit = page.locator("meta[name=viewport]").get_attribute("content")
            assert fit and "viewport-fit=cover" in fit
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
        for path in (
            "/overview",
            "/overview/recurring",
            "/investments",
            "/transactions",
            "/settings",
        ):
            page.goto(url + path, wait_until="networkidle")
            expect(page.get_by_text("Demo", exact=True)).to_be_visible()
            expect(page.get_by_role("link", name="Sign in")).to_have_count(0)
        for code in ("GoTrueClient", "Email me a code"):
            assert scripts and not any(code in script for script in scripts), code
        for path in ("/sign-in", "/api/private/v1/accounts"):
            response = page.goto(url + path)
            assert response and response.status == 404
        browser.close()
