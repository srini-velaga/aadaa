"""Passkeys in a real browser with Supabase's own server and a pretend Face ID.

Chromium's virtual authenticator makes and uses them. Run by make check-database.
"""

import os
import re
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from playwright.sync_api import CDPSession, Page, Route, expect, sync_playwright
from postgres import ISSUER, admin, server, web_server  # noqa: F401
from postgres_private_environment import (
    PUBLISHABLE,
    SECRET,
    hosted,  # noqa: F401
    sign_in_server,
)
from postgres_sign_in_browser import API, assert_fits
from sqlalchemy import Engine, text

from database import invite
from database.models import AccountRow, Passkey
from database.private import private_engine
from database.provision_private import provision_private
from scripts import check_private

EMAIL = "alex.mercer@example.test"
# Passkeys belong to an address, so the browser finds the website at a fixed one.
SITE = "http://localhost"
ACCOUNT = "Synthetic everyday account"


@contextmanager
def running(
    hosted: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[tuple[str, check_private.Environment, check_private.Person]]:
    """The website, the API and one person who has set up an authenticator."""
    with sign_in_server(monkeypatch, sign_ups=False, passkeys_at=SITE) as auth:
        command.upgrade(Config("database/alembic.ini"), "head")
        provision_private()
        private_engine.cache_clear()
        env = check_private.Environment(auth, "http://127.0.0.1:1", PUBLISHABLE, SECRET)
        body = {"email": EMAIL, "email_confirm": True}
        user = env.administer("POST", "users", body)
        person = check_private.Person(UUID(user["id"]), EMAIL)
        env.first_sign_in(person)
        with hosted.begin() as conn:
            person.owner = invite.give_access(conn, ISSUER, person.id)
            conn.execute(
                sa.insert(AccountRow).values(
                    owner_id=person.owner,
                    id=uuid4(),
                    name=ACCOUNT,
                    kind="checking",
                    currency="USD",
                    source="manual",
                )
            )
        monkeypatch.setenv("PRETEND_AUTH", auth)
        api = [sys.executable, "-c", API, "finance_api:app", "--host", "127.0.0.1"]
        api_env = {k: v for k, v in os.environ.items() if k != "POSTGRES_PASSWORD"}
        monkeypatch.setenv("SUPABASE_ISSUER", auth)
        monkeypatch.setenv("PASSKEYS", "on")
        with server(api, api_env) as api_url, web_server(api_url) as url:
            yield url, env, person


class Device:
    def __init__(self, page: Page) -> None:
        self.cdp: CDPSession = page.context.new_cdp_session(page)
        self.cdp.send("WebAuthn.enable")
        options = {
            "protocol": "ctap2",
            "transport": "internal",
            "hasResidentKey": True,
            "hasUserVerification": True,
            "isUserVerified": True,
            "automaticPresenceSimulation": True,
        }
        added = self.cdp.send("WebAuthn.addVirtualAuthenticator", {"options": options})
        self.id = added["authenticatorId"]

    def recognizes(self, person: bool) -> None:
        self.cdp.send(
            "WebAuthn.setUserVerified",
            {"authenticatorId": self.id, "isUserVerified": person},
        )

    def waits(self, waiting: bool) -> None:
        """Whether its window stays open until someone touches it."""
        self.cdp.send(
            "WebAuthn.setAutomaticPresenceSimulation",
            {"authenticatorId": self.id, "enabled": not waiting},
        )

    def passkeys(self) -> int:
        kept = self.cdp.send("WebAuthn.getCredentials", {"authenticatorId": self.id})
        return len(kept["credentials"])


def test_passkeys(
    hosted: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with (
        running(hosted, monkeypatch) as (url, env, person),
        sync_playwright() as playwright,
    ):
        port = url.rsplit(":", 1)[1]
        mapped = f"--host-resolver-rules=MAP localhost:80 127.0.0.1:{port}"
        browser = playwright.chromium.launch(args=[mapped])
        context = browser.new_context(viewport={"width": 390, "height": 844})
        context.set_default_timeout(10_000)
        page = context.new_page()
        device = Device(page)
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))

        # No mail is sent here, so the test asks for the code as administrator.
        def sent(route: Route) -> None:
            headers = {"Access-Control-Allow-Origin": "*"}
            route.fulfill(status=200, json={}, headers=headers)

        context.route(re.compile(r"/auth/v1/otp"), sent)

        def session() -> object:
            return page.evaluate("localStorage.getItem('aadaa-session')")

        def stored() -> object:
            count = text("SELECT count(*) FROM auth.webauthn_credentials")
            with hosted.connect() as conn:
                return conn.scalar(count)

        def app_code() -> str:
            return check_private.one_time_code(person.setup_key)

        def sign_in_with_codes() -> None:
            page.get_by_role("button", name="Continue with email").click()
            page.get_by_label("Email address").fill(EMAIL)
            page.get_by_role("button", name="Email me a code").click()
            link = {"type": "magiclink", "email": EMAIL}
            code = env.administer("POST", "generate_link", link)["email_otp"]
            page.get_by_label("Email code").fill(code)
            page.get_by_role("button", name="Continue", exact=True).click()
            page.get_by_label("Authenticator code").fill(app_code())
            page.get_by_role("button", name="Sign in", exact=True).click()

        def sign_out() -> None:
            page.get_by_role("button", name="Profile").click()
            page.get_by_role("button", name="Sign out", exact=True).click()
            page.get_by_text("You’re signed out.").wait_for()
            assert session() is None

        alert = page.locator("main [role=alert]")
        passkeys = page.get_by_role("region", name="Passkeys")
        with_passkey = page.get_by_role("button", name="Sign in with a passkey")
        again = page.get_by_role("button", name="Try passkey again")
        canceled = "Passkey sign-in was canceled."
        methods = f"{SITE}/settings#sign-in-methods"
        code = passkeys.get_by_label("Code from your authenticator app")
        offer = page.get_by_role("region", name="Skip the codes next time")

        # A device without one changes nothing, and the codes keep working.
        page.goto(f"{SITE}/sign-in")
        expect(with_passkey).to_be_visible()
        assert_fits(page, "sign-in")
        with_passkey.click()
        expect(alert).to_have_text(canceled)
        expect(again).to_be_enabled()
        sign_in_with_codes()
        page.wait_for_url(f"{SITE}/overview")
        expect(page.get_by_role("main")).to_contain_text(ACCOUNT)
        expect(offer).to_be_visible()
        # It opens the section, also for someone who is on that page already.
        page.goto(f"{SITE}/settings")
        expect(page.get_by_role("radio", name="System")).to_be_visible()
        offer.get_by_role("link", name="Set up a passkey").click()

        # A device that does not recognize the person makes none.
        device.recognizes(False)
        passkeys.get_by_role("button", name="Set up a passkey").click()
        expect(code).to_be_focused()
        assert_fits(page, "add")
        code.fill(app_code())
        passkeys.get_by_role("button", name="Continue").click()
        make = passkeys.get_by_role("button", name="Make the passkey")
        expect(make).to_be_focused()
        expect(alert).to_be_visible()
        assert device.passkeys() == 0
        # The same code still counts after that.
        device.recognizes(True)
        make.click()
        expect(passkeys.get_by_text("Your passkey is ready.")).to_be_visible()
        expect(passkeys.get_by_role("listitem")).to_have_count(1)
        expect(passkeys.get_by_text("Not finished")).to_have_count(0)
        assert device.passkeys() == 1
        assert_fits(page, "list")

        sign_out()
        device.recognizes(False)
        with_passkey.click()
        expect(alert).to_have_text(canceled)
        assert session() is None
        device.recognizes(True)
        # A window that nobody answers can be left from the page too.
        device.waits(True)
        again.click()
        expect(page.get_by_role("heading", name="Use your passkey")).to_be_focused()
        page.wait_for_timeout(500)
        page.get_by_role("button", name="Cancel", exact=True).click()
        expect(alert).to_have_text(canceled)
        expect(alert).to_be_focused()
        assert session() is None
        device.waits(False)
        again.click()
        page.wait_for_url(f"{SITE}/overview")
        expect(page.get_by_role("main")).to_contain_text(ACCOUNT)
        expect(offer).to_have_count(0)
        # Another tab and a reload have the same session, and / opens the app.
        other = context.new_page()
        other.goto(SITE)
        other.wait_for_url(f"{SITE}/overview")
        expect(other.get_by_role("main")).to_contain_text(ACCOUNT)
        other.close()
        page.reload()
        expect(page.get_by_role("main")).to_contain_text(ACCOUNT)

        # Supabase knows this passkey, but nobody allowed it with a code.
        sign_out()
        with hosted.begin() as conn:
            conn.execute(sa.delete(Passkey))
        with_passkey.click()
        expect(alert).to_contain_text("This passkey can't open aadaa")
        assert session() is None
        page.reload()
        sign_in_with_codes()
        page.wait_for_url(f"{SITE}/overview")
        page.goto(methods)
        expect(passkeys.get_by_text("Not finished")).to_be_visible()
        remove = passkeys.get_by_role("button", name=re.compile("^Remove"))
        remove.click()
        code.fill(app_code())
        remove.click()
        expect(passkeys.get_by_text("was removed.")).to_be_visible()
        expect(passkeys.get_by_role("listitem")).to_have_count(0)
        assert stored() == 0

        # The device goes on offering it.
        sign_out()
        with_passkey.click()
        expect(alert).to_contain_text("This passkey can't open aadaa")
        assert session() is None
        sign_in_with_codes()
        page.wait_for_url(f"{SITE}/overview")
        page.goto(methods)

        # Removing one ends the session that it opened.
        passkeys.get_by_role("button", name="Set up a passkey").click()
        code.fill(app_code())
        passkeys.get_by_role("button", name="Continue").click()
        expect(passkeys.get_by_text("Your passkey is ready.")).to_be_visible()
        sign_out()
        with_passkey.click()
        page.wait_for_url(f"{SITE}/overview")
        page.goto(methods)
        remove.click()
        code.fill(app_code())
        remove.click()
        expect(with_passkey).to_be_visible()
        assert stored() == 0
        assert not errors
