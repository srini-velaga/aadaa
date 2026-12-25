"""Playwright Chromium tests for the standalone RKI-38 charts preview.

Run against the built Next.js app (no backend or database required):
    .venv/bin/python -m pytest -q apps/web/app/preview/charts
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
from playwright.sync_api import Browser, Page, Route, expect, sync_playwright

WEB_DIR = Path(__file__).resolve().parents[3]
NEXT_BIN = WEB_DIR / "node_modules" / ".bin" / "next"


@pytest.fixture(scope="module")
def preview_url() -> Generator[str]:
    if not (WEB_DIR / ".next").exists():
        pytest.fail("apps/web/.next not found; run next build before browser tests")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = int(sock.getsockname()[1])
    blocked = ("POSTGRES_", "DEMO_DB_", "PRIVATE_DB_")
    server = subprocess.Popen(
        [str(NEXT_BIN), "start", "-H", "127.0.0.1", "-p", str(port)],
        cwd=WEB_DIR,
        env={k: v for k, v in os.environ.items() if not k.startswith(blocked)},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    url = f"http://127.0.0.1:{port}/preview/charts"
    try:
        for _ in range(80):
            try:
                urllib.request.urlopen(url, timeout=2).close()
                break
            except OSError:
                time.sleep(0.25)
        else:
            pytest.fail("preview server did not start")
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
def page(browser: Browser) -> Generator[Page]:
    errors: list[str] = []
    page = browser.new_page(viewport={"width": 360, "height": 800})
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    yield page
    page.close()
    assert errors == []


def _tooltip(page: Page, name: str) -> str:
    """Return the text of the visible tooltip inside one chart."""
    tip = page.get_by_role("slider", name=name).locator("strong").first.locator("../..")
    expect(tip).to_be_visible()
    return tip.inner_text()


@pytest.mark.parametrize("width", [320, 360, 1280])
def test_every_chart_fits_its_viewport(
    page: Page, preview_url: str, width: int
) -> None:
    page.set_viewport_size({"width": width, "height": 800})
    page.goto(preview_url)
    sliders = page.get_by_role("slider")
    expect(sliders).to_have_count(4)
    for slider in sliders.all():
        svg = slider.locator("svg")
        expect(svg).to_be_visible()
        drawn, card = svg.bounding_box(), slider.bounding_box()
        assert drawn and card
        assert drawn["width"] <= card["width"] + 1
    for summary in page.locator("summary").all():
        summary.click()
    expect(page.get_by_role("table")).to_have_count(4)
    assert page.locator("tbody th, tbody td").evaluate_all(
        """cells => cells.every(cell =>
            getComputedStyle(cell).fontVariantNumeric === 'tabular-nums')"""
    )
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_charts_redraw_when_the_viewport_narrows(page: Page, preview_url: str) -> None:
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(preview_url)
    svg = page.get_by_role("slider", name="Monthly cash flow chart").locator("svg")
    expect(svg).to_be_visible()
    page.set_viewport_size({"width": 360, "height": 800})
    expect(svg).to_have_attribute("width", re.compile(r"^2\d\d$"))


def test_arrow_keys_read_values_and_gaps(page: Page, preview_url: str) -> None:
    page.goto(preview_url)
    chart = page.get_by_role("slider", name="Monthly cash flow chart")
    expect(chart.locator("svg")).to_be_visible()
    page.keyboard.press("Tab")
    expect(chart).to_be_focused()
    expect(chart).to_have_attribute("aria-valuetext", re.compile("Jun 2026"))
    assert "$2,875.30" in _tooltip(page, "Monthly cash flow chart")

    page.keyboard.press("ArrowLeft")
    expect(chart).to_have_attribute(
        "aria-valuetext",
        "May 2026: Income $5,450.00, Spending $6,120.75, Net -$670.75, "
        "Coverage Complete",
    )
    page.keyboard.press("Home")
    for _ in range(2):
        page.keyboard.press("ArrowRight")
    expect(chart).to_have_attribute(
        "aria-valuetext",
        "Mar 2026: Income Unavailable, Spending Unavailable, Net Unavailable, "
        "Coverage No data",
    )
    tooltip = _tooltip(page, "Monthly cash flow chart")
    assert "Mar 2026" in tooltip and "Unavailable" in tooltip
    assert "$" not in tooltip

    page.keyboard.press("Escape")
    expect(chart.locator("strong").first).to_be_hidden()
    expect(chart).to_be_focused()


def test_ranked_rows_follow_the_down_arrow(page: Page, preview_url: str) -> None:
    page.goto(preview_url)
    chart = page.get_by_role("slider", name="Allocation chart")
    expect(chart.locator("svg")).to_be_visible()
    chart.focus()
    page.keyboard.press("End")
    expect(chart).to_have_attribute(
        "aria-valuetext",
        "Synthetic Private Note: Quantity 25, Value Unavailable, Share Unavailable",
    )
    assert "Synthetic Private Note" in _tooltip(page, "Allocation chart")
    page.keyboard.press("ArrowUp")
    assert "$3,000.00" in _tooltip(page, "Allocation chart")
    page.keyboard.press("ArrowDown")
    assert "Unavailable" in _tooltip(page, "Allocation chart")


def test_keyboard_opens_a_table_with_the_same_values(
    page: Page, preview_url: str
) -> None:
    page.goto(preview_url)
    chart = page.get_by_role("slider", name="Monthly cash flow chart")
    expect(chart.locator("svg")).to_be_visible()
    chart.focus()
    page.keyboard.press("Tab")
    page.keyboard.press("Enter")
    table = page.get_by_role("table", name=re.compile("Monthly cash flow"))
    rows = table.locator("tbody tr")
    expect(rows).to_have_count(6)
    chart.focus()
    page.keyboard.press("Home")
    for row in rows.all():
        spoken = chart.get_attribute("aria-valuetext") or ""
        for cell in row.locator("th, td").all_inner_texts():
            assert cell in spoken
        page.keyboard.press("ArrowRight")


def test_table_survives_a_failed_chart_download(page: Page, preview_url: str) -> None:
    def block_echarts(route: Route) -> None:
        response = route.fetch()
        if "zrender" in response.text():
            route.abort()
        else:
            route.fulfill(response=response)

    page.route("**/*.js", block_echarts)
    page.goto(preview_url)
    expect(page.get_by_text("The chart could not be drawn.")).to_have_count(4)
    expect(page.get_by_role("table")).to_have_count(4)
    expect(page.get_by_role("slider")).to_have_count(0)


def test_new_data_retries_a_failed_chart_download(page: Page, preview_url: str) -> None:
    blocked = True

    def block_echarts(route: Route) -> None:
        response = route.fetch()
        if blocked and "zrender" in response.text():
            route.abort()
        else:
            route.fulfill(response=response)

    page.route("**/*.js", block_echarts)
    page.goto(preview_url)
    page.get_by_role("radio", name="ready").check()
    expect(page.get_by_text("The chart could not be drawn.")).to_have_count(5)
    blocked = False
    page.get_by_role("radio", name="loading").check()
    page.get_by_role("radio", name="ready").check()
    chart = page.get_by_role("slider", name="Switchable cash flow chart")
    expect(chart.locator("svg")).to_be_visible()


@pytest.mark.parametrize("width", [320, 360])
@pytest.mark.parametrize("name", ["Long fund names chart", "Long amounts chart"])
def test_long_text_never_hides_the_tooltip_or_widens_the_page(
    page: Page, preview_url: str, name: str, width: int
) -> None:
    page.set_viewport_size({"width": width, "height": 800})
    page.goto(preview_url)
    chart = page.get_by_role("slider", name=name)
    expect(chart.locator("svg")).to_be_visible()
    chart.focus()
    for key in ("Home", "End"):
        page.keyboard.press(key)
        spoken = chart.get_attribute("aria-valuetext") or ""
        assert spoken.split(":")[0] in _tooltip(page, name)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_page_keys_move_the_same_way_as_arrows(page: Page, preview_url: str) -> None:
    page.goto(preview_url)
    chart = page.get_by_role("slider", name="Monthly cash flow chart")
    expect(chart.locator("svg")).to_be_visible()
    chart.focus()
    for key, position in (("Home", "1"), ("ArrowUp", "2"), ("PageUp", "6")):
        page.keyboard.press(key)
        expect(chart).to_have_attribute("aria-valuenow", position)
    page.keyboard.press("PageDown")
    expect(chart).to_have_attribute("aria-valuenow", "1")


def test_tables_work_without_javascript(browser: Browser, preview_url: str) -> None:
    context = browser.new_context(java_script_enabled=False)
    page = context.new_page()
    page.goto(preview_url)
    page.get_by_text("View monthly cash flow as a table").click()
    expect(page.get_by_role("cell", name="$6,120.75")).to_be_visible()
    context.close()
