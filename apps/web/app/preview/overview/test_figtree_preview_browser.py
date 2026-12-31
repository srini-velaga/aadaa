"""Check the built overview while the local font and account names are in flight."""

from threading import Event

from playwright.sync_api import Page, Route, expect
from test_loading_preview_browser import gates, page  # noqa: F401


def test_late_font_and_names(page: Page, gates: dict[str, Event]) -> None:  # noqa: F811
    page.set_viewport_size({"width": 360, "height": 800})
    fonts: list[Route] = []
    page.route("**/*.woff2", lambda route: fonts.append(route))
    gates["overview"].set()
    gates["cash-flow"].set()
    gates["alerts"].set()
    page.goto("/overview", wait_until="commit")
    scene = page.locator(".scene")
    summary = scene.locator("summary").first
    expect(summary).to_be_visible()
    summary.press("Enter")
    expect(scene.get_by_text("One balance is missing.")).to_be_visible()
    expect(scene.get_by_text("Accounts: Synthetic savings")).to_have_count(0)
    gates["accounts"].set()
    expect(scene.get_by_text("Accounts: Synthetic savings")).to_be_visible()
    tile = page.get_by_role("region", name="Accounts", exact=True)
    expect(tile).to_contain_text("Synthetic savings")
    height = tile.evaluate("e => e.offsetHeight")
    assert fonts
    page.unroute("**/*.woff2")
    page.evaluate("document.fonts.ready.then(() => true)")
    assert page.evaluate(
        "[...document.fonts].some(f => "
        "/figtree/i.test(f.family) && f.status === 'loaded')"
    )
    assert tile.evaluate("e => e.offsetHeight") == height
    expect(scene.locator("details[open]")).to_have_count(1)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.goto("/trends", wait_until="networkidle")
    page.get_by_text("Period totals", exact=True).click()
    chart = page.get_by_role("region", name="Cash flow").get_by_role("slider").first
    labels = chart.locator("svg text")
    expect(labels.first).to_be_visible()
    assert labels.evaluate_all("""nodes => nodes.every(node => {
        const box = node.getBoundingClientRect();
        const svg = node.ownerSVGElement.getBoundingClientRect();
        return /figtree/i.test(getComputedStyle(node).fontFamily)
            && box.left >= svg.left - 1 && box.right <= svg.right + 1;
    })""")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
