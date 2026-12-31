"""Ranges the overview and cash flow endpoints refuse before reading the ledger."""

from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from importlib import import_module
from unittest.mock import MagicMock
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

app = import_module("finance_api").app
authorized = import_module("finance_api.auth").authorized
OVERVIEW, CASH_FLOW = "/v1/overview", "/v1/cash-flow"
BREAKDOWN, VENDORS = f"{CASH_FLOW}/breakdown", f"{CASH_FLOW}/vendors"
MERCHANTS = f"{CASH_FLOW}/merchants"
PACE, RECAPS = f"{CASH_FLOW}/pace", "/v1/recaps"


@pytest.fixture
def client() -> Iterator[TestClient]:
    app.dependency_overrides[authorized] = lambda: (MagicMock(), UUID(int=11))
    yield TestClient(app)
    del app.dependency_overrides[authorized]


@pytest.mark.parametrize(
    ("path", "query", "field"),
    [
        (OVERVIEW, "start=2026-02-01&end=2026-02-01", "end"),
        (OVERVIEW, "start=2026-02-30", "start"),
        (OVERVIEW, "start=1767225600", "start"),
        (OVERVIEW, "start=1899-12-31", "start"),
        (OVERVIEW, "start=9999-12-31", "start"),
        (OVERVIEW, "end=9999-12-31", "end"),
        (OVERVIEW, "start=1900-01-01&end=2026-01-01", "start"),
        (OVERVIEW, "start=2024-01-01&end=2026-01-01&interval=day", "interval"),
        (OVERVIEW, "interval=week", "interval"),
        (OVERVIEW, "from=2026-01-01", "from"),
        (CASH_FLOW, "start=2026-02&end=2026-02", "end"),
        (CASH_FLOW, "start=2026-13", "start"),
        (CASH_FLOW, "start=2026-01-01", "start"),
        (CASH_FLOW, "start=1899-12", "start"),
        (CASH_FLOW, "start=9999-12", "start"),
        (CASH_FLOW, "end=9999-12", "end"),
        (CASH_FLOW, "start=1900-01&end=2026-01", "start"),
        (CASH_FLOW, "owner_id=2", "owner_id"),
        (BREAKDOWN, "interval=week", "interval"),
        (BREAKDOWN, "start=2026-01", "start"),
        (MERCHANTS, "", "period"),
        (MERCHANTS, "period=2026-13", "period"),
        (VENDORS, "category=dining", "period"),
        (VENDORS, "period=2026-01", "category"),
        (VENDORS, "period=2026-13&category=dining", "period"),
        (VENDORS, "period=2026-Q5&category=dining", "period"),
        (VENDORS, "period=2026-1&category=dining", "period"),
        (VENDORS, "period=2026&category=income", "category"),
        (VENDORS, "period=2026&category=card_payment", "category"),
        (VENDORS, "period=2026&category=received_from_people", "category"),
    ],
)
def test_invalid_ranges(client: TestClient, path: str, query: str, field: str) -> None:
    response = client.get(f"{path}?{query}")
    assert response.status_code == 422, response.text
    assert [error["loc"] for error in response.json()["detail"]] == [["query", field]]


@pytest.mark.parametrize("path", [OVERVIEW, CASH_FLOW])
def test_an_owner_without_data_has_unknown_figures(
    client: TestClient, path: str
) -> None:
    report = client.get(path).json()
    assert report["coverage"] == {
        "included": 0,
        "total": 0,
        "unavailable": [],
        "unsupported": [],
    }
    assert "unknown_periods" in [warning["code"] for warning in report["warnings"]]
    if path == OVERVIEW:
        assert report["net_worth"] is report["assets"] is report["debts"] is None
        assert report["change"]["amount"] is None
        assert {point["amount"] for point in report["history"]} == {None}
    else:
        assert report["total"] == {"income": None, "spending": None, "net": None}
        assert len(report["months"]) == 12 and not report["categories"]


def test_an_owner_without_data_has_no_periods(client: TestClient) -> None:
    for interval in ("month", "quarter", "year"):
        report = client.get(BREAKDOWN, params={"interval": interval}).json()
        assert (report["interval"], report["periods"]) == (interval, [])
    found = client.get(f"{VENDORS}?period=2026-Q1&category=uncategorized").json()
    assert found["start"] is None and found["vendors"] == []


def test_the_first_supported_day_has_a_day_before_it(client: TestClient) -> None:
    report = client.get(f"{OVERVIEW}?start=1900-01-01&end=1900-01-02").json()
    assert report["change"]["since"] == "1899-12-31"
    today = datetime.now(UTC).date()
    params = {"start": today - timedelta(days=1), "end": today, "interval": "day"}
    report = client.get(OVERVIEW, params={k: str(v) for k, v in params.items()}).json()
    assert [date.fromisoformat(point["period"]) for point in report["history"]] == [
        today - timedelta(days=1)
    ]


@pytest.mark.parametrize(
    "path", [OVERVIEW, CASH_FLOW, BREAKDOWN, VENDORS, MERCHANTS, PACE, RECAPS]
)
def test_sign_in_is_required(token: Callable[..., str], path: str) -> None:
    client = TestClient(app)
    assert client.get(path, params={"start": "bad"}).status_code == 401
    partial = {"Authorization": "Bearer " + token(aal="aal1")}
    assert client.get(path, headers=partial).status_code == 403


@pytest.mark.parametrize(
    "path",
    [
        "/v1/demo/overview",
        "/v1/demo/cash-flow",
        "/v1/demo/cash-flow/breakdown",
        "/v1/demo/cash-flow/pace",
        "/v1/demo/recaps",
        "/v1/demo/alerts",
        "/v1/demo/recurring-payments",
        "/v1/demo/looking-ahead",
        "/v1/demo/cash-flow/vendors?period=2025&category=dining",
        "/v1/demo/cash-flow/merchants?period=2025",
    ],
)
def test_demo_without_a_login_is_unavailable(
    monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    monkeypatch.delenv("DEMO_DB_PASSWORD", raising=False)
    response = TestClient(app).get(path)
    assert response.status_code == 503
    assert "no-store" in response.headers["cache-control"]
