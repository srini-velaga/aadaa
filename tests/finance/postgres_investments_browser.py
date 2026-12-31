"""Investments through Next.js, the demo API and PostgreSQL."""

import os
import re
import sys
from decimal import ROUND_DOWN, Decimal

from incomplete_sample import add_unpriced_note
from playwright.sync_api import expect, sync_playwright
from postgres import add_account, admin, demo, server, web_server  # noqa: F401
from postgres_sign_in_browser import assert_fits
from sqlalchemy import Engine

from database.demo import DEMO
from database.history import BROKERAGE
from database.portfolio import seed_portfolio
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

        seed_portfolio(demo)
        add_unpriced_note(demo)
        page.reload()
        # One account needs neither a choice nor a total of its own.
        account = main.get_by_role("region", name="Brokerage", exact=True)
        expect(main.get_by_label("Investment account")).to_have_count(0)
        expect(account).to_contain_text("Brokerage value$19,286.20")
        expect(account).to_contain_text("Reported account value · Jan 1, 2026")
        expect(account).to_contain_text("As of Dec 31, 2025")
        expect(account).to_contain_text("The chart covers $17,786.20 of priced")
        response = page.request.get(f"{api_url}/v1/demo/accounts/{BROKERAGE}/holdings")
        assert response.ok
        # The page rounds partial coverage away from 100% to one decimal.
        ratio = Decimal(response.json()["holdings"]["coverage"])
        assert 0 < ratio < 1
        percent = (ratio * 100).quantize(Decimal("0.1"), rounding=ROUND_DOWN)
        why = page.get_by_text("Why do the amounts differ?")
        priced = account.get_by_role("group").filter(has=why)
        why.click()
        expect(priced).to_contain_text(f"which is {percent}%")
        expect(priced).to_contain_text("$17,786.20 of the $19,286.20 that was reported")
        expect(priced).to_contain_text("Private note has no price we can use")

        rows = account.get_by_role("region", name="Holdings").get_by_role("listitem")
        fund = rows.filter(has_text="US stocks")
        expect(fund).to_contain_text("$10,500.00")
        expect(fund).to_contain_text("59.0%")
        price = fund.get_by_text("$100.00", exact=True)
        expect(price).to_be_hidden()
        fund.locator("summary").press("Enter")
        expect(price).to_be_visible()
        expect(fund).to_contain_text("Units105")
        expect(rows.filter(has_text="Cash")).to_contain_text("$686.20")
        note = rows.filter(has_text="Private note")
        note.locator("summary").press("Enter")
        # One row is open at a time.
        expect(price).to_be_hidden()
        expect(note).to_contain_text("Unpriced")
        expect(note).to_contain_text("Price per unitUnavailable")
        expect(note).not_to_contain_text("%")

        fields = account.get_by_role("slider", name="Holdings in Brokerage")
        expect(fields).to_have_attribute(
            "aria-valuetext", "Brokerage value: $19,286.20"
        )
        fields.focus()
        box = fields.bounding_box()
        fields.press("End")
        expect(fields).to_have_attribute("aria-valuenow", "4")
        expect(account.locator(".scene")).to_contain_text("Cash$686.20")
        fields.press("ArrowLeft")
        expect(fields).to_have_attribute(
            "aria-valuetext", "Bonds: $2,400.00. 13.5% of the priced holdings"
        )
        fields.press("Home")
        expect(fields).to_have_attribute("aria-valuenow", "0")
        assert fields.bounding_box() == box
        assert_fits(page, "investments")

        overview = browser.new_page(viewport={"width": 360, "height": 800})
        overview.emulate_media(reduced_motion="reduce")
        overview.goto(url + "/overview")
        groups = overview.get_by_role("main")
        row = groups.get_by_role("button", name=re.compile(r"^Brokerage\b"))
        expect(row).to_have_count(1)
        expect(row).to_have_attribute("aria-expanded", "false")
        expect(row).to_contain_text("$19,286.20")
        expect(groups.get_by_text("What you have")).to_have_count(0)
        expect(groups.locator(".hills-birds path")).to_have_count(2)
        inline = groups.get_by_role("region", name="Brokerage", exact=True)
        expect(inline).to_have_count(0)

        with demo.begin() as conn:
            conn.exec_driver_sql("REVOKE SELECT ON holdings FROM finance_demo_reader")
        try:
            page.reload()
            retry = account.get_by_role(
                "button", name="Try again: Holdings for Brokerage"
            )
            expect(retry).to_be_visible()
            row.press("Enter")
            expect(row).to_be_focused()
            again = inline.get_by_role(
                "button", name="Try again: Holdings for Brokerage"
            )
            expect(again).to_be_visible()
            expect(row).to_contain_text("$19,286.20")
        finally:
            with demo.begin() as conn:
                conn.exec_driver_sql("GRANT SELECT ON holdings TO finance_demo_reader")
        again.press("Enter")
        expect(inline.get_by_role("list")).to_contain_text("Private note")
        expect(inline).to_contain_text("Unpriced")
        expect(inline).to_contain_text(f"{percent}%")
        expect(inline.get_by_role("slider")).to_have_count(0)
        assert_fits(overview, "expanded brokerage")
        overview.set_viewport_size({"width": 1440, "height": 900})
        assert_fits(overview, "desktop brokerage")
        row.press("Space")
        expect(inline).to_have_count(0)
        retry.press("Enter")
        expect(fund).to_be_visible()
        expect(priced).to_contain_text(f"{percent}%")

        # With a second account the page opens on both, or on the one in the address.
        with demo.begin() as conn:
            add_account(conn, DEMO, 106, kind="investment")
        page.goto(url + "/investments")
        together = main.get_by_role("region", name="All investments", exact=True)
        expect(together).to_contain_text("Portfolio value$19,286.20")
        expect(together).to_contain_text("1 of 2 accounts")
        expect(together).to_contain_text("Synthetic manual 106 has no reported value")
        together.get_by_role("button", name=re.compile("^Brokerage")).click()
        expect(fund).to_be_visible()
        assert page.url == f"{url}/investments?account_id={BROKERAGE}"
        page.reload()
        expect(fund).to_be_visible()
        picker = main.get_by_label("Investment account")
        picker.select_option(label="Synthetic manual 106")
        unknown = main.get_by_role("region", name="Synthetic manual 106", exact=True)
        expect(unknown).to_contain_text("Holdings are unknown")
        expect(unknown.get_by_role("slider")).to_have_count(0)
        page.go_back()
        expect(fund).to_be_visible()
        page.go_back()
        expect(together).to_contain_text("Portfolio value$19,286.20")
        assert page.url == url + "/investments"
        browser.close()
