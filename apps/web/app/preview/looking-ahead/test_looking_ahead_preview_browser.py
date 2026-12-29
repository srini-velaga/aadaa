"""Exercise Looking ahead and the recurring list with synthetic data."""

import re
from collections.abc import Iterator

import pytest
from playwright.sync_api import Browser, Page, expect, sync_playwright

from tests.finance.postgres import web_server


@pytest.fixture(scope="module")
def preview_url() -> Iterator[str]:
    with web_server("http://127.0.0.1:1") as url:
        yield url + "/preview/looking-ahead"


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        chromium = playwright.chromium.launch()
        yield chromium
        chromium.close()


@pytest.fixture
def page(browser: Browser) -> Iterator[Page]:
    tab = browser.new_page()
    errors: list[str] = []
    tab.on("pageerror", lambda error: errors.append(str(error)))
    yield tab
    tab.close()
    assert not errors


def visit(page: Page, url: str, name: str) -> None:
    page.goto(f"{url}?fixture={name}", wait_until="networkidle")


def fits(page: Page) -> None:
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("width", [360, 1280])
def test_history_and_keyboard(page: Page, preview_url: str, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 800})
    visit(page, preview_url, "normal")
    row = page.get_by_role("button", name=re.compile("^Netflix"))
    for _ in range(8):
        page.keyboard.press("Tab")
        if row.evaluate("el => el === document.activeElement"):
            break
    expect(row).to_be_focused()
    page.keyboard.press("Enter")
    expect(row).to_have_attribute("aria-expanded", "true")
    history = page.get_by_role("list", name="Past payments")
    expect(history.get_by_role("listitem")).to_have_count(8)
    fits(page)
    page.keyboard.press("Tab")
    drop = page.get_by_role("button", name="Not recurring")
    expect(drop).to_be_focused()
    page.keyboard.press("Space")
    expect(row).to_have_count(0)
    expect(page.get_by_role("button", name="Bring back Netflix")).to_be_focused()
    expect(page.locator(".figure")).to_have_text("$1,602.13")
    page.keyboard.press("Enter")
    expect(row).to_be_focused()
    expect(page.locator(".figure")).to_have_text("$1,620.12")
    page.keyboard.press("Enter")
    page.get_by_role("button", name="Rent").click()
    expect(row).to_have_attribute("aria-expanded", "false")
    expect(history).to_have_count(1)
    page.add_style_tag(content="html { font-size: 200% }")
    fits(page)


@pytest.mark.parametrize("width", [360, 1280])
def test_what_the_estimate_is_made_of(page: Page, preview_url: str, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 800})
    visit(page, preview_url, "ready")
    row = page.get_by_role("button", name=re.compile("^Recurring payments due"))
    row.focus()
    page.keyboard.press("Enter")
    due = page.get_by_role("dialog", name="Due in January")
    expect(due.get_by_role("listitem")).to_have_count(4)
    expect(due).to_contain_text("about $87.13")
    fits(page)
    page.keyboard.press("Escape")
    expect(due).to_have_count(0)
    expect(row).to_be_focused()
    page.get_by_role("button", name="All 4 payments due").click()
    due.get_by_role("button", name="Close").click()
    expect(due).to_have_count(0)

    page.get_by_role("button", name=re.compile("^Other spending")).click()
    other = page.get_by_role("dialog", name="Other spending")
    expect(other).to_contain_text("Halfway between the middle two")
    expect(other.get_by_text("Middle", exact=True)).to_have_count(2)
    other.get_by_text("October 2025").click()
    expect(other).to_contain_text("Groceries")
    other.get_by_role("button", name="See 2 transactions").click()
    expect(other).to_contain_text("Grocer")
    expect(other).to_contain_text("$843.00")
    fits(page)
    page.add_style_tag(content="html { font-size: 200% }")
    fits(page)


@pytest.mark.parametrize("width", [360, 1280])
def test_long_text(page: Page, preview_url: str, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 800})
    for name in (
        "ready",
        "new",
        "partial",
        "moved",
        "back",
        "long",
        "varying",
        "rhythms",
        "stopped",
    ):
        visit(page, preview_url, name)
        if name in ("long", "rhythms", "stopped"):
            page.locator("[data-payment]").last.click()
        fits(page)
        page.add_style_tag(content="html { font-size: 200% }")
        fits(page)


def test_several_dropped(page: Page, preview_url: str) -> None:
    visit(page, preview_url, "dropped")
    page.get_by_role("button", name="Bring back 3").click()
    page.get_by_role("button", name="Bring back Netflix").click()
    expect(page.get_by_role("button", name=re.compile("^Netflix"))).to_be_focused()
    expect(page.get_by_role("button", name="Bring back 2")).to_be_visible()


def test_failures_and_pending_save(page: Page, preview_url: str) -> None:
    visit(page, preview_url, "fail-load")
    main = page.get_by_role("main")
    expect(main.get_by_role("alert")).to_have_text(
        "Recurring payments could not be loaded."
    )
    page.get_by_role("button", name="Try again: Recurring payments").click()
    row = page.get_by_role("button", name=re.compile("^Netflix"))
    expect(row).to_be_visible()
    visit(page, preview_url, "fail-save")
    row.click()
    drop = page.get_by_role("button", name="Not recurring")
    top = row.evaluate("e=>e.offsetTop")
    drop.press("Enter")
    expect(main.get_by_role("alert")).to_have_text("Could not be saved")
    expect(drop).to_be_focused()
    assert row.evaluate("e=>e.offsetTop") == top
    visit(page, preview_url, "slow-save")
    row.click()
    drop.press("Enter")
    expect(drop).to_have_attribute("aria-busy", "true")
    page.keyboard.press("Enter")
    expect(row).to_be_visible()
    expect(page.get_by_role("button", name="Bring back Netflix")).to_be_focused(
        timeout=6000
    )
