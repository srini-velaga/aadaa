"""What someone watches on Trends, through Next.js and the private API."""

import os
from datetime import date
from decimal import Decimal
from uuid import uuid4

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

from database.watches import load_watches, remove_watch, save_watch

SHOTS = os.getenv("SCREENSHOTS")
CAFE = "Corner Cafe"


def test_browser_watches(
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
            for number, (day, amount, merchant, category) in enumerate(
                (
                    (date(2026, 5, 9), "-350", CAFE, "dining"),
                    (date(2026, 5, 9), "-480", "Green Grocer", "groceries"),
                    (date(2026, 6, 9), "-300", CAFE, "dining"),
                    (date(2026, 6, 10), "-20", "Night Noodles", "dining"),
                    (date(2026, 6, 11), "-450", "Green Grocer", "groceries"),
                    (date(2026, 6, 12), "-9", CAFE, "groceries"),
                )
            ):
                record(
                    conn,
                    owner,
                    f"row {number}",
                    amount,
                    posted_on=day,
                    merchant=merchant,
                    provider_category=category,
                )
        browser = playwright.chromium.launch()
        page = browser.new_page(
            viewport={"width": 360, "height": 780}, device_scale_factor=2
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
        page.goto(url + "/trends")
        section = page.get_by_role("region", name="Watching")
        window = page.get_by_role("dialog")
        # Only the full screen chart's is left, once the form is closed and gone.
        windows = page.locator("dialog")
        rows = section.get_by_role("listitem")
        ranking = page.get_by_role("list", name="Spending by category")

        # Nothing takes up room until someone asks for it.
        ranking.get_by_role("button", name="Dining").click()
        expect(section).to_have_count(0)
        watch = page.get_by_role("button", name="Watch Dining")
        assert_fits(page, "the category")
        shot("watch-category-phone")
        watch.click()
        expect(window.get_by_label("Name")).to_have_value("Dining")
        window.get_by_label("Monthly target").fill("none")
        window.get_by_role("button", name="Watch", exact=True).click()
        expect(window.get_by_role("alert")).to_contain_text("above zero")
        window.get_by_label("Monthly target").fill("400")
        assert_fits(page, "the form")
        shot("watch-form-phone")

        # One that is not confirmed says so, and what was typed stays.
        page.route("**/v1/watches", lambda route: route.abort())
        window.get_by_role("button", name="Watch", exact=True).click()
        expect(window.get_by_role("alert")).to_contain_text("could not confirm")
        page.unroute("**/v1/watches")
        window.get_by_role("button", name="Watch", exact=True).dblclick()
        expect(windows).to_have_count(1)
        expect(section).to_contain_text("Watching · June")
        expect(rows).to_have_count(1)
        expect(rows).to_contain_text("$320 of $400")
        expect(rows).to_contain_text("$80 left")
        expect(page.get_by_role("button", name="Watching Dining")).to_be_focused()

        # A merchant, in every category and without a target.
        page.get_by_role("button", name=CAFE).click()
        page.get_by_role("button", name=f"Watch {CAFE}").click()

        # It is saved, but the answer gets lost. Trying again doesn't add a second one,
        # also after looking at another choice.
        def lose_answer(route: Route) -> None:
            assert route.fetch().ok
            route.abort()

        page.route("**/v1/watches", lose_answer)
        window.get_by_role("button", name="Watch", exact=True).click()
        expect(window.get_by_role("alert")).to_contain_text("could not confirm")
        page.unroute("**/v1/watches")
        window.get_by_label("Add to").select_option("Dining")
        expect(window.get_by_role("list", name="Includes")).to_contain_text(CAFE)
        window.get_by_label("Add to").select_option("Something new to watch")
        expect(window.get_by_label("Name")).to_have_value(CAFE)
        window.get_by_role("button", name="Watch", exact=True).click()
        expect(rows).to_have_count(2)
        cafe = rows.filter(has_text=CAFE)
        expect(cafe).to_contain_text("$309")
        expect(cafe).to_contain_text("$41 less than May")
        section.scroll_into_view_if_needed()
        assert_fits(page, "the watches")
        shot("watching-phone")

        # Exactly its rows, which add up to the same. The address names nothing.
        cafe.get_by_role("link").click()
        results = page.get_by_role("region", name="Results")
        expect(results.get_by_label("Totals of all matches")).to_contain_text(
            "Spent$309.00"
        )
        expect(results.locator("[data-transaction-id]")).to_have_count(2)
        assert page.url == url + "/transactions"
        assert_fits(page, "the transactions")
        shot("watch-transactions-phone")
        # The button of the watch goes below rather than squeeze what is typed.
        before = page.viewport_size
        page.set_viewport_size({"width": 640, "height": 800})
        field = page.get_by_role("searchbox", name="Search").bounding_box()
        assert field and field["width"] >= 190
        page.set_viewport_size(before or {"width": 1280, "height": 900})
        page.get_by_role("button", name=f"Leave the filter Watching {CAFE}").press(
            "Enter"
        )
        expect(results.locator("[data-transaction-id]")).to_have_count(4)
        expect(results.get_by_role("heading", level=2)).to_be_focused()

        # A row that leaves what is watched says why it is gone.
        page.goto(url + "/trends")
        rows.filter(has_text="Dining").get_by_role("link").click()
        listed = results.locator("[data-transaction-id]")
        expect(listed).to_have_count(2)
        for category, message in (
            ("Groceries", "no longer part of Dining, so it leaves the list"),
            ("Dining", "moved to Dining."),
        ):
            detail = page.get_by_role("dialog")
            if not detail.count():
                listed.filter(has_text="Night Noodles").click()
            detail.get_by_label("Your category").select_option(label=category)
            detail.get_by_role("button", name="Save category").click()
            expect(detail).to_contain_text(message)
        page.keyboard.press("Escape")
        expect(listed).to_have_count(2)

        # Changing a watch, with the keyboard, on a wide screen.
        page.set_viewport_size({"width": 1280, "height": 900})
        page.goto(url + "/trends")
        expect(rows).to_have_count(2)
        section.get_by_role("button", name="Manage").press("Enter")
        edit = section.get_by_role("button", name="Edit Dining")
        edit.press("Enter")
        window.get_by_label("Name").fill("Food")
        window.get_by_label("Monthly target").fill("770")
        window.get_by_role("button", name="Add a category").press("Enter")
        page.keyboard.type("groc")
        page.keyboard.press("Enter")
        expect(window.get_by_role("list", name="Includes")).to_contain_text("Groceries")
        shot("watch-form-desktop")
        window.get_by_role("button", name="Save").press("Enter")
        food = rows.filter(has_text="Food")
        expect(food).to_contain_text("$779 of $770")
        expect(food).to_contain_text("$9 over")
        section.scroll_into_view_if_needed()
        shot("watching-desktop")

        # A month that can't be read, and then can. The first one is not read again.
        section.get_by_role("button", name="Done").click()
        page.route("**/v1/watches?**", lambda route: route.abort())
        page.get_by_role("button", name="Earlier").click()
        page.get_by_role("button", name="Try again: What you watch").click()
        expect(
            page.get_by_role("button", name="Try again: What you watch")
        ).to_be_visible()
        page.unroute("**/v1/watches?**")
        page.get_by_role("button", name="Try again: What you watch").click()
        expect(section).to_contain_text("Watching · May")
        expect(food).to_contain_text("$830 of $770")
        expect(cafe).to_contain_text("Nothing earlier to compare")
        # Another month leaves the focus alone, also where a click gives none.
        page.evaluate("document.activeElement.blur()")
        page.get_by_role("button", name="Later").evaluate("(later) => later.click()")
        expect(section).to_contain_text("Watching · June")
        assert page.evaluate("document.activeElement === document.body")

        # What another device changed in between is never undone from here.
        section.get_by_role("button", name="Manage").click()
        section.get_by_role("button", name="Edit Food").click()
        window.get_by_label("Monthly target").fill("1")
        with admin.begin() as conn:
            [now] = [one for one in load_watches(conn, owner) if one.name == "Food"]
            members = (now.merchants, now.categories)
            other = (now.id, "Food", Decimal(780), *members)
            save_watch(conn, owner, *other, seen=now.version)
        window.get_by_role("button", name="Save").click()
        expect(window.get_by_role("alert")).to_contain_text("in the meantime")
        page.keyboard.press("Escape")
        expect(windows).to_have_count(1)
        expect(food).to_contain_text("of $780")

        # Right after a change, the form waits for it instead of showing what was.
        held: list[Route] = []
        page.route("**/v1/watches?**", held.append)
        section.get_by_role("button", name="Edit Food").click()
        window.get_by_label("Monthly target").fill("790")
        window.get_by_role("button", name="Save").click()
        expect(windows).to_have_count(1)
        section.get_by_role("button", name="Edit Food").click()
        expect(window.get_by_role("status")).to_have_text("Loading…")
        expect(window.get_by_label("Monthly target")).to_have_count(0)
        for request in held:
            request.continue_()
        page.unroute("**/v1/watches?**")
        expect(window.get_by_label("Monthly target")).to_have_value("790")
        page.keyboard.press("Escape")
        expect(windows).to_have_count(1)

        # A watch that is full says so, and takes nothing more.
        full = uuid4()
        shops = [
            f"Synthetic shop {chr(97 + n // 26)}{chr(97 + n % 26)}" for n in range(30)
        ]
        with admin.begin() as conn:
            save_watch(conn, owner, full, "Full", None, shops, [], seen=None)
        page.goto(url + "/trends")
        ranking.get_by_role("button", name="Dining").click()
        page.get_by_role("button", name="Night Noodles").click()
        page.get_by_role("button", name="Watch Night Noodles").click()
        window.get_by_label("Add to").select_option("Full")
        window.get_by_role("button", name="Save").click()
        expect(window.get_by_role("alert")).to_contain_text("up to 30")
        page.keyboard.press("Escape")
        expect(windows).to_have_count(1)
        with admin.begin() as conn:
            remove_watch(conn, owner, full)
        page.goto(url + "/trends")
        expect(rows).to_have_count(2)

        # Stopping leaves no trace, and the focus stays where the list was.
        for name in (CAFE, "Food"):
            manage = section.get_by_role("button", name="Manage")
            if manage.count():
                manage.click()
            section.get_by_role("button", name=f"Edit {name}").click()
            window.get_by_role("button", name="Stop watching").click()
            expect(window).to_contain_text("Your transactions stay as they are.")
            window.get_by_role("button", name="Stop watching").click()
            expect(windows).to_have_count(1)
            expect(rows.filter(has_text=name)).to_have_count(0)
            expect(page.get_by_text(f"Stopped watching {name}.")).to_be_attached()
        expect(section).to_have_count(0)
        assert page.evaluate("document.activeElement !== document.body")
        browser.close()
