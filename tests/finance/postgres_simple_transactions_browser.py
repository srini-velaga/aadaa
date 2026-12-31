"""Search, filters, their summary and the way back to everything (RKI-250)."""

import os
from datetime import timedelta
from typing import Any

import pytest
from playwright.sync_api import Route, expect, sync_playwright
from postgres import add_account, admin  # noqa: F401
from postgres_ledger import CARD, CHECKING, DAY, record
from postgres_sign_in_browser import (  # noqa: F401
    USERS,
    PretendAuth,
    assert_fits,
    auth,
    running,
    sign_in,
)
from sqlalchemy import Engine

SHOTS = os.getenv("SCREENSHOTS")
TRANSFER = "CROSS_ACCOUNT_TRANSFER BROKERAGE DEPOSIT"
LONG = "Synthetic Neighborhood Cooperative for Bicycles and Garden Tools of the North"


def test_browser_summary_and_clear(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, issuer = auth
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        with admin.begin() as conn:
            owner = conn.exec_driver_sql(
                "SELECT owner_id FROM identities ORDER BY subject LIMIT 1"
            ).scalar_one()
            conn.exec_driver_sql(
                "DELETE FROM transactions WHERE owner_id = %s", (owner,)
            )
            for number, name in ((CHECKING, "Checking"), (CARD, "Everyday card")):
                conn.exec_driver_sql(
                    "UPDATE accounts SET name = %s WHERE owner_id = %s AND id = %s",
                    (name, owner, number),
                )
            add_account(conn, owner, 703, name="Brokerage", kind="investment")
            brokerage = conn.exec_driver_sql(
                "SELECT id FROM accounts WHERE name = 'Brokerage'"
            ).scalar_one()

            def add(name: str, amount: str, category: str | None, **more: Any) -> None:
                record(
                    conn,
                    owner,
                    f"{name} {amount}",
                    amount,
                    merchant=name,
                    provider_category=category,
                    **more,
                )

            yesterday, before = DAY - timedelta(1), DAY - timedelta(2)
            add("Maple Market", "-48.20", "groceries", pending=True)
            add(TRANSFER, "-300", "transfer")
            add(TRANSFER, "300", "transfer", account_id=brokerage)
            add("BIRCH CAFE 0042", "-5.40", "dining", posted_on=yesterday)
            add("Northline", "-32.80", None, posted_on=yesterday, account_id=CARD)
            add("Paycheck", "2400", "income", posted_on=before)
            add("Cedar Apartments", "-1250", "housing", posted_on=before)
            add("Garden Café", "-13.40", "dining", posted_on=before, account_id=CARD)
        browser = playwright.chromium.launch()
        page = browser.new_page(
            viewport={"width": 360, "height": 780}, device_scale_factor=2
        )

        def shot(name: str) -> None:
            if not SHOTS:
                return
            for scheme in ("light", "dark"):
                page.emulate_media(color_scheme=scheme)
                page.wait_for_timeout(300)
                page.screenshot(path=f"{SHOTS}/{name}-{scheme}.png")
            page.emulate_media(color_scheme="light")

        page.goto(url + "/sign-in")
        sign_in(page, next(iter(USERS)))
        page.goto(url + "/transactions")
        rows = page.locator("[data-transaction-id]")
        search = page.get_by_role("searchbox")
        filters = page.get_by_role("button", name="Filters", exact=False).first
        clear = page.get_by_role("button", name="Clear filters")
        totals = page.get_by_label("Totals of all matches")
        account = page.get_by_label("Account", exact=True)
        category = page.get_by_label("Category", exact=True)
        status = page.get_by_label("Status", exact=True)
        views = page.get_by_role("group", name="Transaction views")
        everything = 7

        # Every transaction, without a summary or anything to clear.
        expect(rows).to_have_count(everything)
        first = page.locator("tr:has([data-transaction-id])").first
        expect(first).to_be_in_viewport(ratio=1)
        expect(page.get_by_role("heading", name="Transactions")).to_be_visible()
        assert_fits(page, "the list")
        shot("tx-all-phone")
        for _ in range(2):
            expect(clear).to_have_count(0)
            expect(totals).to_have_count(0)
            filters.click()
        expect(account).to_be_hidden()

        # Names that people can read. The details keep the bank's own text.
        expect(rows.filter(has_text="Birch Cafe")).to_have_count(1)
        expect(page.get_by_text(TRANSFER)).to_have_count(0)
        rows.filter(has_text="Checking to Brokerage").press("Enter")
        detail = page.get_by_role("dialog")
        expect(detail).to_contain_text("Original bank description" + TRANSFER)
        page.keyboard.press("Escape")
        expect(rows.filter(has_text="Checking to Brokerage")).to_be_focused()

        # One category, with the way back beside the filters.
        filters.click()
        category.select_option(label="Dining")
        expect(totals).to_contain_text("$18.80 spent2 transactions")
        filters.click()
        expect(filters).to_have_text("Filters 1")
        expect(page.get_by_text("Dining", exact=True).first).to_be_visible()
        expect(first).to_be_in_viewport(ratio=1)
        near, far = filters.bounding_box(), clear.bounding_box()
        assert near and far and near["y"] == far["y"]
        assert_fits(page, "a filter")
        shot("tx-dining-phone")
        clear.click()
        expect(search).to_be_focused()
        expect(clear).to_have_count(0)
        expect(totals).to_have_count(0)
        expect(rows).to_have_count(everything)

        # What is posted, received, pending and moved stay apart.
        page.set_viewport_size({"width": 1280, "height": 900})
        filters.click()
        account.select_option(label="Everyday card")
        expect(totals).to_contain_text("$46.20 spent2 transactions")
        account.select_option(label="Checking")
        expect(totals).to_contain_text("$1,255.40 spent · $2,400.00 received")
        expect(totals).to_contain_text("5 transactions · 1 pending · 1 moved")
        shot("tx-checking-desktop")
        totals.locator("summary").press("Enter")
        expect(totals.get_by_role("definition").last).to_have_text("$1,144.60")
        expect(totals.get_by_role("listitem")).to_have_text(
            ["Transfers between your accounts1", "Pending1"]
        )
        shot("tx-checking-open-desktop")
        status.select_option(label="Pending")
        expect(totals).to_contain_text("Nothing posted yet1 transaction · 1 pending")
        expect(totals).not_to_contain_text("$")
        status.select_option(label="Posted")
        search.fill("cross")
        expect(totals).to_contain_text("Only moved between your accounts")
        page.get_by_label("To", exact=True).fill(str(before))
        search.fill("")
        expect(totals).to_contain_text("$1,250.00 spent · $2,400.00 received")

        # No match keeps the way back, and the list offers none of its own.
        search.fill("nobody")
        results = page.get_by_role("region", name="Results")
        expect(results).to_contain_text("No matching transactions")
        expect(results.get_by_role("button")).to_have_count(0)
        expect(totals).to_have_count(0)
        shot("tx-none-desktop")
        filters.click()
        clear.click()
        expect(search).to_have_value("")
        expect(rows).to_have_count(everything)
        filters.click()
        for field in (account, category, status, page.get_by_label("To", exact=True)):
            expect(field).to_have_value("")
        filters.click()

        # The other views have no totals of their own, and Clear leaves them too.
        search.fill("cafe")  # Also finds Garden Café.
        expect(totals).to_contain_text("$18.80 spent2 transactions")
        views.get_by_role("button", name="Needs review").click()
        expect(totals).to_have_count(0)
        clear.click()
        expect(views.get_by_role("button", name="All")).to_have_attribute(
            "aria-pressed", "true"
        )
        views.get_by_role("button", name="Recurring").click()
        expect(totals).to_have_count(0)
        clear.click()
        expect(rows).to_have_count(everything)

        # An older API sends no totals, and a late answer changes nothing.
        def without_totals(route: Route) -> None:
            answer = route.fetch()
            route.fulfill(
                response=answer,
                json={k: v for k, v in answer.json().items() if k != "totals"},
            )

        page.route("**/v1/transactions?**", without_totals)
        search.fill("birch")
        expect(rows).to_have_count(1)
        expect(totals).to_have_count(0)
        expect(clear).to_be_visible()
        page.unroute("**/v1/transactions?**")
        held: list[Route] = []
        page.route("**/v1/transactions?**search=garden**", held.append)
        search.fill("garden")
        page.wait_for_timeout(600)
        assert held
        clear.click()
        expect(rows).to_have_count(everything)
        for route in held:
            route.abort()
        page.unroute("**/v1/transactions?**search=garden**")
        expect(rows).to_have_count(everything)
        expect(totals).to_have_count(0)

        # A refund on its own, long names, and more than one page.
        with admin.begin() as conn:
            conn.exec_driver_sql(
                "UPDATE accounts SET name = %s WHERE owner_id = %s AND id = %s",
                ("Everyday rewards card for groceries and travel", owner, CARD),
            )
            add(LONG, "20.25", "shopping", account_id=CARD)
            for stand in range(60):
                add(f"Corner stand {stand}", "-1", "dining")
        page.reload()
        page.set_viewport_size({"width": 360, "height": 780})
        search.fill("neighborhood")
        expect(totals).to_contain_text("$20.25 refunded1 transaction")
        assert_fits(page, "a long name")
        shot("tx-refund-phone")
        search.fill("corner")
        expect(rows).to_have_count(50)
        expect(totals).to_contain_text("$60.00 spent60 transactions")
        page.get_by_role("button", name="Load more", exact=True).click()
        expect(rows).to_have_count(60)
        expect(totals).to_contain_text("$60.00 spent60 transactions")
        shot("tx-corner-phone")

        # Import, download and selecting several are behind one button.
        clear.click()
        more = page.get_by_role("button", name="More", exact=True)
        choices = (
            page.get_by_role("link", name="Import transactions"),
            page.get_by_role("button", name="Download", exact=True),
            page.get_by_role("button", name="Select multiple"),
        )
        for choice in choices:
            expect(choice).to_have_count(0)
        more.press("Enter")
        for choice in choices:
            expect(choice).to_be_visible()
        assert_fits(page, "more")
        shot("tx-more-phone")
        choices[2].click()
        chosen = page.get_by_role("group", name="Selected transactions")
        rows.first.locator("xpath=ancestor::tr").get_by_role("checkbox").check()
        expect(chosen).to_contain_text("1 selected")
        search.fill("corner")
        expect(totals).to_be_visible()
        clear.click()
        expect(chosen).to_have_count(0)
        browser.close()
