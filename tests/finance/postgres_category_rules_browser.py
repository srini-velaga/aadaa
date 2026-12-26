"""Always using a category, through Next.js and the private API."""

import os

import pytest
import sqlalchemy as sa
from playwright.sync_api import expect, sync_playwright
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

from database.models import CategoryRule

SHOTS = os.getenv("SCREENSHOTS")


def test_browser_category_rules(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, issuer = auth
    cafe = "Synthetic cafe"
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        with admin.begin() as conn:
            owner = conn.exec_driver_sql(
                "SELECT owner_id FROM identities ORDER BY subject LIMIT 1"
            ).scalar_one()
            for name, merchant in (
                ("one", cafe),
                ("two", cafe.upper()),
                ("three", cafe),
                ("four", "Synthetic market"),
                ("five", "Synthetic market"),
            ):
                record(
                    conn, owner, name, "-4", merchant=merchant, provider_category=None
                )
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 360, "height": 800})
        asked: list[str] = []
        page.on("request", lambda request: asked.append(request.url))

        def shot(name: str) -> None:
            if SHOTS:
                page.wait_for_timeout(500)
                page.screenshot(path=f"{SHOTS}/{name}.png")

        page.goto(url + "/sign-in")
        sign_in(page, next(iter(USERS)))
        page.goto(url + "/transactions")
        rows = page.locator("[data-transaction-id]")
        expect(rows).to_have_count(6)
        table = page.get_by_role("region", name="Results")
        detail = page.get_by_role("dialog")
        always = detail.get_by_role("button", name="Always use Dining")

        def choose(merchant: str, category: str) -> None:
            page.get_by_role("button", name=merchant, exact=True).first.click()
            expect(detail.get_by_role("button", name="Always use")).to_have_count(0)
            detail.get_by_label("Your category").select_option(label=category)
            detail.get_by_role("button", name="Save category").click()
            expect(detail.get_by_text("Category saved.")).to_be_visible()

        # The owner sees how many would change, and can still say no.
        choose(cafe, "Dining")
        always.click()
        question = detail.get_by_text("2 transactions from before would change")
        expect(question).to_be_focused()
        shot("question-phone")
        detail.get_by_role("button", name="Cancel").click()
        expect(table.get_by_text("Dining", exact=True)).to_have_count(1)
        with admin.connect() as conn:
            assert not conn.execute(sa.select(CategoryRule)).all()
        always.click()
        detail.get_by_role("button", name="Change all 2 too").click()
        expect(detail.get_by_role("status").last).to_be_attached()
        expect(detail.get_by_text("Saved. Dining is now used for 2")).to_be_visible()
        expect(detail.get_by_text("You always use Dining")).to_be_visible()
        expect(always).to_have_count(0)
        shot("saved-phone")
        page.keyboard.press("Escape")
        expect(rows).to_have_count(6)
        page.get_by_role("button", name=cafe.upper(), exact=True).click()
        expect(detail).to_contain_text("Always used for this merchant")
        expect(detail.get_by_label("Your category")).to_have_value("")
        shot("ruled-phone")
        page.keyboard.press("Escape")

        # Only for new ones.
        page.set_viewport_size({"width": 1280, "height": 900})
        choose("Synthetic market", "Groceries")
        detail.get_by_role("button", name="Always use Groceries").click()
        shot("question-desktop")
        detail.get_by_role("button", name="Only new ones").click()
        expect(detail.get_by_text("used for every new transaction")).to_be_visible()
        page.keyboard.press("Escape")
        page.get_by_label("Category", exact=True).select_option(label="Groceries")
        expect(rows).to_have_count(1)

        page.goto(url + "/settings")
        section = page.get_by_role("region", name="Categories you always use")
        items = section.get_by_role("listitem")
        expect(items).to_have_count(2)
        expect(items.nth(0)).to_contain_text("Dining, used for 2 transactions")
        expect(items.nth(1)).to_contain_text("Groceries, used for 0 transactions")
        shot("settings-desktop")
        assert_fits(page, "settings")
        page.set_viewport_size({"width": 360, "height": 800})
        section.get_by_role("button", name="Change " + cafe).click()
        save = section.get_by_role("button", name="Save category")
        expect(save).to_be_disabled()
        section.get_by_label("Category to always use").select_option(label="Travel")
        expect(section).to_contain_text("This also changes 2 transactions from before")
        assert_fits(page, "settings with a panel")
        shot("settings-phone")

        # One that arrives meanwhile is not changed without being counted.
        with admin.begin() as conn:
            record(conn, owner, "new", "-4", merchant=cafe)
        save.click()
        expect(section.get_by_role("alert")).to_contain_text("nothing was saved")
        expect(items.nth(0)).to_contain_text("Dining, used for 3 transactions")
        # A keyboard user is still where they were.
        expect(save).to_be_focused()
        # The answer stays on the page when the list cannot be loaded after it.
        page.route("**/v1/category-rules**", lambda route: route.abort())
        save.click()
        retry = section.get_by_role("button", name="Try again")
        expect(retry).to_be_visible()
        expect(section.get_by_text("could not confirm")).to_be_visible()
        page.unroute("**/v1/category-rules**")
        retry.click()
        section.get_by_role("button", name="Change " + cafe).click()
        section.get_by_label("Category to always use").select_option(label="Travel")
        save.click()
        expect(items.nth(0)).to_contain_text("Travel, used for 3 transactions")
        status = section.get_by_text(f"{cafe} is now always Travel")
        expect(status).to_be_focused()
        section.get_by_role("button", name="Remove " + cafe).click()
        expect(section).to_contain_text("will go back to the category from before")
        section.get_by_role("button", name="Stop using it").click()
        expect(items).to_have_count(1)
        # No merchant is in an address, which servers keep a record of.
        assert not [u for u in asked if "cafe" in u.lower() or "market" in u.lower()]

        # The second owner has none of them.
        second = browser.new_page()
        second.goto(url + "/sign-in")
        sign_in(second, list(USERS)[1])
        second.goto(url + "/settings")
        expect(second.get_by_text("None yet.")).to_be_visible()
        browser.close()
