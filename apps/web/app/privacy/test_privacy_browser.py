"""Chromium checks for the privacy policy against the built Next.js app."""

from __future__ import annotations

from collections.abc import Generator

import pytest
from playwright.sync_api import Browser, Page, expect, sync_playwright

from tests.finance.postgres import web_server

# Nothing listens here, so the page must work without the API.
NO_API = "http://127.0.0.1:9"


@pytest.fixture(scope="module", params=["demo", "private"])
def base_url(request: pytest.FixtureRequest) -> Generator[str]:
    issuer = "https://synthetic.supabase.co/auth/v1"
    with pytest.MonkeyPatch.context() as patch:
        patch.delenv("SUPABASE_ISSUER", raising=False)
        if request.param == "private":
            patch.setenv("SUPABASE_ISSUER", issuer)
            patch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test")
        with web_server(NO_API) as url:
            yield url


@pytest.fixture(scope="module")
def browser() -> Generator[Browser]:
    with sync_playwright() as playwright:
        instance = playwright.chromium.launch()
        yield instance
        instance.close()


@pytest.fixture
def page(browser: Browser, base_url: str) -> Generator[Page]:
    context = browser.new_context(base_url=base_url, reduced_motion="reduce")
    yield context.new_page()
    context.close()


@pytest.mark.parametrize("text_size", ["100%", "200%"])
@pytest.mark.parametrize("width", [320, 360, 768, 1280])
def test_policy_fits(page: Page, width: int, text_size: str) -> None:
    page.set_viewport_size({"width": width, "height": 800})
    page.goto("/privacy", wait_until="networkidle")
    page.add_style_tag(content=f"html {{ font-size: {text_size} }}")
    expect(page).to_have_title("Privacy policy · aadaa")
    expect(page.get_by_role("heading", level=1)).to_have_text("Privacy policy")
    article = page.get_by_role("article")
    # The frame hides what sticks out, so look at the text itself.
    cut = """e => {
      const { left, right } = e.getBoundingClientRect();
      return [...e.querySelectorAll('h2, h3, p, li, dt, dd, a')].filter(part => {
        const box = part.getBoundingClientRect();
        return box.left < left || box.right > right
          || part.scrollWidth > part.clientWidth + 1 && part.clientWidth;
      }).map(part => part.textContent);
    }"""
    assert article.evaluate(cut) == []
    assert page.evaluate("document.documentElement.scrollWidth") <= width


def test_policy_opens_from_the_homepage_and_sets_no_cookies(page: Page) -> None:
    page.goto("/", wait_until="networkidle")
    page.get_by_role("link", name="Privacy policy").click()
    expect(page.get_by_role("heading", name="Your privacy at aadaa")).to_be_visible()
    assert page.context.cookies() == []


def test_keyboard_reaches_every_link(page: Page) -> None:
    page.goto("/privacy", wait_until="networkidle")
    links = page.get_by_role("article").get_by_role("link")
    links.first.focus()
    for index in range(links.count()):
        expect(links.nth(index)).to_be_focused()
        expect(links.nth(index)).to_have_css("outline-style", "solid")
        page.keyboard.press("Tab")
