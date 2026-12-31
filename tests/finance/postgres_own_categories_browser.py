"""Adding, using and removing an own category, through Next.js and the private API."""

import os

import pytest
from financial_core.ledger import CATEGORY_NAMES
from playwright.sync_api import expect, sync_playwright
from postgres import admin  # noqa: F401
from postgres_ledger import record
from postgres_sign_in_browser import (  # noqa: F401
    USERS,
    PretendAuth,
    assert_fits,
    auth,
    open_section,
    running,
    sign_in,
)
from sqlalchemy import Engine

SHOTS = os.getenv("SCREENSHOTS")


def test_browser_own_categories(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, issuer = auth
    vet, club = "Synthetic vet", "Savings club"
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        with admin.begin() as conn:
            owner = conn.exec_driver_sql(
                "SELECT owner_id FROM identities ORDER BY subject LIMIT 1"
            ).scalar_one()
            for name, merchant in (
                ("one", vet),
                ("two", vet),
                ("three", vet),
                ("four", club),
            ):
                record(
                    conn, owner, name, "-40", merchant=merchant, provider_category=None
                )
        browser = playwright.chromium.launch()
        page = browser.new_page(
            viewport={"width": 360, "height": 800}, device_scale_factor=2
        )
        asked: list[str] = []
        page.on("request", lambda request: asked.append(request.url))

        def shot(name: str, height: int | None = None) -> None:
            if SHOTS and (size := page.viewport_size):
                # A taller window shows the whole form at once.
                tall = {"width": size["width"], "height": height or size["height"]}
                page.set_viewport_size(tall)  # type: ignore[arg-type]
                page.wait_for_timeout(500)
                page.screenshot(path=f"{SHOTS}/{name}.png")
                page.set_viewport_size(size)

        page.goto(url + "/sign-in")
        sign_in(page, next(iter(USERS)))
        page.goto(url + "/transactions")
        table = page.get_by_role("region", name="Results")
        detail = page.get_by_role("dialog")
        category = detail.get_by_label("Your category")
        name_field = detail.get_by_label("Name", exact=True)
        add = detail.get_by_role("button", name="Add category")

        # Made while choosing, and used for this transaction at once.
        page.get_by_role("button", name=vet, exact=True).first.click()
        category.select_option(label="New category…")
        expect(name_field).to_be_focused()
        expect(add).to_have_attribute("aria-disabled", "true")
        name_field.fill(" dining ")
        add.click()
        expect(detail.get_by_role("alert")).to_contain_text("already a category")
        name_field.fill("Pets")
        assert_fits(page, "details with a new category")
        shot("new-phone", 1000)
        name_field.press("Enter")
        expect(detail.get_by_text("Category saved.")).to_be_visible()
        expect(category.locator("option:checked")).to_have_text("Pets")
        shot("added-phone", 1000)

        # Then for the others like it.
        detail.get_by_text("Past and new ones", exact=True).click()
        detail.get_by_role("button", name="Change 2 and use it from now on").click()
        expect(
            detail.get_by_text("Saved. 2 transactions changed to Pets.")
        ).to_be_visible()
        page.keyboard.press("Escape")
        expect(table.get_by_text("Pets", exact=True)).to_have_count(3)

        # One that does not count.
        page.set_viewport_size({"width": 1280, "height": 900})
        page.get_by_role("button", name=club, exact=True).click()
        category.select_option(label="New category…")
        name_field.fill("Shared pot")
        detail.get_by_text("Not counted", exact=True).click()
        shot("new-desktop")
        add.click()
        expect(detail).to_contain_text("You chose that Shared pot does not count.")
        page.keyboard.press("Escape")
        shot("list-desktop", 1600)
        page.get_by_role("button", name="Filters", exact=True).click()
        page.get_by_label("Category", exact=True).select_option(label="Pets")
        expect(page.locator("[data-transaction-id]")).to_have_count(3)

        # Rolling totals name it and lead to its transactions.
        page.goto(url + "/trends")
        page.get_by_role("button", name="History", exact=True).click()
        page.get_by_text("Period totals", exact=True).click()
        spending = page.get_by_role("region", name="Spending", exact=True)
        expect(spending.get_by_role("link", name="Pets")).to_contain_text("$120.00")
        shot("trends-desktop", 1700)
        spending.get_by_role("link", name="Pets").click()
        expect(page.locator("[data-transaction-id]")).to_have_count(3)
        expect(page.get_by_label("Category", exact=True)).not_to_have_value("")

        # Without the names it says so, instead of leaving them out of the lists.
        page.route("**/v1/categories", lambda route: route.abort())
        for path in ("transactions", "trends"):
            page.goto(f"{url}/{path}")
            failed = page.get_by_text("Your own categories could not be loaded.")
            expect(failed).to_be_visible()
            shot(f"failed-{path}")
            page.unroute("**/v1/categories")
            page.get_by_role("button", name="Try again: Your own").click()
            expect(failed).to_have_count(0)
            if path == "trends":
                page.get_by_role("button", name="History", exact=True).click()
                page.get_by_text("Period totals", exact=True).click()
            expect(
                page.get_by_text("Pets").locator("visible=true").first
            ).to_be_visible()
            page.route("**/v1/categories", lambda route: route.abort())
        page.unroute("**/v1/categories")

        page.goto(url + "/settings")
        open_section(page, "Categories & rules")
        own = page.get_by_role("region", name="Your own categories")
        rules = page.get_by_role("region", name="Categories you always use")
        items = own.get_by_role("listitem")
        expect(items).to_have_count(2)
        expect(items.nth(0)).to_contain_text("Spending, 3 transactions")
        expect(items.nth(1)).to_contain_text("Not counted, 1 transaction")
        expect(rules).to_contain_text("Pets, used for 2 transactions")
        shot("settings-desktop", 1300)
        page.set_viewport_size({"width": 360, "height": 800})

        # Another name changes no figure, so nobody has to agree to anything.
        own.get_by_role("button", name="Change Pets").click()
        own.get_by_label("Name", exact=True).fill("Animals")
        own.get_by_role("button", name="Save", exact=True).click()
        expect(items.nth(0)).to_contain_text("Animals")
        expect(own.get_by_text("Saved.")).to_be_focused()
        expect(rules).to_contain_text("Animals, used for 2 transactions")

        # Another effect says how many change. That has to be the number that was seen.
        own.get_by_role("button", name="Change Animals").click()
        own.get_by_text("Not counted", exact=True).click()
        change = own.get_by_role("button", name="Change 3 transactions")
        expect(own).to_contain_text("in past months too")
        assert_fits(page, "settings with a panel")
        shot("settings-change-phone", 1500)
        with admin.begin() as conn:
            record(conn, owner, "late", "-40", merchant=vet, provider_category=None)
        change.click()
        expect(own.get_by_role("alert")).to_contain_text("nothing was saved")
        own.get_by_role("button", name="Change 4 transactions").click()
        expect(items.nth(0)).to_contain_text("Not counted, 4 transactions")

        own.get_by_role("button", name="Remove Animals").click()
        expect(own).to_contain_text("The keyword that always gives it")
        shot("settings-remove-phone", 1500)
        own.get_by_role("button", name="Remove from 4 transactions").click()
        expect(items).to_have_count(1)
        expect(own.get_by_text("Animals removed.")).to_be_focused()
        expect(rules).to_contain_text("None yet.")
        # The last one takes the list with it, but not the answer.
        own.get_by_role("button", name="Remove Shared pot").click()
        own.get_by_role("button", name="Remove from 1 transaction").click()
        expect(own.get_by_text("Shared pot removed.")).to_be_focused()
        expect(items).to_have_count(0)
        words = ("pets", "animals", "shared", "vet")
        assert not [u for u in asked if any(word in u.lower() for word in words)]

        # Nobody else ever saw them.
        second = browser.new_page()
        second.goto(url + "/sign-in")
        sign_in(second, list(USERS)[1])
        second.goto(url + "/transactions")
        options = second.get_by_label("Category", exact=True).locator("option")
        expect(options).to_have_count(len(CATEGORY_NAMES) + 2)
        browser.close()
