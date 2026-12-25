"""Check the net worth hills in the built Overview with the loading preview's API."""

from calendar import monthrange
from collections.abc import Iterator
from threading import Event
from typing import Any

import pytest
from playwright.sync_api import FloatRect, Locator, Page, expect
from test_loading_preview_browser import RESPONSES, gates, page  # noqa: F401

from tests.finance.postgres import assert_stable_layout, observe_layout_shifts

UNKNOWN = {"amount": None, "percent": None}
AMOUNTS = (
    "19012.52 19309.38 19139.24 19614.21 20819.03 21651.49 22157.49 - "
    "23730.34 24467.59 24987.14 21429.52 21429.52"
).split()


def month(index: int, amount: str) -> dict[str, Any]:
    year, number = 2025 + index // 12, index % 12 + 1
    period = f"{year}-{number:02}"
    return {
        "period": period,
        "day": f"{period}-{monthrange(year, number)[1]}",
        "amount": None if amount == "-" else amount,
        "partial": index == 9,
        "change": {"amount": "737.25", "percent": "3.11"} if index == 9 else UNKNOWN,
        "change_to_end": UNKNOWN
        if amount == "-"
        else {"amount": "-3038.07", "percent": "-12.42"},
    }


@pytest.fixture(autouse=True)
def history(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    points = [month(index, amount) for index, amount in enumerate(AMOUNTS)]
    report = {"net_worth": "21429.52", "history": points}
    monkeypatch.setitem(RESPONSES, "overview", RESPONSES["overview"] | report)  # type: ignore[operator]
    yield


@pytest.fixture
def ready(page: Page, gates: dict[str, Event]) -> Page:  # noqa: F811
    for gate in gates.values():
        gate.set()
    return page


def box(locator: Locator) -> FloatRect:
    bounds = locator.bounding_box()
    assert bounds
    return bounds


def tile(tab: Page) -> Locator:
    return tab.locator(".scene > div").first


def slider(tab: Page) -> Locator:
    return tab.get_by_role("slider", name="Net worth by month")


def point_at(tab: Page, index: int) -> None:
    bounds = box(slider(tab))
    x = bounds["x"] + bounds["width"] * (0.09 + 0.81 * index / 12)
    tab.mouse.move(x, bounds["y"] + 60)


@pytest.mark.parametrize("width", [1280, 360])
def test_pointing_at_a_month(ready: Page, width: int) -> None:
    ready.set_viewport_size({"width": width, "height": 900})
    ready.emulate_media(reduced_motion="reduce")
    ready.goto("/overview", wait_until="networkidle")
    top, line = tile(ready), ready.locator("[data-part=selected]")
    sun = ready.locator(".hills-sun")
    expect(top).to_contain_text("+$300.00 (+30.00%) since Nov 30, 2025")
    expect(line).to_have_count(0)
    place, size = box(sun), box(top)

    point_at(ready, 9)
    expect(top.get_by_role("heading")).to_have_text("Net worth, Oct 2025 (partial)")
    expect(top).to_contain_text("$24,467.59")
    expect(top).to_contain_text("+$737.25 (+3.11%) from Sep 2025")
    expect(line).to_have_count(1)
    point_at(ready, 7)
    expect(top.get_by_role("heading")).to_have_text("Net worth, Aug 2025")
    expect(top).to_contain_text("UnavailableNo data for Aug 2025")
    expect(line).to_have_count(1)
    point_at(ready, 8)
    expect(top).to_contain_text("No figure for Aug 2025 to compare")
    point_at(ready, 10)
    expect(top).to_contain_text("Not compared with Oct 2025, when other accounts")
    # The sun is the only circle, and neither it nor the tile moves.
    expect(top.locator("circle")).to_have_count(1)
    assert box(sun) == place and box(top) == size

    ready.mouse.move(1, 1)
    expect(top.get_by_role("heading")).to_have_text("Net worth")
    expect(top).to_contain_text("$21,429.52")
    expect(line).to_have_count(0)


@pytest.mark.parametrize("width", [1280, 360])
def test_ranges(ready: Page, width: int) -> None:
    ready.set_viewport_size({"width": width, "height": 900})
    ready.emulate_media(reduced_motion="reduce")
    ready.goto("/overview", wait_until="networkidle")
    buttons = ready.get_by_role("group", name="Time range").get_by_role("button")
    expect(buttons).to_have_count(3)
    place, size = box(ready.locator(".hills-sun")), box(tile(ready))
    for name, months, change in (
        ("3M (3 months)", 4, "-$3,038.07 (-12.42%) since Oct 31, 2025"),
        ("6M (6 months)", 7, "-$3,038.07 (-12.42%) since Jul 31, 2025"),
        ("1Y (1 year)", 13, "+$300.00 (+30.00%) since Nov 30, 2025"),
    ):
        button = buttons.and_(ready.get_by_role("button", name=name, exact=True))
        assert box(button)["height"] >= 44 and box(button)["width"] >= 44
        button.click()
        expect(button).to_have_attribute("aria-pressed", "true")
        expect(buttons.and_(ready.locator("[aria-pressed=true]"))).to_have_count(1)
        expect(tile(ready)).to_contain_text(change)
        expect(slider(ready)).to_have_attribute("aria-valuemax", str(months))
        expect(tile(ready)).to_contain_text("High $24,987.14")
        assert box(ready.locator(".hills-sun")) == place
        assert box(tile(ready)) == size
        assert ready.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_months_in_a_shorter_range(ready: Page) -> None:
    ready.goto("/overview", wait_until="networkidle")
    ready.get_by_role("button", name="3M").click()
    slider(ready).focus()
    ready.keyboard.press("Home")
    expect(tile(ready).get_by_role("heading")).to_have_text(
        "Net worth, Oct 2025 (partial)"
    )
    expect(tile(ready)).to_contain_text("$24,467.59+$737.25 (+3.11%) from Sep 2025")
    expect(slider(ready)).to_have_attribute(
        "aria-valuetext",
        "Oct 2025: $24,467.59 (partial). +$737.25 (+3.11%) from Sep 2025",
    )


def test_a_range_without_figures_can_be_left(
    ready: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    points = [month(i, amount if i < 8 else "-") for i, amount in enumerate(AMOUNTS)]
    report = RESPONSES["overview"] | {"history": points}  # type: ignore[operator]
    monkeypatch.setitem(RESPONSES, "overview", report)
    ready.goto("/overview", wait_until="networkidle")
    top = tile(ready)
    ready.get_by_role("button", name="3M").click()
    expect(top).to_contain_text(
        "Change unavailable since Oct 31, 2025, which has no figure"
    )
    expect(top).not_to_contain_text("High")
    # The headline still counts the accounts that have a balance.
    slider(ready).press("End")
    expect(top.get_by_role("heading")).to_have_text("Net worth, Jan 2026 (partial)")
    expect(top).to_contain_text("$21,429.52Not every account has a figure")
    expect(ready.get_by_text("View net worth as a table")).to_be_visible()
    ready.get_by_role("button", name="1Y").click()
    expect(top).to_contain_text("High $22,157.49")


def test_keyboard(ready: Page) -> None:
    ready.goto("/overview", wait_until="networkidle")
    top, hills = tile(ready), slider(ready)
    hills.focus()
    ready.keyboard.press("ArrowLeft")
    expect(top.get_by_role("heading")).to_have_text("Net worth, Dec 2025")
    ready.keyboard.press("Home")
    expect(hills).to_have_attribute("aria-valuenow", "1")
    expect(hills).to_have_attribute(
        "aria-valuetext",
        "Jan 2025: $19,012.52. Not compared with Nov 30, 2025, "
        "when other accounts counted",
    )
    ready.keyboard.press("ArrowLeft")
    expect(hills).to_have_attribute("aria-valuenow", "1")
    ready.keyboard.press("End")
    expect(top.get_by_role("heading")).to_have_text("Net worth, Jan 2026")
    ready.keyboard.press("Escape")
    expect(top.get_by_role("heading")).to_have_text("Net worth")
    ready.keyboard.press("ArrowLeft")
    ready.keyboard.press("Tab")
    expect(top.get_by_role("button", name="3M")).to_be_focused()
    expect(top.get_by_role("heading")).to_have_text("Net worth")


def test_a_touched_month_stays_until_a_tap_elsewhere(ready: Page) -> None:
    browser = ready.context.browser
    assert browser
    ready.goto("/overview")
    address = ready.url
    phone = browser.new_context(
        viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True
    )
    tab = phone.new_page()
    tab.goto(address, wait_until="networkidle")
    heading = tile(tab).get_by_role("heading")
    slider(tab).tap(position={"x": 351 * (0.09 + 0.81 * 9 / 12), "y": 60})
    expect(heading).to_have_text("Net worth, Oct 2025 (partial)")
    tab.wait_for_timeout(300)
    expect(heading).to_have_text("Net worth, Oct 2025 (partial)")
    # iOS keeps the focus when plain text is tapped, so stop it from moving here too.
    tab.evaluate("""document.addEventListener('mousedown', event =>
        event.preventDefault(), true)""")
    tab.get_by_text("As of Dec 31, 2025").first.tap()
    expect(heading).to_have_text("Net worth")
    phone.close()


def test_exact_figures_stay_in_a_table(ready: Page) -> None:
    ready.set_viewport_size({"width": 360, "height": 800})
    ready.goto("/overview", wait_until="networkidle")
    summary = ready.get_by_text("View net worth as a table")
    assert box(summary)["height"] >= 44
    summary.press("Enter")
    table = ready.get_by_role("table").filter(has_text="Aug 2025").first
    expect(table.get_by_role("row")).to_have_count(14)
    expect(table).to_contain_text("Aug 2025UnavailableNo data")
    assert ready.evaluate("document.documentElement.scrollWidth <= innerWidth")


def watch_motion(tab: Page) -> None:
    tab.add_init_script("""
        window.started = [];
        document.addEventListener('animationstart', event => {
            const [effect] = event.target.getAnimations();
            const {duration, delay, iterations} = effect.effect.getTiming();
            started.push([event.animationName, duration, delay, iterations]);
        });
    """)


@pytest.mark.parametrize("width", [1280, 360])
def test_the_scene_settles_once(ready: Page, width: int) -> None:
    ready.set_viewport_size({"width": width, "height": 900})
    ready.emulate_media(reduced_motion="no-preference")
    watch_motion(ready)
    ready.goto("/overview", wait_until="networkidle")
    # They are there on a phone too, unseen when the highest month's label is near.
    names = "started.map(([name]) => name).filter(n => n.startsWith('settle')).sort()"
    expected = ["settle-birds", "settle-hills", "settle-sun"]
    ready.wait_for_function(f"{names}.length >= {len(expected)}")
    for name, duration, delay, iterations in ready.evaluate("started"):
        assert duration + delay <= 3500 and iterations == 1, name
    ready.wait_for_timeout(3500)
    # Nothing starts again when a month or a range is picked.
    point_at(ready, 9)
    for name in ("3M", "1Y"):
        ready.get_by_role("button", name=name).click()
        ready.wait_for_timeout(300)
    assert ready.evaluate(names) == expected
    assert ready.evaluate("""() => document.querySelector('.scene')
        .getAnimations({subtree: true})
        .every(animation => animation instanceof CSSTransition)""")

    ready.emulate_media(reduced_motion="reduce")
    ready.reload(wait_until="networkidle")
    expect(slider(ready)).to_be_visible()
    assert ready.evaluate("started") == []


@pytest.mark.parametrize("width", [1280, 390])
def test_loading_and_failure_keep_the_tile(
    page: Page,  # noqa: F811
    gates: dict[str, Event],  # noqa: F811
    width: int,
) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    observe_layout_shifts(page)
    watch_motion(page)
    gates["fail_once"] = Event()
    page.goto("/overview", wait_until="commit")
    main = page.get_by_role("main")
    loading = main.get_by_role("status").filter(has_text="Loading net worth…")
    expect(loading).to_be_visible()
    expect(page.get_by_role("group", name="Time range")).to_have_count(1)
    expect(page.get_by_role("button", name="3M")).to_have_count(0)
    size = box(tile(page))
    for name in RESPONSES:
        gates[name].set()
    retry = main.get_by_role("button", name="Try again: Net worth", exact=True)
    expect(retry).to_be_visible()
    failed = box(retry.locator("xpath=ancestor::div[contains(@class, 'bg-mint')][1]"))
    assert failed == size
    expect(main.get_by_role("heading", name="Net worth", exact=True)).to_have_count(0)
    retry.click()
    expect(loading).to_be_visible()
    assert box(tile(page)) == size
    gates["overview"].set()
    expect(slider(page)).to_be_visible()
    assert box(tile(page)) == size
    page.wait_for_function("started.some(([name]) => name === 'settle-hills')")
    page.wait_for_timeout(300)
    assert sorted(
        name for name, *_ in page.evaluate("started") if name.startswith("settle")
    ) == ["settle-birds", "settle-hills", "settle-sun"]

    page.reload(wait_until="networkidle")
    expect(slider(page)).to_be_visible()
    assert_stable_layout(page)


def test_forced_colors_keep_the_labels(ready: Page) -> None:
    ready.emulate_media(forced_colors="active", color_scheme="light")
    ready.goto("/overview", wait_until="networkidle")
    names = slider(ready).get_by_text("Nov", exact=True)
    text, behind = names.evaluate("""el => [getComputedStyle(el).color,
        getComputedStyle(el.parentElement).backgroundColor]""")
    assert text != behind and behind != "rgba(0, 0, 0, 0)"


def test_hills_at_large_text(ready: Page) -> None:
    ready.set_viewport_size({"width": 320, "height": 800})
    ready.goto("/overview", wait_until="networkidle")
    ready.add_style_tag(content="html { font-size: 200% }")
    expect(tile(ready)).to_contain_text("$21,429.52")
    assert ready.evaluate("document.documentElement.scrollWidth <= innerWidth")
    bounds = box(slider(ready))
    assert bounds["height"] >= 200
