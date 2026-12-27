"""Exercise the built card rewards preview with synthetic data and no backend."""

from collections.abc import Iterator

import pytest
from playwright.sync_api import Browser, Locator, Page, expect, sync_playwright

from tests.finance.postgres import web_server


@pytest.fixture(scope="module")
def preview_url() -> Iterator[str]:
    with web_server("http://127.0.0.1:1") as url:
        yield url + "/preview/card-rewards"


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


def visit(page: Page, url: str, name: str = "all") -> Locator:
    page.goto(f"{url}?fixture={name}", wait_until="networkidle")
    return page.get_by_role("main")


def fits(page: Page) -> None:
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def tab_to(page: Page, target: Locator) -> None:
    for _ in range(45):
        if target.evaluate("e => document.activeElement === e"):
            return
        page.keyboard.press("Tab")
    pytest.fail("Tab did not reach the control")


SKY = "About $210 earned in 2026, $95 fee"
CASH = "About $84 earned in 2026, no fee"
PICK = "Pick your card to see rewards"


@pytest.mark.parametrize("width", [360, 1280])
def test_keyboard(page: Page, preview_url: str, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 800})
    main = visit(page, preview_url)
    sky = button(main, SKY)
    tab_to(page, sky)
    page.keyboard.press("Enter")
    expect(sky).to_have_attribute("aria-expanded", "true")
    expect(main.get_by_text("Wholesale clubs").locator("..")).not_to_contain_text("$")
    add = button(main, "Add a category")
    tab_to(page, add)
    page.keyboard.press("Enter")
    dining = button(main, "Dining")
    expect(dining).to_be_focused()
    submit = button(main, "Add")
    tab_to(page, submit)
    page.keyboard.press("Enter")
    expect(dining).to_be_focused()
    expect(main).to_contain_text("Pick a category.")
    page.keyboard.press("Space")
    expect(dining).to_have_attribute("aria-pressed", "true")
    tab_to(page, button(main, "More"))
    page.keyboard.press("Enter")
    expect(button(main, "Flights")).to_be_focused()
    tab_to(page, main.get_by_label("Rate", exact=True))
    page.keyboard.type("4.25")
    fits(page)
    page.keyboard.press("Enter")
    expect(add).to_be_focused()
    remove = button(main, "Remove Dining, 4.25x")
    page.keyboard.press("Shift+Tab")
    expect(remove).to_be_focused()
    page.keyboard.press("Enter")
    expect(add).to_be_focused()
    expect(remove).to_have_count(0)
    tab_to(page, button(main, PICK))
    page.keyboard.press("Enter")
    expect(sky).to_have_attribute("aria-expanded", "false")
    search = main.get_by_role("searchbox")
    expect(search).to_be_focused()
    expect(main.get_by_role("link", name="OpenCard DB")).to_have_attribute(
        "href", "https://github.com/thedavidweng/opencard-db"
    )
    expect(main.get_by_role("button", name="Simple Cash")).to_have_count(0)
    page.keyboard.type("simple")
    expect(main).to_contain_text("8 of 10")
    page.keyboard.type(" nobody")
    expect(main).to_contain_text("No card found.")
    page.keyboard.press("ControlOrMeta+a")
    page.keyboard.type("harbor quart")
    page.keyboard.press("Tab")
    expect(main.get_by_role("button", name="Quarterly Cash")).to_be_focused()
    page.keyboard.press("Enter")
    picked = button(main, "No estimate yet, no fee")
    expect(picked).to_be_focused()
    expect(picked).to_have_attribute("aria-expanded", "true")
    page.keyboard.press("Tab")
    change = button(main, "Change card")
    expect(change).to_be_focused()
    page.keyboard.press("Enter")
    expect(search).to_be_focused()
    page.keyboard.press("Escape")
    expect(change).to_be_focused()
    fits(page)


@pytest.mark.parametrize("width", [360, 1280])
def test_quarter(page: Page, preview_url: str, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 800})
    main = visit(page, preview_url, "alert")
    main.get_by_role("link", name="New 5% categories Jan 1").press("Enter")
    expect(button(main, CASH)).to_have_attribute("aria-expanded", "true")
    expect(button(main, "Dining")).to_be_focused()
    expect(main.get_by_label("Rate", exact=True)).to_have_value("5")
    expect(main.get_by_label("From")).to_have_value("2027-01-01")
    expect(main.get_by_label("Until")).to_have_value("2027-03-31")
    fits(page)
    button(main, "Cancel").press("Enter")
    expect(button(main, "Add a category")).to_be_focused()
    main = visit(page, preview_url, "long")
    button(main, "About $210 earned since Mar 3").press("Enter")
    expect(button(main, "No estimate yet, $95 fee")).to_be_visible()
    button(main, "Add a category").press("Enter")
    page.evaluate("document.documentElement.style.fontSize='200%'")
    fits(page)


def test_alert_details_override_defaults(page: Page, preview_url: str) -> None:
    params = "&rate=4.5&from=2026-04-01&until=2026-06-30"
    unknown = "00000000-0000-0000-0000-000000000009"
    page.goto(preview_url + "?card=" + unknown + params, wait_until="networkidle")
    main = page.get_by_role("main")
    expect(button(main, CASH)).to_have_attribute("aria-expanded", "false")
    expect(main.get_by_role("form")).to_have_count(0)
    known = "00000000-0000-0000-0000-000000000002"
    page.goto(preview_url + "?card=" + known + params)
    expect(button(main, "Dining")).to_be_focused()
    expect(main.get_by_label("Rate", exact=True)).to_have_value("4.5")
    expect(main.get_by_label("From")).to_have_value("2026-04-01")
    expect(main.get_by_label("Until")).to_have_value("2026-06-30")


def test_failures(page: Page, preview_url: str) -> None:
    main = visit(page, preview_url, "fail-load")
    expect(main.get_by_role("alert")).to_have_count(3)
    expect(main).to_contain_text("$642.18 owed")
    button(main, "Try again").first.press("Enter")
    expect(main.get_by_role("alert").first).to_have_text("Rewards could not be loaded.")
    main = visit(page, preview_url, "fail-products")
    button(main, PICK).press("Enter")
    expect(main.get_by_role("alert")).to_have_text("Cards could not be loaded.")
    main = visit(page, preview_url, "fail-save")
    button(main, CASH).press("Enter")
    button(main, "Remove Groceries, 5%").press("Enter")
    expect(main.get_by_role("alert")).to_have_text("Could not be removed. Try again.")
    expect(button(main, "Add a category")).to_be_focused()
    page.keyboard.press("Enter")
    button(main, "Gas").press("Space")
    rate = main.get_by_label("Rate", exact=True)
    rate.fill("7")
    button(main, "Add").press("Enter")
    expect(main.get_by_role("alert")).to_have_text("Could not be saved. Try again.")
    expect(rate).to_have_value("7")
    expect(button(main, "Gas")).to_have_attribute("aria-pressed", "true")
    button(main, "Cancel").press("Enter")
    button(main, PICK).press("Enter")
    search = main.get_by_role("searchbox")
    search.fill("tres")
    main.get_by_role("button", name="A very long synthetic").press("Enter")
    expect(main.get_by_role("alert")).to_have_text("Could not be saved. Try again.")
    expect(search).to_have_value("tres")


def test_slow_save(page: Page, preview_url: str) -> None:
    main = visit(page, preview_url, "slow")
    button(main, CASH).press("Enter")
    button(main, "Add a category").press("Enter")
    button(main, "Gas").press("Space")
    button(main, "Add").press("Enter")
    expect(main.get_by_role("form")).to_have_attribute("aria-busy", "true")
    page.keyboard.press("Enter")
    expect(button(main, "Add a category")).to_be_focused(timeout=6000)
    expect(button(main, "Remove Gas, 5%")).to_have_count(1)
