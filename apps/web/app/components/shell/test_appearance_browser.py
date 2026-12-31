"""The light and dark appearance, with synthetic data and no backend."""

import re
from collections.abc import Iterator

import pytest
from playwright.sync_api import Browser, Page, expect, sync_playwright

from tests.finance.postgres import (
    assert_stable_layout,
    observe_layout_shifts,
    web_server,
)

LIGHT = "rgb(238, 242, 240)"
DARK = "rgb(15, 20, 18)"
# Behind the public pages, which stand in the sky.
DARK_SKY = "rgb(18, 57, 47)"
BACKGROUND = "getComputedStyle(document.body).backgroundColor"
# Every background that the browser was about to draw, from the first one on.
DRAWN = """
    window.drawn = [];
    (function look() {
        if (document.body) {
            const color = getComputedStyle(document.body).backgroundColor;
            if (window.drawn.at(-1) !== color) window.drawn.push(color);
        }
        requestAnimationFrame(look);
    })();
"""
# Text whose contrast with the nearest background is under 4.5, except on drawings.
FAINT = """() => {
  const canvas = document.createElement("canvas").getContext("2d", {
    willReadFrequently: true });
  const read = (colors) => {
    canvas.clearRect(0, 0, 1, 1);
    for (const color of colors) {
      canvas.fillStyle = color;
      canvas.fillRect(0, 0, 1, 1);
    }
    return [...canvas.getImageData(0, 0, 1, 1).data];
  };
  const light = ([r, g, b]) => [r, g, b].map((v) => v / 255)
    .map((v) => v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)
    .reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0);
  const found = [];
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const element = walker.currentNode.parentElement;
    if (!walker.currentNode.data.trim() || !element.checkVisibility({
      visibilityProperty: true, opacityProperty: true })) continue;
    if (element.closest("svg, script, style, .sr-only, [role=slider]")) continue;
    const behind = [];
    for (let e = element; e; e = e.parentElement) {
      behind.unshift(getComputedStyle(e).backgroundColor);
      if (read([behind[0]])[3] === 255) break;
    }
    const color = getComputedStyle(element).color;
    const [a, b] = [light(read(behind)), light(read([...behind, color]))];
    const ratio = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
    if (ratio < 4.5)
      found.push([walker.currentNode.data.trim(), color, behind[0],
                  ratio.toFixed(2)].join(" | "));
  }
  return found;
}"""


@pytest.fixture(scope="module")
def base_url() -> Iterator[str]:
    with web_server("http://127.0.0.1:1") as url:
        yield url


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        chromium = playwright.chromium.launch()
        yield chromium
        chromium.close()


@pytest.fixture
def page(browser: Browser, base_url: str) -> Iterator[Page]:
    context = browser.new_context(base_url=base_url)
    context.add_init_script(DRAWN)
    tab = context.new_page()
    problems: list[str] = []
    tab.on("pageerror", lambda error: problems.append(str(error)))
    yield tab
    context.close()
    assert not problems


def choose(page: Page, name: str) -> None:
    page.get_by_role("radio", name=name, exact=True).press("Space")
    expect(page.get_by_role("radio", name=name, exact=True)).to_be_checked()


@pytest.mark.parametrize("width", [360, 1280])
def test_a_choice_survives_reloads_and_routes_without_a_flash(
    page: Page, width: int
) -> None:
    page.set_viewport_size({"width": width, "height": 800})
    page.goto("/settings")
    expect(page.get_by_role("radio", name="System", exact=True)).to_be_checked()
    assert page.evaluate(BACKGROUND) == LIGHT
    choose(page, "Dark")
    assert page.evaluate(BACKGROUND) == DARK
    assert page.evaluate("({...localStorage})") == {"aadaa-appearance": "dark"}
    observe_layout_shifts(page)
    page.reload(wait_until="networkidle")
    expect(page.get_by_role("radio", name="Dark", exact=True)).to_be_checked()
    assert page.evaluate("drawn") == [DARK]
    assert_stable_layout(page)
    page.get_by_role("link", name="Overview", exact=True).click()
    expect(page).to_have_url(re.compile("/overview$"))
    for path, color in (("/", DARK), ("/privacy", DARK_SKY)):
        page.goto(path)
        assert page.evaluate("drawn") == [color]
    # Back to the device, which is light, and nothing stays behind.
    page.goto("/settings")
    choose(page, "System")
    assert page.evaluate(BACKGROUND) == LIGHT
    assert page.evaluate("({...localStorage})") == {}


def test_the_device_decides_until_someone_chooses(page: Page) -> None:
    page.emulate_media(color_scheme="dark")
    page.goto("/settings")
    assert page.evaluate("drawn") == [DARK]
    page.emulate_media(color_scheme="light")
    expect(page.locator("body")).to_have_css("background-color", LIGHT)
    page.emulate_media(color_scheme="dark")
    choose(page, "Light")
    assert page.evaluate(BACKGROUND) == LIGHT
    # Another tab follows at once.
    other = page.context.new_page()
    other.emulate_media(color_scheme="dark")
    other.goto("/settings")
    assert other.evaluate("drawn") == [LIGHT]
    choose(other, "Dark")
    expect(page.locator("body")).to_have_css("background-color", DARK)
    expect(page.get_by_role("radio", name="Dark", exact=True)).to_be_checked()


def test_a_browser_that_blocks_storage_follows_the_device(page: Page) -> None:
    page.add_init_script(
        "Object.defineProperty(window, 'localStorage',"
        " { get() { throw new DOMException('blocked') } })"
    )
    page.emulate_media(color_scheme="dark")
    page.goto("/settings")
    assert page.evaluate(BACKGROUND) == DARK
    choose(page, "Light")
    assert page.evaluate(BACKGROUND) == LIGHT


def test_a_changed_device_keeps_the_selected_month(page: Page) -> None:
    page.goto("/preview/investments", wait_until="networkidle")
    slider = page.get_by_role("slider").first
    slider.press("ArrowLeft")
    chosen = slider.get_attribute("aria-valuetext")
    page.emulate_media(color_scheme="dark")
    expect(page.locator("body")).to_have_css("background-color", DARK)
    expect(slider).to_have_attribute("aria-valuetext", chosen or "")


# The app's own pages fail to load here, and the previews have made-up figures.
PAGES = [
    "/",
    "/privacy",
    "/settings",
    "/overview",
    "/trends",
    "/transactions",
    "/preview/alerts?fixture=all",
    "/preview/auth",
    "/preview/card-rewards",
    "/preview/cash-flow",
    "/preview/charts",
    "/preview/investments",
    "/preview/looking-ahead",
    "/preview/manual-accounts",
    "/preview/transactions",
]


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("path", PAGES)
def test_text_is_readable(page: Page, path: str, scheme: str) -> None:
    page.emulate_media(
        color_scheme="dark" if scheme == "dark" else "light", reduced_motion="reduce"
    )
    page.goto(path, wait_until="networkidle")
    assert page.evaluate(FAINT) == []
    for summary in page.get_by_role("main").locator("summary:visible").all():
        summary.click()
        # In Settings, each one closes the one before it.
        assert page.evaluate(FAINT) == []


def test_the_cash_flow_view_is_readable(page: Page) -> None:
    page.emulate_media(color_scheme="dark", reduced_motion="reduce")
    page.goto("/preview/cash-flow", wait_until="networkidle")
    page.get_by_role("link", name="normal", exact=True).click()
    page.get_by_role("button", name="Expand cash flow").click()
    view = page.get_by_role("dialog", name="Cash flow")
    for name in ("Compare", "Flow"):
        view.get_by_role("button", name=name, exact=True).click()
        assert page.evaluate(FAINT) == []


def test_forced_colors_keep_the_choice_visible(page: Page) -> None:
    page.emulate_media(forced_colors="active", color_scheme="dark")
    page.goto("/settings")
    chosen = page.locator("label").filter(has_text="System")
    other = page.locator("label").filter(has_text="Light")
    edge = "e => getComputedStyle(e).borderTopColor"
    assert chosen.evaluate(edge) != other.evaluate(edge)
    expect(page.get_by_role("img", name="aadaa").first).to_be_visible()
