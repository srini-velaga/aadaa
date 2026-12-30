"""The totals of filtered transactions, through Next.js and the private API."""

import os
from typing import Any

import pytest
from playwright.sync_api import Route, expect, sync_playwright
from postgres import admin  # noqa: F401
from postgres_ledger import record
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


def test_browser_filtered_totals(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, issuer = auth
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        with admin.begin() as conn:
            owner, other = conn.exec_driver_sql(
                "SELECT owner_id FROM identities ORDER BY subject LIMIT 2"
            ).scalars()

            def add(person: Any, name: str, amount: str, **values: Any) -> None:
                values = {"provider_category": "groceries", **values}
                record(conn, person, name, amount, **values)

            for number in range(62):
                add(owner, f"market {number}", "-5", merchant="Corner market")
            add(owner, "refund", "10", merchant="Corner market")
            add(owner, "pending", "-7", merchant="Corner market", pending=True)
            add(owner, "train", "-3", merchant="Night train", pending=True)
            add(other, "theirs", "-900", merchant="Corner market")
        browser = playwright.chromium.launch()
        page = browser.new_page(
            viewport={"width": 360, "height": 780}, device_scale_factor=2
        )

        def shot(name: str) -> None:
            if SHOTS:
                page.wait_for_timeout(400)
                page.screenshot(path=f"{SHOTS}/{name}.png")

        page.goto(url + "/sign-in")
        sign_in(page, next(iter(USERS)))
        page.goto(url + "/transactions")
        rows = page.locator("[data-transaction-id]")
        # The order within a day is random, so the refund can be anywhere.
        purchases = page.locator("tr", has_text="-$5.00").locator(
            "[data-transaction-id]"
        )
        results = page.get_by_role("region", name="Results")
        search = page.get_by_role("searchbox")
        totals = results.get_by_label("Totals of all matches")
        more = results.get_by_role("button", name="Load more", exact=True)
        detail = page.get_by_role("dialog")
        expect(rows).to_have_count(50)
        # Without a filter the list stays as calm as before.
        expect(totals).to_have_count(0)

        # Every match counts at once, not only the rows that are loaded.
        search.fill("corner")
        market = "$300.00 spent64 transactions · 1 pending"
        expect(totals).to_contain_text(market)
        expect(results).to_contain_text("Showing 50 of 64 transactions.")
        expect(page.locator("tr:has([data-transaction-id])").first).to_be_in_viewport(
            ratio=1
        )
        assert_fits(page, "the totals")
        shot("totals-phone")
        left_out = totals.locator("summary")
        left_out.press("Enter")
        expect(
            results.get_by_role("listitem").filter(has_text="Pending1")
        ).to_be_visible()
        expect(totals.get_by_role("term")).to_have_text(["Spent", "Income", "Net"])
        expect(totals.get_by_role("definition")).to_have_text(
            ["$300.00", "$0.00", "-$300.00"]
        )
        shot("totals-not-counted-phone")
        left_out.press("Enter")
        more.click()
        expect(rows).to_have_count(64)
        expect(totals).to_contain_text(market)

        # A correction changes the rows and the totals together, and keeps the place.
        page.set_viewport_size({"width": 1280, "height": 900})
        purchases.nth(58).focus()
        place = page.evaluate("scrollY")
        assert place > 1000
        page.keyboard.press("Enter")
        detail.get_by_role("button", name="Don’t count in spending").click()
        expect(totals).to_contain_text("$295.00 spent")
        page.keyboard.press("Escape")
        expect(rows).to_have_count(64)
        expect(purchases.nth(58)).to_be_focused()
        assert abs(page.evaluate("scrollY") - place) < 100

        # When only the list cannot be read again, the old totals don't stay.
        page.route("**/v1/transactions?**", lambda route: route.abort())
        purchases.nth(58).press("Enter")
        detail.get_by_role("button", name="Count in spending", exact=True).click()
        expect(detail).to_contain_text("Counted in spending again.")
        page.keyboard.press("Escape")
        expect(results.get_by_role("alert")).to_have_text(
            "The list could not be updated."
        )
        expect(totals).to_have_count(0)
        expect(rows).to_have_count(64)
        page.unroute("**/v1/transactions?**")
        results.get_by_role("button", name="Try again").click()
        expect(totals).to_contain_text(market)
        expect(page.get_by_role("heading", name="Results")).to_be_focused()
        page.evaluate("scrollTo(0, 0)")
        shot("totals-desktop")

        # A row that no longer matches leaves, and its amount leaves with it.
        page.get_by_role("button", name="Filters", exact=True).click()
        page.get_by_label("Category", exact=True).select_option(label="Groceries")
        expect(rows).to_have_count(50)
        expect(totals).to_contain_text(market)
        purchases.nth(5).press("Enter")
        detail.get_by_label("Your category").select_option(label="Dining")
        detail.get_by_role("button", name="Save category").click()
        expect(detail).to_contain_text("so it leaves the list")
        expect(totals).to_contain_text("$295.00 spent")
        page.keyboard.press("Escape")
        expect(page.get_by_role("heading", name="Results")).to_be_focused()

        # "Load more" after a list that was not read again also replaces its old rows.
        page.route("**/v1/transactions?**", lambda route: route.abort())
        moved = purchases.nth(5).get_attribute("data-transaction-id")
        purchases.nth(5).press("Enter")
        detail.get_by_label("Your category").select_option(label="Dining")
        detail.get_by_role("button", name="Save category").click()
        expect(detail).to_contain_text("so it leaves the list")
        page.keyboard.press("Escape")
        expect(results.get_by_role("alert")).to_be_visible()
        expect(page.locator(f"[data-transaction-id='{moved}']")).to_have_count(1)
        page.unroute("**/v1/transactions?**")
        more.click()
        expect(rows).to_have_count(62)
        expect(page.locator(f"[data-transaction-id='{moved}']")).to_have_count(0)
        expect(results.get_by_role("alert")).to_have_count(0)
        expect(totals).to_contain_text("$290.00 spent")

        # Totals of an earlier filter never stand above the rows of a newer one.
        held: list[Route] = []
        page.route("**/v1/transactions?**search=night**", held.append)
        page.get_by_label("Category", exact=True).select_option(value="")
        expect(totals).to_contain_text(market)
        search.fill("night")
        page.wait_for_timeout(600)
        assert held
        expect(totals).to_have_count(0)
        search.fill("corner")
        expect(totals).to_contain_text(market)
        for route in held:
            route.abort()
        page.unroute("**/v1/transactions?**search=night**")
        expect(totals).to_contain_text(market)

        # No match that counts is not the same as no match.
        search.fill("night")
        expect(rows).to_have_count(1)
        expect(totals).to_contain_text("Nothing posted yet1 transaction · 1 pending")
        expect(totals).not_to_contain_text("$")
        search.fill("nobody")
        expect(results).to_contain_text("No matching transactions")
        expect(totals).to_have_count(0)

        # The other owner has their own.
        second = browser.new_page()
        second.goto(url + "/sign-in")
        sign_in(second, list(USERS)[1])
        second.goto(url + "/transactions")
        second.get_by_role("searchbox").fill("corner")
        expect(second.get_by_label("Totals of all matches")).to_contain_text(
            "$900.00 spent1 transaction"
        )
        browser.close()
