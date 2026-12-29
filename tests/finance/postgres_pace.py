"""This month's spending beside the usual pace, against a fresh PostgreSQL container.

See ADR 0048.
"""

from calendar import monthrange
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from finance_api import app
from financial_core.breakdown import month_shift
from financial_core.connections import ConnectionState
from postgres import admin, runtime  # noqa: F401
from postgres_ledger import CARD, everything, record
from postgres_transactions import Call, call, owners  # noqa: F401
from sqlalchemy import Connection, Engine

from database.history import seed_history
from database.models import ProviderAccountRow, ProviderConnection
from database.provision_demo import provision
from database.seed import seed
from database.sync import add_connection

PACE = "/v1/cash-flow/pace"


def today() -> date:
    return datetime.now(UTC).date()


def spend(conn: Connection, owner: UUID, *amounts: str) -> None:
    """Spend these on the first of each month, the last one in this month."""
    for ago, amount in enumerate(reversed(amounts)):
        day = month_shift(today().replace(day=1), -ago)
        record(conn, owner, f"rent {ago}", f"-{amount}", posted_on=day, account_id=CARD)


def test_the_pace_is_exact_and_private(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        spend(conn, owners[1], "2300.10", "2700.00", "2460.25", "2140.05")
        spend(conn, owners[2], "10", "10", "10", "99")
    # Without a bank, the card is known until its newest row.
    first = f"{today():%Y-%m}-01"
    report = call(1, "GET", PACE)
    assert report["through"] == first
    assert report["held_back_by"] == ([] if today().day == 1 else [str(CARD)])

    with admin.begin() as conn:
        bank = add_connection(conn, owners[1], "plaid", "synthetic item")
        conn.execute(
            sa.update(ProviderConnection)
            .where(ProviderConnection.id == bank)
            .values(last_success_at=datetime.now(UTC), state=ConnectionState.ACTIVE)
        )
        conn.execute(
            sa.insert(ProviderAccountRow).values(
                owner_id=owners[1], connection_id=bank, source_id="c", account_id=CARD
            )
        )
    stored = everything(admin)
    report = call(1, "GET", PACE)
    assert report.pop("as_of")
    days, months = report.pop("days"), report.pop("months")
    assert report == {
        "currency": "USD",
        "month": first[:7],
        "through": today().isoformat(),
        "full_months": 3,
        "needed_months": 3,
        "ready_in": None,
        "held_back_by": [],
        "partial": False,
    }
    assert days[0] == {
        "day": first,
        "spent": "2140.05",
        "usual": "2460.25",
        "difference": "-320.20",
    }
    assert days[today().day - 1] == days[0] | {"day": report["through"]}
    assert len(days) == monthrange(today().year, today().month)[1]
    assert all(d["spent"] is None for d in days if d["day"] > report["through"])
    assert [(m["by_now"], m["total"]) for m in months] == [
        (amount, amount) for amount in ("2460.25", "2700.00", "2300.10")
    ]
    assert everything(admin) == stored
    assert call(2, "GET", PACE)["days"][0]["spent"] == "99"
    # It agrees with the breakdown of the same month.
    period = call(1, "GET", "/v1/cash-flow/breakdown")["periods"][-1]
    assert (period["period"], period["spending"]) == (report["month"], "2140.05")


def test_a_new_account_and_an_empty_one(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        spend(conn, owners[1], "20", "30")
    report = call(1, "GET", PACE)
    first = report["days"][0]
    assert (first["spent"], first["usual"], first["difference"]) == ("30", None, None)
    assert report["full_months"] == 1
    assert report["ready_in"] == f"{month_shift(today().replace(day=1), 2):%Y-%m}"
    empty = call(2, "GET", PACE)
    assert (empty["through"], empty["ready_in"], empty["months"]) == (None, None, [])
    assert {day["spent"] for day in empty["days"]} == {None}


def test_it_needs_a_sign_in() -> None:
    assert TestClient(app).get(PACE).status_code == 401


def test_the_demo_has_a_pace(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed(admin)
    seed_history(admin)
    monkeypatch.setenv("DEMO_DB_PASSWORD", "synthetic-password")
    provision()
    with TestClient(app) as client:
        response = client.get("/v1/demo/cash-flow/pace")
        assert response.status_code == 200, response.text
        report = response.json()
        flow = client.get("/v1/demo/cash-flow").json()["months"]
    spent = {month["period"]: month["spending"] for month in flow}
    day = report["days"][date.fromisoformat(report["through"]).day - 1]
    assert (report["month"], day["spent"]) == ("2025-12", spent["2025-12"])
    assert {m["month"]: m["total"] for m in report["months"]} == {
        month: spent[month] for month in list(spent)[-7:-1]
    }
    assert Decimal(day["difference"]) == Decimal(day["spent"]) - Decimal(day["usual"])
