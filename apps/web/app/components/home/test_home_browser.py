"""Chromium checks for the homepage against the built Next.js app."""

from __future__ import annotations

import re
from collections.abc import Generator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from playwright.sync_api import Browser, Page, expect, sync_playwright

from tests.finance.postgres import (
    assert_stable_layout,
    observe_layout_shifts,
    web_server,
)

SIGN_IN = "https://private.example/sign-in"
LINKS: list[tuple[str, str | re.Pattern[str]]] = [
    ("Sign in", SIGN_IN),
    ("Try the demo", "/overview"),
    ("What do I own?", "/overview"),
    ("Where did it go?", "/trends"),
    ("What was that charge?", "/transactions"),
    ("Privacy policy", "/privacy"),
    ("How it was built", re.compile("docs/case-study.md$")),
    ("Code on GitHub", re.compile("^https://github.com/")),
]
MOTION = """() => [...document.querySelectorAll('.home-landscape *')]
    .map(e => getComputedStyle(e))
    .filter(s => s.animationName !== 'none')
    .map(s => [s.animationName, parseFloat(s.animationDuration),
               parseFloat(s.animationDelay), s.animationIterationCount])"""


@pytest.fixture(scope="module")
def api() -> Generator[tuple[str, list[str]]]:
    asked: list[str] = []

    class Api(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            asked.append(self.path)
            self.send_error(503)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Api)
    Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", asked
    server.shutdown()
    server.server_close()


@pytest.fixture(scope="module")
def base_url(api: tuple[str, list[str]]) -> Generator[str]:
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("SIGN_IN_URL", SIGN_IN)
        patch.delenv("SUPABASE_ISSUER", raising=False)
        with web_server(api[0]) as url:
            yield url


@pytest.fixture(scope="module")
def browser() -> Generator[Browser]:
    with sync_playwright() as playwright:
        instance = playwright.chromium.launch()
        yield instance
        instance.close()


@pytest.fixture
def page(browser: Browser, base_url: str) -> Generator[Page]:
    context = browser.new_context(base_url=base_url)
    tab = context.new_page()
    problems: list[str] = []
    tab.on("pageerror", lambda error: problems.append(str(error)))
    tab.on(
        "console",
        lambda msg: problems.append(msg.text) if msg.type == "error" else None,
    )
    yield tab
    context.close()
    assert problems == []


@pytest.mark.parametrize("width", [320, 360, 768, 1024, 1280, 1920, 2560])
def test_homepage_fits_and_has_no_app_menu(page: Page, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 800})
    # The landscape is measured at rest.
    page.emulate_media(reduced_motion="reduce")
    observe_layout_shifts(page)
    page.goto("/", wait_until="networkidle")
    expect(page).to_have_title("aadaa · Your money, in one clear view")
    expect(page.get_by_role("heading", level=1)).to_have_count(1)
    expect(page.get_by_role("link", name="Settings")).to_have_count(0)
    # One invitation, whole on the first screen, also of a small phone.
    page.set_viewport_size({"width": width, "height": 640})
    expect(page.get_by_role("link", name="Try the demo")).to_be_in_viewport(ratio=1)
    assert page.evaluate("document.documentElement.scrollWidth") <= width
    # Nothing is cut off, and rows do not run into each other.
    cut = "e => [...e.querySelectorAll('p, h1, h3, a')]"
    cut += ".filter(e => e.scrollWidth > e.clientWidth + 1).map(e => e.textContent)"
    assert page.locator("body").evaluate(cut) == []
    sun = page.locator(".home-landscape circle").bounding_box()
    top = page.get_by_role("main").bounding_box()
    assert sun is not None and top is not None
    assert sun["y"] >= top["y"], "the sun must be whole"
    style = "e => getComputedStyle(e).overflow"
    assert page.locator(".home-landscape").evaluate(style) == "visible"
    assert_stable_layout(page)


def test_large_text_does_not_scroll_sideways(page: Page) -> None:
    page.set_viewport_size({"width": 320, "height": 800})
    page.goto("/")
    page.add_style_tag(content="html { font-size: 200% }")
    assert page.evaluate("document.documentElement.scrollWidth") <= 320
    # A card clips what does not fit.
    cards = page.get_by_role("article")
    expect(cards).to_have_count(3)
    clipped = "cards => cards.filter(e => e.scrollWidth > e.clientWidth).length"
    assert cards.evaluate_all(clipped) == 0


# The opening's lines of text that touch the sun, which is a circle.
TOUCHES_SUN = """() => {
  const sun = document.querySelector(".home-landscape circle").getBoundingClientRect();
  const r = sun.width / 2, x = sun.x + r, y = sun.y + r;
  const texts = document.querySelectorAll("main > div:first-child :is(h1, p, a)");
  return [...texts].filter((text) => {
    const range = document.createRange();
    range.selectNodeContents(text);
    return [...range.getClientRects()].some((line) => Math.hypot(
      Math.max(line.left - x, 0, x - line.right),
      Math.max(line.top - y, 0, y - line.bottom)) < r);
  }).map((text) => text.textContent);
}"""


@pytest.mark.parametrize("size", [12, 16, 20, 24, 32])
def test_text_stays_clear_of_the_sun(
    browser: Browser, base_url: str, size: int
) -> None:
    # The reader's own text size, which rem follows.
    args = [f"--blink-settings=defaultFontSize={size}"]
    other = browser.browser_type.launch(args=args)
    page = other.new_page(reduced_motion="reduce")
    page.goto(base_url)
    expect(page.locator("html")).to_have_css("font-size", f"{size}px")
    assert page.locator("main > div:first-child :is(h1, p, a)").count() == 4
    touching = {}
    for width in (360, 656, 768, 1024, 1280, 1366, 1536, 1920, 2560):
        page.set_viewport_size({"width": width, "height": 800})
        touching[width] = page.evaluate(TOUCHES_SUN)
    other.close()
    assert not any(touching.values()), touching


@pytest.mark.parametrize(("width", "columns"), [(360, 1), (768, 3), (1280, 3)])
def test_the_three_excerpts_share_the_width(
    page: Page, width: int, columns: int
) -> None:
    page.set_viewport_size({"width": width, "height": 800})
    page.goto("/")
    places = [card.bounding_box() for card in page.get_by_role("article").all()]
    assert len({place["x"] for place in places if place}) == columns
    assert len({round(place["width"]) for place in places if place}) == 1
    # Compact: with one column, two of them fit a phone's screen.
    assert all(place["height"] < 260 for place in places if place)


def test_homepage_asks_the_api_for_nothing(
    page: Page, api: tuple[str, list[str]]
) -> None:
    asked = api[1]
    asked.clear()
    page.goto("/", wait_until="networkidle")
    expect(page.get_by_text("$26,929.52")).to_be_visible()
    # Links that come into view would otherwise prepare their pages.
    page.get_by_role("contentinfo").scroll_into_view_if_needed()
    page.wait_for_load_state("networkidle")
    assert asked == []
    page.goto("/overview", wait_until="networkidle")
    assert asked, "the counter must see the demo's requests"


@pytest.mark.parametrize("width", [360, 1280])
def test_keyboard_reaches_every_link_in_order(page: Page, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 800})
    page.goto("/", wait_until="networkidle")
    for name, address in LINKS:
        page.keyboard.press("Tab")
        focused = page.locator("a:focus")
        expect(focused).to_have_text(name)
        expect(focused).to_have_attribute("href", address)
        # A card's link covers the card, so the card shows the focus.
        target = page.locator("article:has(a:focus), a:focus").first
        bounds = target.bounding_box()
        assert bounds is not None and bounds["height"] >= 44
        on_ink = target.evaluate("e => !!e.closest('section[aria-labelledby=demo]')")
        ring = "rgb(255, 255, 255)" if on_ink else "rgb(11, 11, 11)"
        expect(target).to_have_css("outline-style", "solid")
        expect(target).to_have_css("outline-color", ring)


def test_a_card_opens_its_page_anywhere(page: Page) -> None:
    page.goto("/", wait_until="networkidle")
    page.get_by_role("article").filter(has_text="What was that charge?").click(
        position={"x": 40, "y": 150}
    )
    expect(page.get_by_role("heading", level=1)).to_have_text("Transactions")
    assert page.url.endswith("/transactions")
    page.get_by_role("link", name="aadaa", exact=True).click()
    expect(page.get_by_role("heading", level=1)).to_have_text(
        "Your money, in one clear view."
    )


def test_landscape_settles_once_or_stays_still(page: Page) -> None:
    page.goto("/")
    moves = page.evaluate(MOTION)
    assert len(moves) == 5
    assert all(
        lasts + waits <= 3.5 and times == "1" for _, lasts, waits, times in moves
    )
    page.emulate_media(reduced_motion="reduce")
    assert page.evaluate(MOTION) == []
