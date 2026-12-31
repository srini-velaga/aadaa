"""The accounts of the demo through Next.js, the demo API and PostgreSQL."""

import os
import re
import sys
from datetime import date
from uuid import UUID

from incomplete_sample import lose_balance
from playwright.sync_api import expect, sync_playwright
from postgres import admin, demo, server, web_server  # noqa: F401
from postgres_sign_in_browser import assert_fits
from sqlalchemy import Engine

from database.history import VACATION
from database.portfolio import seed_portfolio
from database.seed import NAMES, seed


def test_browser_accounts(demo: Engine) -> None:  # noqa: F811
    api = [sys.executable, "-m", "uvicorn", "finance_api:app", "--host", "127.0.0.1"]
    with (
        server(api, dict(os.environ)) as api_url,
        web_server(api_url) as url,
        sync_playwright() as playwright,
    ):
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 360, "height": 800})
        # The old address opens the accounts over Overview.
        page.goto(url + "/accounts")
        expect(page).to_have_url(url + "/overview#accounts")
        sheet = page.get_by_role("dialog", name="Accounts", exact=True)
        empty = sheet.get_by_text("No accounts yet.")
        expect(empty).to_be_visible()
        rows = sheet.get_by_role("listitem")
        expect(rows).to_have_count(0)

        seed(demo)
        seed_portfolio(demo)
        lose_balance(demo, VACATION, date(2026, 1, 1))
        page.reload()
        expect(rows).to_have_count(5)
        expect(empty).to_have_count(0)
        cash = sheet.get_by_role("list", name="Cash", exact=True)
        expect(cash.get_by_role("listitem")).to_have_count(3)
        for number, kind, amount in (
            (101, "Checking", "$4,285.50"),
            (102, "Savings", "$3,000.00"),
            (103, "Credit card", "$642.18 owed"),
            (104, "Savings · Not in the totals", "Unavailable"),
        ):
            name = NAMES[UUID(int=number)]
            heading = page.get_by_role("heading", name=name, exact=True)
            row = rows.filter(has=heading)
            expect(row.get_by_text(kind, exact=True)).to_be_visible()
            expect(row.get_by_text(amount, exact=True)).to_be_visible()
            label = "Unknown on" if number == 104 else "As of"
            expect(row.get_by_text(f"{label} Jan 1, 2026", exact=True)).to_be_visible()
        # Nothing here can be added, changed or put away.
        changes = re.compile("Add|Archive|Restore|Connect|Edit")
        expect(page.get_by_role("button", name=changes)).to_have_count(0)
        assert_fits(page, "accounts")

        page.keyboard.press("Escape")
        expect(sheet).to_have_count(0)
        expect(page).to_have_url(url + "/overview")
        details = page.get_by_role("main").get_by_role("link", name="Account details")
        details.press("Enter")
        expect(rows).to_have_count(5)
        page.keyboard.press("Escape")
        expect(details).to_be_focused()

        with demo.begin() as conn:
            conn.exec_driver_sql("REVOKE SELECT ON accounts FROM finance_demo_reader")
        try:
            page.goto(url + "/accounts", wait_until="networkidle")
            retry = sheet.get_by_role("button", name="Try again: Accounts", exact=True)
            expect(retry).to_be_visible()
            sheet.get_by_role("button", name="Close").focus()
            page.keyboard.press("Tab")
            expect(retry).to_be_focused()
        finally:
            with demo.begin() as conn:
                conn.exec_driver_sql("GRANT SELECT ON accounts TO finance_demo_reader")
        page.keyboard.press("Enter")
        expect(rows).to_have_count(5)
        expect(retry).to_have_count(0)
        browser.close()
