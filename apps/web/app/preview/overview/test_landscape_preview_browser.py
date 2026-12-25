"""Check the built Overview with the loading preview's synthetic API."""

from base64 import b64encode
from threading import Event

import pytest
from playwright.sync_api import Locator, Page, Route, expect
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from test_loading_preview_browser import gates, page  # noqa: F401

from tests.finance.postgres import assert_stable_layout, observe_layout_shifts

MOTION = {
    "rise-sun": ["circle", 2800, 0, 62.4],
    "rise-far": ["far", 2000, 0, 15.6],
    "rise-middle": ["middle", 2200, 0, 23.4],
    "rise-near": ["near", 2400, 0, 31.2],
    "glide-birds": ["g", 3200, -66, 19.5],
}


def observe_motion(browser_page: Page, *, pause: bool = False) -> None:
    # Keep finished animations and any restarts, even between Playwright calls.
    browser_page.add_init_script(
        f"const pauseLandscape = {str(pause).lower()};"
        """
        window.visits = new Map();
        function sampleLandscape() {
            const svg = document.querySelector('svg.landscape');
            if (svg) {
                if (!visits.has(svg)) visits.set(svg, new Set());
                const seen = visits.get(svg);
                for (const a of svg.getAnimations({subtree: true})) {
                    if (seen.has(a)) continue;
                    seen.add(a);
                    if (pauseLandscape) a.pause();
                }
            }
            requestAnimationFrame(sampleLandscape);
        }
        requestAnimationFrame(sampleLandscape);
        """
    )


def capture_motion(svg: Locator) -> None:
    expect(svg).to_be_visible()
    try:
        svg.page.wait_for_function(
            "n => visits.get(document.querySelector('svg.landscape'))?.size >= n",
            arg=len(MOTION),
            timeout=2500,
        )
    except PlaywrightTimeoutError:
        seen = svg.evaluate(
            "svg => Array.from(visits.get(svg) ?? [], a => a.animationName)"
        )
        pytest.fail(
            f"Expected {len(MOTION)} landscape animations within 2.5s, saw {seen}"
        )
    assert svg.evaluate("""svg => {
        window.motion = [...visits.get(svg)];
        return motion.length;
    }""") == len(MOTION)


def max_channel_delta(browser_page: Page, first: bytes, second: bytes) -> int:
    delta: int = browser_page.evaluate(
        """async screenshots => {
            const [a, b] = await Promise.all(screenshots.map(async png => {
                const image = new Image();
                image.src = 'data:image/png;base64,' + png;
                await image.decode();
                const canvas = document.createElement('canvas');
                canvas.width = image.naturalWidth;
                canvas.height = image.naturalHeight;
                const context = canvas.getContext('2d');
                context.drawImage(image, 0, 0);
                return context.getImageData(0, 0, canvas.width, canvas.height);
            }));
            if (a.width !== b.width || a.height !== b.height)
                throw new Error('Landscape screenshot dimensions differ');
            let maximum = 0;
            for (let i = 0; i < a.data.length; i++)
                maximum = Math.max(maximum, Math.abs(a.data[i] - b.data[i]));
            return maximum;
        }""",
        [b64encode(png).decode("ascii") for png in (first, second)],
    )
    return delta


@pytest.mark.parametrize("width", [1440, 390])
def test_settle_once(
    page: Page,  # noqa: F811
    gates: dict[str, Event],  # noqa: F811
    width: int,
) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    page.emulate_media(reduced_motion="no-preference")
    observe_motion(page)
    observe_layout_shifts(page)
    for gate in gates.values():
        gate.set()
    page.goto("/overview", wait_until="commit")
    svg = page.locator("svg.landscape")
    capture_motion(svg)
    expect(svg).to_have_attribute("aria-hidden", "true")
    effects = svg.evaluate("""svg => {
        return motion.map(a => {
            const target = a.effect.target;
            const {duration, iterations, delay} = a.effect.getTiming();
            const properties = new Set(a.effect.getKeyframes().flatMap(Object.keys));
            for (const key of ['offset', 'computedOffset', 'easing', 'composite'])
                properties.delete(key);
            return [a.animationName, target.dataset.hill || target.localName,
                duration, iterations, delay, [...properties].sort()];
        });
    }""")
    assert len(effects) == len(MOTION)
    assert {effect[0] for effect in effects} == MOTION.keys()
    for name, target, duration, iterations, delay, properties in effects:
        assert [target, duration] == MOTION[name][:2]
        assert (iterations, delay) == (1, 0)
        assert properties == (
            ["opacity", "transform"] if name == "glide-birds" else ["transform"]
        )
    assert svg.locator(".fill-ink").evaluate("""el => !el.getAnimations().length &&
        motion.every(a => a.effect.target !== el)""")
    page.wait_for_function(
        "motion.every(a => a.playState === 'finished')", timeout=3500
    )
    # Measure from the first start even if Playwright resumed after the last frame.
    assert page.evaluate("""() => {
        const first = Math.min(...motion.map(a => a.startTime));
        return motion.every(a =>
            a.startTime + a.effect.getComputedTiming().endTime - first <= 3500);
    }""")
    assert svg.evaluate("""svg => !svg.getAnimations({subtree: true}).length &&
        visits.get(svg).size === motion.length""")
    assert_stable_layout(page)
    card = page.locator(".scene h2").locator("..")
    assert card.evaluate("""card => {
        const {x, y, width, height} = card.getBoundingClientRect();
        return card.contains(document.elementFromPoint(x+width-20, y+height-20));
    }""")
    hide_card = ".scene { visibility: hidden; }"
    settled = svg.screenshot(style=hide_card)

    page.emulate_media(reduced_motion="reduce")
    page.add_init_script("""
        window.started = [];
        document.addEventListener('animationstart', e => {
            if (e.target.closest('.landscape')) started.push(e.animationName);
        });
    """)
    page.reload(wait_until="commit")
    expect(svg).to_be_visible()
    assert svg.evaluate("svg => !svg.getAnimations({subtree: true}).length")
    assert_stable_layout(page)
    still = svg.screenshot(style=hide_card)
    assert svg.evaluate("svg => visits.get(svg).size === 0")
    # Chromium can keep pixels it drew during the animation, which leaves the edge of a
    # bird up to 29 levels off. The one-pixel shifts below must still stand out.
    tolerance = 32
    assert max_channel_delta(page, settled, still) <= tolerance
    assert page.evaluate("started") == []

    # Convert one screen pixel to SVG units at each viewport width.
    offset = svg.evaluate("svg => 1 / svg.getScreenCTM().d")
    hills = ("[data-hill=far]", "[data-hill=middle]", "[data-hill=near]")
    for part in ("circle", *hills, "g"):
        shift = f".landscape > {part} {{ transform: translateY({offset}px); }}"
        moved = svg.screenshot(style=hide_card + shift)
        assert max_channel_delta(page, still, moved) > tolerance, part


@pytest.mark.parametrize("width", [1440, 390])
def test_hill_edges(
    page: Page,  # noqa: F811
    gates: dict[str, Event],  # noqa: F811
    width: int,
) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    observe_motion(page, pause=True)
    for gate in gates.values():
        gate.set()
    page.goto("/overview", wait_until="commit")
    svg = page.locator("svg.landscape")
    capture_motion(svg)
    starts = svg.evaluate("""svg => {
        return Object.fromEntries(motion.map(a => {
            a.currentTime = 0;
            const style = getComputedStyle(a.effect.target);
            const matrix = new DOMMatrix(style.transform);
            return [a.animationName, [matrix.e, matrix.f, Number(style.opacity)]];
        }));
    }""")
    assert starts.keys() == MOTION.keys()
    for name, (_, _, x, y) in MOTION.items():
        assert starts[name] == pytest.approx([x, y, int(name != "glide-birds")])

    for ms in (0, 100, 400, 1000, 2000, 2400, 3200):
        # Probe each fill separately so another hill cannot hide a short edge.
        assert svg.evaluate(
            """(svg, ms) => {
            for (const a of motion) a.currentTime = ms;
            return [...svg.querySelectorAll('[data-hill]')].every(hill => {
                const local = hill.getScreenCTM().inverse()
                    .multiply(svg.getScreenCTM());
                const filled = (x, y) => hill.isPointInFill(
                    new DOMPoint(x, y).matrixTransform(local));
                // Start inside each slope at its lowest position.
                const left = hill.dataset.hill === 'near' ? 280 : 20;
                for (let x = left; x < 660; x++)
                    if (!filled(x, 389.9)) return false;
                for (let y = 330; y < 390; y++)
                    if (!filled(659.9, y)) return false;
                return true;
            });
        }""",
            ms,
        ), ms


def assert_same_visit(svg: Locator) -> None:
    assert svg.evaluate("""svg => svg === window.original &&
        visits.get(svg).size === motion.length &&
        svg.getAnimations({subtree: true}).every(a => motion.includes(a))""")


def test_menu_handover_and_retry(
    page: Page,  # noqa: F811
    gates: dict[str, Event],  # noqa: F811
) -> None:
    gates["fail_once"] = Event()
    observe_motion(page)
    page.goto("/settings", wait_until="networkidle")
    nav = page.get_by_role("navigation", name="Main")
    overview = nav.get_by_role("link", name="Overview")
    # Let Next prefetch the layout, then hold the page response at the menu click.
    held: list[Route] = []
    page.route("**/overview?_rsc=*", lambda route: held.append(route))
    overview.click()
    loading = page.get_by_text("Loading net worth…", exact=True)
    expect(loading).to_be_visible()
    expect(loading).not_to_have_attribute("role", "status")
    svg = page.locator("svg.landscape")
    capture_motion(svg)
    svg.evaluate("svg => window.original = svg")
    assert held
    page.unroute("**/overview?_rsc=*")
    expect(loading).to_have_attribute("role", "status")
    assert_same_visit(svg)
    gates["cash-flow"].set()
    gates["overview"].set()
    retry = page.get_by_role("button", name="Try again: Net worth")
    expect(retry).to_be_visible()
    assert_same_visit(svg)
    retry.click()
    expect(loading).to_be_visible()
    assert_same_visit(svg)
    gates["overview"].set()
    scene = page.locator(".scene")
    expect(scene).to_contain_text("$1,300.00")
    assert_same_visit(svg)
    scene.locator("summary").click()
    expect(scene.locator("details[open]")).to_be_visible()
    assert_same_visit(svg)
    gates["accounts"].set()
    expect(scene).to_contain_text("Accounts: Synthetic savings")
    assert_same_visit(svg)
    assert svg.locator("..").bounding_box() == scene.bounding_box()
    nav.get_by_role("link", name="Settings").click()
    expect(svg).to_have_count(0)
    overview.click()
    capture_motion(svg)
    assert svg.evaluate("svg => svg !== window.original && visits.size === 2")
