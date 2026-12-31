"""Accounts through Next.js, the demo API and PostgreSQL."""

import os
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
        page.goto(url + "/accounts")
        main = page.get_by_role("main")
        empty = main.get_by_role("heading", name="No accounts", exact=True)
        expect(empty).to_be_visible()
        rows = main.get_by_role("listitem")
        expect(rows).to_have_count(0)

        seed(demo)
        seed_portfolio(demo)
        lose_balance(demo, VACATION, date(2026, 1, 1))
        page.reload()
        expect(empty).to_have_count(0)
        expect(rows).to_have_count(5)
        cash = main.get_by_role("list", name="Cash", exact=True)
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

        # The fields and the debt come from the same totals as Overview.
        scene = main.locator(".scene")
        expect(scene).to_contain_text("What you have$25,071.70in 3 accounts, as of Jan")
        expect(scene).to_contain_text("You owe $642.18")
        expect(main).to_contain_text("Partial: 4 of 5 accounts included")
        fields = scene.get_by_role("slider", name="Parts of what you have")
        expect(fields).to_have_attribute("aria-valuetext", "What you have: $25,071.70")
        box = fields.bounding_box()
        fields.press("ArrowRight")
        fields.press("ArrowRight")
        expect(fields).to_have_attribute(
            "aria-valuetext", "Cash: $7,285.50. 29.1% of what you have, in 2 accounts"
        )
        assert fields.bounding_box() == box
        fields.press("Escape")
        expect(scene).to_contain_text("What you have$25,071.70")
        fields.hover(position={"x": 20, "y": 100})
        expect(scene).to_contain_text("70.9% of what you have, in Brokerage")
        assert fields.bounding_box() == box
        page.mouse.move(5, 5)
        expect(scene.get_by_text("70.9% of what you have")).to_have_count(0)
        assert_fits(page, "accounts")

        with demo.begin() as conn:
            conn.exec_driver_sql("REVOKE SELECT ON accounts FROM finance_demo_reader")
        try:
            page.reload(wait_until="networkidle")
            retry = main.get_by_role("button", name="Try again: Accounts", exact=True)
            expect(retry).to_be_visible()
            main.focus()
            page.keyboard.press("Tab")
            expect(retry).to_be_focused()
        finally:
            with demo.begin() as conn:
                conn.exec_driver_sql("GRANT SELECT ON accounts TO finance_demo_reader")
        page.keyboard.press("Enter")
        expect(rows).to_have_count(5)
        expect(scene).to_contain_text("What you have$25,071.70")
        expect(retry).to_have_count(0)
        browser.close()
