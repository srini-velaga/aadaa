"""Always using a category, through Next.js and the private API."""

import os

import pytest
import sqlalchemy as sa
from playwright.sync_api import Locator, expect, sync_playwright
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

from database.models import CategoryRule

SHOTS = os.getenv("SCREENSHOTS")


def test_browser_category_rules(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, issuer = auth
    cafe = "Synthetic cafe"
    zelle = [f"Zelle payment to {name} 82{i}" for i, name in enumerate(("Cleo", "Ben"))]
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
                ("six", zelle[0]),
                ("seven", zelle[1]),
            ):
                record(
                    conn, owner, name, "-4", merchant=merchant, provider_category=None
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
        rows = page.locator("[data-transaction-id]")
        expect(rows).to_have_count(8)
        table = page.get_by_role("region", name="Results")
        detail = page.get_by_role("dialog")
        category = detail.get_by_label("Your category")
        keyword = detail.get_by_label("When the description contains")
        matches = detail.get_by_role("list", name="Transactions that contain")

        def choose(merchant: str, label: str, scope: str) -> None:
            page.get_by_role("button", name=merchant, exact=True).first.click()
            category.select_option(label=label)
            detail.get_by_text(scope, exact=True).click()

        def button(name: str) -> Locator:
            return detail.get_by_role("button", name=name, exact=True)

        # Our own label stands there without anyone's help, with a small mark.
        labelled = table.get_by_role("row").filter(has_text="Zelle")
        expect(labelled).to_have_count(2)
        for row in labelled.all():
            expect(row).to_contain_text("Sent to people")
            expect(row.get_by_text("Auto", exact=True).first).to_be_visible()
        shot("labels-phone")
        page.get_by_role("button", name=zelle[1], exact=True).click()
        expect(detail).to_contain_text("Use original (Sent to people)")
        expect(detail.get_by_text("Auto", exact=True)).to_be_visible()
        assert_fits(page, "details with a label")
        shot("label-details-phone")
        page.keyboard.press("Escape")
        if SHOTS and (phone := page.viewport_size):
            page.set_viewport_size({"width": 1280, "height": 900})
            shot("labels-desktop")
            page.set_viewport_size(phone)

        # One word finds two people. The owner is told, and narrows it down.
        choose(zelle[0], "Transfer", "Past and new ones")
        expect(keyword).to_have_value("Zelle payment to Cleo")
        expect(button("Change 1 and use it from now on")).to_be_enabled()
        keyword.fill("  ZELLE ")
        expect(detail).to_contain_text("This matches 2 different people or merchants")
        expect(detail).to_contain_text("neither income nor spending")
        expect(matches.get_by_role("listitem")).to_have_count(2)
        expect(button("Change 2 and use it from now on")).to_be_enabled()
        assert_fits(page, "details with a keyword")
        shot("warning-phone", 1500)
        keyword.fill("cash")
        expect(detail.get_by_role("alert")).to_contain_text("does not contain")
        keyword.press("Enter")
        keyword.fill("z")
        expect(detail.get_by_role("alert")).to_contain_text("at least 2 characters")
        # Leaving saves nothing.
        page.keyboard.press("Escape")
        with admin.connect() as conn:
            assert not conn.execute(sa.select(CategoryRule)).all()

        # Without an answer, the same button asks again.
        page.route("**/category-rule/preview", lambda route: route.abort())
        choose(cafe, "Dining", "Past and new ones")
        expect(detail.get_by_role("alert")).to_contain_text("Check your connection")
        button("Try again").press("Enter")
        expect(button("Try again")).to_be_focused()
        page.unroute("**/category-rule/preview")
        button("Try again").press("Enter")
        expect(button("Change 3 and use it from now on")).to_be_focused()
        expect(detail.get_by_role("alert")).to_have_count(0)
        page.keyboard.press("Escape")
        with admin.connect() as conn:
            assert not conn.execute(sa.select(CategoryRule)).all()

        # Past and new ones, whose number has to be the one that was seen.
        choose(cafe, "Dining", "Past and new ones")
        save_all = button("Change 3 and use it from now on")
        expect(save_all).to_be_enabled()
        shot("preview-phone", 1300)
        with admin.begin() as conn:
            record(conn, owner, "late", "-4", merchant=cafe, provider_category=None)
        save_all.click()
        expect(detail.get_by_role("alert")).to_contain_text("nothing was saved")
        with admin.connect() as conn:
            assert not conn.execute(sa.select(CategoryRule)).all()
        button("Change 4 and use it from now on").click()
        done = detail.get_by_text("Saved. 4 transactions changed to Dining.")
        expect(done).to_be_visible()
        expect(button("Save category")).to_be_focused()
        expect(detail).to_contain_text(f"when the description contains “{cafe}”")
        expect(category).to_have_value("")
        shot("saved-phone")
        page.keyboard.press("Escape")
        expect(table.get_by_text("Dining", exact=True)).to_have_count(4)
        page.get_by_role("button", name=cafe.title(), exact=True).click()
        expect(detail).to_contain_text("Your rule")
        expect(detail).to_contain_text("Use your rule (Dining)")
        shot("ruled-phone")

        # The keyword has a rule, so another category for it changes the past too.
        category.select_option(label="Travel")
        detail.get_by_text("New ones", exact=True).click()
        keyword.fill(cafe)
        expect(detail.get_by_role("alert")).to_contain_text("already gives Dining")
        page.keyboard.press("Escape")

        # Only for new ones, by keyboard.
        page.set_viewport_size({"width": 1280, "height": 900})
        page.get_by_role("button", name="Synthetic market", exact=True).first.click()
        category.select_option(label="Groceries")
        category.press("Tab")
        expect(detail.get_by_role("radio", name="Only this one")).to_be_focused()
        page.keyboard.press("ArrowRight")
        page.keyboard.press("Tab")
        expect(keyword).to_be_focused()
        expect(detail).to_contain_text("1 transaction from before stays as it is")
        shot("new-ones-desktop", 1150)
        keyword.press("Enter")
        expect(detail.get_by_text("New ones that contain")).to_be_visible()
        expect(category).to_have_value("groceries")
        page.keyboard.press("Escape")
        page.get_by_role("button", name="Filters", exact=True).click()
        page.get_by_label("Category", exact=True).select_option(label="Groceries")
        expect(rows).to_have_count(1)

        # The details lead to the section, which opens by itself.
        page.get_by_label("Category", exact=True).select_option(label="Dining")
        rows.first.click()
        detail.get_by_role("link", name="Change it in Settings").click()
        expect(page).to_have_url(url + "/settings#categories")
        section = page.get_by_role("region", name="Categories you always use")
        items = section.get_by_role("listitem")
        expect(items).to_have_count(2)
        expect(items.nth(0)).to_contain_text(f"Contains “{cafe}”")
        expect(items.nth(0)).to_contain_text("Dining, used for 4 transactions")
        expect(items.nth(1)).to_contain_text("Groceries, used for 0 transactions")
        shot("settings-desktop")
        assert_fits(page, "settings")
        page.set_viewport_size({"width": 360, "height": 800})
        section.get_by_role("button", name=f"Change “{cafe}”").click()
        save = section.get_by_role("button", name="Save category")
        expect(save).to_be_disabled()
        section.get_by_label("Category to always use").select_option(label="Travel")
        expect(section).to_contain_text("This also changes 4 transactions from before")
        assert_fits(page, "settings with a panel")
        shot("settings-phone")

        # One that arrives meanwhile is not changed without being counted.
        with admin.begin() as conn:
            record(conn, owner, "new", "-4", merchant=cafe)
        save.click()
        expect(section.get_by_role("alert")).to_contain_text("nothing was saved")
        expect(items.nth(0)).to_contain_text("Dining, used for 5 transactions")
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
        section.get_by_role("button", name=f"Change “{cafe}”").click()
        section.get_by_label("Category to always use").select_option(label="Travel")
        save.click()
        expect(items.nth(0)).to_contain_text("Travel, used for 5 transactions")
        status = section.get_by_text(f"“{cafe}” is now always Travel")
        expect(status).to_be_focused()
        section.get_by_role("button", name=f"Remove “{cafe}”").click()
        expect(section).to_contain_text("will go back to the category from before")
        section.get_by_role("button", name="Stop using it").click()
        expect(items).to_have_count(1)
        # No description or keyword is in an address, which servers keep a record of.
        words = ("cafe", "market", "zelle", "cleo")
        assert not [u for u in asked if any(word in u.lower() for word in words)]

        # The second owner has none of them.
        second = browser.new_page()
        second.goto(url + "/sign-in")
        sign_in(second, list(USERS)[1])
        second.goto(url + "/settings")
        open_section(second, "Categories & rules")
        expect(second.get_by_text("None yet.")).to_be_visible()
        browser.close()
