"""Explicitly run by make check-database, always against a fresh local container."""

import os
import random
import re
import socket
import subprocess
import time
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager, suppress
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from functools import partial
from secrets import token_hex
from typing import Any, Callable
from uuid import UUID

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from financial_core.accounts import AccountType, Money, usd_net_worth
from playwright.sync_api import Page, expect, sync_playwright
from sqlalchemy import Engine, select, text

from database.balances import (
    RequestConflict,
    accounts_on,
    record_balance,
    shown_balances,
)
from database.connection import maintenance_url, owner_transaction
from database.demo import DEMO, reader_engine
from database.models import AccountRow, Base, Observation, Owner
from database.provision_demo import provision
from database.seed import ACCOUNTS, OBSERVED, SECOND, seed


def docker(*args: str) -> str:
    return subprocess.check_output(["docker", *args], text=True).strip()


@pytest.fixture
def admin(monkeypatch: pytest.MonkeyPatch) -> Iterator[Engine]:
    password = token_hex(16)
    monkeypatch.setenv("POSTGRES_PASSWORD", password)
    monkeypatch.setenv("POSTGRES_DB", "postgres")
    monkeypatch.setenv("POSTGRES_USER", "postgres")
    container = docker(
        "run",
        "--rm",
        "-d",
        "-e",
        "POSTGRES_PASSWORD",
        "-p",
        "127.0.0.1::5432",
        "postgres:17-alpine",
    )
    try:
        port = docker("port", container, "5432/tcp").split(":")[-1]
        monkeypatch.setenv("POSTGRES_PORT", port)
        engine = sa.create_engine(maintenance_url())
        for _ in range(60):
            try:
                with engine.connect():
                    break
            except sa.exc.OperationalError:
                time.sleep(0.5)
        else:
            pytest.fail("PostgreSQL did not start")
        yield engine
        engine.dispose()
    finally:
        docker("stop", container)


def test_migration_and_seeding(admin: Engine) -> None:
    config = Config("database/alembic.ini")
    assert not sa.inspect(admin).get_table_names()
    command.upgrade(config, "head")
    command.check(config)
    for _ in range(3):
        seed(admin)
        with admin.connect() as conn:
            assert set(conn.scalars(select(Owner.id))) == {DEMO, SECOND}
            assert conn.scalar(select(sa.func.count()).select_from(AccountRow)) == 6
            rows = conn.execute(select(Observation.__table__)).all()
            assert len(rows) == 6
            assert {
                (r.owner_id, r.account_id, r.observed_at, r.currency, r.amount)
                for r in rows
            } == {(a.owner_id, a.id, OBSERVED, a.currency, a.balance) for a in ACCOUNTS}
    with admin.begin() as conn:
        conn.execute(sa.update(AccountRow).values(nickname="Daily"))
    with pytest.raises(sa.exc.IntegrityError, match="downgrade_empty"):
        command.downgrade(config, "0036")
    with admin.begin() as conn:
        assert conn.scalar(select(AccountRow.nickname)) == "Daily"
        conn.execute(sa.update(AccountRow).values(nickname=None))
    command.downgrade(config, "base")
    assert sa.inspect(admin).get_table_names() == ["alembic_version"]
    command.upgrade(config, "head")
    assert set(Base.metadata.tables) <= set(sa.inspect(admin).get_table_names())


@pytest.fixture(scope="function")
def runtime(admin: Engine) -> Iterator[Engine]:
    command.upgrade(Config("database/alembic.ini"), "head")
    seed(admin)
    password = token_hex(16)
    with admin.begin() as conn:
        conn.exec_driver_sql(
            f"CREATE ROLE app LOGIN NOSUPERUSER NOBYPASSRLS PASSWORD '{password}'"
        )
        conn.exec_driver_sql(
            "GRANT SELECT ON owners, identities, page_totals, "
            "cost_months, deleted_account_costs, card_products, card_rates, "
            "card_list_refresh TO app"
        )
        conn.exec_driver_sql(
            "GRANT SELECT, INSERT, UPDATE, DELETE ON accounts, balance_observations, "
            "transactions, category_overrides, transfer_links, securities, "
            "holding_snapshots, holdings, import_previews, imports, "
            "provider_connections, provider_accounts, unreadable_transactions, "
            "balance_snapshots, sync_jobs, job_outbox, left_out_transactions, "
            "connection_credentials, bank_consents, confirmations, erasures, "
            "possible_copies, category_rules, activity_events, page_openings, "
            "passkeys, passkey_sessions, own_categories, alert_reads, "
            "not_recurring, picked_cards, added_card_rates, "
            "bill_schedules, bill_payments, paydays, payday_deposits, "
            "not_paydays, planned_payments, savings_goals, goal_progress, "
            "monthly_plans, watches, watch_members TO app"
        )
    engine = sa.create_engine(
        maintenance_url().set(username="app", password=password),
        pool_size=1,
        max_overflow=0,
    )
    try:
        yield engine
    finally:
        engine.dispose()


def test_web_server_credentials() -> None:
    from unittest.mock import MagicMock, patch

    from postgres_overview_browser import test_browser_overview

    env = {
        "POSTGRES_PASSWORD": "synthetic-postgres",
        "DEMO_DB_PASSWORD": "synthetic-demo",
        "PRIVATE_DB_PASSWORD": "synthetic-private",
        "PRIVATE_DB_OTHER": "synthetic-other",
    }
    api = MagicMock()
    api.__enter__.return_value.poll.return_value = None
    with (
        patch("os.environ", env),
        patch("socket.socket") as sock,
        patch(
            "subprocess.Popen", side_effect=[api, OSError("stop before web")]
        ) as start,
        pytest.raises(OSError, match="stop before web"),
    ):
        sock.return_value.__enter__.return_value.connect_ex.return_value = 0
        test_browser_overview(MagicMock())
    assert start.call_args_list[0].kwargs["env"]["DEMO_DB_PASSWORD"] == "synthetic-demo"
    web = start.call_args_list[1].kwargs["env"]
    assert "API_BASE_URL" in web
    assert env.keys().isdisjoint(web)


ISSUER = "https://synthetic.supabase.co/auth/v1"


def invite_two_owners(conn: sa.Connection) -> dict[int, UUID]:
    """Create synthetic Auth tables and map users 1 and 2 to their own owners."""
    from database.models import Identity

    conn.exec_driver_sql("CREATE SCHEMA auth")
    conn.exec_driver_sql("""CREATE TABLE auth.users(
        id uuid PRIMARY KEY, email_confirmed_at timestamptz,
        deleted_at timestamptz, banned_until timestamptz)""")
    conn.exec_driver_sql("""CREATE TABLE auth.sessions(
        id uuid PRIMARY KEY, user_id uuid, not_after timestamptz,
        created_at timestamptz DEFAULT now(), factor_id uuid)""")
    conn.exec_driver_sql("""CREATE TABLE auth.mfa_factors(
        id uuid PRIMARY KEY, user_id uuid, created_at timestamptz)""")
    conn.exec_driver_sql("""CREATE TABLE auth.webauthn_credentials(
        id uuid PRIMARY KEY, user_id uuid, credential_id bytea, public_key bytea)""")
    owners = {i: UUID(int=10 + i) for i in (1, 2)}
    for i, owner in owners.items():
        conn.execute(sa.insert(Owner).values(id=owner))
        conn.execute(
            sa.insert(Identity).values(
                issuer=ISSUER, subject=UUID(int=i), owner_id=owner
            )
        )
        conn.execute(
            text("INSERT INTO auth.users VALUES (:id,now())"), {"id": UUID(int=i)}
        )
        conn.execute(
            text("INSERT INTO auth.sessions VALUES (:sid,:id,NULL,now(),:factor)"),
            {"sid": UUID(int=100 + i), "id": UUID(int=i), "factor": UUID(int=200 + i)},
        )
        conn.execute(
            text("INSERT INTO auth.mfa_factors VALUES (:factor,:id,'2026-01-01')"),
            {"factor": UUID(int=200 + i), "id": UUID(int=i)},
        )
    return owners


def test_private_sessions(
    admin: Engine, monkeypatch: pytest.MonkeyPatch, token: Callable[..., str]
) -> None:
    from unittest.mock import patch

    import httpx
    from fastapi.testclient import TestClient
    from finance_api import app

    from database import private
    from database.models import Identity
    from database.private import private_engine
    from database.provision_private import provision_private

    verified_transaction = partial(private.verified_transaction, by_passkey=False)
    config = Config("database/alembic.ini")
    command.upgrade(config, "head")
    seed(admin)
    command.downgrade(config, "0001")
    assert "identities" not in sa.inspect(admin).get_table_names()
    command.upgrade(config, "head")
    issuer = ISSUER
    with admin.begin() as conn:
        for i, owner in invite_two_owners(conn).items():
            for account in (i, 3):
                conn.execute(
                    sa.insert(AccountRow).values(
                        owner_id=owner,
                        id=UUID(int=account),
                        name=f"Owner {i}",
                        kind="checking",
                        currency="USD",
                        source="manual",
                    )
                )
    password = token_hex(16)
    monkeypatch.setenv("PRIVATE_DB_PASSWORD", password)
    provision_private()
    with (
        pytest.raises(PermissionError),
        verified_transaction(
            admin, issuer, UUID(int=1), UUID(int=101), by_passkey=False
        ),
    ):
        pytest.fail("admin must never serve private requests")
    engine = private_engine()
    with pytest.raises(sa.exc.ProgrammingError), engine.begin() as conn:
        conn.execute(text("SELECT * FROM auth.users"))
    with verified_transaction(
        engine, issuer, UUID(int=1), UUID(int=101), by_passkey=False
    ) as (conn, _):
        assert conn.scalars(select(Identity.subject)).all() == [UUID(int=1)]
        assert set(conn.scalars(select(AccountRow.owner_id))) == {UUID(int=11)}
        assert not conn.execute(
            sa.update(AccountRow)
            .where(AccountRow.owner_id == UUID(int=12))
            .values(name="forbidden")
            .returning(AccountRow.id)
        ).all()
    # Private entries are append-only and stay with their owner.
    for i in (1, 2):
        with verified_transaction(
            engine, issuer, UUID(int=i), UUID(int=100 + i), by_passkey=False
        ) as (
            conn,
            owner,
        ):
            day = date(2026, 3, 1)
            add_account(conn, owner, 4)
            record_balance(
                conn, owner, UUID(int=4), "USD", Decimal(i), day, None, UUID(int=9)
            )
            assert set(conn.scalars(select(Observation.owner_id))) == {owner}
            archive = sa.update(AccountRow).values(archived_at=sa.func.now())
            mine = archive.where(AccountRow.id == UUID(int=4))
            assert conn.execute(mine).rowcount == 1
            conn.execute(sa.update(AccountRow).values(archived_at=None))
    for forbidden in (
        sa.update(Observation).values(amount=0),
        sa.delete(Observation),
        sa.insert(Observation).values(
            owner_id=UUID(int=11),
            account_id=UUID(int=4),
            currency="USD",
            as_of=date(2026, 3, 1),
            observed_at=OBSERVED.replace(year=2999),
        ),
        sa.update(AccountRow).values(currency="EUR"),
        sa.delete(AccountRow),
    ):
        with (
            pytest.raises(sa.exc.ProgrammingError, match="permission denied"),
            verified_transaction(
                engine, issuer, UUID(int=1), UUID(int=101), by_passkey=False
            ) as (
                conn,
                _,
            ),
        ):
            conn.execute(forbidden)
    # Refuse to serve if any private table loses its row security.
    for table in (
        "accounts",
        "owners",
        "identities",
        "balance_observations",
        "transactions",
        "category_overrides",
        "transfer_links",
        "left_out_transactions",
        "not_recurring",
        "bill_schedules",
        "bill_payments",
        "paydays",
        "payday_deposits",
        "not_paydays",
        "planned_payments",
        "savings_goals",
        "goal_progress",
        "monthly_plans",
        "category_rules",
        "own_categories",
        "watches",
        "watch_members",
        "securities",
        "holding_snapshots",
        "holdings",
        "import_previews",
        "imports",
        "provider_connections",
        "provider_accounts",
        "balance_snapshots",
        "unreadable_transactions",
        "confirmations",
        "erasures",
        "possible_copies",
        "connection_credentials",
        "bank_consents",
        "sync_jobs",
        "job_outbox",
        "activity_events",
        "page_openings",
        "alert_reads",
        "passkeys",
        "passkey_sessions",
    ):
        with admin.begin() as conn:
            conn.exec_driver_sql(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
        with (
            pytest.raises(PermissionError),
            verified_transaction(
                engine, issuer, UUID(int=1), UUID(int=101), by_passkey=False
            ),
        ):
            pytest.fail(f"served without row security on {table}")
        with admin.begin() as conn:
            conn.exec_driver_sql(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    with admin.begin() as conn:
        conn.execute(
            sa.delete(Observation).where(Observation.account_id == UUID(int=4))
        )
        conn.execute(sa.delete(AccountRow).where(AccountRow.id == UUID(int=4)))

    def headers(i: int) -> dict[str, str]:
        return {"Authorization": "Bearer " + token(i)}

    def path(i: int) -> str:
        return f"/v1/accounts/{UUID(int=i)}"

    with engine.connect() as conn:
        pid = conn.scalar(text("SELECT pg_backend_pid()"))
    with TestClient(app) as client:
        mismatched = token(1, session_id=str(UUID(int=102)))
        assert (
            client.get(
                "/v1/accounts", headers={"Authorization": "Bearer " + mismatched}
            ).status_code
            == 401
        )
        for i in (1, 2, 1):
            other = 3 - i
            h = headers(i)
            result = client.get(
                "/v1/accounts",
                params={"owner_id": str(UUID(int=10 + other))},
                headers=h,
            )
            assert result.status_code == 200
            assert "no-store" in result.headers["cache-control"]
            assert [r["id"] for r in result.json()] == [
                str(UUID(int=i)),
                str(UUID(int=3)),
            ]
            assert client.get(path(i), headers=h).json()["name"] == f"Owner {i}"
            assert client.get(path(other), headers=h).status_code == 404
            alias = {"nickname": " Travel card "}
            assert (
                client.put(path(other) + "/nickname", headers=h, json=alias).status_code
                == 404
            )
            nickname = path(i) + "/nickname"
            assert client.put(nickname, headers=h, json=alias).status_code == 200
            renamed = client.get(path(i), headers=h).json()
            assert renamed["name"] == "Travel card"
            assert renamed["original_name"] == f"Owner {i}"
            assert (
                client.put(
                    nickname, headers=h, json={"nickname": "a" * 101}
                ).status_code
                == 422
            )
            cleared = client.put(nickname, headers=h, json={"nickname": "  "}).json()
            assert cleared["name"] == f"Owner {i}" and cleared["nickname"] is None
            assert (
                client.patch(path(other), headers=h, json={"name": "wrong"}).status_code
                == 404
            )
            assert (
                client.patch(
                    path(i), headers=h, json={"name": "wrong", "owner_id": "bad"}
                ).status_code
                == 422
            )
            assert (
                client.patch(path(3), headers=h, json={"name": f"New {i}"}).status_code
                == 200
            )
            with engine.connect() as conn:
                assert conn.scalar(text("SELECT pg_backend_pid()")) == pid
                assert not conn.execute(select(AccountRow.id)).all()
                assert not conn.execute(select(Identity.owner_id)).all()
                assert not conn.execute(
                    text("SELECT * FROM finance_auth.active_session")
                ).all()
        assert client.get(path(3), headers=headers(2)).json()["name"] == "New 2"
        with admin.begin() as conn:
            conn.execute(
                text("UPDATE auth.users SET email_confirmed_at=NULL WHERE id=:id"),
                {"id": UUID(int=2)},
            )
        refused = client.get("/v1/accounts", headers=headers(2))
        assert (refused.status_code, refused.json()["detail"]) == (
            401,
            "Invalid session",
        )
        # Only a session that is fine in every other way hears that access is missing.
        with admin.begin() as conn:
            conn.execute(
                text("INSERT INTO auth.users VALUES (:id, now())"), {"id": UUID(int=7)}
            )
            conn.execute(
                text(
                    "INSERT INTO auth.sessions VALUES (:open, :id, NULL),"
                    " (:ended, :id, now())"
                ),
                {"open": UUID(int=107), "ended": UUID(int=108), "id": UUID(int=7)},
            )
        passkey = [{"method": "passkey", "timestamp": 1}]
        for claims, status, detail in (
            ({}, 401, "No access yet"),
            ({"session_id": str(UUID(int=108))}, 401, "Invalid session"),
            ({"amr": passkey}, 401, "Invalid session"),
            ({"aal": "aal1"}, 403, "MFA required"),
        ):
            stranger = {"Authorization": f"Bearer {token(7, **claims)}"}
            refused = client.get("/v1/accounts", headers=stranger)
            assert (refused.status_code, refused.json()["detail"]) == (status, detail)
        # A new token cannot revive a session whose server-side lifetime ended.
        with admin.begin() as conn:
            conn.execute(
                text("INSERT INTO auth.sessions VALUES (:sid, :id, now())"),
                {"sid": UUID(int=103), "id": UUID(int=1)},
            )
            conn.execute(
                text("INSERT INTO auth.sessions VALUES (:sid, :id)"),
                {"sid": UUID(int=104), "id": UUID(int=1)},
            )
            conn.execute(
                text(
                    "INSERT INTO auth.sessions VALUES"
                    " (:sid, :id, NULL, now() - interval '7 days')"
                ),
                {"sid": UUID(int=105), "id": UUID(int=1)},
            )
            conn.execute(
                text(
                    "INSERT INTO auth.sessions VALUES"
                    " (:sid, :id, NULL, now() - interval '167 hours')"
                ),
                {"sid": UUID(int=106), "id": UUID(int=1)},
            )
        last = {"Authorization": "Bearer " + token(1, session_id=str(UUID(int=106)))}
        assert client.get("/v1/accounts", headers=last).status_code == 200
        old = {"Authorization": "Bearer " + token(1, session_id=str(UUID(int=105)))}
        assert client.get("/v1/accounts", headers=old).status_code == 401
        expired = token(1, session_id=str(UUID(int=103)))
        assert (
            client.get(
                "/v1/accounts", headers={"Authorization": "Bearer " + expired}
            ).status_code
            == 401
        )
        h = headers(1)

        def logout(url: str, **kwargs: object) -> httpx.Response:
            assert url == issuer + "/logout"
            assert kwargs["params"] == {"scope": "local"}
            assert kwargs["headers"] == {**h, "apikey": "synthetic"}
            with admin.begin() as conn:
                conn.execute(
                    text("DELETE FROM auth.sessions WHERE id=:id"),
                    {"id": UUID(int=101)},
                )
            return httpx.Response(204, request=httpx.Request("POST", url))

        with patch("httpx.post", side_effect=logout):
            assert client.post("/v1/auth/sign-out", headers=h).status_code == 204
        assert client.get("/v1/accounts", headers=h).status_code == 401
        assert client.get("/v1/accounts", headers=headers(1)).status_code == 401
        other_session = token(1, session_id=str(UUID(int=104)))
        assert (
            client.get(
                path(3), headers={"Authorization": "Bearer " + other_session}
            ).json()["name"]
            == "New 1"
        )
    engine.dispose()
    private_engine.cache_clear()


def test_manual_account_api(
    admin: Engine, monkeypatch: pytest.MonkeyPatch, token: Callable[..., str]
) -> None:
    from concurrent.futures import ThreadPoolExecutor

    import httpx
    from fastapi.testclient import TestClient
    from finance_api import app

    from database.private import private_engine
    from database.provision_private import provision_private

    command.upgrade(Config("database/alembic.ini"), "head")
    provider = UUID(int=900)
    day = date(2026, 3, 1)
    with admin.begin() as conn:
        owners = invite_two_owners(conn)
        for owner in owners.values():
            add_account(conn, owner, provider.int, source="provider")
            record_balance(conn, owner, provider, "USD", None, day)
    monkeypatch.setenv("PRIVATE_DB_PASSWORD", token_hex(16))
    provision_private()
    private_engine.cache_clear()

    def count(model: type[Base]) -> int | None:
        with admin.connect() as conn:
            return conn.scalar(select(sa.func.count()).select_from(model))

    def url(account: UUID, action: str = "") -> str:
        return f"/v1/accounts/{account}{action}"

    with TestClient(app) as client:

        def call(
            user: int, method: str, path: str, status: int, **kwargs: object
        ) -> Any:
            headers = {"Authorization": "Bearer " + token(user)}
            request: Callable[..., httpx.Response] = client.request
            result = request(method, path, headers=headers, **kwargs)
            assert result.status_code == status, result.text
            assert "no-store" in result.headers["cache-control"]
            return result.json()

        def shown(user: int, account: UUID, **params: str) -> list[tuple[str, str]]:
            entries = call(user, "GET", url(account, "/balances"), 200, params=params)
            return [(e["as_of"], e["amount"]) for e in entries]

        # Both owners use the same IDs, which must never collide.
        savings, card, unknown = UUID(int=500), UUID(int=501), UUID(int=502)
        opening = {
            "request_id": str(savings),
            "name": " Synthetic savings ",
            "kind": "savings",
            "currency": "USD",
            "institution_name": "Synthetic bank",
            "opening_balance": {"amount": "100.10", "as_of": "2026-03-01"},
        }
        for user in (1, 2):
            created = call(user, "POST", "/v1/accounts", 201, json=opening)
            assert created["balance"].pop("observed_at")
            assert created == {
                "id": str(savings),
                "name": "Synthetic savings",
                "original_name": "Synthetic savings",
                "nickname": None,
                "kind": "savings",
                "currency": "USD",
                "source": "manual",
                "institution_name": "Synthetic bank",
                "mask": None,
                "archived_at": None,
                "balance": {
                    "amount": "100.10",
                    "currency": "USD",
                    "as_of": "2026-03-01",
                    "note": None,
                },
                "unsaved_transactions": 0,
                "continued_by": None,
            }
            read = call(user, "GET", url(savings), 200)
            assert read["balance"].pop("observed_at")
            assert read == created
            assert shown(user, savings) == [("2026-03-01", "100.10")]
            assert call(user, "GET", url(provider, "/balances"), 200)[0]["amount"] is (
                None
            )
            bare = {
                "request_id": str(unknown),
                "name": "No balance yet",
                "kind": "mortgage",
                "currency": "EUR",
            }
            call(user, "POST", "/v1/accounts", 201, json=bare)
            assert shown(user, unknown) == []

        # Owner 1 has an account that owner 2 does not.
        debt = {
            "request_id": str(card),
            "name": "Synthetic card",
            "kind": "credit_card",
            "currency": "USD",
            "opening_balance": {"amount": "642.18", "as_of": "2026-03-01"},
        }
        call(1, "POST", "/v1/accounts", 201, json=debt)
        entry = {
            "request_id": str(UUID(int=600)),
            "amount": "-5.20",
            "currency": "USD",
            "as_of": "2026-03-02",
            "note": "refund",
        }
        changes: Any
        before = count(AccountRow), count(Observation)
        for method, action, body in (
            ("GET", "", None),
            ("PATCH", "", {"name": "wrong"}),
            ("POST", "/archive", None),
            ("POST", "/restore", None),
            ("POST", "/balances", entry),
            ("GET", "/balances", None),
        ):
            call(2, method, url(card, action), 404, json=body)
        call(1, "GET", url(savings), 200, params={"owner_id": str(owners[2])})
        assert (count(AccountRow), count(Observation)) == before
        assert call(1, "GET", url(card), 200)["name"] == "Synthetic card"

        # A debt is stored as entered. Negative means a credit, per ADR 0005.
        saved = call(1, "POST", url(card, "/balances"), 201, json=entry)
        assert saved["amount"] == "-5.20" and saved["note"] == "refund"
        with admin.connect() as conn:
            cards = [
                a
                for a in accounts_on(conn, owners[1], date(2026, 3, 2))
                if a.id == card
            ]
            assert usd_net_worth(owners[1], cards).total == Money(
                Decimal("5.20"), "USD"
            )

        # Retries return the first entry, even after a correction.
        later = {**entry, "request_id": str(UUID(int=601)), "amount": "7"}
        call(1, "POST", url(card, "/balances"), 201, json=later)
        before = count(AccountRow), count(Observation)
        for _ in range(2):
            assert call(1, "POST", url(card, "/balances"), 201, json=entry) == saved
            assert call(1, "POST", "/v1/accounts", 201, json=debt)["id"] == str(card)
        assert shown(1, card) == [("2026-03-02", "7"), ("2026-03-01", "642.18")]
        call(1, "POST", url(savings, "/balances"), 409, json=entry)
        for changes in ({"amount": "9"}, {"as_of": "2026-03-03"}, {"note": "x"}):
            call(1, "POST", url(card, "/balances"), 409, json=entry | changes)
        for changes in (
            {"name": "Other"},
            {"kind": "loan"},
            {"currency": "EUR"},
            {"institution_name": "Other"},
            {"opening_balance": None},
            {"opening_balance": {"amount": "1", "as_of": "2026-03-01"}},
            {"request_id": str(provider)},
        ):
            call(1, "POST", "/v1/accounts", 409, json=debt | changes)
        opened = {"opening_balance": {"amount": "1", "as_of": "2026-03-01"}}
        call(1, "POST", "/v1/accounts", 409, json=bare | opened)
        # A failed opening balance must not leave an account behind.
        reused = debt | {"request_id": entry["request_id"]}
        call(1, "POST", "/v1/accounts", 409, json=reused)
        assert (count(AccountRow), count(Observation)) == before
        # The other owner can use the same request ID.
        call(2, "POST", url(savings, "/balances"), 201, json=entry)

        together = debt | {"request_id": str(UUID(int=503)), "name": "Together"}
        rows = count(AccountRow), count(Observation)
        with ThreadPoolExecutor(4) as pool:
            results = list(
                pool.map(
                    lambda _: call(1, "POST", "/v1/accounts", 201, json=together),
                    range(4),
                )
            )
        assert all(result == results[0] for result in results)
        assert (count(AccountRow), count(Observation)) == tuple(
            (n or 0) + 1 for n in rows
        )

        # The start date is included and the end date is not.
        for i, as_of in enumerate(("2026-03-03", "2026-03-04")):
            body = entry | {"request_id": str(UUID(int=610 + i)), "as_of": as_of}
            call(1, "POST", url(savings, "/balances"), 201, json=body)
        assert shown(1, savings, start="2026-03-03") == [
            ("2026-03-04", "-5.20"),
            ("2026-03-03", "-5.20"),
        ]
        window = {"start": "2026-03-01", "end": "2026-03-04"}
        assert [d for d, _ in shown(1, savings, **window)] == [
            "2026-03-03",
            "2026-03-01",
        ]
        assert shown(1, savings, start="2026-03-03", end="2026-03-03") == []
        for params in (
            {"start": "2026-03-04", "end": "2026-03-03"},
            {"start": "1700000000"},
            {"end": "2026-02-30"},
        ):
            call(1, "GET", url(savings, "/balances"), 422, params=params)

        # The list has the balances that the overview counts today, and no later ones.
        with admin.begin() as conn:
            # Two days, because the API's today is the latest date anywhere on Earth.
            later_day = datetime.now(UTC).date() + timedelta(days=2)
            record_balance(conn, owners[1], savings, "USD", Decimal(999), later_day)
        listed = {}
        for user in (1, 2):
            rows = call(user, "GET", "/v1/accounts", 200)
            listed[user] = {UUID(row["id"]): row["balance"] for row in rows}
            assert listed[user][unknown] is None
            assert listed[user][provider]["amount"] is None
            for account, balance in listed[user].items():
                past = call(
                    user,
                    "GET",
                    url(account, "/balances"),
                    200,
                    params={"end": later_day.isoformat()},
                )
                assert balance == (past[0] if past else None)
            debts = {UUID(row["id"]) for row in rows if row["kind"] == "credit_card"}
            assert call(user, "GET", "/v1/overview", 200)["net_worth"] == str(
                sum(
                    Decimal(balance["amount"]) * (-1 if account in debts else 1)
                    for account, balance in listed[user].items()
                    if balance and balance["amount"] is not None
                )
            )
        # Both owners have an account with this ID, each with its own balance.
        assert listed[1][savings]["as_of"] == "2026-03-04"
        assert listed[2][savings]["as_of"] == "2026-03-02"
        assert card in listed[1] and card not in listed[2]

        # Invalid input is explained and never saved.
        before = count(AccountRow), count(Observation)
        fresh = {"request_id": str(UUID(int=700))}
        ahead = (datetime.now(UTC) + timedelta(days=2)).date().isoformat()
        for changes in (
            {"amount": 5.2},
            {"amount": None},
            {"amount": "1,000"},
            {"amount": "+1"},
            {"amount": "--1"},
            {"amount": "1e3"},
            {"amount": "NaN"},
            {"amount": "Infinity"},
            {"amount": "٣"},
            {"amount": "9" * 41},
            {"currency": "EUR"},
            {"currency": "usd"},
            {"as_of": "2026-02-30"},
            {"as_of": "2026-03-01T00:00:00"},
            {"as_of": 1700000000},
            {"as_of": ahead},
            {"note": "x" * 241},
            {"note": " "},
            {"note": "a\x00b"},
            {"request_id": None},
            {"owner_id": str(owners[2])},
        ):
            error = call(
                1, "POST", url(savings, "/balances"), 422, json=entry | fresh | changes
            )
            assert error["detail"][0]["loc"][:2] == ["body", next(iter(changes))]
        for changes in (
            {"name": " "},
            {"name": "x" * 101},
            {"name": "a\x00b"},
            {"kind": "pension"},
            {"currency": "ZZZ"},
            {"institution_name": "x" * 81},
            {"opening_balance": {"amount": "1", "as_of": ahead}},
            {"source": "provider"},
        ):
            call(1, "POST", "/v1/accounts", 422, json=debt | fresh | changes)
        call(1, "PATCH", url(savings), 422, json={"name": "a\x00b"})

        # Accounts from a provider are readable but cannot be edited here.
        for method, action, body in (
            ("PATCH", "", {"name": "wrong"}),
            ("POST", "/archive", None),
            ("POST", "/balances", entry | fresh),
        ):
            call(1, method, url(provider, action), 409, json=body)
        assert call(1, "GET", url(provider), 200)["name"] == "Synthetic manual 900"
        assert (count(AccountRow), count(Observation)) == before

        # Archiving keeps the account and its history, and stops new edits.
        assert call(1, "PATCH", url(card), 200, json={"name": "Old card"})["name"] == (
            "Old card"
        )
        call(1, "POST", "/v1/accounts", 409, json=debt)
        # Restoring it changes every total back to what it was.
        before_archiving = call(1, "GET", "/v1/overview", 200)
        call(1, "POST", url(card, "/archive"), 200)
        without = call(1, "GET", "/v1/overview", 200)
        assert without["coverage"]["total"] == before_archiving["coverage"]["total"] - 1
        for _ in range(2):
            restored = call(1, "POST", url(card, "/restore"), 200)
            assert restored["archived_at"] is None
            assert restored == call(1, "GET", url(card), 200)
        again = call(1, "GET", "/v1/overview", 200)
        assert again | {"as_of": None} == before_archiving | {"as_of": None}

        archived = call(1, "POST", url(card, "/archive"), 200)
        assert archived["archived_at"]
        assert call(1, "POST", url(card, "/archive"), 200) == archived
        assert archived in call(1, "GET", "/v1/accounts", 200)
        assert len(shown(1, card)) == 2
        call(1, "PATCH", url(card), 409, json={"name": "wrong"})
        call(1, "POST", url(card, "/balances"), 409, json=entry | fresh)
        assert call(1, "POST", url(card, "/balances"), 201, json=entry) == saved
        assert call(2, "GET", url(savings), 200)["archived_at"] is None

        saved_entries = count(Observation) or 0
        assert (count(AccountRow), saved_entries) == before

        def wait_for_lock() -> None:
            waiting = text(
                "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type='Lock'"
            )
            for _ in range(100):
                with admin.connect() as watcher:
                    if watcher.scalar(waiting):
                        return
                time.sleep(0.05)
            pytest.fail("The request did not wait for the account lock")

        # More accounts must not mean more queries.
        queries: list[str] = []

        def note(*args: Any) -> None:
            queries.append(args[2])

        sa.event.listen(private_engine(), "before_cursor_execute", note)
        accounts = len(call(1, "GET", "/v1/accounts", 200))
        for_many, queries[:] = len(queries), []
        few = len(call(2, "GET", "/v1/accounts", 200))
        assert few < accounts and len(queries) == for_many > 0
        sa.event.remove(private_engine(), "before_cursor_execute", note)

        with ThreadPoolExecutor(1) as pool:
            # An archive that waits for a balance is dated after that balance.
            mine = AccountRow.owner_id == owners[1], AccountRow.id == unknown
            with admin.begin() as conn:
                conn.execute(select(AccountRow.id).where(*mine).with_for_update())
                ending = pool.submit(call, 1, "POST", url(unknown, "/archive"), 200)
                wait_for_lock()
                last = record_balance(
                    conn, owners[1], unknown, "EUR", Decimal(1), date(2026, 3, 5)
                )
            archived_at = datetime.fromisoformat(ending.result()["archived_at"])
            assert archived_at > last.observed_at

            # A balance that waits for an archive is refused.
            with admin.begin() as conn:
                conn.execute(
                    sa.update(AccountRow)
                    .where(AccountRow.id == savings)
                    .values(archived_at=sa.func.now())
                )
                late = pool.submit(
                    call, 1, "POST", url(savings, "/balances"), 409, json=entry | fresh
                )
                wait_for_lock()
            late.result()
        # Only the balance added directly above was saved.
        assert (count(AccountRow), count(Observation)) == (before[0], saved_entries + 1)
    private_engine().dispose()
    private_engine.cache_clear()


def test_pool_isolation(admin: Engine, runtime: Engine) -> None:
    with pytest.raises(PermissionError), owner_transaction(admin, DEMO):
        pytest.fail("Accepted a superuser")
    with runtime.connect() as conn:
        pid = conn.scalar(text("SELECT pg_backend_pid()"))
    for owner in (DEMO, SECOND, DEMO):
        with owner_transaction(runtime, owner) as conn:
            assert conn.scalar(text("SELECT pg_backend_pid()")) == pid
            assert list(conn.scalars(select(Owner.id))) == [owner]
            expected = {a.id for a in ACCOUNTS if a.owner_id == owner}
            assert set(conn.scalars(select(AccountRow.id))) == expected
            assert set(conn.scalars(select(Observation.account_id))) == expected
            other = SECOND if owner == DEMO else DEMO
            for model in (AccountRow, Observation):
                result = conn.execute(
                    sa.delete(model)
                    .where(model.owner_id == other)
                    .returning(model.owner_id)
                )
                assert not result.all()
            assert not conn.execute(
                sa.update(AccountRow)
                .where(AccountRow.owner_id == other)
                .values(name="wrong")
                .returning(AccountRow.id)
            ).all()
        with runtime.connect() as conn:
            for table in Base.metadata.tables.values():
                assert not conn.execute(select(table)).all()


def test_writes(runtime: Engine) -> None:
    values = dict(
        owner_id=DEMO,
        account_id=UUID(int=101),
        currency="USD",
        observed_at=OBSERVED.replace(year=2027),
        as_of=date(2027, 1, 1),
        amount=Decimal("1.23456789123456789"),
    )
    with owner_transaction(runtime, DEMO) as conn:
        assert (
            conn.scalar(
                sa.insert(Observation).values(**values).returning(Observation.amount)
            )
            == values["amount"]
        )
    invalid: list[tuple[dict[str, object], str]] = [
        ({"owner_id": SECOND, "account_id": UUID(int=201), "currency": "EUR"}, "42501"),
        ({"account_id": UUID(int=201), "currency": "EUR"}, "23503"),
        ({"currency": "EUR"}, "23503"),
        ({"amount": Decimal("NaN")}, "23514"),
        ({"note": ""}, "23514"),
        ({"note": "x" * 241}, "23514"),
        ({"as_of": None}, "23502"),
    ]
    for changes, state in invalid:
        with (
            pytest.raises(sa.exc.DBAPIError) as error,
            owner_transaction(runtime, DEMO) as conn,
        ):
            conn.execute(
                sa.insert(Observation).values(
                    **{
                        **values,
                        "observed_at": OBSERVED.replace(year=2028),
                        **changes,
                    }
                )
            )
        assert getattr(error.value.orig, "sqlstate", None) == state
    with (
        pytest.raises(sa.exc.ProgrammingError),
        owner_transaction(runtime, DEMO) as conn,
    ):
        conn.execute(sa.update(AccountRow).values(owner_id=SECOND))
    with runtime.connect() as conn:
        assert not conn.execute(select(AccountRow)).all()


def test_account_insert_scope_and_currency(runtime: Engine) -> None:
    account = sa.insert(AccountRow).values(
        id=UUID(int=301),
        owner_id=DEMO,
        kind="checking",
        name="Synthetic",
        currency="USD",
        source="synthetic",
    )
    with pytest.raises(sa.exc.ProgrammingError), runtime.begin() as conn:
        conn.execute(account)
    with (
        pytest.raises(sa.exc.ProgrammingError),
        owner_transaction(runtime, SECOND) as conn,
    ):
        conn.execute(account)
    with pytest.raises(sa.exc.IntegrityError), owner_transaction(runtime, DEMO) as conn:
        conn.execute(account.values(currency="ZZZ"))
    with owner_transaction(runtime, DEMO) as conn:
        conn.execute(account)


ASSETS = "checking savings cash investment other_asset".split()
DEBTS = "credit_card loan mortgage other_debt".split()


def add_account(conn: sa.Connection, owner: UUID, i: int, **values: object) -> None:
    conn.execute(
        sa.insert(AccountRow).values(
            **{
                "owner_id": owner,
                "id": UUID(int=i),
                "name": f"Synthetic manual {i}",
                "kind": "cash",
                "currency": "USD",
                "source": "manual",
                **values,
            }
        )
    )


def test_manual_account_types(runtime: Engine) -> None:
    day = date(2026, 3, 1)
    for owner in (DEMO, SECOND):
        with owner_transaction(runtime, owner) as conn:
            conn.execute(sa.delete(Observation))
            conn.execute(sa.delete(AccountRow))
            for i, kind in enumerate(ASSETS + DEBTS, start=1):
                add_account(conn, owner, i, kind=kind, institution_name="Synthetic")
                record_balance(conn, owner, UUID(int=i), "USD", Decimal(100), day)
            found = accounts_on(conn, owner, day)
            assert {a.kind for a in found} == set(AccountType)
            # Five assets of 100 less four debts of 100, each counted once.
            assert usd_net_worth(owner, found).total == Money(Decimal(100), "USD")
    for changes in ({"kind": "pension"}, {"institution_name": "x" * 81}):
        with (
            pytest.raises(sa.exc.IntegrityError),
            owner_transaction(runtime, DEMO) as conn,
        ):
            add_account(conn, DEMO, 50, **changes)


def test_corrections_and_retries(runtime: Engine) -> None:
    account = UUID(int=900)
    first, second = date(2026, 3, 1), date(2026, 3, 2)
    request = UUID(int=7000)

    def shown(conn: sa.Connection, owner: UUID) -> list[tuple[date, Decimal | None]]:
        rows = conn.execute(
            shown_balances(owner).where(Observation.account_id == account)
        )
        return [(row.as_of, row.amount) for row in rows]

    for owner in (DEMO, SECOND):
        with owner_transaction(runtime, owner) as conn:
            add_account(conn, owner, account.int)

            def record(
                amount: str | None,
                day: date,
                note: str | None = None,
                request_id: UUID | None = None,
                *,
                conn: sa.Connection = conn,
                owner: UUID = owner,
            ) -> datetime:
                value = Decimal(amount) if amount is not None else None
                entered: datetime = record_balance(
                    conn, owner, account, "USD", value, day, note, request_id
                ).observed_at
                return entered

            before = datetime.now(UTC) - timedelta(minutes=5)
            saved = record("100.00", first, "opening", request)
            assert before < saved < datetime.now(UTC) + timedelta(minutes=5)
            record("300", second)
            # Backdated correction: entered last, but an earlier day.
            corrected = record("150.00", first, "typo")
            assert corrected > saved
            assert shown(conn, owner) == [
                (second, Decimal(300)),
                (first, Decimal(150)),
            ]
            # A late retry returns the original without undoing the correction.
            assert record("100.0", first, "opening", request) == saved
            assert shown(conn, owner)[1] == (first, Decimal(150))
            entries = conn.execute(
                select(Observation.amount, Observation.note)
                .where(Observation.account_id == account, Observation.as_of == first)
                .order_by(Observation.observed_at)
            ).all()
            assert [tuple(e) for e in entries] == [
                (Decimal(100), "opening"),
                (Decimal(150), "typo"),
            ]
            for amount, day, note in (
                ("999", first, "opening"),
                (None, first, "opening"),
                ("100", second, "opening"),
                ("100", first, "other"),
            ):
                with pytest.raises(RequestConflict):
                    record(amount, day, note, request)
            assert [
                a.balance
                for day in (date(2026, 2, 28), first, second)
                for a in accounts_on(conn, owner, day)
                if a.id == account
            ] == [None, Decimal(150), Decimal(300)]
            # An unknown correction stays unknown instead of reviving old values.
            record(None, second)
            assert shown(conn, owner)[0] == (second, None)
    # One owner cannot reuse, see or be blocked by another owner's request ID.
    with owner_transaction(runtime, DEMO) as conn:
        assert set(conn.scalars(select(Observation.owner_id))) == {DEMO}
        assert not conn.execute(shown_balances(SECOND)).all()
        assert not accounts_on(conn, SECOND, second)
    with (
        pytest.raises(sa.exc.ProgrammingError),
        owner_transaction(runtime, DEMO) as conn,
    ):
        record_balance(conn, SECOND, account, "USD", Decimal(1), first)


def test_concurrent_retry(admin: Engine, runtime: Engine) -> None:
    from concurrent.futures import ThreadPoolExecutor

    account, day, request = UUID(int=101), date(2026, 3, 1), UUID(int=7001)
    engine = sa.create_engine(runtime.url, pool_size=4)

    def save(_: int) -> datetime:
        with owner_transaction(engine, DEMO) as conn:
            row = record_balance(
                conn, DEMO, account, "USD", Decimal(5), day, None, request
            )
            conn.execute(text("SELECT pg_sleep(0.2)"))
            entered: datetime = row.observed_at
            return entered

    with ThreadPoolExecutor(4) as pool:
        assert len(set(pool.map(save, range(4)))) == 1
    engine.dispose()
    with admin.connect() as conn:
        query = select(sa.func.count()).where(Observation.request_id == request)
        assert conn.scalar(query) == 1


def test_equal_entry_times(admin: Engine, runtime: Engine) -> None:
    """Two saves can read the same microsecond from the clock."""
    from concurrent.futures import ThreadPoolExecutor

    account, day = UUID(int=101), date(2026, 3, 1)
    engine = sa.create_engine(runtime.url, pool_size=4)

    def save(amount: int, request: int | None = None) -> Any:
        request_id = UUID(int=request) if request else None
        with owner_transaction(engine, DEMO) as conn:
            return record_balance(
                conn, DEMO, account, "USD", Decimal(amount), day, None, request_id
            )

    def set_clock(default: str) -> None:
        with admin.begin() as conn:
            conn.exec_driver_sql(
                "ALTER TABLE balance_observations "
                f"ALTER observed_at SET DEFAULT {default}"
            )

    with admin.begin() as conn:
        # Each second lasts for four reads.
        conn.exec_driver_sql("CREATE SEQUENCE ticks MINVALUE 0")
        conn.exec_driver_sql("GRANT USAGE ON ticks TO app")
    start = datetime(2100, 1, 1, tzinfo=UTC)
    forget = sa.delete(Observation).where(Observation.observed_at >= start)
    set_clock("to_timestamp(4102444800 + nextval('ticks') / 4)")
    try:
        # Different entries are all stored, in order, with or without a request ID.
        saved = [save(1), save(2), save(3, 7101), save(4, 7102), save(4)]
        assert [row.amount for row in saved] == [1, 2, 3, 4, 4]
        assert [row.request_id and row.request_id.int for row in saved] == [
            None,
            None,
            7101,
            7102,
            None,
        ]
        times = [row.observed_at for row in saved]
        assert times == sorted(set(times))
        with pytest.raises(RequestConflict):
            save(5, 7101)

        # Copies of one request that start together all return its one entry.
        with ThreadPoolExecutor(4) as pool:
            for request in range(7201, 7226):
                with admin.begin() as conn:
                    conn.exec_driver_sql(
                        "LOCK TABLE balance_observations IN EXCLUSIVE MODE"
                    )
                    conn.execute(forget)
                    conn.exec_driver_sql("SELECT setval('ticks', 0, false)")
                    copies = [pool.submit(save, 5, request) for _ in range(4)]
                    wait_for_saves(admin, 4)
                assert len({copy.result().observed_at for copy in copies}) == 1
    finally:
        engine.dispose()
        set_clock("clock_timestamp()")
        with admin.begin() as conn:
            conn.exec_driver_sql("DROP SEQUENCE ticks")
            conn.execute(forget)


def wait_for_saves(admin: Engine, count: int) -> None:
    """Wait until this many saves stand in line for a lock."""
    waiting = text("SELECT count(*) FROM pg_locks WHERE NOT granted")
    for _ in range(500):
        with admin.connect() as conn:
            if conn.scalar(waiting) == count:
                return
        time.sleep(0.01)
    pytest.fail("The saves did not wait for the lock")


def test_archive_keeps_history(runtime: Engine) -> None:
    day = OBSERVED.date()
    card = UUID(int=103)
    with owner_transaction(runtime, DEMO) as conn:
        before = usd_net_worth(DEMO, accounts_on(conn, DEMO, day))
        assert before.total == Money(Decimal("9143.32"), "USD")
        assert not conn.execute(
            sa.update(AccountRow)
            .where(AccountRow.owner_id == SECOND)
            .values(archived_at=sa.func.now(), institution_name="wrong")
            .returning(AccountRow.id)
        ).all()
        conn.execute(
            sa.update(AccountRow)
            .where(AccountRow.id == card)
            .values(archived_at=sa.func.now())
        )
        after = usd_net_worth(DEMO, accounts_on(conn, DEMO, day))
        assert after.total == Money(Decimal("9785.50"), "USD")
        history = shown_balances(DEMO).where(Observation.account_id == card)
        assert [r.amount for r in conn.execute(history)] == [Decimal("642.18")]
    with owner_transaction(runtime, SECOND) as conn:
        assert not conn.scalars(
            select(AccountRow.id).where(AccountRow.archived_at.is_not(None))
        ).all()


def test_balance_migration(admin: Engine) -> None:
    config = Config("database/alembic.ini")
    command.upgrade(config, "0002")
    accounts = sa.table(
        "accounts",
        *map(sa.column, ("owner_id", "id", "name", "kind", "currency", "source")),
    )
    balances = sa.table(
        "balance_observations",
        *map(
            sa.column, ("owner_id", "account_id", "observed_at", "currency", "amount")
        ),
    )
    # 23:30 on the 1st in New York is already the 2nd in UTC.
    instant = datetime.fromisoformat("2026-01-01T23:30:00-05:00")
    with admin.begin() as conn:
        for owner in (DEMO, SECOND):
            conn.execute(sa.insert(Owner).values(id=owner))
            conn.execute(
                sa.insert(accounts).values(
                    owner_id=owner,
                    id=UUID(int=1),
                    name="Synthetic",
                    kind="savings",
                    currency="USD",
                    source="synthetic",
                )
            )
            conn.execute(
                sa.insert(balances).values(
                    owner_id=owner,
                    account_id=UUID(int=1),
                    observed_at=instant,
                    currency="USD",
                    amount=Decimal("12.340"),
                )
            )

    def snapshot() -> list[tuple[object, ...]]:
        with admin.connect() as conn:
            return [
                tuple(r)
                for r in conn.execute(select(balances).order_by(balances.c.owner_id))
            ]

    original = snapshot()
    # A migration login that owns the tables is still subject to forced RLS.
    with admin.begin() as conn:
        conn.exec_driver_sql("CREATE ROLE migrator NOSUPERUSER NOBYPASSRLS")
        conn.exec_driver_sql("GRANT ALL ON SCHEMA public TO migrator")
        for table in sa.inspect(conn).get_table_names():
            conn.exec_driver_sql(f"ALTER TABLE {table} OWNER TO migrator")
        conn.exec_driver_sql("ALTER ROLE postgres SET role = migrator")
    fresh = sa.create_engine(maintenance_url(), poolclass=sa.NullPool)
    with fresh.connect() as conn:
        assert conn.scalar(text("SELECT current_user")) == "migrator"
    for revision in ("0003", "0002", "0003"):
        (command.downgrade if revision == "0002" else command.upgrade)(config, revision)
        assert snapshot() == original
    with admin.begin() as conn:
        assert set(conn.scalars(select(Observation.as_of))) == {date(2026, 1, 2)}
    # Stop a downgrade that would revive, misdate or drop what was entered.
    for table, change in (
        ("accounts", "kind = 'loan'"),
        ("accounts", "archived_at = now()"),
        ("accounts", "institution_name = 'Synthetic'"),
        ("balance_observations", "as_of = as_of - 1"),
        ("balance_observations", "note = 'typo'"),
    ):
        with admin.begin() as conn:
            conn.exec_driver_sql(
                f"UPDATE {table} SET {change} WHERE owner_id = '{SECOND}'"
            )
        with pytest.raises(sa.exc.IntegrityError):
            command.downgrade(config, "0002")
        with admin.begin() as conn:
            if table == "accounts":
                conn.exec_driver_sql(
                    "UPDATE accounts SET kind = 'savings', archived_at = NULL, "
                    "institution_name = NULL"
                )
            else:
                conn.exec_driver_sql(
                    "UPDATE balance_observations SET as_of = '2026-01-02', note = NULL"
                )
    command.downgrade(config, "0002")
    assert snapshot() == original


@pytest.fixture
def demo(admin: Engine, monkeypatch: pytest.MonkeyPatch) -> Engine:
    command.upgrade(Config("database/alembic.ini"), "head")
    monkeypatch.setenv("DEMO_DB_PASSWORD", token_hex(16))
    provision()
    return admin


def test_api_demo(demo: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    import httpx
    from finance_api import app

    seed(demo)
    with (
        pytest.raises(sa.exc.ProgrammingError, match="permission denied"),
        owner_transaction(reader_engine(), DEMO) as conn,
    ):
        conn.execute(sa.delete(Observation))
    # A newer observation under the same account ID must stay private.
    with demo.begin() as conn:
        conn.execute(
            sa.insert(AccountRow).values(
                owner_id=SECOND,
                id=UUID(int=101),
                name="Other checking",
                currency="USD",
                kind="checking",
                source="synthetic",
            )
        )
        conn.execute(
            sa.insert(Observation).values(
                owner_id=SECOND,
                account_id=UUID(int=101),
                currency="USD",
                amount=Decimal("999.99"),
                observed_at=OBSERVED.replace(year=2027),
                as_of=date(2027, 1, 1),
            )
        )
        # Neither a later entry for an earlier day nor an earlier entry for the
        # same day may replace the current balance.
        for entered, day in ((1, -1), (-1, 0)):
            conn.execute(
                sa.insert(Observation).values(
                    owner_id=DEMO,
                    account_id=UUID(int=101),
                    currency="USD",
                    amount=Decimal("1.00"),
                    observed_at=OBSERVED + timedelta(hours=entered),
                    as_of=OBSERVED.date() + timedelta(days=day),
                )
            )

    async def exercise() -> None:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            path = "/v1/demo/checking"
            response = await client.get(
                path, params={"owner_id": str(SECOND)}, headers={"X-Owner": str(SECOND)}
            )
            assert response.status_code == 200
            assert response.json() == {
                "name": "Main checking",
                "currency": "USD",
                "amount": "4285.50",
                "as_of": "2026-01-01T12:00:00Z",
            }
            assert "no-store" in response.headers["cache-control"]
            assert (await client.post(path)).status_code == 405
            monkeypatch.delenv("DEMO_DB_PASSWORD")
            failed = await client.get(path)
            assert failed.status_code == 503
            assert "no-store" in failed.headers["cache-control"]
            assert failed.json() is None

    asyncio.run(exercise())


def test_demo_connections_are_reused_without_an_owner(
    demo: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed(demo)
    engine = reader_engine()
    assert reader_engine() is engine
    pid = text("SELECT pg_backend_pid()")
    accounts = select(AccountRow.owner_id)

    def visit(owner: UUID) -> int:
        with owner_transaction(engine, owner) as conn:
            assert set(conn.scalars(accounts)) == {owner}
            return int(conn.scalar(pid) or 0)

    # One connection serves both owners in turn, and nobody between them.
    first = visit(DEMO)
    for failing in (False, True):
        if failing:
            with pytest.raises(sa.exc.DBAPIError), owner_transaction(engine, DEMO) as c:
                assert c.scalars(accounts).all()
                c.exec_driver_sql("SELECT 1 / 0")
        with engine.begin() as conn:
            assert conn.scalar(pid) == first
            assert not conn.scalar(text("SELECT current_setting('finance.owner_id')"))
            assert not conn.scalars(accounts).all()
        assert visit(SECOND) == first
        assert visit(DEMO) == first

    # Two revisions can overlap while deploying. Supabase Free allows 15.
    held = [engine.connect() for _ in range(5)]
    with pytest.raises(sa.exc.TimeoutError):
        engine.connect()
    for conn in held:
        conn.close()

    # A pooler restart or a paused container leaves dead connections behind.
    with demo.begin() as conn:
        conn.execute(
            text(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE usename = 'finance_demo_reader'"
            )
        )
    assert visit(DEMO) != first
    # A new password or server gets its own pool.
    monkeypatch.setenv("DEMO_DB_PASSWORD", token_hex(16))
    assert reader_engine() is not engine
    engine.dispose()


def server_port() -> int:
    """Find a port that stays free until the server has started.

    The system gives out ports from 32768 on Linux and 49152 on macOS, also to the
    containers that Docker starts for other tests. One of those could be faster. Below
    that, each of the processes that run tests has a thousand of its own.
    """
    process = int(os.getenv("PYTEST_XDIST_WORKER", "gw0").removeprefix("gw"))
    first = 20_000 + process % 10 * 1_000
    for port in random.sample(range(first, first + 1_000), 100):
        with socket.socket() as sock, suppress(OSError):
            sock.bind(("127.0.0.1", port))
            return port
    pytest.fail("No free port for a test server")


@contextmanager
def server(cmd: list[str], env: dict[str, str]) -> Iterator[str]:
    port = server_port()
    with subprocess.Popen([*cmd, "--port", str(port)], env=env) as proc:
        try:
            for _ in range(100):
                if proc.poll() is not None:
                    pytest.fail(f"{cmd[0]} exited before serving")
                with socket.socket() as probe:
                    if probe.connect_ex(("127.0.0.1", port)) == 0:
                        break
                time.sleep(0.1)
            else:
                pytest.fail(f"{cmd[0]} failed to start")
            yield f"http://127.0.0.1:{port}"
        finally:
            proc.terminate()


def observe_layout_shifts(page: Page) -> None:
    page.add_init_script("""
        window.shifts = [];
        const observer = new PerformanceObserver(list => {
            for (const entry of list.getEntries()) window.shifts.push(entry.value);
        });
        observer.observe({type: "layout-shift", buffered: true});
    """)


def assert_stable_layout(page: Page) -> None:
    page.wait_for_load_state("networkidle")
    page.evaluate(
        "() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))"
    )
    shifts = page.evaluate("window.shifts")
    assert sum(shifts) < 0.02, shifts


def wait_until(page: Page, expression: str) -> None:
    """Unlike wait_for_function, does not use eval, which our policy refuses."""
    for _ in range(300):
        if page.evaluate(expression):
            return
        page.wait_for_timeout(100)
    pytest.fail(f"Never became true: {expression}")


def web_server(api_url: str) -> AbstractContextManager[str]:
    web = [
        "node",
        "apps/web/node_modules/next/dist/bin/next",
        "start",
        "apps/web",
        "--hostname",
        "127.0.0.1",
    ]
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("POSTGRES_", "DEMO_DB_", "PRIVATE_DB_"))
    }
    return server(web, {**env, "API_BASE_URL": api_url})


def test_browser_manual_preview() -> None:
    console_errors: list[str] = []
    page_errors: list[str] = []
    with web_server("http://127.0.0.1:1") as url, sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 320, "height": 800})
        page.on(
            "console",
            lambda msg: (
                console_errors.append(msg.text) if msg.type == "error" else None
            ),
        )
        page.on("pageerror", lambda exc: page_errors.append(str(exc)))
        opened = page.goto(f"{url}/preview/manual-accounts", wait_until="networkidle")
        assert opened
        assert "frame-ancestors 'none'" in opened.headers["content-security-policy"]
        assert opened.headers["x-content-type-options"] == "nosniff"

        card = page.get_by_role("article", name="Pinecrest Household Checking")
        active = page.get_by_text("6 accounts", exact=True)
        expect(active).to_be_visible()

        # Blank create submit focuses the first invalid required field.
        page.get_by_role("button", name="Save account").click()
        name = page.get_by_role("textbox", name="Account name", exact=True)
        expect(name).to_be_focused()
        expect(name).to_have_attribute("required", "")
        expect(name).to_have_attribute("aria-invalid", "true")

        # History toggle must not point aria-controls at an unmounted panel.
        history = card.get_by_role("button", name="History")
        expect(history).not_to_have_attribute("aria-controls", re.compile(r".+"))

        # Slow archive invalidated by Reset fixtures must leave 6 active accounts.
        page.clock.install()
        page.get_by_label("Simulate slow save").check()
        archive = card.get_by_role("button", name="Archive", exact=True)
        archive.press("Enter")
        confirm = card.get_by_role("button", name="Archive account")
        confirm.press("Enter")
        expect(archive).to_be_disabled()
        page.get_by_role("button", name="Reset fixtures").click()
        page.clock.fast_forward(2000)
        page.clock.run_for(100)
        expect(active).to_be_visible()
        expect(card).to_be_visible()

        # Slow create invalidated by Reset fixtures must not add a ghost account.
        page.get_by_label("Simulate slow save").check()
        name.fill("Slow Ghost Account")
        page.get_by_role("combobox", name="Currency").select_option("USD")
        page.get_by_role("button", name="Save account").click()
        expect(page.get_by_role("button", name="Saving account…")).to_be_disabled()
        page.get_by_role("button", name="Reset fixtures").click()
        page.clock.fast_forward(2000)
        page.clock.run_for(100)
        expect(active).to_be_visible()
        expect(page.get_by_role("article", name="Slow Ghost Account")).to_have_count(0)

        # Overlong balance note must display an inline field error and receive focus.
        card.get_by_role("button", name="Update balance").press("Enter")
        amount = card.get_by_placeholder("0.00")
        expect(amount).to_be_focused()
        amount.fill("0.00")
        note = card.get_by_label("Note")
        note.fill("x" * 241)
        save = card.get_by_role("button", name="Save balance update")
        save.click()
        expect(note).to_have_attribute("aria-invalid", "true")
        expect(note).to_have_accessible_description(
            "Note must be 240 characters or fewer."
        )
        expect(note).to_be_focused()
        expect(amount).to_have_value("0.00")

        # Fixing to 240 chars clears the error; failure preserves input; save persists.
        note.fill("x" * 240)
        expect(note).not_to_have_attribute("aria-invalid", "true")
        page.get_by_label("Simulate save failure").check()
        save.click()
        expect(card.get_by_role("alert")).to_contain_text("Simulated save failure")
        expect(note).to_have_value("x" * 240)
        page.get_by_label("Simulate save failure").uncheck()
        save.click()
        history.click()
        expect(history).to_have_attribute("aria-controls", re.compile(r".+"))
        expect(card.get_by_role("list").get_by_text("x" * 240)).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

        # Keyboard archive tells what happened, and moves the account with its history.
        archive.press("Enter")
        confirm.press("Enter")
        status = page.get_by_role("status").filter(has_text="archived")
        expect(status).to_be_focused()
        expect(page.get_by_text("5 accounts", exact=True)).to_be_visible()
        expect(card).to_have_count(0)
        archived = page.get_by_role("region", name="Archived accounts")
        expect(archived).to_contain_text("2 accounts")
        archived.get_by_role("button", name="Archived accounts").press("Enter")
        expect(archived.get_by_role("article")).to_have_count(2)
        expect(card.get_by_role("button", name="Archive")).to_have_count(0)
        history.click()
        expect(card.get_by_role("list").get_by_text("x" * 240)).to_be_visible()

        # Another currency counts for one account. The next one starts with USD again.
        currency = page.get_by_role("combobox", name="Currency")
        name.fill("Travel cash")
        currency.select_option("EUR")
        page.get_by_role("textbox", name="Amount", exact=True).fill("5")
        page.get_by_role("button", name="Save account").click()
        travel = page.get_by_role("article", name="Travel cash")
        expect(travel.get_by_text("€5.00")).to_be_visible()
        expect(currency).to_have_value("USD")

        # Max-length account name wraps without horizontal overflow at 320px and 1280px.
        name.fill("A" * 80)
        page.get_by_role("button", name="Save account").click()
        created = page.get_by_role("article", name="A" * 80)
        expect(created.get_by_text("No balance recorded")).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.set_viewport_size({"width": 1280, "height": 900})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

        assert console_errors == []
        assert page_errors == []
        browser.close()


def test_browser_manual_preview_races() -> None:
    console_errors: list[str] = []
    page_errors: list[str] = []
    with web_server("http://127.0.0.1:1") as url, sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.on(
            "console",
            lambda msg: (
                console_errors.append(msg.text) if msg.type == "error" else None
            ),
        )
        page.on("pageerror", lambda exc: page_errors.append(str(exc)))
        page.goto(f"{url}/preview/manual-accounts", wait_until="networkidle")

        six = page.get_by_text("6 accounts", exact=True)
        entries = page.get_by_role("article").get_by_role("listitem")

        # 1. Immediate (same-task, slow save OFF) reset races for all 4 operations.
        # Create + immediate reset
        page.get_by_role("textbox", name="Account name", exact=True).fill(
            "Same Task Ghost"
        )
        page.get_by_role("combobox", name="Currency").select_option("USD")
        page.evaluate(
            """() => {
                const form = document.querySelector("section form");
                const reset = [...document.querySelectorAll("button")]
                    .find((b) => b.textContent?.includes("Reset fixtures"));
                form.requestSubmit();
                reset.click();
            }"""
        )
        page.wait_for_timeout(100)
        expect(six).to_be_visible()
        expect(page.get_by_role("article", name="Same Task Ghost")).to_have_count(0)

        # Archive + immediate reset
        card = page.get_by_role("article", name="Pinecrest Household Checking")
        card.get_by_role("button", name="Archive", exact=True).click()
        page.evaluate(
            """() => {
                const article = [...document.querySelectorAll("article")].find(
                    (a) => a.textContent?.includes("Pinecrest Household Checking"),
                );
                const confirm = [...article.querySelectorAll("button")].find(
                    (b) => b.textContent?.includes("Archive account"),
                );
                const reset = [...document.querySelectorAll("button")].find(
                    (b) => b.textContent?.includes("Reset fixtures"),
                );
                confirm.click();
                reset.click();
            }"""
        )
        page.wait_for_timeout(100)
        expect(six).to_be_visible()
        expect(card).to_be_visible()

        # Rename + immediate reset
        card.get_by_role("button", name="Rename").click()
        card.get_by_label("New account name").fill("Same Task Rename")
        page.evaluate(
            """() => {
                const article = [...document.querySelectorAll("article")].find(
                    (a) => a.textContent?.includes("Pinecrest Household Checking"),
                );
                const form = article.querySelector("form");
                const reset = [...document.querySelectorAll("button")].find(
                    (b) => b.textContent?.includes("Reset fixtures"),
                );
                form.requestSubmit();
                reset.click();
            }"""
        )
        page.wait_for_timeout(100)
        expect(six).to_be_visible()
        expect(page.get_by_role("article", name="Same Task Rename")).to_have_count(0)
        expect(card).to_be_visible()

        # Balance update + immediate reset
        card.get_by_role("button", name="Update balance").click()
        card.get_by_placeholder("0.00").fill("777.77")
        card.get_by_label("Note").fill("same-task-note")
        page.evaluate(
            """() => {
                const article = [...document.querySelectorAll("article")].find(
                    (a) => a.textContent?.includes("Pinecrest Household Checking"),
                );
                const form = article.querySelector("form");
                const reset = [...document.querySelectorAll("button")].find(
                    (b) => b.textContent?.includes("Reset fixtures"),
                );
                form.requestSubmit();
                reset.click();
            }"""
        )
        page.wait_for_timeout(100)
        expect(six).to_be_visible()
        card.get_by_role("button", name="History").click()
        expect(entries).to_have_count(3)

        # 2. Delayed (slow save ON) reset / unmount races for all 4 operations.
        page.clock.install()
        name = page.get_by_role("textbox", name="Account name", exact=True)
        page.get_by_label("Simulate slow save").check()
        card.get_by_role("button", name="Rename").click()
        card.get_by_label("New account name").fill("Slow Ghost Rename")
        card.get_by_role("button", name="Save name").click()
        page.get_by_role("button", name="Reset fixtures").click()
        page.clock.fast_forward(2000)
        page.clock.run_for(100)
        expect(page.get_by_role("article", name="Slow Ghost Rename")).to_have_count(0)
        expect(six).to_be_visible()

        page.get_by_label("Simulate slow save").check()
        card.get_by_role("button", name="Update balance").click()
        card.get_by_placeholder("0.00").fill("888.88")
        card.get_by_label("Note").fill("slow-ghost-note")
        card.get_by_role("button", name="Save balance update").click()
        page.get_by_role("button", name="Reset fixtures").click()
        page.clock.fast_forward(2000)
        page.clock.run_for(100)
        card.get_by_role("button", name="History").click()
        expect(entries).to_have_count(3)

        # 3. A failed slow save keeps the draft and says so on its own account.
        cedar = page.get_by_role("article", name="Cedar Travel Envelope")
        page.get_by_label("Simulate slow save").check()
        page.get_by_label("Simulate save failure").check()
        card.get_by_role("button", name="Update balance").click()
        card.get_by_placeholder("0.00").fill("123.45")
        card.get_by_label("Note").fill("kept-draft")
        card.get_by_role("button", name="Save balance update").click()
        cedar.get_by_role("button", name="Rename").click()
        cedar.get_by_label("New account name").fill("Cedar Pending Rename")
        cedar.get_by_role("button", name="Save name").click()
        page.clock.fast_forward(2000)
        page.clock.run_for(100)
        expect(card.get_by_role("alert")).to_contain_text("Simulated save failure")
        expect(card.get_by_placeholder("0.00")).to_have_value("123.45")
        expect(card.get_by_label("Note")).to_have_value("kept-draft")
        expect(cedar.get_by_role("alert")).to_contain_text("Simulated save failure")
        expect(cedar.get_by_label("New account name")).to_have_value(
            "Cedar Pending Rename"
        )
        page.get_by_label("Simulate save failure").uncheck()
        page.get_by_label("Simulate slow save").uncheck()
        card.get_by_role("button", name="Save balance update").click()
        expect(card.get_by_role("status")).to_contain_text("Recorded 123.45 USD")
        expect(entries).to_have_count(4)
        cedar.get_by_role("button", name="Save name").click()
        cedar_renamed = page.get_by_role("article", name="Cedar Pending Rename")
        expect(cedar_renamed.get_by_role("status")).to_contain_text(
            "Renamed account to Cedar Pending Rename"
        )

        # 4. Same-tick duplicate submissions for all 4 operations dispatch 1 timer each.
        page.get_by_role("button", name="Reset fixtures").click()
        page.evaluate(
            """() => {
                window.__slowTimers = 0;
                const orig = window.setTimeout;
                window.setTimeout = (fn, ms, ...args) => {
                    if (ms >= 1000) window.__slowTimers += 1;
                    return orig.call(window, fn, ms, ...args);
                };
            }"""
        )

        # Create x2 same-tick
        page.get_by_label("Simulate slow save").check()
        name.fill("Single Create Only")
        page.get_by_role("combobox", name="Currency").select_option("USD")
        page.evaluate(
            """() => {
                window.__slowTimers = 0;
                const form = document.querySelector("section form");
                form.requestSubmit();
                form.requestSubmit();
            }"""
        )
        assert page.evaluate("window.__slowTimers") == 1
        page.clock.fast_forward(2000)
        page.clock.run_for(100)
        expect(page.get_by_role("article", name="Single Create Only")).to_have_count(1)

        # Rename x2 same-tick
        card.get_by_role("button", name="Rename").click()
        card.get_by_label("New account name").fill("Single Rename Only")
        page.evaluate(
            """() => {
                window.__slowTimers = 0;
                const article = [...document.querySelectorAll("article")].find(
                    (a) => a.textContent?.includes("Pinecrest Household Checking"),
                );
                const form = article.querySelector("form");
                form.requestSubmit();
                form.requestSubmit();
            }"""
        )
        assert page.evaluate("window.__slowTimers") == 1
        page.clock.fast_forward(2000)
        page.clock.run_for(100)
        renamed = page.get_by_role("article", name="Single Rename Only")
        expect(renamed).to_have_count(1)

        # Balance update x2 same-tick
        renamed.get_by_role("button", name="Update balance").click()
        renamed.get_by_placeholder("0.00").fill("50.00")
        page.evaluate(
            """() => {
                window.__slowTimers = 0;
                const article = [...document.querySelectorAll("article")]
                    .find((a) => a.textContent?.includes("Single Rename Only"));
                const form = article.querySelector("form");
                form.requestSubmit();
                form.requestSubmit();
            }"""
        )
        assert page.evaluate("window.__slowTimers") == 1
        page.clock.fast_forward(2000)
        page.clock.run_for(100)
        renamed.get_by_role("button", name="History").click()
        expect(entries).to_have_count(4)

        # Archive x2 same-tick
        renamed.get_by_role("button", name="Archive", exact=True).click()
        page.evaluate(
            """() => {
                window.__slowTimers = 0;
                const article = [...document.querySelectorAll("article")]
                    .find((a) => a.textContent?.includes("Single Rename Only"));
                const confirm = [...article.querySelectorAll("button")]
                    .find((b) => b.textContent?.includes("Archive account"));
                confirm.click();
                confirm.click();
            }"""
        )
        assert page.evaluate("window.__slowTimers") == 1
        page.clock.fast_forward(2000)
        page.clock.run_for(100)
        expect(six).to_be_visible()
        archived = page.get_by_role("region", name="Archived accounts")
        expect(archived).to_contain_text("2 accounts")

        assert console_errors == []
        assert page_errors == []
        browser.close()
