"""Next month's estimate against a fresh PostgreSQL container. See ADR 0045."""

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from finance_api import app
from financial_core.breakdown import month_shift
from financial_core.ledger import Category
from postgres import admin, runtime  # noqa: F401
from postgres_ledger import CARD, everything, record
from postgres_transactions import Call, call, owners  # noqa: F401
from sqlalchemy import Connection, Engine

from database.history import seed_history
from database.provision_demo import provision
from database.seed import seed

AHEAD = "/v1/looking-ahead"
RECURRING = "/v1/recurring-payments"


def this_month() -> date:
    return datetime.now(UTC).date().replace(day=1)


def live(conn: Connection, owner: UUID, rent: str = "-1200.00") -> list[UUID]:
    """Four months with pay, rent, one purchase and a transfer to a brokerage."""
    rents = []
    for ago in (4, 3, 2, 1):
        start = month_shift(this_month(), -ago)
        for day, name, amount, category, detail in (
            (1, "Employer", "3000.00", Category.INCOME, None),
            (3, "Landlord", rent, Category.HOUSING, None),
            (5, f"Shop {'abcde'[ago]}", "-300.25", Category.SHOPPING, None),
            (
                6,
                "Synth brokerage",
                "-400.00",
                Category.TRANSFER,
                "TRANSFER_OUT_INVESTMENT_AND_RETIREMENT_FUNDS",
            ),
        ):
            row = record(
                conn,
                owner,
                f"{name} {ago}",
                amount,
                merchant=name,
                posted_on=start.replace(day=day),
                provider_category=category,
                category_detail=detail,
            )
            if name == "Landlord":
                rents.append(row)
    return rents


def test_the_answer_is_exact_and_private(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        rents = live(conn, owners[1])
        live(conn, owners[2], rent="-900.00")
    stored = everything(admin)
    report = call(1, "GET", AHEAD)
    assert report.pop("as_of")
    last = month_shift(this_month(), -1)
    due, used = report["expected"].pop("due"), report["expected"].pop("months")
    assert [(d["name"], d["amount"], d["varies"]) for d in due] == [
        ("Landlord", "1200.00", False)
    ]
    assert [(m["amount"], m["middle"], m["transactions"]) for m in used] == [
        ("300.25", False, 1),
        ("300.25", True, 1),
        ("300.25", True, 1),
        ("300.25", False, 1),
    ]
    assert used[0]["categories"] == [{"category": "shopping", "amount": "300.25"}]

    # The purchases of one month are the owner's own, and no other month has any.
    month = f"{AHEAD}/months/{used[0]['month']}"
    bought = call(1, "GET", month)
    assert (bought["month"], bought["amount"]) == (used[0]["month"], "300.25")
    assert [(t["merchant"], t["amount"]) for t in bought["transactions"]] == [
        ("Shop b", "-300.25")
    ]
    theirs = call(2, "GET", month)["transactions"]
    assert not {t["id"] for t in theirs} & {t["id"] for t in bought["transactions"]}
    call(1, "GET", f"{AHEAD}/months/{this_month():%Y-%m}", status=404)
    assert report == {
        "currency": "USD",
        "next_month": f"{month_shift(this_month(), 1):%Y-%m}",
        "expected": {"total": "1500.25", "recurring": "1200.00", "other": "300.25"},
        "full_months": 4,
        "needed_months": 3,
        "ready_in": None,
        "saved": {
            "month": f"{last:%Y-%m}",
            "income": "3000.00",
            "spending": "1500.25",
            "saved": "1499.75",
            "overspent": None,
            "percent": "49.99",
            "moved": "400.00",
            "in_cash": "1099.75",
            "partial": True,
        },
    }
    assert everything(admin) == stored
    assert call(2, "GET", AHEAD)["expected"]["recurring"] == "900.00"

    # It agrees with the list of payments and with the cash flow of that month.
    due = [
        Decimal(payment["amount"])
        for payment in call(1, "GET", RECURRING)["upcoming"]
        if payment["due_on"].startswith(report["next_month"])
    ]
    assert sum(due) == Decimal(report["expected"]["recurring"])
    months = call(1, "GET", "/v1/cash-flow/breakdown?interval=month")["periods"]
    (month,) = [m for m in months if m["period"] == f"{last:%Y-%m}"]
    assert (month["income"], month["spending"]) == ("3000.00", "1500.25")

    # A dropped payment goes to the rest, for its owner only.
    call(1, "PUT", f"{RECURRING}/{rents[0]}", json={"dropped": True})
    dropped = call(1, "GET", AHEAD)["expected"]
    assert dropped.pop("due") == []
    assert [m["transactions"] for m in dropped.pop("months")] == [2, 2, 2, 2]
    assert dropped == {"total": "1500.25", "recurring": "0", "other": "1500.25"}
    assert call(2, "GET", AHEAD)["expected"]["recurring"] == "900.00"


def test_a_new_account_and_an_empty_one(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        for ago in (1, 0):
            day = month_shift(this_month(), -ago)
            record(conn, owners[1], f"{ago}", "-20.00", posted_on=day, account_id=CARD)
    report = call(1, "GET", AHEAD)
    assert (report["expected"], report["full_months"]) == (None, 1)
    assert report["ready_in"] == f"{month_shift(this_month(), 2):%Y-%m}"
    saved = report["saved"]
    assert (saved["saved"], saved["overspent"]) == (None, "20.00")
    assert (saved["percent"], saved["moved"], saved["in_cash"]) == (None, None, None)
    empty = call(2, "GET", AHEAD)
    assert [empty[k] for k in ("expected", "full_months", "ready_in", "saved")] == [
        None,
        0,
        None,
        None,
    ]


def test_it_needs_a_sign_in() -> None:
    assert TestClient(app).get(AHEAD).status_code == 401
    assert TestClient(app).get(AHEAD + "/months/2026-01").status_code == 401


def test_the_demo_has_an_estimate(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed(admin)
    seed_history(admin)
    monkeypatch.setenv("DEMO_DB_PASSWORD", "synthetic-password")
    provision()
    with TestClient(app) as client:
        response = client.get("/v1/demo/looking-ahead")
        assert response.status_code == 200, response.text
        report = response.json()
        upcoming = client.get("/v1/demo/recurring-payments").json()["upcoming"]
        months = report["expected"].pop("months")
        bought = [
            client.get(f"/v1/demo/looking-ahead/months/{m['month']}").json()
            for m in months
        ]
        assert client.get("/v1/demo/looking-ahead/months/2024-01").status_code == 404
    listed = report["expected"].pop("due")
    due = sum(Decimal(payment["amount"]) for payment in upcoming)
    assert sum(Decimal(payment["amount"]) for payment in listed) == due
    for used, month in zip(months, bought, strict=True):
        spent = -sum(Decimal(row["amount"]) for row in month["transactions"])
        assert spent == Decimal(used["amount"]) == Decimal(month["amount"])
        assert sum(Decimal(c["amount"]) for c in used["categories"]) == spent
    middle = [Decimal(m["amount"]) for m in months if m["middle"]]
    assert round(sum(middle) / len(middle), 2) == Decimal("617.54")
    assert report.pop("as_of")
    assert report == {
        "currency": "USD",
        "next_month": "2026-01",
        "expected": {"total": "2318.65", "recurring": str(due), "other": "617.54"},
        "full_months": 6,
        "needed_months": 3,
        "ready_in": None,
        "saved": {
            "month": "2025-11",
            "income": "2600.00",
            "spending": "2183.47",
            "saved": "416.53",
            "overspent": None,
            "percent": "16.02",
            "moved": "300.00",
            "in_cash": "116.53",
            # Nothing was ever reported for the vacation savings.
            "partial": True,
        },
    }
