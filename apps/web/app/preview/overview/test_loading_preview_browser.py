"""Hold synthetic responses independently while the built pages load."""

import json
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread
from urllib.parse import urlsplit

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
RESPONSES = {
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
        "categories": [],
        "excluded": [],
        "matched_transfers": [],
        "transfers_to_review": [],
    },
    "transactions": {"items": [], "next_cursor": None},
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
            if name == "overview" and gates.pop("fail_once", None):
                gates[name].clear()
                self.send_error(503)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(RESPONSES[name]).encode())

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as api:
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


def test_unknown_route_has_no_report_placeholder(page: Page) -> None:
    response = page.goto("/missing-page")
    assert response is not None and response.status == 404
    expect(page.locator(".landscape")).to_have_count(0)
    expect(page.get_by_role("status").filter(has_text="Loading")).to_have_count(0)


@pytest.mark.parametrize("width", [1440, 390, 360])
def test_staggered_reports(page: Page, gates: dict[str, Event], width: int) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    page.emulate_media(reduced_motion="reduce" if width == 390 else "no-preference")
    observe_layout_shifts(page)
    page.goto("/overview", wait_until="commit")
    main = page.get_by_role("main")
    expect(main.locator(".landscape")).to_be_visible()
    scene = main.locator(".scene")
    expect(scene.get_by_role("heading", name="Net worth", exact=True)).to_be_visible()
    expect(scene).to_have_text("Net worthLoading net worth…")
    expect(main.locator(".landscape")).to_have_css("animation-name", "none")
    for name in ("net worth", "cash flow", "account names"):
        status = main.get_by_role("status").filter(has_text=f"Loading {name}…")
        expect(status).to_have_count(1)
    height = scene.evaluate("el => el.offsetHeight")
    card = scene.get_by_role("heading", name="Net worth", exact=True).locator("..")
    card_height = card.evaluate("el => el.offsetHeight")
    gates["overview"].set()
    balances = main.get_by_role("region", name="Balances", exact=True)
    amount = balances.locator(".scene").get_by_text("$1,300.00", exact=True)
    expect(amount).to_be_visible()
    expect(amount).to_have_css(
        "animation-name", "none" if width == 390 else "reveal-figure"
    )
    if width == 1440:
        expect(amount).to_have_css("animation-duration", "0.2s")
    expect(amount).to_have_css("transform", "none")
    gates["cash-flow"].set()
    flow = main.get_by_role("region", name="Cash flow", exact=True)
    expect(flow.get_by_text("$95.00", exact=True).filter(visible=True)).to_be_visible()
    gates["accounts"].set()
    for region in (balances, flow):
        expect(region).to_contain_text("Accounts: Synthetic savings")
    assert scene.evaluate("el => el.offsetHeight") == height
    assert card.evaluate("el => el.offsetHeight") == card_height
    assert_stable_layout(page)


@pytest.mark.parametrize("width", [1440, 390])
def test_retry_preserves_landscape(
    page: Page, gates: dict[str, Event], width: int
) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    gates["fail_once"] = Event()
    page.goto("/overview", wait_until="commit")
    main = page.get_by_role("main")
    landscape = main.locator("svg.landscape")
    expect(
        main.get_by_role("status").filter(has_text="Loading net worth…")
    ).to_be_visible()
    expect(landscape).to_be_visible()
    position = landscape.bounding_box()
    scene = landscape.locator("..").bounding_box()
    card = main.get_by_role("heading", name="Net worth", exact=True).locator("..")
    bounds = card.bounding_box()
    assert scene and bounds
    landscape.evaluate("el => window.originalLandscape = el")
    for name in RESPONSES:
        gates[name].set()
    alert = main.get_by_role("alert").filter(has_text="Net worth could not be loaded.")
    expect(alert).to_be_visible()
    box = alert.locator("..").bounding_box()
    assert box and box["width"] == bounds["width"]
    for axis, size in (("x", "width"), ("y", "height")):
        assert scene[axis] < box[axis] == bounds[axis]
        assert box[axis] + box[size] < scene[axis] + scene[size]
    expect(main.get_by_role("heading", name="Net worth", exact=True)).to_have_count(0)
    assert landscape.evaluate("el => el === window.originalLandscape")
    assert landscape.bounding_box() == position
    main.get_by_role("button", name="Try again: Net worth", exact=True).click()
    expect(main.get_by_text("Loading net worth…", exact=True)).to_be_visible()
    assert landscape.evaluate("el => el === window.originalLandscape")
    gates["overview"].set()
    balances = main.get_by_role("region", name="Balances", exact=True)
    expect(balances.locator(".scene")).to_contain_text("$1,300.00")
    expect(alert).to_have_count(0)
    assert landscape.evaluate("el => el === window.originalLandscape")
    assert landscape.bounding_box() == position
