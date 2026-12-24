"""Investments through Next.js, the demo API and PostgreSQL."""

import os
import sys
from decimal import ROUND_DOWN, Decimal

from playwright.sync_api import expect, sync_playwright
from postgres import add_account, admin, demo, server, web_server  # noqa: F401
from sqlalchemy import Engine

from database.demo import DEMO
from database.portfolio import BROKERAGE, seed_portfolio
from database.seed import seed


def test_browser_investments(demo: Engine) -> None:  # noqa: F811
    seed(demo)
    api = [sys.executable, "-m", "uvicorn", "finance_api:app", "--host", "127.0.0.1"]
    with (
        server(api, dict(os.environ)) as api_url,
        web_server(api_url) as url,
        sync_playwright() as playwright,
    ):
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 360, "height": 800})
        page.goto(url + "/investments")
        main = page.get_by_role("main")
        expect(
            main.get_by_role("heading", name="No investment accounts")
        ).to_be_visible()

        with demo.begin() as conn:
            add_account(conn, DEMO, 106, kind="investment")
        seed_portfolio(demo)
        page.reload()
        unknown = main.get_by_role("region", name="Synthetic manual 106", exact=True)
        expect(unknown).to_contain_text("Holdings are unknown")
        expect(unknown.get_by_role("slider")).to_have_count(0)
        account = main.get_by_role("region", name="Synthetic brokerage 105", exact=True)
        expect(account).to_contain_text("$17,786.20")
        expect(account).to_contain_text("Account value as of 2026-01-01")
        expect(account).to_contain_text("Positions and cash as of 2025-12-31")
        response = page.request.get(f"{api_url}/v1/demo/accounts/{BROKERAGE}/holdings")
        assert response.ok
        # The chart rounds partial coverage away from 100% to one decimal.
        ratio = Decimal(response.json()["holdings"]["coverage"])
        assert 0 < ratio < 1
        percent = (ratio * 100).quantize(Decimal("0.1"), rounding=ROUND_DOWN)
        allocation = account.get_by_role("article", name="Allocation", exact=True)
        expect(allocation).to_contain_text(f"Valued holdings cover {percent}%")

        rows = account.get_by_role("listitem")
        fund = rows.filter(has_text="Synthetic total market fund")
        for value in ("84.125", "$129.20", "$10,868.95", "66.7%"):
            expect(fund).to_contain_text(value)
        expect(rows.filter(has_text="Cash")).to_contain_text("$2,420.25")
        note = rows.filter(has_text="Synthetic private note")
        expect(note).to_contain_text("Unpriced")
        expect(note.get_by_text("Unavailable", exact=True)).to_have_count(3)
        expect(note).not_to_contain_text("%")

        chart = allocation.get_by_role("slider")
        chart.press("Home")
        chart.press("ArrowDown")
        expect(chart).to_have_attribute("aria-valuenow", "2")
        page.keyboard.press("Tab")
        page.keyboard.press("Enter")
        table = allocation.get_by_role("table")
        expect(table).to_be_visible()
        market = table.get_by_role("row").filter(has_text="Synthetic total market fund")
        expect(market).to_contain_text("66.7%")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

        with demo.begin() as conn:
            conn.exec_driver_sql("REVOKE SELECT ON holdings FROM finance_demo_reader")
        try:
            page.reload()
            retry = account.get_by_role(
                "button", name="Try again: Holdings for Synthetic brokerage 105"
            )
            expect(retry).to_be_visible()
        finally:
            with demo.begin() as conn:
                conn.exec_driver_sql("GRANT SELECT ON holdings TO finance_demo_reader")
        retry.press("Enter")
        expect(fund).to_be_visible()
        expect(allocation).to_contain_text(f"Valued holdings cover {percent}%")
        browser.close()
