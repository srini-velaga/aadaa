"""Check the net worth hills in the built Overview with the loading preview's API."""

import re
from calendar import monthrange
from collections.abc import Sequence
from datetime import date, timedelta
from threading import Event
from typing import Any

import pytest
from playwright.sync_api import FloatRect, Locator, Page, expect
from test_loading_preview_browser import RESPONSES, gates, page  # noqa: F401

from tests.finance.postgres import (
    assert_stable_layout,
    observe_layout_shifts,
    wait_until,
)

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


# As the other tests see them, before this file answers by range.
REPORTS = {name: RESPONSES[name] for name in ("overview", "cash-flow")}


def answers(amounts: Sequence[str] = AMOUNTS) -> dict[str, Any]:
    """Reports that follow the range of a request, from January 2025 without one."""
    points = [month(index, amount) for index, amount in enumerate(amounts)]
    overview = REPORTS["overview"] | {"net_worth": "21429.52"}
    cash_flow = REPORTS["cash-flow"]

    def worth(query: dict[str, str]) -> dict[str, Any]:
        start = query.get("start", "2025-01-01")
        since = date.fromisoformat(start) - timedelta(days=1)
        history = [point for point in points if point["day"] >= start]
        if query.get("interval") == "day":
            days = (date(2025, 12, 1) + timedelta(days=i) for i in range(32))
            history = [
                points[-1] | {"period": day.isoformat(), "day": day.isoformat()}
                for day in days
            ]
        before = [point for point in points if point["day"] == since.isoformat()]
        baseline = before[0]["amount"] if before else "1000"
        change = {"since": since.isoformat(), "baseline": baseline}
        if baseline is None:
            change |= UNKNOWN
        elif before:
            change |= before[0]["change_to_end"]
        else:
            change |= {"amount": "300", "percent": "30.00"}
        return overview | {
            "history": history,
            "change": change,
            "interval": query.get("interval", "month"),
        }

    def flow(query: dict[str, str]) -> dict[str, Any]:
        first = int(query.get("start", "2025-01")[-2:])
        spent = {"income": "100", "spending": "5", "net": "95"}
        months = [
            {"period": f"2025-{number:02}", **spent, "partial": True}
            for number in range(first, 13)
        ]
        total = {"income": str(100 * len(months)), "spending": "5", "net": "95"}
        return cash_flow | {"months": months, "total": total}

    return {"overview": worth, "cash-flow": flow}


@pytest.fixture(autouse=True)
def history(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, answer in answers().items():
        monkeypatch.setitem(RESPONSES, name, answer)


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


def picked(tab: Page) -> Locator:
    """The line about one month, below the total that stays."""
    return tile(tab).locator("[data-part=picked]")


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
    expect(top).to_contain_text("+$300.00 (+30.00%) since Dec 31, 2024")
    expect(line).to_have_count(0)
    place, size = box(sun), box(top)

    point_at(ready, 9)
    expect(picked(ready)).to_have_text("Oct 2025 (partial): $24,467.59")
    expect(top).to_contain_text("$21,429.52")
    expect(top).to_contain_text("+$737.25 (+3.11%) from Sep 2025")
    expect(line).to_have_count(1)
    point_at(ready, 7)
    expect(picked(ready)).to_have_text("Aug 2025: Unavailable")
    expect(top).to_contain_text("Unavailable No data for Aug 2025")
    expect(line).to_have_count(1)
    point_at(ready, 8)
    expect(top).to_contain_text("No figure for Aug 2025 to compare")
    point_at(ready, 10)
    expect(top).to_contain_text("Not compared with Oct 2025, when other accounts")
    # The sun is the only circle, and neither it nor the tile moves.
    expect(top.locator("circle")).to_have_count(1)
    assert box(sun) == place and box(top) == size

    ready.mouse.move(1, 1)
    expect(picked(ready)).to_have_count(0)
    expect(top).to_contain_text("$21,429.52")
    expect(line).to_have_count(0)


# What the sun touches: the lines of text in the tile, and the hills below it.
TOUCHED = """() => {
    const box = (el) => el.getBoundingClientRect();
    const sun = box(document.querySelector('.hills-sun circle'));
    const [x, y, r] = [sun.x + sun.width / 2, sun.y + sun.height / 2, sun.width / 2];
    const touched = box(document.querySelector('.hills')).top < sun.bottom
        ? ['the hills'] : [];
    const texts = document.createTreeWalker(
        document.querySelector('.scene > div'), NodeFilter.SHOW_TEXT);
    while (texts.nextNode()) {
        const range = document.createRange();
        range.selectNodeContents(texts.currentNode);
        for (const {left, right, top, bottom, width} of range.getClientRects()) {
            const near = [Math.max(left, Math.min(x, right)) - x,
                Math.max(top, Math.min(y, bottom)) - y];
            if (width > 1 && Math.hypot(...near) < r) touched.push(range.toString());
        }
    }
    return touched;
}"""


@pytest.mark.parametrize("width", [1280, 1024, 768, 640, 390, 320])
def test_nothing_covers_the_sun(
    ready: Page, monkeypatch: pytest.MonkeyPatch, width: int
) -> None:
    ready.set_viewport_size({"width": width, "height": 900})
    ready.emulate_media(reduced_motion="reduce")
    rising = [str(100000 + 9000 * index) for index in range(13)]
    for amounts in (rising, rising[::-1], ["-"] * 12 + ["-133256.2095"]):
        worth = answers(amounts)["overview"]
        report = {"net_worth": amounts[-1]}
        monkeypatch.setitem(
            RESPONSES,
            "overview",
            lambda query, worth=worth, report=report: worth(query) | report,
        )
        ready.goto("/overview", wait_until="networkidle")
        assert ready.evaluate(TOUCHED) == []
        # A single figure has no hills.
        if amounts[0] == "-":
            continue
        point_at(ready, 9)
        expect(picked(ready)).to_contain_text("Oct 2025")
        assert ready.evaluate(TOUCHED) == []
        assert ready.evaluate("document.documentElement.scrollWidth <= innerWidth")


def period(tab: Page, name: str) -> Locator:
    return tab.get_by_role("group", name="Period").get_by_role("button", name=name)


@pytest.mark.parametrize("width", [1280, 640, 360])
def test_net_worth_follows_the_period(ready: Page, width: int) -> None:
    ready.set_viewport_size({"width": width, "height": 900})
    ready.emulate_media(reduced_motion="reduce")
    ready.goto("/overview", wait_until="networkidle")
    group = ready.get_by_role("group", name="Period")
    # Here the year to date is the whole year.
    expect(group.get_by_role("button")).to_have_count(3)
    expect(period(ready, "1Y")).to_have_attribute("aria-pressed", "true")
    title = ready.get_by_role("heading", name="Overview", exact=True)
    if width > 360:
        assert box(title)["y"] < box(group)["y"] + box(group)["height"]
        assert box(group)["y"] + box(group)["height"] <= box(tile(ready))["y"]
    place, size = box(ready.locator(".hills-sun")), box(tile(ready))
    for name, points, change in (
        ("1M (latest month)", 32, "(-12.42%) since Nov 30, 2025"),
        ("3M (latest 3 months)", 4, "(-12.42%) since Sep 30, 2025"),
        ("1Y (latest 12 months)", 13, "+$300.00 (+30.00%) since Dec 31"),
    ):
        button = group.get_by_role("button", name=name, exact=True)
        assert box(button)["height"] >= 44 and box(button)["width"] >= 44
        button.focus()
        ready.keyboard.press("Enter")
        expect(tile(ready)).to_contain_text(change)
        expect(button).to_be_focused()
        expect(button).to_have_attribute("aria-pressed", "true")
        expect(group.locator("[aria-pressed=true]")).to_have_count(1)
        hills = ready.get_by_role("slider", name=re.compile("Net worth by"))
        expect(hills).to_have_attribute("aria-valuemax", str(points))
        assert box(ready.locator(".hills-sun")) == place
        assert box(tile(ready)) == size
        assert ready.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_the_old_figures_stay_until_the_new_ones_arrive(
    ready: Page,
    gates: dict[str, Event],  # noqa: F811
) -> None:
    ready.set_viewport_size({"width": 360, "height": 800})
    ready.goto("/overview", wait_until="networkidle")
    gates["overview"].clear()
    ready.evaluate("scrollTo(0, 40)")
    period(ready, "3M").click()
    expect(period(ready, "3M")).to_have_attribute("aria-pressed", "true")
    status = ready.get_by_role("status").filter(has_text="latest 3 months")
    expect(status).to_have_text("Loading the latest 3 months…")
    ready.wait_for_timeout(300)
    expect(tile(ready)).to_contain_text("since Dec 31, 2024")
    expect(ready.get_by_role("main").get_by_text("Loading net")).to_have_count(0)
    gates["overview"].set()
    expect(tile(ready)).to_contain_text("since Sep 30, 2025")
    expect(status).to_have_text("Net worth is for the latest 3 months.")
    assert ready.evaluate("scrollY") == 40


def with_january() -> Any:
    """Cash flow once January has begun, which the page did not know at first."""
    december = answers()["cash-flow"]

    def january(query: dict[str, str]) -> dict[str, Any]:
        if query.get("start") == "2026-01":
            report = december({"start": "2025-12"})
            return report | {"months": [report["months"][0] | {"period": "2026-01"}]}
        report = december(query)
        months = report["months"]
        return report | {"months": [*months, months[0] | {"period": "2026-01"}]}

    return january


def totals(tab: Page) -> tuple[Locator, Locator]:
    """Opens the rolling totals of Trends, with their own choice of period."""
    tab.goto("/trends", wait_until="networkidle")
    tab.get_by_text("Period totals", exact=True).click()
    group = tab.get_by_role("group", name="Rolling period")
    return group, tab.get_by_role("region", name="Cash flow", exact=True)


@pytest.mark.parametrize("width", [1280, 360])
def test_totals_follow_their_period(
    ready: Page,
    gates: dict[str, Event],  # noqa: F811
    width: int,
) -> None:
    ready.set_viewport_size({"width": width, "height": 900})
    group, flow = totals(ready)
    spending = ready.get_by_role("region", name="Spending", exact=True)
    for name, first in (("1M", "Dec"), ("3M", "Oct"), ("YTD", "Jan"), ("1Y", "Jan")):
        button = group.get_by_role("button", name=name)
        assert box(button)["height"] >= 44 and box(button)["width"] >= 44
        button.press("Enter")
        for region in (spending, flow):
            expect(region).to_contain_text(f"{first} 1, 2025 to Dec 31, 2025")
        assert ready.evaluate("document.documentElement.scrollWidth <= innerWidth")
    gates["cash-flow"].clear()
    group.get_by_role("button", name="3M").click()
    status = ready.get_by_role("status").filter(has_text="latest 3 months")
    expect(status).to_have_text("Loading the latest 3 months…")
    expect(flow).to_contain_text("Jan 1, 2025 to Dec 31, 2025")
    gates["cash-flow"].set()
    expect(flow).to_contain_text("Oct 1, 2025 to Dec 31, 2025")


def test_totals_can_be_tried_again(
    ready: Page,
    gates: dict[str, Event],  # noqa: F811
) -> None:
    group, flow = totals(ready)
    gates["down_cash-flow"] = Event()
    group.get_by_role("button", name="1M").click()
    again = ready.get_by_role("button", name="Try again: Period totals")
    expect(again).to_be_visible()
    del gates["down_cash-flow"]
    again.click()
    expect(flow).to_contain_text("Dec 1, 2025 to Dec 31, 2025")


def test_totals_keep_their_length_when_data_arrives(
    ready: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    group, flow = totals(ready)
    monkeypatch.setitem(RESPONSES, "cash-flow", with_january())
    group.get_by_role("button", name="YTD").click()
    expect(flow).to_contain_text("Jan 1, 2026 to Jan 1, 2026. January is not over.")
    # The year is read again too, and not from when the page opened.
    group.get_by_role("button", name="1Y").click()
    expect(flow).to_contain_text(re.compile("2025 to Jan 1, 2026. January is not over"))


def test_a_period_that_failed_can_be_tried_again(
    ready: Page,
    gates: dict[str, Event],  # noqa: F811
) -> None:
    ready.goto("/overview", wait_until="networkidle")
    gates["fail_once"] = Event()
    period(ready, "1M").click()
    again = ready.get_by_role("button", name="Try again: Net worth", exact=True)
    expect(again).to_be_visible()
    gates["overview"].set()
    again.click()
    expect(tile(ready)).to_contain_text("since Nov 30, 2025")
    expect(ready.get_by_role("slider", name="Net worth by day")).to_be_visible()


def test_a_period_without_the_first_cash_flow(
    ready: Page,
    gates: dict[str, Event],  # noqa: F811
) -> None:
    gates["fail_cash-flow"] = Event()
    ready.goto("/overview", wait_until="networkidle")
    again = ready.get_by_role("button", name="Try again: This month")
    expect(again).to_be_visible()
    # The latest month is asked for, and not guessed from a balance in January.
    period(ready, "1M").click()
    expect(tile(ready)).to_contain_text("since Nov 30, 2025")
    status = ready.get_by_role("status").filter(has_text="latest month")
    expect(status).to_have_text("Net worth is for the latest month.")
    period(ready, "3M").click()
    expect(tile(ready)).to_contain_text("since Sep 30, 2025")


def test_net_worth_knows_the_latest_month_once_it_can_be_read(
    ready: Page,
    gates: dict[str, Event],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    worth = answers()["overview"]
    monkeypatch.setitem(
        RESPONSES, "overview", lambda query: worth(query) | {"day": "2026-01-01"}
    )
    gates["down_cash-flow"] = Event()
    ready.goto("/overview", wait_until="networkidle")
    period(ready, "3M").click()
    expect(tile(ready)).to_contain_text("since Oct 31, 2025")
    del gates["down_cash-flow"]
    period(ready, "1M").click()
    expect(tile(ready)).to_contain_text("since Nov 30, 2025")
    period(ready, "3M").click()
    expect(tile(ready)).to_contain_text("since Sep 30, 2025")


def test_a_period_keeps_its_length_when_data_arrives(
    ready: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    ready.goto("/overview", wait_until="networkidle")
    worth = answers()["overview"]
    monkeypatch.setitem(RESPONSES, "cash-flow", with_january())
    monkeypatch.setitem(
        RESPONSES, "overview", lambda query: worth(query) | {"day": "2026-01-01"}
    )
    period(ready, "3M").click()
    # Net worth had asked from October, because it knew of nothing newer.
    expect(tile(ready)).to_contain_text("since Oct 31, 2025")
    status = ready.get_by_role("status").filter(has_text="latest 3 months")
    expect(status).to_have_text("Net worth is for the latest 3 months.")


def test_older_balances_are_asked_for_once(
    ready: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The year and the year to date have the same cash flow, but not net worth."""
    asked: list[str] = []

    def worth(query: dict[str, str]) -> dict[str, Any]:
        asked.append(query.get("start", "2024-11-01"))
        points = [
            month(index, str(1000 + index)) for index in range(-2, 10)
        ]  # From November 2024.
        since = date.fromisoformat(asked[-1]) - timedelta(days=1)
        change = {"amount": "1", "percent": "1.00", "baseline": "999"}
        return REPORTS["overview"] | {
            "day": "2025-10-15",
            "history": [point for point in points if point["day"] > asked[-1]],
            "change": change | {"since": since.isoformat()},
        }

    monkeypatch.setitem(RESPONSES, "overview", worth)
    ready.goto("/overview", wait_until="networkidle")
    expect(tile(ready)).to_contain_text("since Oct 31, 2024")
    asked.clear()
    period(ready, "YTD").click()
    expect(tile(ready)).to_contain_text("since Dec 31, 2024")
    ready.wait_for_timeout(500)
    assert asked == ["2025-01-01"]


def test_days_of_one_month(ready: Page) -> None:
    ready.set_viewport_size({"width": 360, "height": 800})
    ready.goto("/overview", wait_until="networkidle")
    period(ready, "1M").click()
    hills = ready.get_by_role("slider", name="Net worth by day")
    hills.press("ArrowLeft")
    expect(picked(ready)).to_contain_text("Dec 31, 2025:")
    # A day that was picked is not one of the next period.
    period(ready, "3M").press("Enter")
    expect(slider(ready)).to_be_visible()
    expect(picked(ready)).to_have_count(0)


def test_months_in_a_shorter_period(ready: Page) -> None:
    ready.goto("/overview", wait_until="networkidle")
    period(ready, "3M").click()
    expect(slider(ready)).to_have_attribute("aria-valuemax", "4")
    slider(ready).focus()
    ready.keyboard.press("Home")
    expect(picked(ready)).to_contain_text("Oct 2025 (partial):")
    expect(tile(ready)).to_contain_text("$24,467.59 +$737.25 (+3.11%) from Sep 30")
    expect(slider(ready)).to_have_attribute(
        "aria-valuetext",
        "Oct 2025: $24,467.59 (partial). +$737.25 (+3.11%) from Sep 30, 2025",
    )


def test_a_period_without_figures_can_be_left(
    ready: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    amounts = [amount if i < 8 else "-" for i, amount in enumerate(AMOUNTS)]
    monkeypatch.setitem(RESPONSES, "overview", answers(amounts)["overview"])
    ready.goto("/overview", wait_until="networkidle")
    top = tile(ready)
    period(ready, "3M").click()
    # The headline still counts the accounts that have a balance.
    expect(top).to_contain_text("Known balance$21,429.52As of")
    expect(top).not_to_contain_text("High")
    expect(slider(ready)).to_have_count(0)
    expect(top.locator(".hills-sun")).to_be_visible()
    expect(top.locator(".hills-birds")).to_be_visible()
    period(ready, "1Y").click()
    expect(top).to_contain_text("High $22,157.49")


def test_keyboard(ready: Page) -> None:
    ready.goto("/overview", wait_until="networkidle")
    top, hills = tile(ready), slider(ready)
    birds = top.locator(".hills-birds")
    offset = """svg => {
        const {x, y} = svg.getBoundingClientRect();
        return [x, y + scrollY];
    }"""
    place = birds.evaluate(offset)
    hills.focus()
    ready.keyboard.press("ArrowLeft")
    expect(picked(ready)).to_contain_text("Dec 2025:")
    ready.keyboard.press("Home")
    expect(hills).to_have_attribute("aria-valuenow", "1")
    expect(hills).to_have_attribute(
        "aria-valuetext",
        "Jan 2025: $19,012.52. Not compared with Dec 31, 2024, "
        "when other accounts counted",
    )
    ready.keyboard.press("ArrowLeft")
    expect(hills).to_have_attribute("aria-valuenow", "1")
    ready.keyboard.press("End")
    expect(picked(ready)).to_contain_text("Jan 2026:")
    ready.keyboard.press("Escape")
    expect(picked(ready)).to_have_count(0)
    ready.keyboard.press("ArrowLeft")
    ready.keyboard.press("Tab")
    expect(hills).not_to_be_focused()
    expect(picked(ready)).to_have_count(0)
    assert birds.evaluate(offset) == place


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
    heading = picked(tab)
    slider(tab).tap(position={"x": 351 * (0.09 + 0.81 * 9 / 12), "y": 60})
    expect(heading).to_contain_text("Oct 2025 (partial):")
    tab.wait_for_timeout(300)
    expect(heading).to_contain_text("Oct 2025 (partial):")
    # iOS keeps the focus when plain text is tapped, so stop it from moving here too.
    tab.evaluate("""document.addEventListener('mousedown', event =>
        event.preventDefault(), true)""")
    tab.get_by_text("Known balance", exact=True).tap()
    expect(heading).to_have_count(0)
    phone.close()


def test_exact_figures_stay_in_a_table(ready: Page) -> None:
    ready.set_viewport_size({"width": 360, "height": 800})
    ready.goto("/overview", wait_until="networkidle")
    summary = ready.get_by_text("View data")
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
def test_the_scene_settles_once(
    ready: Page,
    gates: dict[str, Event],  # noqa: F811
    width: int,
) -> None:
    ready.set_viewport_size({"width": width, "height": 900})
    ready.emulate_media(reduced_motion="no-preference")
    watch_motion(ready)
    gates["overview"].clear()
    ready.goto("/overview", wait_until="commit")
    expect(ready.get_by_text("Loading net worth…").first).to_be_visible()
    gates["overview"].set()
    ready.wait_for_load_state("networkidle")
    expect(ready.locator(".hills-birds")).to_be_visible()
    names = "started.map(([name]) => name).filter(n => n.startsWith('settle')).sort()"
    expected = ["settle-birds", "settle-hills", "settle-sun"]
    wait_until(ready, f"{names}.length >= {len(expected)}")
    for name, duration, delay, iterations in ready.evaluate("started"):
        # The bars pulse for as long as something loads, and then they are gone.
        if name != "pulse":
            assert duration + delay <= 3500 and iterations == 1, name
    assert not ready.evaluate(
        "document.getAnimations().some(each => each.animationName === 'pulse')"
    )
    ready.wait_for_timeout(3500)
    # Nothing starts again when a month or a period is picked.
    point_at(ready, 9)
    for name in ("3M", "1Y"):
        period(ready, name).click()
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
    size = box(tile(page))
    for name in RESPONSES:
        gates[name].set()
    retry = main.get_by_role("button", name="Try again: Net worth", exact=True)
    expect(retry).to_be_visible()
    failed = box(retry.locator("xpath=ancestor::div[contains(@class, 'bg-mint')][1]"))
    assert failed["height"] == pytest.approx(size["height"], abs=2)
    expect(main.get_by_role("heading", name="Net worth", exact=True)).to_have_count(0)
    retry.click()
    expect(loading).to_be_visible()
    assert box(tile(page)) == size
    gates["overview"].set()
    expect(slider(page)).to_be_visible()
    # Only the line about the missing account is new.
    assert 0 <= box(tile(page))["height"] - size["height"] <= 60
    wait_until(page, "started.some(([name]) => name === 'settle-hills')")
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


def guess(query: dict[str, str]) -> dict[str, Any]:
    """A bank that was linked in December, with a brokerage and a second account."""
    report = answers()["overview"](query)
    amounts = (
        "11200 11650.40 11310.12 12440 12980.55 12610 16120 16480.75 "
        "15990.10 16930 17350.25 17100.12"
    ).split()
    history = []
    for index, amount in enumerate(amounts):
        guessed = index < len(amounts) - 1
        # Another account has its first transaction in July.
        change = UNKNOWN if index in (0, 6) else {"amount": "450.40", "percent": "4.02"}
        history.append(
            month(index, amount)
            | {
                "partial": False,
                "estimated": guessed,
                "change": change | {"estimated": True},
                "change_to_end": UNKNOWN | {"estimated": guessed},
            }
        )
    change = {"since": "2025-07-31", "baseline": "16120", "estimated": True}
    return report | {
        "history": [
            point | {"amount": None if index < 11 else "61200.12"}
            for index, point in enumerate(report["history"][:12])
        ],
        "net_worth": "61200.12",
        "estimated_history": {
            "covers": "cash_and_cards",
            "left_out": ["a"],
            "reported_from": "2025-12-26",
            "change": change | {"amount": "980.12", "percent": "6.08"},
            "history": history,
        },
    }


@pytest.mark.parametrize("width", [1280, 360, 320])
def test_estimated_months(
    ready: Page, width: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(RESPONSES, "overview", guess)
    ready.set_viewport_size({"width": width, "height": 900})
    ready.emulate_media(reduced_motion="reduce")
    ready.goto("/overview", wait_until="networkidle")
    top = tile(ready)
    expect(top).to_contain_text("$61,200.12")
    # Cash minus cards is another figure, so it is only drawn when asked for.
    expect(top.locator("[data-part=estimate]")).to_have_count(0)
    ready.get_by_role("button", name="Cash minus cards").click()
    expect(top.locator("[data-part=estimate]")).to_have_count(1)
    expect(top).to_contain_text(
        "+$980.12 (+6.08%) in cash minus cards since Jul 31, 2025, estimated"
    )
    # The dashed line says it, and only screen readers get the word.
    word = top.get_by_text("estimated")
    expect(word).to_have_count(1)
    assert box(word)["width"] <= 1
    expect(ready.get_by_text("The dashed line is an estimate.")).to_be_visible()
    note = ready.get_by_text("Not in the hills, because")
    expect(note).to_be_hidden()
    # The lighter part ends at the first month with reported balances.
    hill = box(top.locator("[data-part=hill]"))
    light = box(top.locator("[data-part=estimate]"))
    assert light["x"] == pytest.approx(hill["x"], abs=1)
    assert light["width"] == pytest.approx(hill["width"] * 0.9, abs=2)
    assert ready.evaluate(TOUCHED) == []
    hills = ready.get_by_role("slider", name="Cash minus cards by month")
    size, place = box(top), box(hills)

    hills.focus()
    ready.keyboard.press("ArrowLeft")
    expect(top.get_by_role("heading", level=2)).to_have_text("Known balance")
    expect(ready.get_by_role("button", name="Cash minus cards")).to_have_attribute(
        "aria-pressed", "true"
    )
    expect(picked(ready)).to_have_text("Nov 2025 (estimated): $17,350.25")
    expect(top).to_contain_text("+$450.40 (+4.02%) from Oct 2025")
    expect(top.get_by_text("estimated")).to_have_count(1)
    expect(hills).to_have_attribute(
        "aria-valuetext",
        "Nov 2025: $17,350.25 (estimated). +$450.40 (+4.02%) from Oct 2025",
    )
    for _ in range(4):
        ready.keyboard.press("ArrowLeft")
    expect(top).to_contain_text("Not compared with Jun 2025, when other accounts")
    assert box(top) == size and box(hills) == place
    assert ready.evaluate("document.documentElement.scrollWidth <= innerWidth")

    ready.get_by_text("Synthetic savings unavailable").click()
    expect(note).to_contain_text("not known: Synthetic savings.")
    expect(ready.get_by_text("A missing one makes every earlier")).to_be_visible()
    table = ready.get_by_role("region", name="Cash minus cards table")
    ready.get_by_text("View data").click()
    expect(table.get_by_role("cell", name="Estimated", exact=True)).to_have_count(11)
