"""Exercise this month's spending beside the usual pace with synthetic data."""

import re
from collections.abc import Iterator

import pytest
from playwright.sync_api import Browser, Locator, Page, expect, sync_playwright

from tests.finance.postgres import web_server


@pytest.fixture(scope="module")
def preview_url() -> Iterator[str]:
    with web_server("http://127.0.0.1:1") as url:
        yield url + "/preview/pace"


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


def view(page: Page, name: str) -> Locator:
    return page.get_by_role("group", name="Spending view").get_by_role(
        "button", name=name
    )


@pytest.mark.parametrize("width", [360, 1280])
def test_a_day_is_picked_and_kept(page: Page, preview_url: str, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    visit(page, preview_url, "below")
    slider = page.get_by_role("slider", name="Spending by day")
    expect(slider).to_have_attribute(
        "aria-valuetext",
        "Dec 18, 2026, $2,140.00 spent, $320.00 below the usual $2,460.00",
    )
    slider.press("ArrowLeft")
    heading = page.get_by_role("heading", name="Spent by Dec 17, 2026")
    expect(heading).to_be_visible()
    slider.press("Home")
    expect(slider).to_have_attribute(
        "aria-valuetext",
        "Dec 1, 2026, $1,500.00 spent, The same as the usual $1,500.00",
    )
    link = page.get_by_role("link", name=re.compile("^View transactions through"))
    expect(link).to_have_attribute(
        "href", "/transactions?start=2026-12-01&end=2026-12-02"
    )
    # The day stays when the focus and the pointer go to the link.
    link.focus()
    link.hover()
    expect(link).to_have_text("View transactions through Dec 1, 2026")
    slider.press("Escape")
    expect(link).to_have_text("View transactions through Dec 18, 2026")
    # A day to come can't be picked.
    box = slider.bounding_box()
    assert box
    slider.click(position={"x": box["width"] - 20, "y": 40})
    expect(link).to_have_text("View transactions through Dec 18, 2026")
    slider.click(position={"x": box["width"] * 0.1, "y": 40})
    expect(link).to_have_text(re.compile("Dec [12], 2026"))
    # The mouse shows the days that it passes, and the link keeps the clicked one.
    slider.click(position={"x": box["width"] * 0.4, "y": 40})
    kept = link.inner_text()
    heading = page.get_by_role("heading", name=re.compile("^Spent by"))
    chosen = heading.inner_text()
    page.mouse.move(box["x"] + box["width"] * 0.1, box["y"] + 60, steps=5)
    expect(heading).not_to_have_text(chosen)
    expect(link).to_have_text(kept)
    link.hover()
    expect(heading).to_have_text(chosen)
    # A finger that starts on the hills and scrolls the page picks nothing.
    slider.press("Escape")
    x, y = box["x"] + box["width"] * 0.2, box["y"] + 40
    touch = {"pointerType": "touch", "clientX": x, "clientY": y, "bubbles": True}
    slider.dispatch_event("pointerdown", touch)
    expect(link).not_to_have_text("View transactions through Dec 18, 2026")
    slider.dispatch_event("pointercancel", touch)
    expect(link).to_have_text("View transactions through Dec 18, 2026")

    page.get_by_text("View data").first.press("Enter")
    expect(page.get_by_role("cell", name="$3,410.50")).to_be_visible()
    fits(page)
    page.add_style_tag(content="html { font-size: 200% }")
    fits(page)


def test_the_history_stays_reachable(page: Page, preview_url: str) -> None:
    visit(page, preview_url, "below")
    expect(view(page, "This month")).to_have_attribute("aria-pressed", "true")
    view(page, "History").press("Enter")
    expect(page.get_by_role("slider", name="Spending by month")).to_be_visible()
    expect(page.get_by_role("list", name="Spending by category")).to_be_visible()
    view(page, "This month").press("Enter")
    expect(page.get_by_role("slider", name="Spending by day")).to_be_visible()


@pytest.mark.parametrize("name", ["unknown", "empty", "failing", "old-api"])
def test_the_history_shows_when_there_is_no_comparison(
    page: Page, preview_url: str, name: str
) -> None:
    visit(page, preview_url, name)
    expect(view(page, "History")).to_have_attribute("aria-pressed", "true")
    expect(page.get_by_role("slider", name="Spending by month")).to_be_visible()
    view(page, "This month").click()
    if name in ("unknown", "empty"):
        expect(page.get_by_text("No comparison yet")).to_be_visible()
        return
    again = page.get_by_role("button", name="Try again: Spending this month")
    again.click()
    if name == "failing":
        expect(page.get_by_role("slider", name="Spending by day")).to_be_visible()
    else:
        expect(again).to_be_visible()


def test_loading_keeps_its_place(page: Page, preview_url: str) -> None:
    page.set_viewport_size({"width": 1280, "height": 900})
    page.goto(preview_url + "?fixture=loading", wait_until="commit")
    expect(page.get_by_text("Loading spending…").first).to_be_visible()
    result = page.get_by_role("region", name="Result")
    before = result.bounding_box()
    expect(page.get_by_role("slider", name="Spending by day")).to_be_visible()
    expect(page.get_by_text("accounts included").first).to_be_visible()
    after = result.bounding_box()
    assert before and after and abs(before["y"] - after["y"]) < 2


def test_reduced_motion(page: Page, preview_url: str) -> None:
    page.emulate_media(reduced_motion="reduce")
    visit(page, preview_url, "below")
    assert (
        page.locator(".hills > g").evaluate("el => getComputedStyle(el).animationName")
        == "none"
    )
