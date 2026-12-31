"""Exercise this month's spending beside the usual pace with synthetic data."""

import re
from collections.abc import Iterator
from decimal import Decimal
from typing import Literal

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
    heading = page.get_by_role("heading", name="Spent through Dec 17")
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
    expect(link).to_have_text("View transactions through Dec 1")
    slider.press("Escape")
    expect(link).to_have_text("View transactions through Dec 18")
    # A day to come can't be picked.
    box = slider.bounding_box()
    assert box
    slider.click(position={"x": box["width"] - 20, "y": 40})
    expect(link).to_have_text("View transactions through Dec 18")
    slider.click(position={"x": box["width"] * 0.1, "y": 40})
    expect(link).to_have_text(re.compile("Dec [12]$"))
    # The mouse shows the days that it passes, and the link keeps the clicked one.
    slider.click(position={"x": box["width"] * 0.4, "y": 40})
    kept = link.inner_text()
    heading = page.get_by_role("heading", name=re.compile("^Spent through"))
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
    expect(link).not_to_have_text("View transactions through Dec 18")
    slider.dispatch_event("pointercancel", touch)
    expect(link).to_have_text("View transactions through Dec 18")

    page.get_by_text("How we compare").press("Enter")
    expect(page.get_by_role("cell", name="$3,410.50")).to_be_visible()
    fits(page)
    page.add_style_tag(content="html { font-size: 200% }")
    fits(page)


def tile(page: Page, name: str) -> Locator:
    return page.get_by_role("region", name=name, exact=True)


@pytest.mark.parametrize("width", [360, 1280])
def test_two_days_are_a_list_and_no_chart(
    page: Page, preview_url: str, width: int
) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    visit(page, preview_url, "two-days")
    spent = tile(page, "Amount spent")
    expect(spent).to_contain_text("Spent through Dec 30$53.60")
    expect(spent).to_contain_text("Activity from Synthetic checking starts Dec 29.")
    expect(spent).to_contain_text("No activity yet from Synthetic travel card.")
    expect(spent).not_to_contain_text("usual $")
    expect(page.get_by_role("slider")).to_have_count(0)
    expect(tile(page, "Merchants").get_by_role("listitem")).to_have_count(2)
    expect(tile(page, "Merchants")).to_contain_text("Maple Market1 payment")
    expect(page.get_by_text("Partial: 1 of 3 accounts included")).to_be_visible()
    fits(page)
    # One month is no history to compare.
    view(page, "History").click()
    expect(tile(page, "Amount spent")).to_contain_text("December 2026 so far$53.60")
    expect(tile(page, "Monthly spending")).to_have_count(0)


def test_later_days_of_one_account_are_explained(page: Page, preview_url: str) -> None:
    visit(page, preview_url, "ahead")
    expect(tile(page, "Amount spent")).to_contain_text("Spent through Dec 28")
    expect(tile(page, "Where it went")).to_contain_text(
        "December so far · $2,140.80 with newer activity"
    )
    visit(page, preview_url, "growing")
    expect(tile(page, "Where it went")).to_contain_text("December so far")
    expect(tile(page, "Where it went")).not_to_contain_text("newer")


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("width", [360, 1280])
def test_a_repair_goes_above_the_usual_pace(
    page: Page, preview_url: str, width: int, scheme: Literal["light", "dark"]
) -> None:
    page.emulate_media(color_scheme=scheme)
    page.set_viewport_size({"width": width, "height": 900})
    visit(page, preview_url, "growing")
    expect(tile(page, "Amount spent")).to_contain_text(
        "$2,140.80$319.20 below the usual $2,460.00"
    )
    visit(page, preview_url, "repair")
    expect(tile(page, "Amount spent")).to_contain_text(
        "$2,840.80$380.80 above the usual $2,460.00"
    )
    slider = page.get_by_role("slider", name="Spending by day")
    slider.press("Home")
    # Above, below and above again. The repair is on the 16th.
    said = []
    for _ in range(16):
        said.append(re.findall("above|below", slider.get_attribute("aria-valuetext")))
        slider.press("ArrowRight")
    assert said[2] == said[15] == ["above"] and said[14] == ["below"]
    # The line has the color of the hill on the sky, and of the sky on the hill.
    colors = [
        page.locator(f'[data-part="{part}"]').evaluate(
            "(el, name) => getComputedStyle(el)[name]", name
        )
        for part, name in (
            ("usual-sky", "stroke"),
            ("usual-hill", "stroke"),
            ("hill", "fill"),
        )
    ]
    assert len(set(colors[1:])) == 2 and colors[0] != colors[1]

    merchants = tile(page, "Merchants")
    names = merchants.get_by_role("button").all_inner_texts()
    assert [name.split("\n")[0] for name in names] == [
        "Cedar Apartments",
        "Park Auto",
        "Maple Market",
        "Oak Fuel",
        "Orchard Foods",
    ]
    maple = merchants.get_by_role("button", name=re.compile("^Maple Market"))
    expect(maple).to_contain_text("5 payments · Groceries")
    maple.press("Enter")
    paid = merchants.get_by_role("list", name="Maple Market payments")
    rows = paid.get_by_role("listitem").all_inner_texts()
    assert rows[0].split("\n") == ["Dec 30", "$48.20"]
    amounts = [Decimal(row.split("$")[1]) for row in rows]
    assert sum(amounts) == Decimal("288.60")
    maple.press("Enter")
    expect(paid).to_have_count(0)
    fits(page)
    page.add_style_tag(content="html { font-size: 200% }")
    fits(page)


@pytest.mark.parametrize("width", [360, 1280])
def test_a_year_of_history(page: Page, preview_url: str, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    visit(page, preview_url, "established")
    view(page, "History").press("Enter")
    months = tile(page, "Monthly spending")
    expect(months.get_by_role("listitem")).to_have_count(6)
    months.get_by_role("button", name="Show 6 earlier").press("Enter")
    expect(months.get_by_role("listitem")).to_have_count(12)
    expect(months.get_by_role("button", name=re.compile("^June 2026"))).to_be_focused()
    summary = tile(page, "Amount spent")
    went = tile(page, "Where it went")

    # A gap is not zero, and neither is money that came back.
    gap = months.get_by_role("button", name=re.compile("^March 2026"))
    gap.press("Enter")
    expect(gap).to_be_focused()
    expect(gap).to_have_attribute("aria-pressed", "true")
    expect(summary).to_contain_text("March 2026No transactions")
    expect(went).to_have_count(0)
    expect(tile(page, "Merchants")).to_have_count(0)
    months.get_by_role("button", name=re.compile("^April 2026")).click()
    expect(summary).to_contain_text("$0.00")
    expect(went).to_contain_text("No spending in this period.")
    expect(tile(page, "Merchants")).to_have_count(0)
    months.get_by_role("button", name=re.compile("^May 2026")).click()
    expect(summary).to_contain_text("-$40.00")
    expect(went).to_contain_text("Groceries refunds")
    expect(went).not_to_contain_text("%")
    expect(tile(page, "Merchants")).to_have_count(0)

    shown = page.get_by_role("combobox", name="Period shown")
    expect(shown).to_have_value("2026-05")
    shown.select_option("2026-11")
    expect(tile(page, "Merchants")).to_contain_text("2 transactions")
    # A category opens beside the list, or in place of it, and Back returns to the row.
    row = page.locator('[data-line="transport"]')
    row.press("Enter")
    detail = tile(page, "Transport")
    expect(detail.get_by_role("button", name="Back")).to_be_focused()
    expect(tile(page, "Merchants")).to_have_count(0)
    expect(went).to_be_visible(visible=width > 700)
    detail.get_by_role("button", name="Back").press("Enter")
    expect(row).to_be_focused()

    # This month has no choice of period, and leaves the one of History as it was.
    view(page, "This month").click()
    expect(shown).to_have_count(0)
    expect(went).to_contain_text("December so far")
    view(page, "History").click()
    expect(shown).to_have_value("2026-11")
    page.get_by_role("button", name="Year", exact=True).click()
    expect(summary).to_contain_text("2026 so far")
    page.get_by_role("button", name="Cash flow", exact=True).click()
    expect(page.get_by_role("button", name="Year", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )
    fits(page)


def test_merchants_fail_on_their_own(page: Page, preview_url: str) -> None:
    page.goto(preview_url + "?recap=no-merchants", wait_until="networkidle")
    merchants = tile(page, "Merchants")
    expect(merchants.get_by_role("alert")).to_have_text(
        "Top merchants could not be loaded."
    )
    expect(page.get_by_role("list", name="Spending by category")).to_be_visible()
    merchants.get_by_role("button", name="Try again").click()
    expect(merchants).to_contain_text("Maple Market")
    # An API from before this has none, so the tile is left out.
    page.goto(preview_url + "?recap=older-api", wait_until="networkidle")
    expect(page.get_by_role("list", name="Spending by category")).to_be_visible()
    expect(merchants).to_have_count(0)


@pytest.mark.parametrize("name", ["unknown", "empty", "failing", "old-api"])
def test_the_history_shows_when_there_is_no_comparison(
    page: Page, preview_url: str, name: str
) -> None:
    visit(page, preview_url, name)
    expect(view(page, "History")).to_have_attribute("aria-pressed", "true")
    expect(tile(page, "Amount spent")).to_contain_text("December 2026 so far")
    view(page, "This month").click()
    if name in ("unknown", "empty"):
        expect(tile(page, "Amount spent")).to_contain_text("Unavailable")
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
    below = page.get_by_text("View transactions through")
    scene = tile(page, "Amount spent")
    before = scene.bounding_box()
    expect(page.get_by_role("slider", name="Spending by day")).to_be_visible()
    expect(page.get_by_text("accounts included").first).to_be_visible()
    expect(below).to_be_visible()
    after = scene.bounding_box()
    assert before and after and abs(before["height"] - after["height"]) < 2


def test_reduced_motion(page: Page, preview_url: str) -> None:
    page.emulate_media(reduced_motion="reduce")
    visit(page, preview_url, "below")
    assert (
        page.locator(".hills > g").evaluate("el => getComputedStyle(el).animationName")
        == "none"
    )
