"""Hold synthetic responses independently while the built pages load."""

import json
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import pytest
from playwright.sync_api import Page, expect, sync_playwright

from tests.finance.postgres import (
    assert_stable_layout,
    observe_layout_shifts,
    web_server,
)

COMMON = {
    "currency": "USD",
    "as_of": "2026-01-01T12:00:00Z",
    "coverage": {"included": 1, "total": 2, "unavailable": ["a"], "unsupported": []},
    "warnings": [
        {
            "code": "missing_balances",
            "message": "One balance is missing.",
            "account_ids": ["a"],
            "transaction_ids": [],
        }
    ],
}
TOTAL = {"income": "100", "spending": "5", "net": "95"}
RESPONSES: dict[str, Any] = {
    "looking-ahead": {
        "next_month": "2026-01",
        "expected": {"recurring": "0", "other": "10", "total": "10"},
    },
    "recurring-payments": {"payments": [], "upcoming": []},
    "alerts": {"alerts": [], "currency": "USD", "as_of": COMMON["as_of"]},
    "accounts": [
        {
            "id": "a",
            "name": "Synthetic savings",
            "kind": "savings",
            "currency": "USD",
            "source": "synthetic",
            "balance": None,
            "institution_name": None,
            "archived_at": None,
        }
    ],
    "overview": {
        **COMMON,
        "day": "2025-12-31",
        "oldest_balance": "2025-12-31",
        "net_worth": "1300",
        "assets": "1500",
        "debts": "200",
        "change": {
            "since": "2025-11-30",
            "baseline": "1000",
            "amount": "300",
            "percent": "30.00",
        },
        "interval": "month",
        "history": [
            {
                "period": "2025-12",
                "day": "2025-12-31",
                "amount": "1300",
                "partial": True,
                "change": {"amount": "300", "percent": "30.00"},
                "change_to_end": {"amount": "0", "percent": "0.00"},
            }
        ],
    },
    "cash-flow": {
        **COMMON,
        "total": TOTAL,
        "months": [{"period": "2025-12", **TOTAL, "partial": True}],
        "categories": [{"category": "dining", "amount": "5"}],
        "excluded": [],
        "matched_transfers": [],
        "separate_transfers": [],
        "transfers_to_review": [],
    },
    "transactions": {
        "items": [
            {
                "id": "t",
                "account_id": "a",
                "posted_on": "2025-12-30",
                "merchant": "Synthetic cafe",
                "amount": "-5",
                "currency": "USD",
                "provider_category": "dining",
                "category_override": None,
                "status": "posted",
                "exclusion": None,
            }
        ],
        "next_cursor": None,
        "unsaved": [],
    },
}


@pytest.fixture
def gates() -> dict[str, Event]:
    return {name: Event() for name in RESPONSES}


@pytest.fixture
def page(gates: dict[str, Event]) -> Iterator[Page]:

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            name = urlsplit(self.path).path.removeprefix("/v1/demo/")
            if name not in gates:
                self.send_error(404)
                return
            if not gates[name].wait(timeout=10):
                self.send_error(504)
                return
            if gates.pop(f"fail_{name}", None) or f"down_{name}" in gates:
                self.send_error(503)
                return
            if "start=" in self.path and gates.pop("fail_month", None):
                self.send_error(503)
                return
            if name == "overview" and gates.pop("fail_once", None):
                gates[name].clear()
                self.send_error(503)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            answer = RESPONSES[name]
            if callable(answer):
                answer = answer(dict(parse_qsl(urlsplit(self.path).query)))
            self.wfile.write(json.dumps(answer).encode())

    class Api(ThreadingHTTPServer):
        # Overview sends six requests at once, and the default queue holds five.
        request_queue_size = 32

    with Api(("127.0.0.1", 0), Handler) as api:
        thread = Thread(target=api.serve_forever)
        thread.start()
        try:
            with (
                web_server(f"http://127.0.0.1:{api.server_port}") as url,
                sync_playwright() as playwright,
            ):
                browser = playwright.chromium.launch()
                yield browser.new_page(base_url=url)
                browser.close()
        finally:
            for gate in gates.values():
                gate.set()
            api.shutdown()
            thread.join()


@pytest.mark.parametrize(
    "title", ["Overview", "Transactions", "Investments", "Accounts"]
)
def test_menu_before_data(page: Page, gates: dict[str, Event], title: str) -> None:
    page.clock.install()
    page.goto("/settings", wait_until="networkidle")
    main = page.get_by_role("main")
    expect(main.get_by_role("heading", name="Settings", exact=True)).to_be_visible()
    expect(main.get_by_text("Loading net worth…", exact=True)).to_have_count(0)
    nav = page.get_by_role("navigation", name="Main", exact=True)
    nav.get_by_role("link", name=title, exact=True).click()
    expect(main.get_by_role("heading", name=title, exact=True)).to_be_visible()
    section = "net worth" if title == "Overview" else title.lower()
    loading = main.get_by_text(f"Loading {section}…", exact=True)
    expect(loading).to_be_visible()
    expect(loading).to_have_attribute("role", "status")
    expect(nav).to_be_visible()
    # Advance only the browser clock. The server's ten-second abort stays real.
    page.clock.fast_forward(10_000)
    expect(loading).to_be_visible()
    for gate in gates.values():
        gate.set()
    expect(loading).to_have_count(0)


def test_first_figures_outlive_a_better_range_that_failed(
    page: Page, gates: dict[str, Event], monkeypatch: pytest.MonkeyPatch
) -> None:
    flow = RESPONSES["cash-flow"]
    months = [flow["months"][0] | {"period": f"2025-{n:02}"} for n in range(1, 13)]
    monkeypatch.setitem(RESPONSES, "cash-flow", flow | {"months": months})
    for gate in gates.values():
        gate.set()
    # Cash flow is for a year and net worth for a month, so that is asked for again.
    gates["fail_month"] = Event()
    page.goto("/overview", wait_until="networkidle")
    assert "fail_month" not in gates
    main = page.get_by_role("main")
    expect(main.locator(".scene")).to_contain_text("$1,300.00")
    expect(main.get_by_role("alert")).to_have_count(0)


def test_unknown_route_has_no_report_placeholder(page: Page) -> None:
    response = page.goto("/missing-page")
    assert response is not None and response.status == 404
    expect(page.get_by_role("status").filter(has_text="Loading")).to_have_count(0)


@pytest.mark.parametrize("width", [1440, 390, 360])
def test_staggered_reports(page: Page, gates: dict[str, Event], width: int) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    page.emulate_media(reduced_motion="reduce" if width == 390 else "no-preference")
    observe_layout_shifts(page)
    page.goto("/overview", wait_until="commit")
    main = page.get_by_role("main")
    scene = main.locator(".scene")
    expect(scene.get_by_role("heading", name="Net worth", exact=True)).to_be_visible()
    expect(scene).to_contain_text("Net worthLoading net worth…")
    expect(scene).not_to_contain_text("$")
    for name in ("net worth", "alerts", "spending", "cash flow", "looking ahead"):
        status = main.get_by_role("status").filter(has_text=f"Loading {name}…")
        expect(status).to_have_count(1)
    height = scene.evaluate("el => el.offsetHeight")
    gates["overview"].set()
    balances = main.get_by_role("region", name="Balances", exact=True)
    amount = balances.locator(".scene").locator(".figure").first
    expect(amount).to_have_text("$1,300.00")
    expect(amount).to_be_visible()
    expect(amount).to_have_css(
        "animation-name", "none" if width == 390 else "reveal-figure"
    )
    if width == 1440:
        expect(amount).to_have_css("animation-duration", "0.2s")
    expect(amount).to_have_css("transform", "none")
    gates["cash-flow"].set()
    flow = main.get_by_role("region", name="Cash flow", exact=True)
    expect(flow.locator(".figure").first).to_have_text("$95.00")
    spending = main.get_by_role("region", name="Spending", exact=True)
    expect(spending.locator(".figure").first).to_have_text("$5.00")
    gates["looking-ahead"].set()
    gates["recurring-payments"].set()
    ahead = main.get_by_role("region", name="Looking ahead", exact=True)
    expect(ahead).to_contain_text("Likely costs in January")
    alerts = main.get_by_role("region", name="Alerts", exact=True)
    before = alerts.evaluate("e => e.offsetHeight")
    gates["alerts"].set()
    expect(alerts.get_by_role("status")).to_have_text("Loading alerts…")
    gates["accounts"].set()
    expect(alerts).to_contain_text("All caught up")
    assert alerts.evaluate("e => e.offsetHeight") == before
    order = main.locator("[data-tile]").evaluate_all(
        "els => els.map(e=>e.dataset.tile)"
    )
    assert order == ["Cash", "Alerts", "Spending", "Cash flow", "Looking ahead"]
    if width == 1440:
        assert alerts.evaluate("e=>e.offsetTop") == spending.evaluate("e=>e.offsetTop")
        assert ahead.evaluate("e=>e.offsetLeft") == spending.evaluate("e=>e.offsetLeft")
        assert alerts.evaluate("e=>e.offsetLeft") == flow.evaluate("e=>e.offsetLeft")
        assert flow.evaluate("e=>e.offsetTop") < ahead.evaluate("e=>e.offsetTop")
    chart_height = flow.get_by_role("slider").evaluate("e => e.offsetHeight")
    if width == 1440:
        assert chart_height > 260
    else:
        assert chart_height == 260
    for region in (balances, spending, flow):
        expect(region).to_contain_text("Accounts: Synthetic savings")
    assert scene.evaluate("el => el.offsetHeight") == height
    for link in (*spending.get_by_role("link").all(), *flow.get_by_role("link").all()):
        assert link.evaluate("el => el.offsetHeight >= 44 && el.offsetWidth >= 44")
    assert_stable_layout(page)


@pytest.mark.parametrize("width", [1280, 360])
def test_new_account(
    page: Page, gates: dict[str, Event], monkeypatch: pytest.MonkeyPatch, width: int
) -> None:
    """One full month: an estimate has to wait, and what was saved is known."""
    monkeypatch.setitem(
        RESPONSES,
        "looking-ahead",
        {
            "next_month": "2026-01",
            "expected": None,
            "full_months": 1,
            "needed_months": 3,
            "ready_in": "2026-02",
            "saved": {
                "month": "2025-11",
                "saved": "2110.05",
                "overspent": None,
                "in_cash": "1710.05",
                "moved": "400",
                "percent": "40",
                "partial": False,
            },
        },
    )
    page.set_viewport_size({"width": width, "height": 900})
    observe_layout_shifts(page)
    page.goto("/overview", wait_until="commit")
    main = page.get_by_role("main")
    ahead = main.get_by_role("region", name="Looking ahead", exact=True)
    status = main.get_by_role("status").filter(has_text="Loading looking ahead…")
    expect(status).to_have_count(1)
    tops = "els => els.map(e => e.offsetTop)"
    before = main.locator("[data-tile]").evaluate_all(tops)
    for gate in gates.values():
        gate.set()
    expect(ahead).to_contain_text("Ready in February")
    expect(ahead).to_contain_text("1 of 3 full months")
    expect(ahead).to_contain_text("Saved in November$2,110.05, 40%")
    expect(ahead).not_to_contain_text("Coming up")
    expect(ahead.get_by_role("link")).to_have_count(0)
    alerts = main.get_by_role("region", name="Alerts", exact=True)
    expect(alerts).to_contain_text("All caught up")
    expect(main.get_by_role("region", name="Spending")).to_contain_text("$5.00")
    # No tile that comes later has moved.
    assert main.locator("[data-tile]").evaluate_all(tops) == before
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert_stable_layout(page)


@pytest.mark.parametrize("width", [1280, 360])
@pytest.mark.parametrize("failed", ["looking-ahead", "recurring-payments"])
def test_one_failed_request(
    page: Page, gates: dict[str, Event], width: int, failed: str
) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    observe_layout_shifts(page)
    gates[f"fail_{failed}"] = Event()
    page.goto("/overview", wait_until="commit")
    main = page.get_by_role("main")
    # React hides what it is about to replace.
    tile = main.locator('[data-tile="Looking ahead"]').filter(visible=True)
    # Only the page announces it. The route's own placeholder is about to go.
    status = main.get_by_role("status").filter(has_text="Loading looking ahead…")
    expect(status).to_have_count(1)
    height = tile.evaluate("el => el.offsetHeight")
    for gate in gates.values():
        gate.set()
    again = main.get_by_role("button", name="Try again: Looking ahead")
    expect(again).to_be_visible()
    assert tile.evaluate("el => el.offsetHeight") == height
    # The others stay.
    expect(main.get_by_role("button", name="Try again")).to_have_count(1)
    expect(main.get_by_role("region", name="Spending")).to_contain_text("$5.00")
    expect(main.get_by_role("region", name="Cash flow")).to_contain_text("$95.00")
    expect(main.locator(".scene")).to_contain_text("$1,300.00")
    again.click()
    expect(tile).to_contain_text("Likely costs in January")
    expect(again).to_have_count(0)
    assert_stable_layout(page)


@pytest.mark.parametrize("width", [1280, 700, 360])
def test_spending_before_transactions(
    page: Page, gates: dict[str, Event], width: int
) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    observe_layout_shifts(page)
    page.goto("/transactions", wait_until="commit")
    main = page.get_by_role("main")
    scene = main.locator(".scene")
    expect(scene).to_contain_text("Loading spending…")
    expect(scene).not_to_contain_text("$")
    height = scene.evaluate("el => el.offsetHeight")
    gates["fail_month"] = Event()
    gates["cash-flow"].set()
    expect(scene).to_contain_text("Spent in Dec 2025 (partial)$5.00$100.00 came in")
    went = main.get_by_role("region", name="Where December 2025 went")
    expect(went).to_have_count(0)
    main.get_by_role("button", name="Try again: Categories").click()
    expect(went.get_by_role("link", name="Dining $5.00")).to_be_visible()
    assert scene.evaluate("el => el.offsetHeight") == height

    slider = scene.get_by_role("slider", name="Spending by month")
    slider.press("End")
    expect(slider).to_have_attribute(
        "aria-valuetext", "Dec 2025: $5.00 spent (partial). $100.00 came in"
    )
    expect(scene.locator("[data-part=selected]")).to_be_visible()
    expect(scene.locator("circle")).to_have_count(1)  # Only the sun.
    slider.press("Escape")
    expect(scene.locator("[data-part=selected]")).to_have_count(0)

    gates["accounts"].set()
    gates["transactions"].set()
    expect(main.get_by_role("row").filter(has_text="Synthetic cafe")).to_be_visible()
    expect(scene).to_contain_text("Accounts: Synthetic savings")
    assert_stable_layout(page)


def test_alert_without_cash_flow_or_names(
    page: Page, gates: dict[str, Event], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(
        RESPONSES,
        "alerts",
        {
            **RESPONSES["alerts"],
            "alerts": [
                {
                    "id": "pay",
                    "kind": "paycheck",
                    "period": "2025-12",
                    "read": False,
                    "posted_on": "2025-12-01",
                    "amount": "100",
                    "source": "Payroll",
                    "transaction_id": "synthetic",
                }
            ],
        },
    )
    for gate in gates.values():
        gate.set()
    gates["down_accounts"] = Event()
    gates["down_cash-flow"] = Event()
    page.goto("/overview", wait_until="networkidle")
    main = page.get_by_role("main")
    expect(main.get_by_role("button", name="Try again: Cash flow")).to_be_visible()
    expect(main).not_to_contain_text("Synthetic savings")
    expect(main.get_by_role("button", name="Try again: Accounts")).to_be_visible()
    main.get_by_role("button", name="Paycheck arrived").click()
    dialog = page.get_by_role("dialog", name="Cash flow")
    expect(dialog).to_be_visible()
    page.keyboard.press("Escape")
    expect(main.get_by_role("button", name="Show the alerts again")).to_be_focused()
