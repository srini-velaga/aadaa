"""Accounts through Next.js, the demo API and PostgreSQL."""

import os
import sys
from uuid import UUID

from playwright.sync_api import expect, sync_playwright
from postgres import admin, demo, server, web_server  # noqa: F401
from sqlalchemy import Engine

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
        page.goto(url + "/accounts")
        main = page.get_by_role("main")
        empty = main.get_by_role("heading", name="No accounts", exact=True)
        expect(empty).to_be_visible()
        accounts = main.get_by_role("list", name="Accounts", exact=True)
        expect(accounts).to_have_count(0)

        seed(demo)
        page.reload()
        expect(empty).to_have_count(0)
        rows = accounts.get_by_role("listitem")
        expect(rows).to_have_count(4)
        for number, kind, amount in (
            (101, "Checking", "$4,285.50"),
            (102, "Savings", "$0.00"),
            (103, "Credit card", "$642.18 owed"),
            (104, "Savings", "Unavailable"),
        ):
            name = NAMES[UUID(int=number)]
            heading = page.get_by_role("heading", name=name, exact=True)
            row = rows.filter(has=heading)
            expect(row.get_by_text(kind, exact=True)).to_be_visible()
            expect(row.get_by_text(amount, exact=True)).to_be_visible()
            label = "Unknown on" if number == 104 else "As of"
            expect(row.get_by_text(f"{label} Jan 1, 2026", exact=True)).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

        with demo.begin() as conn:
            conn.exec_driver_sql("REVOKE SELECT ON accounts FROM finance_demo_reader")
        try:
            page.reload(wait_until="networkidle")
            retry = main.get_by_role("button", name="Try again: Accounts", exact=True)
            expect(retry).to_be_visible()
            main.get_by_role("link", name="How it was built").focus()
            page.keyboard.press("Tab")
            expect(retry).to_be_focused()
        finally:
            with demo.begin() as conn:
                conn.exec_driver_sql("GRANT SELECT ON accounts TO finance_demo_reader")
        page.keyboard.press("Enter")
        expect(rows).to_have_count(4)
        expect(retry).to_have_count(0)
        browser.close()
