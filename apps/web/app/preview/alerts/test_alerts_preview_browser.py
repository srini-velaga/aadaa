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
def test_stack(page: Page, preview_url: str, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 800})
    tile = visit(page, preview_url, "all")
    height = tile.evaluate("e => e.offsetHeight")
    bank = tile.get_by_role("link", name="Chase needs a new sign-in")
    expect(bank).to_have_attribute("href", "/accounts")
    cross = button(tile, "Mark as read")
    assert cross.evaluate("e => e.offsetHeight >= 44 && e.offsetWidth >= 44")
    fits(page)
    bank.focus()
    page.keyboard.press("Tab")
    expect(cross).to_be_focused()
    page.keyboard.press("Enter")
    page.keyboard.press("Enter")
    dining = button(tile, "Dining is $80 above usual")
    expect(dining).to_be_visible()
    expect(cross).to_be_focused()
    page.keyboard.press("Shift+Tab")
    page.keyboard.press("Enter")
    view = page.get_by_role("dialog", name="Cash flow")
    expect(button(view, "Compare")).to_have_attribute("aria-pressed", "true")
    expect(view.get_by_role("region", name="Dining")).to_contain_text("Usual")
    if width == 360:
        expect(button(view, "Back")).to_be_focused()
    fits(page)
    assert view.evaluate("e => e.scrollWidth <= e.clientWidth")
    page.go_back()
    groceries = button(tile, "Groceries hit its usual month")
    expect(groceries).to_be_focused()
    page.go_forward()
    expect(view.get_by_role("region", name="Dining")).to_contain_text("Usual")
    button(view, "Flow").press("Enter")
    view.locator('[data-line="dining"]').press("Enter")
    panel = view.get_by_role("region", name="Dining")
    expect(panel).to_contain_text("Usual")
    panel.get_by_role("button", name="November 2025").press("Enter")
    expect(panel).not_to_contain_text("Usual")
    page.keyboard.press("Escape")
    expect(groceries).to_be_focused()
    page.keyboard.press("Enter")
    expect(view.get_by_role("region", name="Groceries")).to_contain_text("Usual")
    expect(button(view, "Compare")).to_have_attribute("aria-pressed", "true")
    button(view, "Back to Overview").click()
    pay = button(tile, "Paycheck arrived")
    expect(pay).to_be_focused()
    pay.press("Enter")
    expect(view).to_contain_text("November 2025")
    expect(button(view, "Flow")).to_have_attribute("aria-pressed", "true")
    page.keyboard.press("Escape")
    reset = button(tile, "Show the alerts again")
    expect(reset).to_be_focused()
    expect(tile).to_contain_text("All caught up")
    assert tile.evaluate("e => e.offsetHeight") == height
    page.keyboard.press("Enter")
    expect(bank).to_be_focused()
    bank.press("Enter")
    expect(page).to_have_url(preview_url.removesuffix("/preview/alerts") + "/accounts")


@pytest.mark.parametrize("width", [360, 1280])
def test_height_and_retry(page: Page, preview_url: str, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 800})
    # The server sends the rest of the page only once this list has arrived.
    page.goto(f"{preview_url}?fixture=loading", wait_until="commit")
    tile = page.get_by_role("region", name="Alerts")
    expect(tile).to_contain_text("Loading alerts")
    height = tile.evaluate("e => e.offsetHeight")
    for name, text in [
        ("all", "Chase"),
        ("one", "Paycheck arrived"),
        ("none", "All caught up"),
        ("read", "All caught up"),
        ("unknown", "Paycheck arrived"),
        ("long", "financial institution needs a new sign-in"),
        ("fail-load", "Alerts could not be loaded."),
    ]:
        visit(page, preview_url, name)
        expect(tile).to_contain_text(text)
        assert tile.evaluate("e => e.offsetHeight") == height
        fits(page)
        if name in ("none", "read"):
            expect(tile.get_by_role("button")).to_have_count(int(name == "read"))
        if name == "long":
            expect(
                tile.get_by_role(
                    "link",
                    name="The very long synthetic name of a financial institution "
                    "needs a new sign-in",
                )
            ).to_be_visible()
            assert tile.locator("[aria-live]").evaluate("e => e.offsetHeight <= 40")
    button(tile, "Try again: Alerts").click()
    expect(tile).to_contain_text("Chase")
    assert tile.evaluate("e => e.offsetHeight") == height


def test_read_failure_and_reset_failure(page: Page, preview_url: str) -> None:
    page.emulate_media(reduced_motion="reduce")
    tile = visit(page, preview_url, "fail-save")
    height = tile.evaluate("e=>e.offsetHeight")
    cross = button(tile, "Mark as read")
    cross.focus()
    page.keyboard.press("Enter")
    assert "All caught up" in tile.inner_text()
    reset = button(tile, "Show the alerts again")
    expect(reset).to_be_focused()
    expect(tile.get_by_role("alert")).to_have_text("Could not be saved")
    expect(button(tile, "Paycheck arrived")).to_be_focused()
    assert tile.evaluate("e=>e.offsetHeight") == height
    cross.click()
    expect(tile.get_by_role("alert")).to_have_count(0)
    visit(page, preview_url, "fail-reset")
    reset.press("Enter")
    expect(reset).to_have_attribute("aria-busy", "true")
    reset.press("Enter")
    expect(tile.get_by_role("alert")).to_have_text("Could not be saved")
    expect(reset).to_be_focused()
    expect(reset).to_have_attribute("aria-busy", "false")


def test_overlapping_reads(page: Page, preview_url: str) -> None:
    page.clock.install()
    tile = visit(page, preview_url, "slow")
    page.clock.pause_at(page.evaluate("new Date(Date.now()+1000).toISOString()"))
    cross = button(tile, "Mark as read")
    cross.press("Enter")
    page.clock.fast_forward(250)
    expect(tile).to_contain_text("Groceries")
    cross.press("Enter")
    page.clock.fast_forward(250)
    expect(tile).to_contain_text("Paycheck")
    page.clock.fast_forward(250)
    expect(tile).to_contain_text("Paycheck")
    cross.press("Enter")
    page.clock.fast_forward(250)
    reset = button(tile, "Show the alerts again")
    expect(reset).to_be_focused()
    reset.press("Enter")
    expect(reset).to_have_attribute("aria-busy", "true")
    for _ in range(3):
        page.clock.fast_forward(800)
    expect(button(tile, "Dining is $80 above usual")).to_be_focused()
