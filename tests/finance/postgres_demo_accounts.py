"""The demo account list against a fresh PostgreSQL container."""

from datetime import date
from decimal import Decimal
from secrets import token_hex
from uuid import UUID

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from finance_api import app
from postgres import add_account, admin  # noqa: F401
from sqlalchemy import Engine

from database.balances import record_balance
from database.demo import DEMO
from database.portfolio import seed_portfolio
from database.provision_demo import provision
from database.seed import OBSERVED, SECOND, seed

PATH = "/v1/demo/accounts"


def test_demo_accounts_belong_to_the_synthetic_owner(
    admin: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    command.upgrade(Config("database/alembic.ini"), "head")
    monkeypatch.setenv("DEMO_DB_PASSWORD", token_hex(16))
    provision()
    seed(admin)
    seed_portfolio(admin)
    with admin.begin() as conn:
        # The other owner's account shares an ID with the demo checking account.
        add_account(conn, SECOND, 101, name="Other checking")
        entries = (
            # Entered later, for a day before the seeded balance.
            (DEMO, 101, "9.99", date(2025, 12, 31)),
            # A correction for the seeded day, which counts.
            (DEMO, 103, "700.10", OBSERVED.date()),
            # Unknown again, so the older amount must not come back.
            (DEMO, 102, None, date(2026, 1, 2)),
            # Not reached yet.
            (DEMO, 101, "8.88", date(9999, 1, 1)),
            (SECOND, 101, "7.77", date(2026, 1, 5)),
        )
        for owner, account, amount, as_of in entries:
            record_balance(
                conn,
                owner,
                UUID(int=account),
                "USD",
                None if amount is None else Decimal(amount),
                as_of,
            )
        add_account(conn, DEMO, 106)
    client = TestClient(app)
    response = client.get(
        PATH, params={"owner_id": str(SECOND)}, headers={"X-Owner": str(SECOND)}
    )
    assert response.status_code == 200
    assert "no-store" in response.headers["cache-control"]
    found = {account["id"][-3:]: account for account in response.json()}
    assert sorted(found) == ["065", "066", "067", "068", "069", "06a"]
    assert found["065"] == {
        "id": "00000000-0000-0000-0000-000000000065",
        "name": "Synthetic checking 101",
        "kind": "checking",
        "currency": "USD",
        "source": "synthetic",
        "institution_name": None,
        "archived_at": None,
        "balance": {
            "amount": "4285.50",
            "currency": "USD",
            "as_of": "2026-01-01",
            "observed_at": "2026-01-01T12:00:00Z",
            "note": None,
        },
    }
    assert found["067"]["balance"]["amount"] == "700.10"
    for unknown, day in (("066", "2026-01-02"), ("068", "2026-01-01")):
        assert found[unknown]["balance"]["amount"] is None
        assert found[unknown]["balance"]["as_of"] == day
    assert found["06a"]["balance"] is None
    # The known balances add up to the overview's net worth for today.
    overview = client.get("/v1/demo/overview").json()
    known = {
        k: Decimal(a["balance"]["amount"]) * (-1 if a["kind"] == "credit_card" else 1)
        for k, a in found.items()
        if a["balance"] and a["balance"]["amount"] is not None
    }
    assert sorted(known) == ["065", "067", "069"]
    assert sum(known.values()) == Decimal(overview["net_worth"])
    assert found["069"]["kind"] == "investment" and found["069"]["name"]
    assert client.post(PATH, json={"name": "New"}).status_code == 405

    with admin.begin() as conn:
        conn.execute(sa.text("REVOKE SELECT ON accounts FROM finance_demo_reader"))
    assert client.get(PATH).status_code == 503
    monkeypatch.delenv("DEMO_DB_PASSWORD")
    assert client.get(PATH).status_code == 503
