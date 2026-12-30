"""One category for several chosen transactions, through Next.js and the private API."""

import os
from typing import Any

import pytest
from playwright.sync_api import Locator, Route, expect, sync_playwright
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


def test_browser_bulk_categories(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, issuer = auth
    market = "Corner market"
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        with admin.begin() as conn:
            owner = conn.exec_driver_sql(
                "SELECT owner_id FROM identities ORDER BY subject LIMIT 1"
            ).scalar_one()

            def add(name: str, amount: str = "-5", **values: Any) -> str:
                values = {"provider_category": "groceries", **values}
                return str(record(conn, owner, name, amount, **values))

            # Every row but the last has the same merchant.
            for number in range(4):
                add(f"market {number}", merchant=market)
            add("cafe", merchant=market, provider_category="dining")
            add("moved", merchant="To savings", provider_category="transfer")
        browser = playwright.chromium.launch()
        page = browser.new_page(
            viewport={"width": 360, "height": 780}, device_scale_factor=2
        )
        saves: list[str] = []
        page.on(
            "request",
            lambda r: (
                saves.append(r.url)
                if r.method == "PUT" and r.url.endswith("/transactions/categories")
                else None
            ),
        )

        def shot(name: str) -> None:
            if SHOTS:
                page.wait_for_timeout(400)
                page.screenshot(path=f"{SHOTS}/{name}.png")
                page.emulate_media(color_scheme="dark")
                page.wait_for_timeout(400)
                page.screenshot(path=f"{SHOTS}/{name}-dark.png")
                page.emulate_media(color_scheme="light")

        page.goto(url + "/sign-in")
        sign_in(page, next(iter(USERS)))
        page.goto(url + "/transactions")
        results = page.get_by_role("region", name="Results")
        bar = page.get_by_role("group", name="Selected transactions")
        window = page.get_by_role("dialog")
        # Also one that is closed but not gone yet, as for a moment on a slow machine.
        windows = page.locator("dialog")
        change = bar.get_by_role("button", name="Change category")
        ticks = results.get_by_role("checkbox")

        def rows(category: str) -> Locator:
            return (
                results.get_by_role("row")
                .filter(has=page.locator("[data-transaction-id]"))
                .filter(has_text=category)
            )

        def pick(category: str) -> None:
            window.get_by_role("option", name=category, exact=True).click()

        expect(rows(market)).to_have_count(5)
        page.get_by_role("searchbox").fill("market")
        totals = results.get_by_label("Totals of all matches")
        expect(totals).to_contain_text("$25.00 spent5 transactions")
        expect(ticks).to_have_count(0)
        page.get_by_role("button", name="More", exact=True).click()
        page.get_by_role("button", name="Select multiple").click()
        expect(page.get_by_role("button", name="Select multiple")).to_have_count(0)
        expect(ticks).to_have_count(5)
        expect(bar).to_contain_text("0 selected")
        expect(change).to_have_count(0)

        # Three rows, one of which is already in Dining. The other two change.
        rows("Dining").get_by_role("checkbox").check()
        for number in (0, 1):
            rows("Groceries").nth(number).get_by_role("checkbox").check()
        expect(bar).to_contain_text("3 selected")
        expect(change).to_be_in_viewport(ratio=1)
        assert_fits(page, "the selection")
        shot("selection-phone")
        change.click()
        expect(window).to_contain_text("Change 3 transactions")
        shot("selection-picker-phone")
        pick("Dining")
        expect(window).to_contain_text("Groceries to Dining")
        expect(window).to_contain_text("2 will change · 1 already Dining")
        save = window.get_by_role("button", name="Change 2 transactions")
        assert_fits(page, "the preview")
        shot("selection-preview-phone")

        # One changes elsewhere meanwhile, so nothing is saved until it is seen again.
        first = rows("Groceries").first.locator("[data-transaction-id]")
        first_id = first.get_attribute("data-transaction-id")
        with admin.begin() as conn:
            conn.exec_driver_sql(
                "INSERT INTO category_overrides (owner_id, transaction_id, category)"
                " VALUES (%s, %s, 'travel')",
                (owner, first_id),
            )
        save.click()
        expect(window.get_by_role("alert")).to_contain_text("nothing was saved")
        window.get_by_role("button", name="Check again").click()
        expect(window).to_contain_text("Groceries 1, Travel 1 to Dining")

        # A save that is not confirmed can be sent again, and two clicks are one save.
        page.route("**/v1/transactions/categories", lambda route: route.abort())
        save.click()
        expect(window.get_by_role("alert")).to_contain_text("could not confirm")
        page.unroute("**/v1/transactions/categories")
        # Its answer has to be seen, so the window stays until then.
        waiting: list[Route] = []
        page.route("**/v1/transactions/categories", waiting.append)
        save.click()
        expect(window).to_contain_text("Saving…")
        for _ in range(3):
            page.keyboard.press("Escape")
        window.get_by_role("button", name="Close").click(force=True)
        page.mouse.click(5, 5)
        expect(window).to_contain_text("Saving…")
        waiting.pop().abort()
        expect(window.get_by_role("alert")).to_contain_text("could not confirm")
        page.unroute("**/v1/transactions/categories")
        saves.clear()
        save.dblclick()
        expect(windows).to_have_count(0)
        assert len(saves) == 1
        expect(bar).to_contain_text("2 transactions changed to Dining.")
        expect(rows("Dining")).to_have_count(3)
        expect(rows("Groceries")).to_have_count(2)
        expect(bar.get_by_role("button", name="Done")).to_be_focused()
        shot("selection-saved-phone")

        # Other filters start with no ticks.
        rows("Groceries").first.get_by_role("checkbox").check()
        expect(bar).to_contain_text("1 selected")
        page.get_by_role("searchbox").fill("")
        expect(rows("To savings")).to_have_count(1)
        expect(bar).to_contain_text("0 selected")
        for tick in ticks.all():
            expect(tick).not_to_be_checked()

        # A move between accounts is not changed here, and the window says so.
        page.set_viewport_size({"width": 1280, "height": 900})
        rows("To savings").get_by_role("checkbox").focus()
        page.keyboard.press("Space")
        rows("Groceries").first.get_by_role("checkbox").check()
        shot("selection-desktop")
        change.press("Enter")
        expect(window.get_by_role("listbox")).to_be_focused()
        page.keyboard.type("dini")
        page.keyboard.press("Enter")
        expect(window).to_contain_text("1 will change · 1 can’t change here")
        expect(window).to_contain_text("Open it to change it.")
        shot("selection-preview-desktop")
        page.keyboard.press("Escape")
        expect(windows).to_have_count(0)
        expect(change).to_be_focused()
        expect(rows("Groceries")).to_have_count(2)

        # While ticking, the merchant still opens the details.
        rows("Groceries").first.get_by_role("button", name=market).click()
        expect(window.get_by_role("button", name="Close details")).to_be_visible()
        page.keyboard.press("Escape")
        bar.get_by_role("button", name="Cancel").click()
        expect(bar).to_have_count(0)
        expect(page.get_by_role("button", name="More", exact=True)).to_be_focused()

        # One row, straight from its category, with the keyboard alone.
        cell = rows("Groceries").first.get_by_role("button", name="Change category")
        cell.focus()
        page.keyboard.press("Enter")
        expect(window).to_contain_text("Category for Corner market")
        expect(window.get_by_role("option", name="Groceries")).to_have_attribute(
            "aria-selected", "true"
        )
        shot("inline-category-desktop")
        page.keyboard.press("Escape")
        expect(windows).to_have_count(0)
        expect(cell).to_be_focused()
        page.keyboard.press("Enter")
        held: list[Route] = []
        page.route("**/v1/transactions/*/category", held.append)
        page.keyboard.type("trav")
        page.keyboard.press("Enter")
        expect(window).to_contain_text("Saving…")
        held.pop().abort()
        expect(window.get_by_role("alert")).to_be_visible()
        page.unroute("**/v1/transactions/*/category")
        page.keyboard.press("Enter")
        expect(windows).to_have_count(0)
        expect(rows("Travel")).to_have_count(1)
        expect(rows("Groceries")).to_have_count(1)
        expect(
            rows("Travel").get_by_role("button", name="Change category")
        ).to_be_focused()
        expect(
            rows("To savings").get_by_role("button", name="Change category")
        ).to_have_count(0)

        # On a phone the icon does it.
        page.set_viewport_size({"width": 360, "height": 780})
        rows("Travel").get_by_role("button", name="Change category").click()
        pick("Use original (Groceries)")
        expect(windows).to_have_count(0)
        expect(rows("Groceries")).to_have_count(2)
        browser.close()
