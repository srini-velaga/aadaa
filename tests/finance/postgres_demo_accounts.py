"""The demo account list against a fresh PostgreSQL container."""

from secrets import token_hex

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from finance_api import app
from postgres import add_account, admin  # noqa: F401
from sqlalchemy import Engine

from database.portfolio import seed_portfolio
from database.provision_demo import provision
from database.seed import SECOND, seed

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
    client = TestClient(app)
    response = client.get(
        PATH, params={"owner_id": str(SECOND)}, headers={"X-Owner": str(SECOND)}
    )
    assert response.status_code == 200
    assert "no-store" in response.headers["cache-control"]
    found = {account["id"][-3:]: account for account in response.json()}
    assert sorted(found) == ["065", "066", "067", "068", "069"]
    assert found["065"] == {
        "id": "00000000-0000-0000-0000-000000000065",
        "name": "Synthetic checking 101",
        "kind": "checking",
        "currency": "USD",
        "source": "synthetic",
        "institution_name": None,
        "archived_at": None,
    }
    assert found["069"]["kind"] == "investment" and found["069"]["name"]
    assert client.post(PATH, json={"name": "New"}).status_code == 405

    with admin.begin() as conn:
        conn.execute(sa.text("REVOKE SELECT ON accounts FROM finance_demo_reader"))
    assert client.get(PATH).status_code == 503
    monkeypatch.delenv("DEMO_DB_PASSWORD")
    assert client.get(PATH).status_code == 503
