"""Exercise the review of a finished month in Trends with synthetic data."""

import re

import pytest
from playwright.sync_api import Locator, Page, expect
from test_pace_preview_browser import browser, fits, page, preview_url  # noqa: F401


def review(page: Page, url: str, name: str) -> Locator:  # noqa: F811
    page.goto(f"{url}?recap={name}", wait_until="networkidle")
    page.get_by_role("group", name="Trends").get_by_role("button", name="Review").press(
        "Enter"
    )
    return page.get_by_role("region", name="Monthly review")


@pytest.mark.parametrize("width", [360, 1280])
def test_the_figures_open_their_month(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
    width: int,
) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    shown = review(page, preview_url, "normal")
    expect(shown.get_by_role("heading", level=2)).to_have_text(
        "December 2025 in review"
    )
    expect(shown.get_by_role("button", name="Later month")).to_be_disabled()
    shown.get_by_role("button", name="Earlier month").press("Enter")
    expect(shown.get_by_role("heading", level=2)).to_have_text(
        "November 2025 in review"
    )

    # The cash flow of that month opens above the page, and Back returns to its row.
    income = shown.get_by_role("button", name=re.compile("^Income"))
    income.press("Enter")
    dialog = page.get_by_role("dialog", name="Cash flow")
    expect(dialog.get_by_text("November 2025").first).to_be_visible()
    dialog.get_by_role("button", name="Back to Review").click()
    expect(dialog).to_have_count(0)
    expect(income).to_be_focused()
    expect(shown.get_by_role("heading", level=2)).to_have_text(
        "November 2025 in review"
    )

    # Net worth is on Overview alone.
    worth = shown.get_by_role("link", name=re.compile("^Net worth change"))
    expect(worth).to_have_attribute("href", "/overview")

    shown.get_by_text("View details").press("Enter")
    fits(page)
    page.add_style_tag(content="html { font-size: 200% }")
    fits(page)


@pytest.mark.parametrize("width", [360, 1280])
def test_what_changed_opens_both_months(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
    width: int,
) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    shown = review(page, preview_url, "normal")
    changed = shown.get_by_role("region", name="What changed")
    rows = changed.get_by_role("button")
    expect(rows).to_have_count(3)
    fits(page)
    # The whole of it is in the details, on the same page.
    rows.nth(0).press("Enter")
    expect(shown.get_by_text("View details")).to_be_focused()
    expect(shown.get_by_role("row", name=re.compile("^Dining"))).to_contain_text(
        "Corner Café +$112.00, others +$33.00"
    )
    # A category opens in Compare, and Back returns to its row.
    dining = rows.filter(has_text="Dining rose $145.00")
    dining.press("Enter")
    dialog = page.get_by_role("dialog", name="Cash flow")
    expect(dialog.get_by_role("button", name="Compare")).to_have_attribute(
        "aria-pressed", "true"
    )
    dialog.get_by_role("button", name="Back to Review").click()
    expect(dining).to_be_focused()
    fits(page)
    page.add_style_tag(content="html { font-size: 200% }")
    fits(page)
    # Names stay readable, and the table scrolls by itself.
    name = shown.get_by_role("rowheader", name=re.compile("^Dining"))
    assert name.evaluate(
        "e => e.offsetWidth >= 5 * parseFloat(getComputedStyle(document.body).fontSize)"
    )


def test_a_failed_review_can_be_asked_for_again(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
) -> None:
    shown = review(page, preview_url, "failing")
    page.get_by_role("button", name="Try again: Monthly review").click()
    expect(shown.get_by_role("heading", level=2)).to_have_text(
        "December 2025 in review"
    )


@pytest.mark.parametrize("name", ["overspent", "missing", "unsaved", "quiet", "empty"])
def test_every_state_fits_a_phone(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
    name: str,
) -> None:
    page.set_viewport_size({"width": 360, "height": 800})
    expect(review(page, preview_url, name)).to_be_visible()
    fits(page)
