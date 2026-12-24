"""Chromium checks for the standalone synthetic investments preview."""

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
    url = f"http://127.0.0.1:{port}/preview/investments"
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
    origin = preview_url.removesuffix("/preview/investments")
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
    yield tab
    context.close()
    assert problems == []


def test_keyboard_allocation_and_scenarios(page: Page) -> None:
    expect(page.get_by_role("main")).to_have_count(1)
    expect(page.get_by_role("banner").get_by_alt_text("aadaa")).to_be_visible()
    scenario = page.get_by_label("Preview scenario")
    scenario.focus()
    page.keyboard.press("Tab")
    chart = page.get_by_role("slider", name="Allocation chart")
    expect(chart).to_be_focused()
    page.keyboard.press("ArrowDown")
    expect(chart).to_have_attribute("aria-valuenow", "2")
    page.keyboard.press("Tab")
    page.keyboard.press("Enter")
    expect(page.get_by_role("table")).to_be_visible()
    scenario.focus()
    page.keyboard.press("s")
    expect(page.get_by_text("Loading investments…")).to_be_visible()
    expect(scenario).to_be_focused()
    scenario.select_option(label="Nothing recorded")
    expect(page.get_by_text("No holdings yet")).to_be_visible()
    scenario.select_option(label="Load failed")
    alert = page.get_by_role("alert").filter(
        has_text="Investments could not be loaded."
    )
    expect(alert).to_be_visible()


def test_mobile_partial_and_unknown_values(page: Page) -> None:
    page.set_viewport_size(MOBILE)
    expect(page.get_by_text("Valued holdings cover 80.0%", exact=False)).to_be_visible()
    rows = page.get_by_role("listitem")
    expect(rows.filter(has_text="Institutional Class")).to_be_visible()
    note = rows.filter(has_text="Cedar Bond")
    expect(note).to_contain_text("Unpriced")
    expect(note.get_by_text("Unavailable", exact=True)).to_have_count(3)
    expect(page.get_by_text("Price as of")).to_have_count(0)
    expect(rows.filter(has_text="Sold Fund")).to_have_count(0)
    page.get_by_text("View allocation as a table").click()
    expect(page.get_by_role("table")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth") <= 360
    scenario = page.get_by_label("Preview scenario")
    scenario.select_option(label="Negative cash")
    expect(rows.filter(has_text="Cash")).to_contain_text("-$100.00")
    scenario.select_option(label="Unknown account value")
    expect(page.get_by_text("cover is unknown", exact=False)).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth") <= 360
