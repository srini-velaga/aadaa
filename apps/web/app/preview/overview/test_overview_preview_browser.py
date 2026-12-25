"""Check the overview in the built app with the demo API offline."""

from collections.abc import Generator

import pytest
from playwright.sync_api import Page, expect, sync_playwright

from tests.finance.postgres import web_server


@pytest.fixture
def page() -> Generator[Page]:
    with web_server("http://127.0.0.1:1") as url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        tab = browser.new_page(viewport={"width": 360, "height": 800})
        errors = []
        tab.on("pageerror", lambda error: errors.append(str(error)))
        tab.goto(url + "/overview", wait_until="networkidle")
        yield tab
        browser.close()
        assert not errors


def test_failed_reads_have_no_figures_or_dates(page: Page) -> None:
    main = page.get_by_role("main")
    expect(page.get_by_role("banner").get_by_text("Demo", exact=True)).to_be_visible()
    expect(page.locator("body")).not_to_contain_text("Local")
    expect(
        main.get_by_role("alert").filter(has_text="could not be loaded.")
    ).to_have_count(3)
    expect(main.locator("time")).to_have_count(0)
    expect(main).not_to_contain_text("$")
    retry = main.get_by_role("button", name="Try again: Net worth")
    retry.focus()
    with page.expect_response(lambda r: r.request.method == "POST"):
        page.keyboard.press("Enter")
    expect(
        main.get_by_role("alert").filter(has_text="Net worth could not be loaded.")
    ).to_be_visible()
    expect(main.locator("time")).to_have_count(0)
    expect(main).not_to_contain_text("$")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
