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
    "recurring-payments": {
        "as_of": COMMON["as_of"],
        "payments": [],
        "upcoming": [],
    },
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
            if "start=" in self.path and gates.pop("fail_month", None) is not None:
                self.send_error(503)
                return
            if name == "overview" and gates.pop("fail_once", None) is not None:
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
        # Allow several requests to wait on independent gates.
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


@pytest.mark.parametrize("title", ["Overview", "Transactions"])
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
    status = main.get_by_role("status").filter(has_text="Loading")
    expect(status).to_have_count(1)
    bar = scene.locator('span[aria-hidden="true"]').first
    expect(bar).to_be_visible()
    expect(bar).to_have_css("animation-name", "none" if width == 390 else "pulse")
    # What is below waits until the height of the summary is known.
    expect(main.locator("[data-tile]")).to_have_count(0)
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
    for name in ("alerts", "questions", "accounts", "this month", "recent activity"):
        expect(status.filter(has_text=f"Loading {name}…")).to_have_count(1)
    gates["cash-flow"].set()
    expect(main.get_by_text("Loading questions…")).to_have_count(0)
    gates["alerts"].set()
    expect(main.get_by_text("Loading alerts…")).to_have_count(0)
    gates["accounts"].set()
    expect(balances).to_contain_text("Accounts: Synthetic savings")
    gates["transactions"].set()
    expect(main.get_by_role("list", name="Recent activity")).to_be_visible()
    tiles = main.locator("[data-tile]")
    expect(tiles).to_have_count(3)
    expect(tiles.first).to_have_attribute("data-tile", "Accounts")
    expect(main.get_by_text("View all alerts")).to_have_count(0)
    expect(main.get_by_role("region", name="Outstanding actions")).to_have_count(0)
    assert_stable_layout(page)


def forecast(page: Page, gates: dict[str, Event]) -> None:
    for name in ("cash-flow", "alerts", "accounts"):
        gates[name].set()
    page.goto("/trends", wait_until="networkidle")
    page.get_by_role("button", name="Forecast", exact=True).click()


@pytest.mark.parametrize("width", [1280, 360])
def test_new_account(
    page: Page, gates: dict[str, Event], monkeypatch: pytest.MonkeyPatch, width: int
) -> None:
    """One full month: an estimate has to wait, and no figure is made up."""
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
    forecast(page, gates)
    main = page.get_by_role("main")
    ahead = main.get_by_role("region", name="Forecast", exact=True)
    status = main.get_by_role("status").filter(has_text="Loading estimate…")
    expect(status).to_have_count(1)
    for gate in gates.values():
        gate.set()
    expect(ahead).to_contain_text("There isn’t enough spending history")
    expect(ahead).to_contain_text("It can be ready in February.")
    expect(ahead).to_contain_text("No scheduled bills in the next 30 days.")
    expect(ahead).not_to_contain_text("$")
    # That belongs in the recap of Cash flow.
    expect(ahead).not_to_contain_text("Saved in")
    expect(ahead.get_by_role("link")).to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("width", [1280, 360])
@pytest.mark.parametrize(
    ("failed", "name"),
    [("looking-ahead", "Estimate"), ("recurring-payments", "Scheduled bills")],
)
def test_one_failed_request(
    page: Page, gates: dict[str, Event], width: int, failed: str, name: str
) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    gates[f"fail_{failed}"] = Event()
    forecast(page, gates)
    main = page.get_by_role("main")
    # React hides what it is about to replace.
    tile = main.locator('[data-tile="Estimate"]').filter(visible=True)
    # Only the page announces it. The route's own placeholder is about to go.
    status = main.get_by_role("status").filter(has_text="Loading estimate…")
    expect(status).to_have_count(1)
    height = tile.evaluate("el => el.offsetHeight")
    for gate in gates.values():
        gate.set()
    again = main.get_by_role("button", name=f"Try again: {name}")
    expect(again).to_be_visible()
    if name == "Estimate":
        assert tile.evaluate("el => el.offsetHeight") == height
    # The others stay.
    expect(main.get_by_role("button", name="Try again")).to_have_count(1)
    again.click()
    expect(main.get_by_role("heading", name="Estimated January costs")).to_be_visible()
    expect(main).to_contain_text("No scheduled bills in the next 30 days.")
    expect(again).to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("width", [1280, 700, 360])
def test_rows_do_not_wait_for_review_or_recurring(
    page: Page, gates: dict[str, Event], width: int
) -> None:
    page.set_viewport_size({"width": width, "height": 780})
    page.goto("/transactions", wait_until="commit")
    main = page.get_by_role("main")
    expect(main.get_by_text("Loading transactions…").first).to_be_visible()
    gates["accounts"].set()
    gates["transactions"].set()
    row = main.get_by_role("row").filter(has_text="Synthetic cafe")
    expect(row).to_be_in_viewport(ratio=1)
    expect(main.locator(".scene")).to_have_count(0)
    gates["recurring-payments"].set()
    gates["cash-flow"].set()
    main.get_by_role("button", name="Needs review").press("Enter")
    expect(main.get_by_text("Nothing needs review.")).to_be_visible()
    main.get_by_role("button", name="Recurring", exact=True).press("Enter")
    expect(main.get_by_text("No matching recurring payments")).to_be_visible()
    main.get_by_role("button", name="All", exact=True).press("Enter")
    expect(row).to_be_in_viewport(ratio=1)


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
    expect(main.get_by_role("button", name="Try again: This month")).to_be_visible()
    expect(main).not_to_contain_text("Synthetic savings")
    expect(main.get_by_role("button", name="Try again: Accounts")).to_be_visible()
    main.get_by_text("View all alerts").click()
    expect(main.get_by_role("link", name="Paycheck arrived")).to_have_attribute(
        "href", "/trends#cash-flow"
    )
    del gates["down_cash-flow"]
    main.get_by_role("button", name="Try again: This month").click()
    expect(main.get_by_text("This month could not be loaded.")).to_have_count(0)
    expect(main.get_by_role("link", name="Paycheck arrived")).to_be_visible()


@pytest.mark.parametrize("width", [1280, 360])
def test_a_failed_section_can_be_tried_again(
    page: Page, gates: dict[str, Event], width: int
) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    for gate in gates.values():
        gate.set()
    gates["fail_transactions"] = Event()
    page.goto("/overview", wait_until="networkidle")
    main = page.get_by_role("main")
    tile = main.get_by_role("region", name="Recent activity", exact=True)
    again = tile.get_by_role("button", name="Try again: Recent activity")
    expect(tile.get_by_role("heading", name="Recent activity")).to_be_visible()
    expect(tile.get_by_role("alert")).to_have_text(
        "Recent activity could not be loaded."
    )
    # What did load stays usable.
    expect(main.locator(".scene")).to_contain_text("$1,300.00")
    expect(main.get_by_role("region", name="Accounts", exact=True)).to_contain_text(
        "Synthetic savings"
    )
    height = tile.evaluate("el => el.offsetHeight")

    # Another failure gives the focus back to the button.
    gates["fail_transactions"] = Event()
    gates["transactions"].clear()
    again.press("Enter")
    expect(tile.get_by_text("Loading recent activity…")).to_have_count(1)
    expect(again).to_have_count(0)
    assert tile.evaluate("el => el.offsetHeight") == height
    gates["transactions"].set()
    expect(again).to_be_focused()

    again.press("Enter")
    expect(main.get_by_role("list", name="Recent activity")).to_be_visible()
    loaded = main.get_by_role("status").filter(has_text="Recent activity loaded.")
    expect(loaded).to_have_count(1)
    expect(loaded).to_be_focused()
    page.keyboard.press("Tab")
    expect(main.get_by_role("link", name="All transactions")).to_be_focused()


def test_no_activity_yet_is_no_failure_and_no_zero(
    page: Page, gates: dict[str, Event], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(
        RESPONSES, "transactions", {"items": [], "next_cursor": None, "unsaved": []}
    )
    for gate in gates.values():
        gate.set()
    page.goto("/overview", wait_until="networkidle")
    tile = page.get_by_role("region", name="Recent activity", exact=True)
    expect(tile).to_contain_text(
        "No transactions yet. New payments and deposits will appear here."
    )
    expect(tile).not_to_contain_text("$")
    # The demo can't take a file.
    expect(tile.get_by_role("link")).to_have_count(0)
    expect(tile.get_by_role("alert")).to_have_count(0)
    page.goto("/transactions", wait_until="networkidle")
    main = page.get_by_role("main")
    expect(main).to_contain_text("New payments and deposits will appear here.")
