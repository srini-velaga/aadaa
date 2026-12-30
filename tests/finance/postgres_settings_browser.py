"""Exporting and deleting in Settings, through Next.js and the private API."""

import io
import re
from collections.abc import Callable
from urllib.parse import urljoin
from zipfile import ZipFile

import pytest
from playwright.sync_api import Page, Route, expect, sync_playwright
from postgres import admin  # noqa: F401
from postgres_ledger import add_long_history
from postgres_sign_in_browser import (  # noqa: F401
    MFA_CODE,
    USERS,
    PretendAuth,
    assert_fits,
    auth,
    choose_settings,
    email_code,
    open_section,
    profile,
    running,
    sign_in,
    sign_out,
)
from sqlalchemy import Engine, select

from database.models import Erasure, Identity, TransactionRow

CODE = "New code from your authenticator app"


def open_settings(page: Page, url: str, email: str) -> None:
    page.goto(url + "/sign-in")
    sign_in(page, email)
    page.goto(url + "/settings")
    open_section(page, "Privacy & data")


def end_session(page: Page) -> None:
    """Do what another tab with the same session does when it signs out."""
    other = page.context.new_page()
    # A page that does not look at the session itself.
    other.goto(urljoin(page.url, "/preview/none"))
    other.evaluate("localStorage.clear()")
    other.close()


def press_until(page: Page, done: Callable[[], bool]) -> None:
    for _ in range(40):
        page.keyboard.press("Tab")
        if done():
            return
    pytest.fail("The keyboard did not reach it")


def test_browser_export_and_deletion(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, issuer = auth

    def asked_to_be_deleted() -> list[int]:
        query = select(Identity.subject).join(
            Erasure, Erasure.owner_id == Identity.owner_id
        )
        with admin.connect() as conn:
            return sorted(subject.int for subject in conn.scalars(query))

    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        with admin.begin() as conn:
            query = select(TransactionRow.owner_id).where(
                TransactionRow.merchant == "Synthetic shop of owner 1"
            )
            add_long_history(conn, conn.scalars(query).one())
        browser = playwright.chromium.launch()
        first, second = USERS
        page = browser.new_context(viewport={"width": 360, "height": 800}).new_page()
        main = page.get_by_role("main")
        controls = main.get_by_role("button", name=re.compile("Download|Delete|Cancel"))
        code = main.get_by_label(CODE)
        alert = main.get_by_role("alert")
        page.goto(url + "/settings")
        expect(main.get_by_label("Email address")).to_be_visible()
        expect(controls).to_have_count(0)

        open_settings(page, url, first)
        start = main.get_by_role("button", name="Download my data")
        start.click()
        expect(code).to_be_focused()
        main.get_by_role("button", name="Cancel").click()
        expect(start).to_be_focused()
        expect(start).to_have_attribute("aria-expanded", "false")
        start.click()
        page.keyboard.type("000000")
        page.keyboard.press("Enter")
        expect(alert).to_contain_text("did not match")
        expect(code).to_be_focused()
        code.fill(MFA_CODE)
        with page.expect_download() as download:
            page.keyboard.press("Enter")
        expect(
            main.get_by_role("region", name="Download my data").get_by_role("status")
        ).to_contain_text("has started")
        name = download.value.suggested_filename
        assert re.fullmatch(r"aadaa-export-\d{4}-\d\d-\d\d\.zip", name)
        with ZipFile(io.BytesIO(download.value.path().read_bytes())) as archive:
            assert archive.testzip() is None
            rows = archive.read("transactions.csv").decode()
        assert "Synthetic shop of owner 1" in rows
        assert rows.count("Synthetic long history") == 20_000
        assert "owner 2" not in rows

        # With the keyboard alone, and not before the box is ticked.
        delete = main.get_by_role("button", name="Delete everything", exact=True)
        for_good = main.get_by_role("button", name="Delete everything for good")
        delete.click()
        expect(main.get_by_role("heading", name="What is erased")).to_be_focused()
        # The privacy policy promises the same limits.
        expect(main).to_contain_text("keep a copy for up to 7 days")
        expect(main).to_contain_text("in our Gmail account, until we delete them")
        expect(code).to_be_disabled()
        expect(for_good).to_be_disabled()
        box = main.get_by_role("checkbox")
        press_until(page, lambda: box.evaluate("el => el === document.activeElement"))
        page.keyboard.press("Space")
        press_until(page, lambda: code.evaluate("el => el === document.activeElement"))
        page.keyboard.type("000000")
        page.keyboard.press("Enter")
        expect(alert).to_contain_text("did not match")
        box.focus()
        page.keyboard.press("Space")
        page.keyboard.press("Space")
        expect(box).to_be_focused()
        expect(box).to_be_checked()
        assert asked_to_be_deleted() == []
        assert page.evaluate("document.documentElement.scrollWidth") <= 360

        # Codes are told apart by the second, and nobody has two in one second.
        page.wait_for_timeout(1100)
        code.fill(MFA_CODE)
        # Someone who opens another page before the answer still learns the outcome.
        held: list[Route] = []
        page.route("**/api/private/v1/me?*", held.append, times=1)
        with page.expect_request("**/api/private/v1/me?*"):
            page.keyboard.press("Enter")
        page.get_by_role("link", name="Privacy policy").click()
        expect(page).to_have_url(url + "/privacy")
        held[0].continue_()
        done = main.get_by_role("heading", name="Your data is being deleted")
        expect(done).to_be_focused()
        expect(controls).to_have_count(0)
        expect(page.get_by_role("link", name="Sign in", exact=True)).to_be_visible()
        assert_fits(page, "after deletion")
        assert page.evaluate("localStorage.length + sessionStorage.length") == 0
        assert asked_to_be_deleted() == [1]

        # Someone who comes back before the answer sees that the request is on its way.
        # Trouble with the next try must not hide that it may have started.
        page = browser.new_context(viewport={"width": 360, "height": 800}).new_page()
        main = page.get_by_role("main")
        open_settings(page, url, second)

        def fail(route: Route) -> None:
            route.fulfill(status=503)

        def lose_reply(route: Route) -> None:
            assert route.fetch().status == 202
            route.abort()

        def open_deletion() -> None:
            main.get_by_role("button", name="Delete everything", exact=True).click()
            main.get_by_role("checkbox").check()

        def try_to_delete() -> None:
            main.get_by_label(CODE).fill(MFA_CODE)
            page.keyboard.press("Enter")

        def come_back_while_waiting() -> None:
            page.get_by_role("link", name="Transactions", exact=True).click()
            title = main.get_by_role("heading", name="Transactions").first
            expect(title).to_be_attached()
            choose_settings(page)
            expect(main).to_contain_text("asking for the deletion")
            delete = main.get_by_role("button", name="Delete everything", exact=True)
            # Settings opens where the request is.
            expect(delete).to_have_attribute("aria-disabled", "true")

        held.clear()
        page.route("**/api/private/v1/me/confirmations", held.append, times=1)
        open_deletion()
        with page.expect_request("**/api/private/v1/me/confirmations"):
            try_to_delete()
        come_back_while_waiting()
        transactions = main.get_by_role("heading", name="Transactions").first
        page.get_by_role("link", name="Transactions", exact=True).click()
        expect(transactions).to_be_attached()
        fail(held.pop())
        page.wait_for_timeout(300)
        choose_settings(page)
        refused = main.get_by_text("Nothing was deleted")
        expect(refused).to_be_visible()
        # It was said, so a later visit opens like any other.
        page.get_by_role("link", name="Transactions", exact=True).click()
        expect(transactions).to_be_attached()
        choose_settings(page)
        expect(main.get_by_role("radio", name="System")).to_be_visible()
        expect(refused).to_be_hidden()
        expect(main.get_by_text("Your last deletion did not go")).to_be_visible()
        open_section(page, "Privacy & data")
        page.route("**/api/private/v1/me?*", held.append, times=1)
        open_deletion()
        with page.expect_request("**/api/private/v1/me?*"):
            try_to_delete()
        come_back_while_waiting()

        # The session ends before the answer, as it does when another tab signs out.
        end_session(page)
        waiting = main.get_by_role("heading", name="Waiting for an answer")
        unsure = main.get_by_role("heading", name="We could not confirm the deletion")
        expect(waiting).to_be_focused()
        waiting.blur()
        fail(held.pop())
        expect(unsure).to_be_focused()
        page.go_back()
        expect(page).to_have_url(url + "/transactions")
        expect(unsure).to_be_focused()

        # A refusal after signing out leaves nothing to say about the deletion.
        main.get_by_role("link", name="sign in").click()
        sign_in(page, second)
        choose_settings(page)
        open_section(page, "Privacy & data")
        page.route("**/api/private/v1/me?*", held.append, times=1)
        open_deletion()
        with page.expect_request("**/api/private/v1/me?*"):
            try_to_delete()
        failing = True
        # Taking a route away would let the request that is held go on.
        page.route(
            "**/auth/sign-out",
            lambda route: fail(route) if failing else route.continue_(),
        )
        sign_out(page)
        expect(waiting).to_be_focused()
        # A sign-out that failed says so here too.
        expect(main.get_by_role("alert")).to_contain_text("did not confirm")
        failing = False
        main.get_by_role("button", name="Retry").click()
        expect(main.get_by_role("alert")).to_have_count(0)
        expect(waiting).to_be_visible()
        held.pop().fulfill(status=403)
        expect(page).to_have_url(url + "/sign-in")
        expect(main.get_by_text("You’re signed out.")).to_be_visible()

        # Whoever signs in next is neither told about it nor moved to another page.
        page.wait_for_timeout(1100)
        sign_in(page, second)
        choose_settings(page)
        open_section(page, "Privacy & data")
        page.route("**/api/private/v1/me?*", held.append, times=1)
        open_deletion()
        with page.expect_request("**/api/private/v1/me?*"):
            try_to_delete()
        sign_out(page)
        expect(waiting).to_be_focused()
        page.get_by_role("link", name="Sign in", exact=True).click()
        email_code(page, second)
        mfa = page.get_by_label("6-digit authenticator code")
        expect(mfa).to_be_visible()
        with page.expect_response("**/api/private/v1/me?*"):
            held.pop().fulfill(status=202)
        page.wait_for_timeout(500)
        expect(mfa).to_be_visible()
        mfa.fill(MFA_CODE)
        page.get_by_role("button", name="Verify code").click()
        expect(profile(page)).to_be_visible()
        # The record of this page comes a second later. After the deletion it would be
        # refused, which ends the session.
        with page.expect_response("**/api/private/v1/page-openings"):
            page.goto(url + "/settings")

        open_section(page, "Privacy & data")
        # Someone who opens another section meanwhile still sees the warning.
        page.route("**/api/private/v1/me?*", held.append, times=1)
        open_deletion()
        with page.expect_request("**/api/private/v1/me?*"):
            try_to_delete()
        open_section(page, "Appearance")
        expect(main.get_by_label(CODE)).to_be_hidden()
        fail(held.pop())
        warning = main.get_by_role("alert").filter(has_text="could not confirm")
        expect(warning).to_be_focused()
        # Beside that section, where they may have been typing.
        expect(main.get_by_role("radio", name="System")).to_be_visible()
        page.route("**/api/private/v1/me/confirmations", held.append, times=1)
        with page.expect_request("**/api/private/v1/me/confirmations"):
            try_to_delete()
        expect(main).to_contain_text("asking for the deletion")
        expect(warning).to_be_visible()
        open_section(page, "Appearance")
        fail(held.pop())
        expect(main.get_by_text("not available right now")).to_be_visible()
        # Once closed, it opens in place of the others again.
        privacy = main.get_by_role("heading", name="Privacy & data")
        privacy.click()
        expect(warning).to_be_hidden()
        privacy.click()
        expect(warning).to_be_visible()
        expect(main.get_by_role("radio", name="System")).to_be_hidden()
        expect(warning).to_be_visible()

        # The request arrives, but its answer never does. A phone must show that beside
        # the button.
        page.route("**/api/private/v1/me?*", lose_reply, times=1)
        try_to_delete()
        expect(warning).to_be_focused()
        expect(warning).to_be_in_viewport()
        assert asked_to_be_deleted() == [1, 2]
        page.wait_for_timeout(1100)
        try_to_delete()
        expect(unsure).to_be_focused()
        expect(main).to_contain_text("the deletion has started")
