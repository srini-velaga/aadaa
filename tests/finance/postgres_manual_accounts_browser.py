"""Manual accounts through Next.js and the private API with synthetic owners."""

import os
import re
import sys
from collections.abc import Callable
from decimal import Decimal
from secrets import token_hex

import pytest
from alembic import command
from alembic.config import Config
from playwright.sync_api import Route, expect, sync_playwright
from postgres import admin, demo, invite_two_owners, server, web_server  # noqa: F401
from postgres_card_rewards import BOTH, TODAY
from postgres_sign_in_browser import (  # noqa: F401
    API,
    USERS,
    PretendAuth,
    auth,
    opening_recorded,
    sign_in,
    sign_out,
)
from sqlalchemy import Engine, text

from database.card_list import claim_refresh, save_cards
from database.private import private_engine
from database.provision_private import provision_private
from database.seed import seed


def test_browser_manual_accounts(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    token: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, issuer = auth
    command.upgrade(Config("database/alembic.ini"), "head")
    with admin.begin() as conn:
        invite_two_owners(conn)
        assert claim_refresh(conn)
        save_cards(conn, BOTH, TODAY)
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
        page = browser.new_page(viewport={"width": 360, "height": 800})
        first, second = USERS
        main = page.get_by_role("main")
        # Accounts open over Overview, whose figures follow each change.
        sheet = page.get_by_role("dialog")
        email = main.get_by_label("Email address")
        page.goto(url + "/accounts")
        expect(email).to_be_visible()
        expect(sheet.get_by_role("button", name="Add account")).to_have_count(0)
        sign_in(page, first)
        title = sheet.get_by_role("heading", name="Manage accounts")
        ways = sheet.get_by_role("heading", name="Add account")
        expect(title).to_be_visible()
        expect(sheet).to_contain_text("No accounts yet.")
        scene = main.locator(".bg-mint").first
        expect(scene).to_contain_text("Welcome to aadaa")
        opener = sheet.get_by_role("button", name="Add account")
        opener.click()
        expect(ways).to_be_focused()
        expect(opener).to_have_count(0)
        form = sheet.get_by_role("region", name="Enter by hand")
        upload = sheet.get_by_role("region", name="Upload a file")
        by_hand = sheet.get_by_role("button", name="Enter by hand")
        by_file = sheet.get_by_role("button", name="Upload a file")
        back = sheet.get_by_role("button", name="All ways to add")
        expect(form).to_have_count(0)
        by_hand.click()
        expect(form.get_by_role("heading", name="Enter by hand")).to_be_focused()
        # Only the way that was picked is on the page.
        expect(sheet.get_by_text(re.compile("Connect a bank|Plaid"))).to_have_count(0)
        back.click()
        expect(ways).to_be_focused()
        by_hand.click()
        name = form.get_by_label("Account name")
        add = form.get_by_role("button", name="Save account")
        currency = form.get_by_label("Currency")
        expect(currency).to_have_value("USD")
        amount = form.get_by_label("Amount")
        today = page.evaluate("new Date().toLocaleDateString('sv-SE')")
        expect(form.get_by_label("As-of date")).to_have_value(today)
        expect(form.get_by_label("As-of date")).to_have_attribute("max", today)

        # Tab through the page and submit an empty form first.
        for _ in range(50):
            page.keyboard.press("Tab")
            if add.evaluate("el => el === document.activeElement"):
                break
        expect(add).to_be_focused()
        page.keyboard.press("Enter")
        expect(name).to_be_focused()
        page.keyboard.type("Reserve")
        page.keyboard.press("Tab")
        page.keyboard.press("Tab")
        expect(currency).to_be_focused()
        page.keyboard.press("Tab")
        page.keyboard.press("Enter")
        expect(scene).to_contain_text("No USD balance is known yet")
        reserve = sheet.get_by_role("article", name="Reserve")
        expect(reserve).to_contain_text("Unavailable")
        page.reload()
        expect(reserve).to_contain_text("Unavailable")

        # On the page itself, a row leads to what happened in the account.
        sheet.get_by_role("button", name="Close").click()
        row = main.get_by_role("link", name=re.compile("^Reserve"))
        expect(row).to_contain_text("Balance unknown")
        main.get_by_role("link", name="Manage banks & accounts").click()
        expect(reserve).to_contain_text("Unavailable")

        # What was typed survives closing the form and picking the other way.
        opener.click()
        expect(ways).to_be_focused()
        expect(opener).to_have_count(0)
        by_hand.click()
        held: list[Route] = []
        name.fill("Half a na")
        form.get_by_role("button", name="Cancel").click()
        expect(form).to_have_count(0)
        expect(title).to_be_focused()
        opener.click()
        by_file.click()
        expect(upload.get_by_role("heading", name="Upload a file")).to_be_focused()
        named = upload.get_by_label("Account name")
        expect(named).to_have_value("Half a na")
        named.fill("")
        # An account that exists only needs the file.
        into = upload.get_by_label("Which account is the file from?")
        into.select_option("Reserve")
        expect(named).to_be_hidden()
        upload.get_by_role("link", name="Choose the file").click()
        page.wait_for_url("**/transactions/import")
        expect(main.get_by_label("Account", exact=True)).to_contain_text("Reserve")
        chosen = "el => el.selectedOptions[0].textContent"
        assert main.get_by_label("Account", exact=True).evaluate(chosen) == "Reserve"
        page.go_back()
        opener.click()
        sheet.get_by_role("button", name="Manage accounts").click()
        expect(ways).to_have_count(0)
        expect(title).to_be_focused()

        def lose_reply(route: Route) -> None:
            assert route.fetch().status == 201
            route.abort()

        def record(value: str, day: str) -> None:
            reserve.get_by_role("button", name="Update balance").click()
            reserve.get_by_label("Balance (USD)").fill(value)
            reserve.get_by_label("As-of date").fill(day)
            save_balance = reserve.get_by_role("button", name="Save balance update")
            if value in ("400", "250"):
                page.route("**/api/private/v1/accounts/*/balances", lose_reply, times=1)
                save_balance.click()
                expect(reserve.get_by_role("alert")).to_contain_text(
                    "could not confirm"
                )
                expect(reserve.get_by_label("Balance (USD)")).to_have_value(value)
                expect(save_balance).to_be_focused()
            if value == "250":
                reserve.get_by_label("Balance (USD)").fill("300")
                reserve.get_by_label("As-of date").fill("2025-04-01")
            save_balance.click()
            if value == "250":
                expect(reserve.get_by_role("status")).to_contain_text(
                    "earlier entry may also have been saved. Check your balance history"
                )
            expect(reserve.get_by_label("Balance (USD)")).to_have_count(0)
            page.reload()
            expect(reserve).to_be_visible()

        record("400", "2025-04-02")
        expect(reserve).to_contain_text("$400.00")
        record("500", "2025-04-02")
        expect(reserve).to_contain_text("$500.00")
        record("250", "2025-03-31")
        expect(reserve).to_contain_text("$500.00")
        reserve.get_by_role("button", name="History").click()
        history = reserve.get_by_role("button", name="History")
        assert history.get_attribute("aria-controls") == reserve.get_by_role(
            "list"
        ).locator("..").get_attribute("id")
        expect(reserve).to_contain_text("$250.00")
        expect(reserve).to_contain_text("$300.00")
        expect(reserve).not_to_contain_text("$400.00")
        with admin.connect() as conn:
            amounts = text("SELECT amount FROM balance_observations ORDER BY amount")
            assert list(conn.scalars(amounts)) == [250, 300, 400, 500]
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

        def credits() -> int:
            with admin.connect() as conn:
                return int(
                    conn.scalar(
                        text(
                            "SELECT count(*) FROM balance_observations "
                            "WHERE amount = -200"
                        )
                    )
                    or 0
                )

        # The figures above follow each change.
        expect(scene).to_contain_text("$500")
        opener.click()
        by_hand.click()
        form.get_by_text("Debt", exact=True).click()
        name.fill("Travel card")
        currency.select_option("USD")
        amount.fill("-200")
        note = form.get_by_label("Note")
        note.fill("x" * 241)
        add.click()
        expect(note).to_be_focused()
        expect(note).to_have_attribute("aria-invalid", "true")
        expect(note).to_have_accessible_description(
            "Note must be 240 characters or fewer."
        )
        note.fill("")
        add.click()
        confirm = form.get_by_role("checkbox")
        expect(confirm).to_be_focused()
        assert credits() == 0
        confirm.check()
        kind = form.get_by_label("Account type")
        kind.select_option("loan")
        expect(confirm).not_to_be_checked()
        kind.select_option("credit_card")
        confirm.check()
        form.get_by_text("Asset", exact=True).click()
        expect(confirm).to_have_count(0)
        form.get_by_text("Debt", exact=True).click()
        expect(confirm).not_to_be_checked()
        confirm.check()
        amount.fill("100")
        amount.fill("-200")
        expect(confirm).not_to_be_checked()
        amount.fill("100")
        add.click()
        # The form closes, and the page says what was saved.
        expect(sheet.get_by_text("Saved Travel card.")).to_be_focused()
        expect(form).to_have_count(0)
        card = sheet.get_by_role("article", name="Travel card")
        expect(card).to_contain_text("$100.00 owed")
        expect(scene).to_contain_text("$400.00")
        products: list[str] = []
        page.on(
            "request",
            lambda r: products.append(r.url) if "card-products" in r.url else None,
        )
        card.get_by_role("button", name="Pick your card to see rewards").click()
        card.get_by_role("searchbox").fill("harbor")
        card.get_by_role("button", name=re.compile("Harbor Quarterly")).click()
        line = card.get_by_role("button", name="No estimate yet, $95 fee")
        expect(line).to_be_focused()
        category = card.get_by_role("button", name="Add a category")
        category.click()
        card.get_by_role("button", name="Dining", exact=True).click()
        card.get_by_label("Rate", exact=True).fill("5")
        card.get_by_role("button", name="Add", exact=True).click()
        expect(category).to_be_focused()
        remove = card.get_by_role("button", name="Remove Dining, 5x")
        expect(remove).to_be_visible()
        card.get_by_role("button", name="Change card").click()
        # Escape leaves only what is open in the sheet.
        page.keyboard.press("Escape")
        expect(card.get_by_role("searchbox")).to_have_count(0)
        card.get_by_role("button", name="Change card").click()
        card.get_by_role("searchbox").fill("lantern")
        card.get_by_role("button", name=re.compile("Lantern Plain")).click()
        expect(
            card.get_by_role("button", name="No estimate yet", exact=True)
        ).to_be_focused()
        remove = card.get_by_role("button", name="Remove Dining, 5%")
        expect(remove).to_be_visible()
        assert products == [url + "/api/private/v1/card-products"]
        page.reload()
        line = card.get_by_role("button", name="No estimate yet", exact=True)
        line.click()
        remove.click()
        expect(category).to_be_focused()
        expect(remove).to_have_count(0)
        page.reload()
        line.click()
        expect(category).to_be_visible()
        expect(remove).to_have_count(0)
        expect(card).to_contain_text("$100.00 owed")
        card.get_by_role("button", name="Update balance").click()
        expect(card.get_by_label("As-of date")).to_have_value(today)
        expect(card.get_by_label("As-of date")).to_have_attribute("max", today)
        card.get_by_label("Balance (USD)").fill("-200")
        save = card.get_by_role("button", name="Save balance update")
        save.click()
        expect(card.get_by_role("checkbox")).to_be_focused()
        assert credits() == 0
        card.get_by_role("checkbox").check()
        save.click()
        expect(card.get_by_label("Balance (USD)")).to_have_count(0)
        page.reload()
        expect(card).to_contain_text("$200.00 credit in your favor")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert credits() == 1

        def worth() -> Decimal:
            response = page.request.get(
                api_url + "/v1/overview",
                headers={"Authorization": "Bearer " + token(USERS[first])},
            )
            assert response.ok
            return Decimal(response.json()["net_worth"])

        assert worth() == 700
        reserve.get_by_role("button", name="Rename").click()
        reserve.get_by_label("New account name").fill("Savings")
        reserve.get_by_role("button", name="Save name").click()
        savings = sheet.get_by_role("article", name="Savings")
        expect(savings).to_be_visible()
        page.reload()
        savings.get_by_role("button", name="Archive", exact=True).click()
        ask = savings.get_by_role("alertdialog", name="Archive Savings?")
        expect(ask).to_contain_text("It disappears from Overview")
        expect(ask).to_contain_text("restore it under “Archived accounts”")
        ask.get_by_role("button", name="Cancel").press("Enter")
        expect(ask).to_have_count(0)
        opens = savings.get_by_role("button", name="Archive", exact=True)
        expect(opens).to_be_focused()
        # It can be undone right away. A failure says so and leaves it possible.
        opens.click()
        ask.get_by_role("button", name="Archive account").click()
        expect(sheet.get_by_text("Savings archived.")).to_be_focused()
        expect(savings).to_have_count(0)
        undo = sheet.get_by_role("button", name="Undo", exact=True)
        page.route("**/v1/accounts/*/restore", lambda r: r.abort(), times=1)
        undo.click()
        expect(sheet.get_by_role("alert")).to_be_visible()
        undo.click()
        expect(sheet.get_by_text("Savings is back.")).to_be_focused()
        expect(undo).to_have_count(0)
        expect(savings).to_be_visible()
        # Once dismissed, the archive still has it.
        opens.click()
        ask.get_by_role("button", name="Archive account").click()
        sheet.get_by_role("button", name="Dismiss", exact=True).press("Enter")
        expect(undo).to_have_count(0)
        expect(savings).to_have_count(0)
        expect(scene).to_contain_text("$200.00")
        page.reload()
        archived = sheet.get_by_role("button", name="Archived accounts")
        archived.click()
        savings.get_by_role("button", name="History").click()
        expect(savings).to_contain_text("$300.00")
        expect(savings).to_contain_text("$500.00")
        assert worth() == 200

        opener.click()
        by_hand.click()
        for original in ("Wallet", "Cash"):
            name.fill(original)
            currency.select_option("USD")
            held.clear()
            page.route("**/api/private/v1/accounts", held.append, times=1)
            with page.expect_request("**/api/private/v1/accounts"):
                add.click()
            # Only the form tells what became of a save, so it can't be closed yet.
            expect(form.get_by_role("button", name="Cancel")).to_be_disabled()
            back.dispatch_event("click")
            expect(form).to_be_visible()
            lose_reply(held[0])
            expect(form.get_by_role("alert")).to_contain_text("could not confirm")
            expect(add).to_be_focused()
            expect(form.get_by_role("alert")).to_be_in_viewport()
            expect(name).to_have_value(original)
            if original == "Cash":
                name.fill("Changed")
            add.click()
            expect(sheet.get_by_role("article", name=original)).to_have_count(1)
            if original == "Cash":
                expect(sheet.get_by_text(re.compile("created Cash"))).to_be_focused()
            page.reload()
            expect(sheet.get_by_role("article", name=original)).to_have_count(1)
            opener.click()
            by_hand.click()
        # Totals that failed along with the accounts are asked for again.
        paths = [f"**/api/private/v1/{path}" for path in ("accounts", "overview")]
        for path in paths:
            page.route(path, lambda r: r.abort())
        page.reload()
        retry = sheet.get_by_role("button", name="Try again: Accounts")
        expect(retry).to_be_visible()
        for path in paths:
            page.unroute(path)
        retry.click()
        expect(card).to_contain_text("$200.00 credit in your favor")
        expect(scene).to_contain_text("$200.00")
        # A history that can't load can be tried again, also in the archive.
        page.route("**/api/private/v1/accounts/*/balances", lambda r: r.abort())
        page.reload()
        # The list of accounts knows the balance too.
        expect(card).to_contain_text("$200.00 credit in your favor")
        card = sheet.get_by_role("article", name="Wallet")
        card.get_by_role("button", name="Archive", exact=True).click()
        card.get_by_role("button", name="Archive account").click()
        expect(sheet.get_by_text("Wallet archived.")).to_be_focused()
        archived.click()
        page.unroute("**/api/private/v1/accounts/*/balances")
        page.evaluate("document.activeElement.blur()")
        card.get_by_role("button", name="Try again").click()
        expect(card.get_by_role("heading", name="Wallet", exact=True)).to_be_focused()
        expect(card.get_by_role("button", name="History")).to_be_visible()
        with admin.connect() as conn:
            assert conn.scalar(text("SELECT count(*) FROM accounts")) == 4
            assert conn.scalar(text("SELECT count(*) FROM balance_observations")) == 6

        page.keyboard.press("Escape")
        sign_out(page)
        expect(page).to_have_url(url + "/sign-in")
        page.goto(url + "/accounts")
        sign_in(page, second)
        expect(sheet).to_contain_text("No accounts yet.")
        expect(sheet.locator("article")).to_have_count(0)
        opener.click()
        # A new account for a file is saved first, then the import opens with it.
        by_file.click()
        expect(into).to_have_count(0)
        named.fill("Second owner")
        # While the import takes its time, nothing asks for the same account again.
        opening: list[Route] = []
        slow = True
        page.route(
            "**/transactions/import*",
            lambda r: opening.append(r) if slow else r.continue_(),
        )
        upload.get_by_role("button", name="Save and choose the file").click()
        expect(upload.get_by_role("link", name="Choose the file")).to_be_focused()
        expect(upload).to_contain_text("Saved Second owner.")
        expect(upload.get_by_role("button")).to_have_count(0)
        expect(named).to_be_hidden()
        expect(upload.get_by_role("button", name="Save")).to_have_count(0)
        # Then the import opens by itself.
        slow = False
        for request in opening:
            request.continue_()
        page.wait_for_url("**/transactions/import")
        account = main.get_by_label("Account", exact=True)
        expect(account).to_be_visible()
        assert account.evaluate(chosen) == "Second owner"
        with opening_recorded(page, "accounts"):
            page.goto(url + "/accounts")
        other = sheet.get_by_role("article", name="Second owner")
        expect(other).to_be_visible()
        expect(scene).to_contain_text("accounts included")
        with admin.begin() as conn:
            conn.execute(text("DELETE FROM auth.sessions"))
        other.get_by_role("button", name="Rename").click()
        other.get_by_label("New account name").fill("Expired")
        other.get_by_role("button", name="Save name").click()
        expect(email).to_be_visible()
        expect(opener).to_have_count(0)
        expect(page.locator("article, main [role=alert], [role=dialog]")).to_have_count(
            0
        )
        browser.close()


def test_browser_demo_accounts_without_sign_in(demo: Engine) -> None:  # noqa: F811
    seed(demo)
    api = [sys.executable, "-m", "uvicorn", "finance_api:app", "--host", "127.0.0.1"]
    with (
        server(api, dict(os.environ)) as api_url,
        web_server(api_url) as url,
        sync_playwright() as playwright,
    ):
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
        page.goto(url + "/accounts", wait_until="networkidle")
        expect(page.get_by_text("Demo", exact=True)).to_be_visible()
        expect(page.get_by_role("list", name="Cash", exact=True)).to_be_visible()
        expect(page.locator("form")).to_have_count(0)
        expect(page.get_by_role("link", name="Sign in")).to_have_count(0)
        assert scripts and not any("GoTrueClient" in script for script in scripts)
        browser.close()
