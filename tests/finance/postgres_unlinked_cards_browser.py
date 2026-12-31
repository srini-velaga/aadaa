"""Payments to a card that isn't linked, through Next.js and the private API."""

import os
import re
from datetime import date

import pytest
import sqlalchemy as sa
from financial_core.ledger import Category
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

from database.models import CategoryRule

SHOTS = os.getenv("SCREENSHOTS")
STORE = "Synth store card autopay"


def test_browser_unlinked_cards(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, issuer = auth
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:

        def pay(name: str, merchant: str, day: date) -> None:
            with admin.begin() as conn:
                record(
                    conn,
                    owner,
                    name,
                    "-120",
                    merchant=merchant,
                    posted_on=day,
                    provider_category=Category.CARD_PAYMENT,
                )

        with admin.begin() as conn:
            owner = conn.exec_driver_sql(
                "SELECT owner_id FROM identities ORDER BY subject LIMIT 1"
            ).scalar_one()
        for month in (1, 2, 3):
            pay(f"store-{month}", STORE, date(2026, month, 9))
        pay("air", "Synth air card", date(2026, 3, 8))

        browser = playwright.chromium.launch()
        page = browser.new_page(
            viewport={"width": 360, "height": 800}, device_scale_factor=2
        )

        def shot(name: str) -> None:
            if SHOTS:
                page.wait_for_timeout(500)
                page.screenshot(path=f"{SHOTS}/{name}.png")

        def rules() -> int:
            with admin.connect() as conn:
                return len(conn.execute(sa.select(CategoryRule)).all())

        page.goto(url + "/sign-in")
        sign_in(page, next(iter(USERS)))
        page.goto(url + "/transactions")
        table = page.get_by_role("region", name="Results")
        detail = page.get_by_role("dialog")
        queue = page.get_by_role("region", name=re.compile("^Needs review"))
        question = queue.get_by_role("group", name=f"The card in {STORE}")
        opens = queue.locator("summary").filter(has_text=f"{STORE} ·")
        # One question for each card, however many payments it has.
        page.get_by_role("button", name="Needs review").press("Enter")
        expect(queue).to_contain_text("Needs review · 2")
        expect(queue.get_by_text("This card isn’t linked")).to_have_count(2)
        expect(table.get_by_text("This card isn’t linked")).to_have_count(0)
        expect(opens).to_contain_text("3 payments")
        opens.press("Enter")
        expect(question).to_have_count(1)
        link = question.get_by_role("link", name="Link this card")
        expect(link).to_have_attribute("href", "/overview#add-account")
        assert_fits(page, "a question on the list")
        question.scroll_into_view_if_needed()
        shot("question-phone")
        page.set_viewport_size({"width": 1280, "height": 900})
        shot("question-desktop")
        page.set_viewport_size({"width": 360, "height": 800})

        # A lost connection says so, and the question can be answered again.
        page.route("**/unlinked-card", lambda route: route.abort())
        # The questions are read again, and must not find the payment that comes later.
        with page.expect_response("**/v1/review") as again:
            question.get_by_role("button", name="Count 3 payments as spending").click()
        again.value.finished()
        expect(question.get_by_role("alert")).to_contain_text("could not confirm")
        assert not rules()
        page.unroute("**/unlinked-card")

        # Another payment arrives meanwhile, so the number is asked again.
        pay("store-late", STORE, date(2026, 1, 2))
        question.get_by_role("button", name="Count 3 payments as spending").click()
        expect(question.get_by_role("alert")).to_contain_text("nothing was saved")
        count = question.get_by_role("button", name="Count 4 payments as spending")
        expect(count).to_be_visible()
        assert not rules()
        shot("changed-phone")
        count.press("Enter")
        expect(queue).to_contain_text("Saved. You can take it back")
        expect(question).to_have_count(0)
        # The focus was on a button that left with its question.
        expect(queue.locator("summary").filter(has_text="Needs review")).to_be_focused()
        expect(table.get_by_text("Unlinked cards", exact=True)).to_have_count(4)
        # The other card still waits for its own answer.
        expect(queue).to_contain_text("Needs review · 1")
        expect(queue.get_by_text("This card isn’t linked")).to_have_count(1)
        assert_fits(page, "an answer on the list")
        shot("counted-phone")
        page.set_viewport_size({"width": 1280, "height": 900})
        shot("counted-desktop")

        # After the page is left, only the details offer to take it back.
        page.goto(url + "/transactions")
        page.get_by_role("button", name="Filters", exact=True).click()
        page.get_by_label("Category", exact=True).select_option(label="Unlinked cards")
        expect(page.locator("[data-transaction-id]")).to_have_count(4)
        expect(question).to_have_count(0)
        page.get_by_role("button", name=STORE, exact=True).last.click()
        expect(detail).to_contain_text("4 payments to this card count as spending.")
        shot("details-desktop")
        page.set_viewport_size({"width": 360, "height": 800})
        assert_fits(page, "details of a counted payment")
        shot("details-phone")

        settings = browser.new_page(
            viewport={"width": 360, "height": 800}, storage_state=None
        )
        settings.goto(url + "/sign-in")
        sign_in(settings, next(iter(USERS)))
        settings.goto(url + "/settings")
        open_section(settings, "Categories & rules")
        section = settings.get_by_role("region", name="Categories you always use")
        expect(section.get_by_role("listitem")).to_contain_text(
            "Unlinked cards, used for 4 transactions"
        )
        expect(section.get_by_role("button", name="Change")).to_have_count(0)
        assert_fits(settings, "settings with a card")
        if SHOTS:
            section.screenshot(path=f"{SHOTS}/settings-phone.png")
        settings.close()

        # Taken back, it is asked again. A lost connection changes nothing.
        page.route("**/unlinked-card", lambda route: route.abort())
        detail.get_by_role("button", name="Take back").click()
        expect(detail.get_by_role("alert")).to_contain_text("could not confirm")
        assert rules() == 1
        page.unroute("**/unlinked-card")
        detail.get_by_role("button", name="Take back").click()
        expect(detail).to_contain_text("This card isn’t linked")
        assert not rules()
        page.keyboard.press("Escape")
        page.goto(url + "/transactions")
        page.get_by_role("button", name="Needs review").click()
        opens.click()
        expect(question).to_contain_text("Count 4 payments as spending")
        browser.close()
