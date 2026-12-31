"""Chromium acceptance tests for the standalone RKI-39 transactions preview.

Run against the built Next.js app (no backend or database required):
    .venv/bin/python -m pytest -q \
        apps/web/app/preview/transactions/test_transactions_preview_browser.py
"""

from __future__ import annotations

import os
import re
import socket
import subprocess
import time
import urllib.request
from collections.abc import Generator
from pathlib import Path

import pytest
from playwright.sync_api import (
    Browser,
    Locator,
    Page,
    ViewportSize,
    expect,
    sync_playwright,
)

WEB_DIR = Path(__file__).resolve().parents[3]
NEXT_BIN = WEB_DIR / "node_modules" / ".bin" / "next"
BLOCKED_ENV = ("POSTGRES_", "DEMO_DB_", "PRIVATE_DB_")
MOBILE = ViewportSize(width=360, height=800)
DESKTOP = ViewportSize(width=1280, height=900)


@pytest.fixture(scope="module")
def preview_url() -> Generator[str]:
    if not (WEB_DIR / ".next").exists():
        pytest.fail("apps/web/.next not found; run next build before browser tests")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}/preview/transactions"
    server = subprocess.Popen(
        [str(NEXT_BIN), "start", "-H", "127.0.0.1", "-p", str(port)],
        cwd=WEB_DIR,
        env={k: v for k, v in os.environ.items() if not k.startswith(BLOCKED_ENV)},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(80):
            try:
                with urllib.request.urlopen(url, timeout=2):
                    break
            except OSError:
                time.sleep(0.25)
        else:
            pytest.fail("Preview server did not start")
        yield url
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()


@pytest.fixture(scope="module")
def browser() -> Generator[Browser]:
    with sync_playwright() as playwright:
        chromium = playwright.chromium.launch()
        yield chromium
        chromium.close()


@pytest.fixture
def page(browser: Browser, preview_url: str) -> Generator[Page]:
    """A loaded preview that must stay free of errors and outside requests."""
    context = browser.new_context(viewport=DESKTOP)
    tab = context.new_page()
    problems: list[str] = []
    origin = preview_url.removesuffix("/preview/transactions")
    tab.on("pageerror", lambda error: problems.append(str(error)))
    tab.on(
        "console",
        lambda message: (
            problems.append(message.text) if message.type == "error" else None
        ),
    )
    tab.on(
        "request",
        lambda request: (
            problems.append(request.url) if not request.url.startswith(origin) else None
        ),
    )
    tab.goto(preview_url, wait_until="networkidle")
    summary(tab, FIRST_PAGE + ONE_MOVE)
    open_filters(tab)
    yield tab
    context.close()
    assert problems == []


ONE_MOVE = " 1 move between your accounts is one row."
TWO_MOVES = " 2 moves between your accounts are one row each."
FIRST_PAGE = "Showing 10 transactions. More are available."


def summary(page: Page, text: str) -> None:
    results = page.get_by_role("region", name="Results")
    expect(results.get_by_role("status").first).to_have_text(text)


def choose(page: Page, category: str) -> None:
    window = page.get_by_role("dialog")
    window.get_by_role("option", name=category, exact=True).click()


def rows(page: Page | Locator) -> Locator:
    return page.locator("button[data-transaction-id]")


def open_filters(page: Page) -> None:
    page.get_by_role("button", name=re.compile("^Filters"), expanded=False).click()


def scenario(page: Page, label: str) -> None:
    page.get_by_label("Preview scenario").select_option(label=label)
    # Each scenario starts over, with the filters folded.
    open_filters(page)


def load_everything(page: Page) -> None:
    page.get_by_role("button", name="Load more").click()
    summary(page, "Showing 20 transactions. More are available." + TWO_MOVES)
    page.get_by_role("button", name="Load more").click()
    summary(page, "Showing all 30 transactions." + TWO_MOVES)


def test_loads_every_transaction_once_and_separates_pending(page: Page) -> None:
    load_everything(page)
    ids = rows(page).evaluate_all("els => els.map((e) => e.dataset.transactionId)")
    assert len(ids) == len(set(ids)) == 28
    expect(page.get_by_role("button", name="Load more")).to_have_count(0)
    pending = page.get_by_role("region", name="Pending", exact=True)
    expect(pending.locator("[data-transaction-id]")).to_have_count(3)
    expect(pending.get_by_text("Dec 23, 2026 · Pending")).to_be_visible()
    transfer = page.get_by_role("row").filter(has_text="Transfer to Birch").first
    expect(
        transfer.get_by_role(
            "cell", name="Pinecrest Household Checking to Birch Rainy Day Savings"
        )
    ).to_be_visible()
    expect(transfer).to_contain_text("Moved $300.00")
    transfer.get_by_role("button").click()
    expect(page.get_by_role("dialog")).to_contain_text(
        "Moved between your own accounts (to Birch Rainy Day Savings)"
    )
    dialog = page.get_by_role("dialog")
    expect(dialog).to_contain_text("-$300.00")
    dialog.get_by_role(
        "button", name="See the other side, Birch Rainy Day Savings"
    ).click()
    expect(dialog).to_contain_text("+$300.00")
    expect(dialog.get_by_role("button", name="Close details")).to_be_focused()
    page.keyboard.press("Escape")
    expect(transfer.get_by_role("button")).to_be_focused()


def test_split_move_on_last_page(page: Page) -> None:
    load_everything(page)
    page.get_by_label("From").fill("2026-12-17")
    summary(page, FIRST_PAGE + ONE_MOVE)
    payment = page.get_by_role("row").filter(has_text="Harbor Rewards Card payment")
    expect(payment).to_contain_text("To Harbor Rewards Card")
    expect(payment).to_contain_text("-$75.00")
    more = page.get_by_role("button", name="Load more")
    more.press("Enter")
    summary(page, "Showing all 12 transactions." + TWO_MOVES)
    expect(payment).to_contain_text("Moved $75.00")
    expect(rows(page).filter(has_text="Fernhill Books refund")).to_be_focused()
    page.get_by_label("From").fill("2026-12-18")
    summary(page, FIRST_PAGE + ONE_MOVE)
    more.press("Enter")
    summary(page, "Showing all 11 transactions." + TWO_MOVES)
    expect(page.get_by_role("heading", name="Results")).to_be_focused()


def test_filters_combine_and_clearing_restores_results(page: Page) -> None:
    page.get_by_role("searchbox", name="Search").fill("cedar")
    summary(page, "Showing all 5 transactions.")
    page.get_by_label("Status").select_option("posted")
    summary(page, "Showing all 4 transactions.")
    page.get_by_label("From").fill("2026-12-11")
    page.get_by_label("To", exact=True).fill("2026-12-14")
    summary(page, "Showing all 2 transactions.")
    page.get_by_role("button", name="Clear filters").click()
    summary(page, FIRST_PAGE + ONE_MOVE)
    expect(page.get_by_role("searchbox", name="Search")).to_have_value("")
    expect(page.get_by_role("searchbox", name="Search")).to_be_focused()
    expect(page.get_by_role("button", name="Clear filters")).to_have_count(0)


def test_empty_search_suggests_how_to_recover(page: Page) -> None:
    page.get_by_role("searchbox", name="Search").fill("zzz")
    page.get_by_label("Account").select_option(label="Harbor Rewards Card")
    expect(page.get_by_role("heading", name="No matching transactions")).to_be_visible()
    # The way back is beside the filters, never in the list.
    results = page.get_by_role("region", name="Results")
    expect(results.get_by_role("button")).to_have_count(0)
    page.get_by_role("searchbox", name="Search").fill("")
    # With one account on screen, each move shows only its own side.
    summary(page, FIRST_PAGE)
    expect(page.get_by_label("Account")).to_have_value("acct-synth-credit-card")


def test_reversed_dates_explain_and_keep_previous_results(page: Page) -> None:
    page.get_by_label("From").fill("2026-12-20")
    summary(page, "Showing all 6 transactions." + ONE_MOVE)
    page.get_by_label("To", exact=True).fill("2026-12-01")
    expect(page.get_by_text("The start date is after the end date")).to_be_visible()
    page.wait_for_timeout(500)
    summary(page, "Showing all 6 transactions." + ONE_MOVE)


def test_keyboard_edits_a_category_and_returns_to_the_row(page: Page) -> None:
    first = rows(page).first
    first.focus()
    page.keyboard.press("Enter")
    dialog = page.get_by_role("dialog", name="Willow Street Cafe")
    expect(dialog).to_be_visible()
    expect(page.get_by_role("button", name="Close details")).to_be_focused()
    page.keyboard.press("Tab")
    category = dialog.get_by_label("Your category")
    expect(category).to_be_focused()
    category.select_option(label="Travel")
    page.keyboard.press("Tab")
    save = dialog.get_by_role("button", name="Save category")
    expect(save).to_be_focused()
    page.keyboard.press("Enter")
    expect(dialog.locator("form").get_by_role("status")).to_have_text(
        "Willow Street Cafe moved to Travel."
    )
    expect(save).to_be_focused()
    expect(dialog.get_by_role("definition").filter(has_text="Dining")).to_be_visible()
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0)
    expect(first).to_be_focused()
    expect(
        page.get_by_role("row").filter(has_text="Willow Street Cafe").first
    ).to_contain_text("Travel")

    # The edit is part of what the category filter matches.
    page.get_by_label("Category", exact=True).select_option("travel")
    summary(page, "Showing all 3 transactions.")


def test_saved_category_outside_the_filter_says_so(page: Page) -> None:
    page.get_by_label("Category", exact=True).select_option("groceries")
    summary(page, "Showing all 5 transactions.")
    rows(page).first.click()
    page.get_by_label("Your category").select_option("dining")
    page.get_by_role("button", name="Save category").click()
    expect(page.locator("dialog form").get_by_role("status")).to_contain_text(
        "no longer matches your category filter"
    )


def test_failed_save_keeps_the_choice_and_can_be_retried(page: Page) -> None:
    scenario(page, "Category save fails once")
    summary(page, FIRST_PAGE + ONE_MOVE)
    rows(page).first.click()
    page.get_by_label("Your category").select_option("travel")
    page.get_by_role("button", name="Save category").click()
    page.get_by_role("button", name="Close details").click()
    alert = page.get_by_role("alert").filter(has_text="may not have been saved")
    expect(alert).to_contain_text("Willow Street Cafe (Dec 23, 2026, ")
    expect(alert).to_contain_text("-$6.75")
    # The transaction stays within reach after its row is filtered away.
    page.get_by_label("Status").select_option("posted")
    summary(page, FIRST_PAGE + TWO_MOVES)
    alert.get_by_role("button", name="Review").click()
    expect(page.get_by_role("dialog", name="Willow Street Cafe")).to_be_visible()
    expect(page.get_by_label("Your category")).to_have_value("travel")
    page.get_by_role("button", name="Save category").click()
    expect(page.locator("dialog form").get_by_role("status")).to_have_text(
        "Willow Street Cafe moved to Travel."
    )


def test_a_save_with_a_lost_response_can_be_undone(page: Page) -> None:
    scenario(page, "Category save loses its response once")
    summary(page, FIRST_PAGE + ONE_MOVE)
    rows(page).first.click()
    dialog = page.get_by_role("dialog")
    page.get_by_label("Your category").select_option("travel")
    page.get_by_role("button", name="Save category").click()
    expect(dialog.get_by_role("alert")).to_contain_text("could not confirm")
    page.get_by_label("Your category").select_option("")
    page.get_by_role("button", name="Save category").click()
    expect(dialog.locator("form").get_by_role("status")).to_have_text(
        "Willow Street Cafe is in Dining."
    )
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0)
    # The source had kept the first save. Undoing it must have reached the source.
    page.get_by_label("Category", exact=True).select_option("travel")
    summary(page, "Showing all 2 transactions.")


def test_keyboard_changes_what_counts_in_spending(page: Page) -> None:
    posted = page.get_by_role("region", name="Posted", exact=True)
    row = posted.get_by_role("row").filter(has_text="Cedar Market").first
    rows(row).focus()
    page.keyboard.press("Enter")
    dialog = page.get_by_role("dialog", name="Cedar Market")
    choice = dialog.get_by_role(
        "button", name=re.compile("Don’t count in spending|Count in spending")
    )
    status = dialog.get_by_role("status").last
    for _ in range(3):
        page.keyboard.press("Tab")
    expect(choice).to_be_focused()
    page.keyboard.press("Enter")
    expect(status).to_have_text("No longer in spending.")
    expect(choice).to_have_text("Count in spending")
    expect(choice).to_be_focused()
    page.keyboard.press("Escape")
    expect(row).to_contain_text("Not in spending, your choice")
    summary(page, FIRST_PAGE + ONE_MOVE)

    # The choice is the source's own answer, not only what the page remembers.
    page.get_by_role("searchbox", name="Search").fill("cedar")
    summary(page, "Showing all 5 transactions.")
    marked = page.get_by_role("row").filter(has_text="Not in spending, your choice")
    expect(marked).to_have_count(1)
    rows(marked).click()
    choice.click()
    expect(status).to_have_text("Counted in spending again.")
    page.keyboard.press("Escape")
    expect(marked).to_have_count(0)
    summary(page, "Showing all 5 transactions.")


def test_undo_explains_why_a_transfer_still_does_not_count(page: Page) -> None:
    rows(page).filter(has_text="Transfer to Birch").first.click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_role("button", name="Don’t count in spending").click()
    expect(dialog).to_contain_text(
        "You chose not to count this transaction in spending"
    )
    dialog.get_by_role("button", name="Count in spending").click()
    expect(dialog.get_by_role("status").last).to_contain_text(
        "still does not count in spending"
    )
    expect(dialog).to_contain_text("Moved between your own accounts")


def test_a_failed_choice_is_reported_after_closing(page: Page) -> None:
    scenario(page, "Counting choice fails once")
    summary(page, FIRST_PAGE + ONE_MOVE)
    rows(page).first.click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_role("button", name="Don’t count in spending").click()
    expect(dialog.get_by_role("alert")).to_contain_text("not saved")
    page.keyboard.press("Escape")
    alert = page.get_by_role("alert").filter(has_text="Your spending choice for")
    expect(alert).to_contain_text("Willow Street Cafe (Dec 23, 2026, ")
    alert.get_by_role("button", name="Review").click()
    dialog.get_by_role("button", name="Don’t count in spending").click()
    expect(dialog.get_by_role("status").last).to_have_text("No longer in spending.")
    page.keyboard.press("Escape")
    expect(alert).to_have_count(0)


def test_a_lost_response_is_settled_by_the_reloaded_list(page: Page) -> None:
    scenario(page, "Counting choice loses its response once")
    summary(page, FIRST_PAGE + ONE_MOVE)
    rows(page).first.click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_role("button", name="Don’t count in spending").click()
    expect(dialog.get_by_role("alert")).to_contain_text("could not confirm")
    page.keyboard.press("Escape")
    alert = page.get_by_role("alert").filter(has_text="Your spending choice for")
    expect(alert).to_have_count(1)

    # The source did save it. Asking to try again would now bring it back.
    page.get_by_role("searchbox", name="Search").fill("willow")
    row = page.get_by_role("row").filter(has_text="Not in spending, your choice")
    expect(row).to_have_count(1)
    expect(alert).to_have_count(0)
    rows(row).click()
    expect(dialog.get_by_role("button", name="Count in spending")).to_be_visible()
    expect(dialog.get_by_role("alert")).to_have_count(0)
    page.keyboard.press("Escape")

    # It stays settled when the row leaves the list.
    page.get_by_role("searchbox", name="Search").fill("cedar")
    summary(page, "Showing all 5 transactions.")
    expect(alert).to_have_count(0)


def test_review_keeps_a_change_saved_after_the_failed_one(page: Page) -> None:
    scenario(page, "Counting choice fails once")
    summary(page, FIRST_PAGE + ONE_MOVE)
    rows(page).first.click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_role("button", name="Don’t count in spending").click()
    expect(dialog.get_by_role("alert")).to_be_visible()
    page.get_by_label("Your category").select_option("travel")
    page.get_by_role("button", name="Save category").click()
    expect(dialog.locator("form").get_by_role("status")).to_have_text(
        "Willow Street Cafe moved to Travel."
    )
    page.keyboard.press("Escape")
    page.get_by_role("searchbox", name="Search").fill("cedar")
    summary(page, "Showing all 5 transactions.")
    page.get_by_role("button", name="Review").click()
    expect(page.get_by_label("Your category")).to_have_value("travel")


def test_a_new_choice_is_not_described_as_saved(page: Page) -> None:
    rows(page).first.click()
    status = page.locator("dialog form").get_by_role("status")
    page.get_by_label("Your category").select_option("travel")
    page.get_by_role("button", name="Save category").click()
    expect(status).to_have_text("Willow Street Cafe moved to Travel.")
    page.get_by_label("Your category").select_option("housing")
    expect(status).to_have_text("")


def test_only_a_press_on_the_backdrop_closes_the_dialog(page: Page) -> None:
    rows(page).first.click()
    dialog = page.get_by_role("dialog")
    heading = dialog.get_by_role("heading", level=2).bounding_box()
    assert heading is not None
    page.mouse.move(heading["x"] + 20, heading["y"] + 10)
    page.mouse.down()
    page.mouse.move(100, heading["y"] + 10, steps=5)
    page.mouse.up()
    page.wait_for_timeout(200)
    expect(dialog).to_be_visible()
    page.mouse.move(100, heading["y"] + 10)
    page.mouse.down()
    page.mouse.move(heading["x"] + 20, heading["y"] + 10, steps=5)
    page.mouse.up()
    page.wait_for_timeout(200)
    expect(dialog).to_be_visible()
    page.mouse.click(100, 300)
    expect(dialog).to_have_count(0)


def test_closing_after_the_list_was_replaced_focuses_the_results(page: Page) -> None:
    page.get_by_role("searchbox", name="Search").fill("cedar")
    rows(page).first.click()
    summary_text = page.locator("p[role=status]").filter(has_text="Showing")
    expect(summary_text).to_have_text("Showing all 5 transactions.")
    page.keyboard.press("Escape")
    expect(page.get_by_role("dialog")).to_have_count(0)
    expect(page.get_by_role("heading", name="Results")).to_be_focused()


def test_typing_a_date_slowly_reports_no_false_problem(page: Page) -> None:
    page.get_by_label("From").fill("2026-12-01")
    summary(page, FIRST_PAGE + ONE_MOVE)
    page.get_by_label("To", exact=True).focus()
    problem = page.get_by_text("The start date is after the end date")
    for key in "12142026":
        page.keyboard.type(key)
        page.wait_for_timeout(400)
        expect(problem).to_have_count(0)
        expect(rows(page).first).to_be_visible()
    summary(page, FIRST_PAGE)
    expect(page.get_by_label("To", exact=True)).to_have_value("2026-12-14")
    expect(page.get_by_text("Finish the date")).to_have_count(0)


def test_typing_a_date_at_normal_speed_shows_no_message(page: Page) -> None:
    page.get_by_label("From").focus()
    for key in "12142026":
        page.keyboard.type(key)
        page.wait_for_timeout(150)
        expect(page.get_by_text("Finish the date")).to_have_count(0, timeout=1)
    expect(page.get_by_label("From")).to_have_value("2026-12-14")


def has_partial_date(field: Locator) -> bool:
    return bool(field.evaluate("(input) => input.validity.badInput"))


def test_a_partly_typed_date_is_explained_and_cleared(page: Page) -> None:
    to = page.get_by_label("To", exact=True)
    problem = page.get_by_text("Finish the date, including the full year.")
    to.focus()
    page.keyboard.type("1214")
    page.get_by_role("searchbox", name="Search").fill("cedar")
    expect(problem).to_be_visible()
    expect(to).to_have_attribute("aria-invalid", "true")
    expect(page.get_by_label("From")).to_have_attribute("aria-invalid", "false")
    assert has_partial_date(to)
    summary(page, "Showing all 5 transactions.")

    page.get_by_role("button", name="Clear filters").click()
    expect(problem).to_have_count(0)
    assert not has_partial_date(to)
    summary(page, FIRST_PAGE + ONE_MOVE)


def test_deleting_part_of_a_date_keeps_the_previous_results(page: Page) -> None:
    start = page.get_by_label("From")
    start.fill("2026-12-20")
    summary(page, "Showing all 6 transactions." + ONE_MOVE)
    start.focus()
    page.keyboard.press("Delete")
    expect(page.get_by_text("Finish the date")).to_be_visible()
    assert has_partial_date(start)
    summary(page, "Showing all 6 transactions." + ONE_MOVE)
    page.keyboard.type("12")
    expect(page.get_by_text("Finish the date")).to_have_count(0)
    expect(start).to_have_value("2026-12-20")


def test_erasing_a_date_part_by_part_removes_the_filter(page: Page) -> None:
    start = page.get_by_label("From")
    start.fill("2026-12-20")
    summary(page, "Showing all 6 transactions." + ONE_MOVE)
    start.focus()
    for key in ("Delete", "Tab", "Delete", "Tab", "Delete"):
        page.keyboard.press(key)
    expect(start).to_be_focused()
    summary(page, FIRST_PAGE + ONE_MOVE)
    expect(page.get_by_text("Finish the date")).to_have_count(0)


def test_a_partly_typed_date_does_not_swallow_the_next_click(page: Page) -> None:
    page.get_by_label("To", exact=True).focus()
    page.keyboard.type("1214")
    expect(page.get_by_text("Finish the date")).to_be_visible()
    rows(page).first.click(delay=80)
    expect(page.get_by_role("dialog")).to_be_visible()


def test_going_back_does_not_restore_a_date_that_is_not_applied(page: Page) -> None:
    page.get_by_label("From").fill("2026-12-20")
    summary(page, "Showing all 6 transactions." + ONE_MOVE)
    page.goto(page.url.replace("transactions", "charts"))
    page.go_back()
    summary(page, FIRST_PAGE + ONE_MOVE)
    expect(page.get_by_label("From")).to_have_value("")


def test_loading_empty_partial_and_failed_states(page: Page) -> None:
    scenario(page, "Still loading")
    summary(page, "Loading transactions…")

    scenario(page, "Nothing recorded")
    expect(page.get_by_role("heading", name="No transactions yet")).to_be_visible()

    scenario(page, "Some could not be saved")
    expect(page.get_by_text("Some transactions may be missing")).to_be_visible()
    expect(page.get_by_text("2 bank transactions could not be saved")).to_be_visible()

    scenario(page, "First load fails once")
    expect(page.get_by_role("alert").first).to_contain_text("could not be loaded")
    page.get_by_role("button", name="Try again").click()
    expect(page.get_by_role("heading", name="Results")).to_be_focused()
    summary(page, FIRST_PAGE + ONE_MOVE)

    scenario(page, "Load more fails once")
    summary(page, FIRST_PAGE + ONE_MOVE)
    page.get_by_role("button", name="Load more").click()
    expect(page.get_by_text("The ones above are unchanged")).to_be_visible()
    expect(rows(page)).to_have_count(9)
    page.get_by_role("button", name="Try loading more again").click()
    summary(page, "Showing 20 transactions. More are available." + TWO_MOVES)


def test_load_more_keeps_keyboard_focus(page: Page) -> None:
    more = page.get_by_role("button", name=re.compile("[Ll]oad"))
    more.focus()
    page.keyboard.press("Enter")
    summary(page, "Showing 20 transactions. More are available." + TWO_MOVES)
    expect(more).to_be_focused()
    page.keyboard.press("Enter")
    summary(page, "Showing all 30 transactions." + TWO_MOVES)
    expect(rows(page).nth(18)).to_be_focused()


def test_mobile_layout_filters_and_focus_order(page: Page) -> None:
    page.set_viewport_size(MOBILE)
    move = page.get_by_role("row").filter(has_text="Transfer to Birch")
    expect(
        move.get_by_text(
            "Pinecrest Household Checking to Birch Rainy Day Savings", exact=True
        ).first
    ).to_be_visible()
    expect(move.get_by_role("button")).to_have_accessible_description(
        re.compile(
            r"Moved \$300.00.*Pinecrest Household Checking to Birch Rainy Day Savings"
        )
    )
    toggle = page.get_by_role("button", name=re.compile("^Filters"))
    toggle.click()
    expect(page.get_by_label("Account")).to_be_hidden()
    expect(page.get_by_label("Status")).to_be_hidden()

    page.get_by_role("searchbox", name="Search").focus()
    page.keyboard.press("Tab")
    expect(toggle).to_be_focused()
    page.keyboard.press("Tab")
    icon = page.get_by_role("button", name="Change category").first
    expect(icon).to_be_focused()
    page.keyboard.press("Tab")
    expect(rows(page).first).to_be_focused()

    toggle.press("Enter")
    page.keyboard.press("Tab")
    expect(page.get_by_label("Account")).to_be_focused()
    page.get_by_label("Status").select_option("posted")
    toggle.click()
    expect(toggle).to_have_text("Filters 1")
    expect(toggle).to_have_accessible_description("Posted")
    summary(page, FIRST_PAGE + TWO_MOVES)

    page.get_by_role("button", name="Clear filters").click()
    load_everything(page)
    long_name = rows(page).filter(has_text="Neighborhood Cooperative")
    expect(long_name).to_be_visible()
    refund = page.get_by_role("row").filter(has_text="Fernhill Books refund")
    expect(refund).to_contain_text("Money in +$20.00")
    expect(refund.locator(".lucide-shopping-bag:visible")).to_be_visible()
    expect(page.locator(".lucide-heart-pulse:visible")).to_be_visible()
    assert long_name.evaluate("el => el.scrollWidth <= el.clientWidth")
    long_name.evaluate("el => el.scrollIntoView({block:'center'})")
    position = page.evaluate("scrollY")
    assert position > 0
    long_name.press("Enter")
    expect(page.get_by_role("dialog")).to_be_visible()
    page.keyboard.press("Escape")
    expect(long_name).to_be_focused()
    assert page.evaluate("scrollY") == position
    long_name.click()
    expect(page.get_by_role("dialog")).to_be_visible()
    for width in (320, 360, 390, 768, 1440):
        page.set_viewport_size({"width": width, "height": 800})
        overflow = page.evaluate(
            "() => [document.documentElement, document.querySelector('dialog')]"
            ".map((el) => el.scrollWidth - el.clientWidth)"
        )
        assert overflow == [0, 0], f"{width}px: {overflow}"


@pytest.mark.parametrize("width", [1280, 360])
def test_a_category_from_the_list_can_be_undone(page: Page, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 780})
    first = rows(page).first
    row = page.get_by_role("row").filter(has_text="Willow Street Cafe").first
    change = row.get_by_role("button", name="Change category")
    undo = page.get_by_role("button", name="Undo", exact=True)
    dismiss = page.get_by_role("button", name="Dismiss", exact=True)
    news = page.get_by_role("status").filter(has_text="Willow Street Cafe")

    def move(category: str) -> None:
        change.press("Enter")
        choose(page, category)
        expect(page.get_by_role("dialog")).to_have_count(0)

    move("Travel")
    # It is announced once, stands below its row, and the focus stays on the row.
    expect(news).to_have_text("Willow Street Cafe moved to Travel.")
    expect(change).to_be_focused()
    above, below = first.bounding_box(), undo.bounding_box()
    assert above and below and 0 < below["y"] - above["y"] < 160
    assert below["height"] >= 44
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    undo.press("Enter")
    expect(row).to_contain_text("Dining")
    expect(news).to_have_text("Willow Street Cafe moved back to Dining.")
    expect(undo).to_have_count(0)
    expect(first).to_be_focused()

    # Without the message, the category can still be changed back as before.
    move("Travel")
    dismiss.press("Enter")
    expect(undo).to_have_count(0)
    expect(first).to_be_focused()
    expect(row).to_contain_text("Travel")
    move("Dining")
    expect(row).to_contain_text("Dining")

    # Other filters are something else. The message does not follow.
    expect(undo).to_have_count(1)
    page.get_by_role("searchbox", name="Search").fill("cedar")
    expect(undo).to_have_count(0)


def test_twice_the_text_size_keeps_names_and_undo_readable(page: Page) -> None:
    page.set_viewport_size({"width": 360, "height": 780})
    page.add_style_tag(content="html { font-size: 200% !important }")
    row = page.get_by_role("row").filter(has_text="Willow Street Cafe").first
    row.get_by_role("button", name="Change category").click()
    choose(page, "Travel")
    undo = page.get_by_role("button", name="Undo", exact=True)
    expect(undo).to_be_visible()
    name = rows(page).first.bounding_box()
    # The amount goes below instead of leaving the name one letter wide.
    assert name and name["width"] > 100
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_the_details_undo_a_category_too(page: Page) -> None:
    rows(page).first.click()
    form = page.locator("dialog form")
    category = page.get_by_label("Your category")
    before = category.input_value()
    category.select_option("travel")
    form.get_by_role("button", name="Save category").click()
    status = form.get_by_role("status")
    expect(status).to_have_text("Willow Street Cafe moved to Travel.")
    form.get_by_role("button", name="Undo").press("Enter")
    expect(status).to_have_text("Willow Street Cafe moved back to Dining.")
    expect(status).to_be_focused()
    expect(category).to_have_value(before)
    expect(form.get_by_role("button", name="Undo")).to_have_count(0)


def test_undo_is_there_when_the_row_left_the_list(page: Page) -> None:
    page.get_by_label("Category", exact=True).select_option("dining")
    row = page.get_by_role("row").filter(has_text="Willow Street Cafe").first
    row.get_by_role("button", name="Change category").click()
    choose(page, "Travel")
    left = page.get_by_text("no longer matches your category filter").last
    expect(left).to_be_visible()
    page.get_by_role("button", name="Undo", exact=True).click()
    expect(left).to_have_count(0)
    expect(row).to_be_visible()
