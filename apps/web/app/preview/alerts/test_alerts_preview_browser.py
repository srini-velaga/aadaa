"""Exercise the built Alerts preview with synthetic data and no backend."""

from collections.abc import Iterator

import pytest
from playwright.sync_api import Browser, Locator, Page, expect, sync_playwright

from tests.finance.postgres import web_server


@pytest.fixture(scope="module")
def preview_url() -> Iterator[str]:
    with web_server("http://127.0.0.1:1") as url:
        yield url + "/preview/alerts"


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        chromium = playwright.chromium.launch()
        yield chromium
        chromium.close()


@pytest.fixture
def page(browser: Browser) -> Iterator[Page]:
    tab = browser.new_page()
    problems: list[str] = []
    tab.on("pageerror", lambda error: problems.append(str(error)))
    yield tab
    tab.close()
    assert not problems


def button(scope: Page | Locator, name: str) -> Locator:
    return scope.get_by_role("button", name=name, exact=True)


def visit(page: Page, url: str, name: str) -> Locator:
    page.goto(f"{url}?fixture={name}", wait_until="networkidle")
    return page.get_by_role("region", name="Alerts")


def fits(page: Page) -> None:
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("width", [360, 1280])
def test_decisions(page: Page, preview_url: str, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 800})
    tile = visit(page, preview_url, "all")
    strip = page.get_by_role("region", name="Outstanding actions")
    links = strip.get_by_role("link")
    expect(links).to_have_count(2)
    expect(links.first).to_have_attribute("href", "/overview#accounts")
    expect(links.last).to_have_attribute("href", "/transactions#review")
    expect(links.last).to_contain_text("2 items need review")
    expect(tile).to_be_hidden()
    page.get_by_text("View all alerts").press("Enter")
    bank = tile.get_by_role("link", name="Chase needs a new sign-in")
    bank.focus()
    page.keyboard.press("Tab")
    cross = button(tile, "Mark as read").first
    expect(cross).to_be_focused()
    assert cross.evaluate("e => e.offsetHeight >= 44 && e.offsetWidth >= 44")
    page.keyboard.press("Enter")
    expect(button(tile, "Read")).to_be_focused()
    expect(links.first).to_contain_text("Reconnect Chase")
    expect(
        tile.get_by_role("link", name="Dining is $80 above usual")
    ).to_have_attribute("href", "/trends#cash-flow")
    button(tile, "Restore alerts").press("Enter")
    expect(button(tile, "Mark as read")).to_have_count(4)
    fits(page)


@pytest.mark.parametrize("width", [360, 1280])
def test_empty_read_long_and_failed(page: Page, preview_url: str, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 800})
    page.goto(f"{preview_url}?fixture=loading", wait_until="commit")
    expect(page.get_by_text("Loading alerts…")).to_be_visible()
    tile = visit(page, preview_url, "none")
    expect(page.get_by_text("View all alerts")).to_have_count(0)
    expect(page.get_by_role("region", name="Outstanding actions")).to_have_count(0)
    for name in ("read", "long", "unknown", "fail-load"):
        visit(page, preview_url, name)
        if name == "fail-load":
            button(page, "Try again: Alerts").click()
        page.get_by_text("View all alerts").click()
        if name == "long":
            expect(tile).to_contain_text("financial institution needs a new sign-in")
        elif name == "read":
            expect(button(tile, "Read")).to_have_count(4)
            expect(page.get_by_role("link", name="Reconnect Chase Fix")).to_be_visible()
        elif name == "unknown":
            expect(tile.get_by_role("link")).to_have_count(1)
        else:
            expect(tile).to_contain_text("Chase")
        fits(page)


@pytest.mark.parametrize(
    "fixture,name", [("fail-save", "Mark as read"), ("fail-reset", "Restore alerts")]
)
def test_write_failure(page: Page, preview_url: str, fixture: str, name: str) -> None:
    page.emulate_media(reduced_motion="reduce")
    tile = visit(page, preview_url, fixture)
    page.get_by_text("View all alerts").click()
    button(tile, name).press("Enter")
    expect(tile).to_have_attribute("aria-busy", "true")
    expect(tile.get_by_role("alert")).to_contain_text("Could not be saved")
    expect(button(tile, name)).to_be_enabled()


def test_slow_read(page: Page, preview_url: str) -> None:
    tile = visit(page, preview_url, "slow")
    page.get_by_text("View all alerts").click()
    cross = button(tile, "Mark as read")
    cross.first.press("Enter")
    expect(cross.last).to_be_disabled()
    expect(button(tile, "Read")).to_have_count(1)
    expect(cross).to_have_count(2)
    button(tile, "Restore alerts").click()
    expect(cross).to_have_count(3)
