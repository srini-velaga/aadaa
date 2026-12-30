"""The review of each finished month, against a fresh PostgreSQL container.

See ADR 0052.
"""

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from finance_api import app
from financial_core.accounts import Money
from financial_core.breakdown import month_shift
from financial_core.connections import ConnectionState
from financial_core.ledger import Category
from postgres import admin, runtime  # noqa: F401
from postgres_ledger import CARD, CHECKING, everything, record
from postgres_transactions import Call, call, owners  # noqa: F401
from sqlalchemy import Connection, Engine

from database.balances import record_balance
from database.history import seed_history
from database.models import (
    AccountRow,
    BankConsent,
    ProviderAccountRow,
    ProviderConnection,
)
from database.provision_demo import provision
from database.refresh import BalanceReading, save_balances
from database.seed import seed
from database.sync import add_connection

RECAPS = "/v1/recaps"


def first(ago: int) -> date:
    return month_shift(datetime.now(UTC).date().replace(day=1), -ago)


def month(conn: Connection, owner: UUID, ago: int, income: str, spending: str) -> None:
    for name, amount, category in (
        ("pay", income, Category.INCOME),
        ("rent", f"-{spending}", Category.HOUSING),
    ):
        record(
            conn,
            owner,
            f"{name} {ago}",
            amount,
            posted_on=first(ago),
            account_id=CARD,
            provider_category=category,
        )


def test_the_review_is_exact_and_private(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    last, before = first(0) - timedelta(days=1), first(1) - timedelta(days=1)
    with admin.begin() as conn:
        month(conn, owners[1], 2, "7700.00", "6280.00")
        month(conn, owners[1], 1, "8000.00", "6160.00")
        month(conn, owners[2], 1, "10", "9")
        record_balance(conn, owners[1], CARD, "USD", Decimal(5000), before)
        record_balance(conn, owners[1], CARD, "USD", Decimal(3080), last)
    # Without a bank, nothing shows that the newest month is all there.
    newest, _ = call(1, "GET", RECAPS)["months"]
    assert (newest["missing"], newest["kept"]) == ([str(CARD)], None)
    assert newest["income"] == "8000.00"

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
    report = call(1, "GET", RECAPS)
    assert report["months"][0] == {
        "month": f"{first(1):%Y-%m}",
        "income": "8000.00",
        "spending": "6160.00",
        "kept": "1840.00",
        "percent": "23.00",
        "missing": [],
        "unsaved": False,
        "undecided": False,
        "one_sided": [],
        "other_currencies": False,
        "change": {
            "income": "300.00",
            "spending": "-120.00",
            "kept": "420.00",
            "parts": {
                "threshold": "50",
                "headlines": [
                    {
                        "part": "kept",
                        "category": None,
                        "change": "420.00",
                        "party": None,
                    },
                    {
                        "part": "income",
                        "category": None,
                        "change": "300.00",
                        "party": {
                            "name": "Synthetic shop",
                            "change": "300.00",
                            "rest": "0.00",
                            "alone": True,
                        },
                    },
                    {
                        "part": "spending",
                        "category": "housing",
                        "change": "-120.00",
                        "party": {
                            "name": "Synthetic shop",
                            "change": "-120.00",
                            "rest": "0.00",
                            "alone": True,
                        },
                    },
                ],
                "sources": [
                    {
                        "name": "Synthetic shop",
                        "amount": "8000.00",
                        "before": "7700.00",
                        "change": "300.00",
                    }
                ],
                "categories": [
                    {
                        "category": "housing",
                        "amount": "6160.00",
                        "before": "6280.00",
                        "change": "-120.00",
                        "party": {
                            "name": "Synthetic shop",
                            "change": "-120.00",
                            "rest": "0.00",
                            "alone": True,
                        },
                    }
                ],
            },
        },
        # The card owes $1,920 less.
        "net_worth": {
            "change": "1920",
            "since": before.isoformat(),
            "day": last.isoformat(),
            "oldest_balance": None,
            # The other account has no balance.
            "partial": True,
        },
        "rewards": None,
    }
    assert [m["change"] for m in report["months"]][1:] == [None]
    assert everything(admin) == stored
    # The bank still answers, but the last balance of the card is old.
    with admin.begin() as conn:
        old = datetime.combine(first(1) + timedelta(days=9), time(12), UTC)
        reading = BalanceReading("c", Money(Decimal(3080), "USD"), old)
        assert not save_balances(conn, owners[1], bank, [reading])
    newest, earlier = call(1, "GET", RECAPS)["months"]
    assert (newest["missing"], earlier["missing"]) == ([str(CARD)], [])
    # Closing it does not show what was bought until then.
    archive = sa.update(AccountRow).where(
        AccountRow.owner_id == owners[1], AccountRow.id == CARD
    )
    with admin.begin() as conn:
        conn.execute(archive.values(archived_at=datetime.now(UTC)))
    assert call(1, "GET", RECAPS)["months"][0]["missing"] == [str(CARD)]
    with admin.begin() as conn:
        conn.execute(archive.values(archived_at=None))
    with admin.begin() as conn:
        today = datetime.now(UTC).date()
        record(conn, owners[1], "new", "-1", posted_on=today, account_id=CARD)
    assert call(1, "GET", RECAPS)["months"][0]["missing"] == []
    # A second bank is linked in that month and never answers.
    with admin.begin() as conn:
        silent = add_connection(conn, owners[1], "plaid", "second item")
        conn.execute(
            sa.insert(ProviderAccountRow).values(
                owner_id=owners[1],
                connection_id=silent,
                source_id="d",
                account_id=CHECKING,
            )
        )
        conn.execute(
            sa.insert(BankConsent).values(
                owner_id=owners[1],
                id=uuid4(),
                connection_id=silent,
                provider="plaid",
                version="1",
                scopes=["transactions"],
                granted_at=datetime.combine(first(1), time(12), UTC),
            )
        )
    newest, earlier = call(1, "GET", RECAPS)["months"]
    assert (newest["missing"], newest["kept"]) == ([str(CHECKING)], None)
    assert (earlier["missing"], earlier["kept"]) == ([], "1420.00")
    assert [m["income"] for m in call(2, "GET", RECAPS)["months"]] == ["10"]


def test_the_demo_has_reviews(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed(admin)
    seed_history(admin)
    monkeypatch.setenv("DEMO_DB_PASSWORD", "synthetic-password")
    provision()
    with TestClient(app) as client:
        response = client.get("/v1/demo/recaps")
        assert response.status_code == 200, response.text
        flow = client.get("/v1/demo/cash-flow").json()["months"]
        worth = client.get("/v1/demo/overview").json()["history"]
        rewards = client.get("/v1/demo/card-rewards").json()["cards"]
    months = response.json()["months"]
    shown = {m["period"]: m for m in flow}
    assert months[0]["month"] == "2025-12"
    for recap in months:
        for name in ("income", "spending"):
            assert recap[name] == shown[recap["month"]][name]
        assert recap["kept"] == shown[recap["month"]]["net"]
    change = {point["period"]: point["change"]["amount"] for point in worth}
    assert months[0]["net_worth"]["change"] == change["2025-12"]
    earned = [Decimal(m["rewards"]) for m in months if m["month"] >= "2025-01"]
    assert sum(earned) == sum(Decimal(card["earned"]) for card in rewards)
