"""Explicitly run by make check-database, always against a fresh local container."""

import subprocess
import time
from collections.abc import Iterator
from decimal import Decimal
from secrets import token_hex
from uuid import UUID

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, select, text

from database.connection import local_url, owner_transaction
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
        engine = sa.create_engine(local_url())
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
        conn.exec_driver_sql("GRANT SELECT ON owners TO app")
        conn.exec_driver_sql(
            "GRANT SELECT, INSERT, UPDATE, DELETE "
            "ON accounts, balance_observations TO app"
        )
    engine = sa.create_engine(
        local_url().set(username="app", password=password), pool_size=1, max_overflow=0
    )
    try:
        yield engine
    finally:
        engine.dispose()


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
                "name": "Synthetic checking 101",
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


def test_browser_demo(demo: Engine) -> None:
    import os
    import socket
    import sys
    from contextlib import contextmanager
    from datetime import timedelta

    from playwright.sync_api import expect, sync_playwright

    @contextmanager
    def server(cmd: list[str], env: dict[str, str]) -> Iterator[str]:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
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

    api = [sys.executable, "-m", "uvicorn", "finance_api:app", "--host", "127.0.0.1"]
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
        if not k.startswith(("POSTGRES_", "DEMO_DB_"))
    }
    with (
        server(api, dict(os.environ)) as api_url,
        server(web, {**env, "API_BASE_URL": api_url}) as url,
        sync_playwright() as playwright,
    ):
        browser = playwright.chromium.launch()
        page = browser.new_page()
        page.goto(url)
        expect(page.get_by_text("No accounts yet")).to_be_visible()
        seed(demo)
        page.reload()
        expect(page.get_by_text("Synthetic checking 101")).to_be_visible()
        expect(page.get_by_text("$4,285.50")).to_be_visible()
        expect(page.locator("time")).to_be_visible()
        expect(page.locator("time")).to_contain_text("12:00 PM UTC")
        expect(page.locator("time")).to_have_attribute(
            "datetime", "2026-01-01T12:00:00.000Z"
        )
        page.set_viewport_size({"width": 375, "height": 812})
        for days, amount in [(1, Decimal("0.00")), (2, None)]:
            with demo.begin() as conn:
                conn.execute(
                    sa.insert(Observation).values(
                        owner_id=DEMO,
                        account_id=UUID(int=101),
                        currency="USD",
                        amount=amount,
                        observed_at=OBSERVED + timedelta(days=days),
                    )
                )
            page.reload()
            expect(page.locator("time")).to_have_attribute(
                "datetime", f"2026-01-0{days + 1}T12:00:00.000Z"
            )
            expect(page.get_by_text("$4,285.50")).to_have_count(0)
            if amount is None:
                expect(page.get_by_text("Balance unavailable")).to_be_visible()
                expect(page.get_by_text("$0.00")).to_have_count(0)
            else:
                expect(page.get_by_text("$0.00")).to_be_visible()
        with demo.begin() as conn:
            conn.exec_driver_sql("REVOKE SELECT ON accounts FROM finance_demo_reader")
        page.reload()
        expect(page.get_by_text("Balance unavailable")).to_be_visible()
        expect(
            page.get_by_text("The local demo could not be reached.", exact=False)
        ).to_be_visible()
        expect(page.locator("time")).to_have_count(0)
        browser.close()
