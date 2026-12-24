"""The editable preview shares the demo's merchant-only search."""

from playwright.sync_api import Page, expect
from test_transactions_preview_browser import browser, page, preview_url, rows, summary  # noqa: F401


def test_search_uses_only_the_merchant(page: Page) -> None:  # noqa: F811
    search = page.get_by_role("searchbox")
    expect(search).to_have_attribute("maxlength", "100")
    search.fill("DEMO CEDAR MARKET")
    expect(page.get_by_text("No matching transactions")).to_be_visible()
    search.fill("Cedar Market")
    summary(page, "Showing all 5 transactions.")
    rows(page).first.click()
    detail = page.get_by_role("dialog")
    expect(detail.get_by_text("Statement text")).to_have_count(0)
    expect(detail.get_by_role("button", name="Save category")).to_be_enabled()
