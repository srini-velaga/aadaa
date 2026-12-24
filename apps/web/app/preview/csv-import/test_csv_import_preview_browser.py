"""Chromium acceptance tests for the standalone RKI-53 csv-import preview.

Run against the built Next.js app (no backend or database required):
    .venv/bin/python -m pytest -q \
        apps/web/app/preview/csv-import/test_csv_import_preview_browser.py
"""

from __future__ import annotations

import os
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
    url = f"http://127.0.0.1:{port}/preview/csv-import"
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
    origin = preview_url.removesuffix("/preview/csv-import")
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
            problems.append(request.url)
            if not request.url.startswith(origin + "/")
            or request.resource_type in ("xhr", "fetch")
            else None
        ),
    )
    tab.goto(preview_url, wait_until="networkidle")
    expect(tab.locator('input[type="file"]')).to_have_count(0)
    yield tab
    context.close()
    assert problems == []


def button(page: Page, name: str) -> Locator:
    return page.get_by_role("button", name=name, exact=True)


def step(page: Page, name: str) -> None:
    heading = page.get_by_role("heading", name=name, exact=True)
    expect(heading).to_be_focused()
    expect(heading).to_have_attribute("aria-live", "polite")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def choose(page: Page, file: str = "December.csv") -> None:
    page.get_by_label("Synthetic file", exact=True).select_option(file)
    expect(button(page, "Continue")).to_be_disabled()
    page.get_by_label("Manual account", exact=True).select_option("Pine Checking")
    button(page, "Continue").click()
    step(page, "Map columns")


DIRECTION = "Amounts without a minus sign mean"


def map_columns(
    page: Page, date_format: str = "YYYY-MM-DD", direction: str = "Money in"
) -> None:
    for field, column in zip(
        ("Date", "Amount", "Merchant"), ("Posted", "Value", "Payee"), strict=True
    ):
        page.get_by_label(field, exact=True).select_option(column)
    page.get_by_label("Date format", exact=True).select_option(date_format)
    page.get_by_label(DIRECTION, exact=True).select_option(direction)
    button(page, "Continue").click()
    step(page, "Review rows")


def decide(page: Page) -> None:
    page.get_by_label("Skip line 3", exact=True).check()
    page.get_by_label("Import anyway", exact=True).check()


def test_keyboard_import_and_undo_one_batch_on_mobile(page: Page) -> None:
    page.set_viewport_size(MOBILE)
    press = page.keyboard.press
    page.get_by_label("Synthetic file", exact=True).focus()
    for key in ("d", "Tab", "p", "Tab", "Enter"):
        press(key)
    step(page, "Map columns")
    for prefix in ("po", "va", "pa", "y", "m"):
        press("Tab")
        page.keyboard.type(prefix)
    press("Tab")
    expect(button(page, "Back")).to_be_focused()
    press("Tab")
    press("Enter")
    step(page, "Review rows")
    rejected = page.get_by_role("listitem").filter(has_text="Line 3")
    expect(rejected).to_contain_text("Invalid amount.")
    group = page.get_by_role("group", name="Possible duplicate on line 4")
    expect(
        page.get_by_text("Willow Street Coffee · 2025-12-03 · -6.75 USD", exact=True)
    ).to_be_visible()
    expect(group).to_contain_text(
        "Existing transaction · Willow Cafe · 2025-12-03 · -6.75 USD"
    )
    expect(group.locator(":checked")).to_have_count(0)
    press("Tab")
    expect(page.get_by_label("Skip line 3", exact=True)).to_be_focused()
    press("Space")
    expect(button(page, "Continue")).to_be_disabled()
    press("Tab")
    expect(page.get_by_label("Import anyway", exact=True)).to_be_focused()
    press("Space")
    press("Tab")
    press("Tab")
    press("Enter")
    step(page, "Confirm import")
    expect(page.get_by_text("Rows to add: 2 · Rows to skip: 1")).to_be_visible()
    press("Tab")
    press("Tab")
    press("Enter")
    step(page, "Import complete")
    history = page.get_by_role("region", name="Import history")
    expect(history.get_by_role("listitem")).to_have_count(2)
    undo = button(page, "Undo batch 2 from December.csv")
    undo.focus()
    press("Enter")
    dialog = page.get_by_role("dialog", name="Undo this import?")
    expect(dialog).to_contain_text(
        "Batch 2 · December.csv · Pine Checking · 2026-01-05 · 2 rows"
    )
    assert dialog.evaluate("el => el.scrollWidth <= el.clientWidth")
    expect(button(page, "Cancel")).to_be_focused()
    press("Escape")
    expect(undo).to_be_focused()
    press("Enter")
    expect(button(page, "Cancel")).to_be_focused()
    press("Tab")
    press("Enter")
    expect(dialog).to_be_hidden()
    expect(history.get_by_role("heading")).to_be_focused()
    expect(history.get_by_role("listitem")).to_have_count(1)
    expect(history).to_contain_text(
        "Batch 1 · November.csv · Pine Checking · 2025-12-01 · 1 row"
    )


def test_mapping_errors_and_explicit_skips(page: Page) -> None:
    choose(page)
    amount = page.get_by_label("Amount", exact=True)
    date = page.get_by_label("Date", exact=True)
    proceed = button(page, "Continue")
    expect(page.locator('select[aria-invalid="true"]')).to_have_count(0)
    expect(amount).to_have_accessible_description("")
    proceed.click()
    expect(date).to_be_focused()
    expect(page.locator('select[aria-invalid="true"]')).to_have_count(5)
    expect(amount).to_have_accessible_description("Choose a column.")
    date.select_option("Posted")
    amount.select_option("Posted")
    page.get_by_label("Merchant", exact=True).select_option("Payee")
    expect(amount).to_have_accessible_description(
        "Use a different column for each field."
    )
    proceed.click()
    expect(date).to_be_focused()
    amount.select_option("Value")
    expect(amount).to_have_accessible_description("")
    date_format = page.get_by_label("Date format", exact=True)
    direction = page.get_by_label(DIRECTION, exact=True)
    expect(date_format).to_have_accessible_description("Choose a date format.")
    expect(direction).to_have_accessible_description("Choose money in or money out.")
    proceed.click()
    expect(date_format).to_be_focused()
    date_format.select_option("YYYY-MM-DD")
    proceed.click()
    expect(direction).to_be_focused()
    direction.select_option("Money in")
    button(page, "Continue").click()
    page.get_by_label("Skip", exact=True).check()
    expect(button(page, "Continue")).to_be_disabled()
    page.get_by_label("Skip line 3", exact=True).check()
    button(page, "Continue").click()
    expect(page.get_by_text("Rows to add: 1 · Rows to skip: 2")).to_be_visible()


@pytest.mark.parametrize(
    "change", ["file", "account", "mapping", "format", "direction"]
)
def test_back_preserves_choices_until_a_change(page: Page, change: str) -> None:
    choose(page)
    map_columns(page)
    decide(page)
    button(page, "Continue").click()
    button(page, "Back").click()
    step(page, "Review rows")
    expect(page.get_by_label("Import anyway", exact=True)).to_be_checked()
    expect(page.get_by_label("Skip line 3", exact=True)).to_be_checked()
    button(page, "Back").click()
    step(page, "Map columns")
    expect(page.get_by_label("Date", exact=True)).to_have_value("Posted")
    if change == "format":
        page.get_by_label("Date format", exact=True).select_option("MM/DD/YY")
    elif change == "direction":
        page.get_by_label(DIRECTION, exact=True).select_option("Money out")
    elif change == "mapping":
        page.get_by_label("Date", exact=True).select_option("Value")
    else:
        button(page, "Back").click()
        step(page, "Choose a file and account")
        if change == "file":
            field = page.get_by_label("Synthetic file", exact=True)
            field.select_option("January.csv")
            field.select_option("December.csv")
        else:
            field = page.get_by_label("Manual account", exact=True)
            field.select_option("Birch Savings")
            field.select_option("Pine Checking")
    expect(page.get_by_text("Row decisions cleared.", exact=False)).to_be_visible()
    if change in ("file", "account"):
        button(page, "Continue").click()
    map_columns(page)
    expect(page.locator("input:checked")).to_have_count(0)
    expect(button(page, "Continue")).to_be_disabled()


def test_loading_empty_and_retry_once(page: Page) -> None:
    scenario = page.get_by_role("combobox", name="Preview scenario", exact=True)
    scenario.select_option("Still loading")
    expect(page.get_by_role("status")).to_have_text("Loading manual accounts…")
    scenario.select_option("No manual accounts")
    expect(page.get_by_role("status")).to_contain_text("No manual accounts yet")
    scenario.select_option("Ready")
    choose(page, "Headers only.csv")
    map_columns(page)
    expect(page.get_by_text("No rows to import.", exact=False)).to_be_visible()
    expect(button(page, "Continue")).to_be_disabled()
    scenario.select_option("Import fails once")
    choose(page)
    map_columns(page)
    decide(page)
    button(page, "Continue").click()
    button(page, "Confirm import").click()
    expect(
        page.get_by_role("alert").filter(has_text="No rows were added")
    ).to_be_visible()
    history = page.get_by_role("region", name="Import history")
    expect(history.get_by_role("listitem")).to_have_count(1)
    button(page, "Try again").evaluate("el => { el.click(); el.click(); }")
    step(page, "Import complete")
    expect(history.get_by_role("listitem")).to_have_count(2)
    expect(history).to_contain_text("Batch 2 · December.csv")


def test_us_purchases_and_repeated_line(page: Page) -> None:
    choose(page, "January.csv")
    map_columns(page, "MM/DD/YYYY", "Money out")
    expect(
        page.get_by_text("Oak Studio · 2026-01-02 · -12.40 USD", exact=True)
    ).to_be_visible()
    expect(
        page.get_by_text("Oak Studio · 2026-01-03 · +5.00 USD", exact=True)
    ).to_be_visible()
    group = page.get_by_role("group", name="Possible duplicate on line 3")
    expect(group).to_contain_text("Matches line 2 in this file.")
    expect(button(page, "Continue")).to_be_disabled()
    group.get_by_label("Import anyway", exact=True).check()
    button(page, "Continue").click()
    expect(page.get_by_text("Rows to add: 3 · Rows to skip: 0")).to_be_visible()
    button(page, "Confirm import").click()
    step(page, "Import complete")
    expect(page.get_by_role("region", name="Import history")).to_contain_text(
        "January.csv · Pine Checking · 2026-01-05 · 3 rows"
    )


def test_undo_during_review_requires_a_new_decision(page: Page) -> None:
    choose(page)
    map_columns(page)
    decide(page)
    button(page, "Continue").click()
    button(page, "Confirm import").click()
    button(page, "Import another file").click()
    step(page, "Choose a file and account")
    choose(page)
    map_columns(page)
    page.get_by_role("group", name="Possible duplicate on line 2").get_by_label(
        "Skip", exact=True
    ).check()
    page.get_by_label("Skip line 3", exact=True).check()
    page.get_by_role("group", name="Possible duplicate on line 4").get_by_label(
        "Import anyway", exact=True
    ).check()
    expect(button(page, "Continue")).to_be_enabled()
    button(page, "Undo batch 2 from December.csv").click()
    button(page, "Undo import").click()
    expect(
        page.get_by_text("Decisions for affected rows were cleared.", exact=False)
    ).to_be_visible()
    changed = page.get_by_role("group", name="Match removed from line 2")
    expect(changed.locator(":checked")).to_have_count(0)
    expect(button(page, "Continue")).to_be_disabled()
    changed.get_by_label("Skip", exact=True).check()
    button(page, "Continue").click()
    expect(page.get_by_text("Rows to add: 1 · Rows to skip: 2")).to_be_visible()
