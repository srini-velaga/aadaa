"""Set up the demo the way a hosted database allows. Run by make check-database.

Hosted administrators are not superusers, and Supabase grants its own API roles
access to every new table.
"""

from datetime import UTC, date, datetime
from decimal import Decimal
from secrets import token_hex
from typing import Any
from uuid import UUID

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from finance_api import app
from postgres import admin  # noqa: F401
from sqlalchemy import Engine

from database.connection import maintenance_url
from database.demo import DEMO, checking, reader_engine
from database.history import BROKERAGE, MERCHANTS, seed_history, transactions
from database.models import (
    AccountRow,
    Base,
    HoldingRow,
    Observation,
    SecurityRow,
    TransactionRow,
)
from database.portfolio import seed_portfolio
from database.provision_demo import provision
from database.provision_worker import provision_worker
from database.rename_samples import rename_samples
from database.seed import ACCOUNTS, seed
from database.update_samples import OLD_SECURITIES, update_samples
from scripts.check_demo import check_pages

API_ROLES = ("anon", "authenticated", "service_role")
PRIVILEGED = sa.text("""
    SELECT r.rolname, c.relname FROM pg_roles r, pg_class c
    WHERE r.rolname = ANY(:roles) AND c.relkind = 'r'
      AND c.relnamespace = 'public'::regnamespace
      AND has_table_privilege(r.oid, c.oid, 'SELECT, INSERT, UPDATE, DELETE')
""")


def test_demo_setup_without_a_superuser(
    admin: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    password = token_hex(16)
    with admin.begin() as conn:
        conn.exec_driver_sql(
            f"CREATE ROLE hosted LOGIN CREATEROLE CREATEDB PASSWORD '{password}'"
        )
        conn.exec_driver_sql("ALTER SCHEMA public OWNER TO hosted")
        conn.exec_driver_sql("GRANT CREATE ON DATABASE postgres TO hosted")
        for role in API_ROLES:
            conn.exec_driver_sql(f"CREATE ROLE {role}")
            conn.exec_driver_sql(
                "ALTER DEFAULT PRIVILEGES FOR ROLE hosted IN SCHEMA public "
                f"GRANT ALL ON TABLES TO {role}"
            )
    monkeypatch.setenv("POSTGRES_USER", "hosted")
    monkeypatch.setenv("POSTGRES_PASSWORD", password)
    monkeypatch.setenv("DEMO_DB_PASSWORD", token_hex(16))

    command.upgrade(Config("database/alembic.ini"), "head")
    hosted = sa.create_engine(maintenance_url(), poolclass=sa.NullPool)
    with hosted.connect() as conn:
        assert conn.execute(PRIVILEGED, {"roles": list(API_ROLES)}).all()
    seed(hosted)
    seed_history(hosted)
    seed_portfolio(hosted)
    provision()

    with hosted.begin() as conn:
        # A table from a later migration must stay closed too.
        conn.exec_driver_sql("CREATE TABLE later (id int)")
        assert not conn.execute(PRIVILEGED, {"roles": list(API_ROLES)}).all()
    account = checking(reader_engine())
    assert account is not None and account.name == "Main checking"


def test_worker_setup_without_a_superuser(
    admin: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    password = token_hex(16)
    with admin.begin() as conn:
        conn.exec_driver_sql(
            f"CREATE ROLE hosted LOGIN CREATEROLE BYPASSRLS PASSWORD '{password}'"
        )
        conn.exec_driver_sql("ALTER SCHEMA public OWNER TO hosted")
        conn.exec_driver_sql("GRANT CREATE ON DATABASE postgres TO hosted")
        for role in API_ROLES:
            conn.exec_driver_sql(f"CREATE ROLE {role}")
            conn.exec_driver_sql(
                "ALTER DEFAULT PRIVILEGES FOR ROLE hosted IN SCHEMA public "
                f"GRANT ALL ON TABLES TO {role}"
            )
    monkeypatch.setenv("POSTGRES_USER", "hosted")
    monkeypatch.setenv("POSTGRES_PASSWORD", password)
    monkeypatch.setenv("WORKER_DB_PASSWORD", token_hex(16))
    monkeypatch.setenv("WEBHOOK_DB_PASSWORD", token_hex(16))
    command.upgrade(Config("database/alembic.ini"), "head")
    provision_worker()
    with admin.connect() as conn:
        assert not conn.execute(PRIVILEGED, {"roles": list(API_ROLES)}).all()


def test_old_sample_names_become_readable(
    admin: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Run as a login that row security restricts, like a hosted administrator."""
    password = token_hex(16)
    with admin.begin() as conn:
        conn.exec_driver_sql(f"CREATE ROLE hosted LOGIN PASSWORD '{password}'")
        conn.exec_driver_sql("ALTER SCHEMA public OWNER TO hosted")
        conn.exec_driver_sql("GRANT CREATE ON DATABASE postgres TO hosted")
    monkeypatch.setenv("POSTGRES_USER", "hosted")
    monkeypatch.setenv("POSTGRES_PASSWORD", password)
    command.upgrade(Config("database/alembic.ini"), "head")
    hosted = sa.create_engine(maintenance_url(), poolclass=sa.NullPool)
    seed(hosted)
    seed_history(hosted)
    seed_portfolio(hosted)

    def everything() -> dict[str, list[str]]:
        with admin.connect() as conn:
            return {
                t.name: sorted(repr(tuple(r)) for r in conn.execute(sa.select(t)))
                for t in Base.metadata.tables.values()
            }

    readable = everything()
    assert rename_samples(hosted) == 0
    kinds = {a.id: f"{a.kind.value} {a.id.int}" for a in ACCOUNTS}
    kinds[BROKERAGE] = "brokerage 105"
    with admin.begin() as conn:
        for account_id, kind in kinds.items():
            conn.execute(
                sa.update(AccountRow)
                .where(AccountRow.id == account_id)
                .values(name=f"Synthetic {kind}")
            )
        for name, old_name in {v: k for k, v in MERCHANTS.items()}.items():
            conn.execute(
                sa.update(TransactionRow)
                .where(TransactionRow.merchant == name)
                .values(merchant=old_name)
            )
        conn.exec_driver_sql(
            "UPDATE transactions SET merchant = 'Synthetic ' || lower(merchant)"
        )
        conn.exec_driver_sql("UPDATE securities SET name = 'Synthetic ' || lower(name)")
        # Two rows that the seed did not write keep their names.
        for i, source in ((900, "manual"), (901, "synthetic")):
            conn.execute(
                sa.insert(AccountRow).values(
                    owner_id=DEMO,
                    id=UUID(int=i),
                    name="Synthetic checking 101",
                    kind="checking",
                    currency="USD",
                    source=source,
                )
            )
    assert rename_samples(hosted) == 7 + len(transactions()) + 3
    assert rename_samples(hosted) == 0
    with admin.begin() as conn:
        kept = conn.execute(
            sa.delete(AccountRow)
            .where(AccountRow.id.in_([UUID(int=900), UUID(int=901)]))
            .returning(AccountRow.name)
        ).scalars()
        assert set(kept) == {"Synthetic checking 101"}
    # Amounts, dates and IDs are the ones a new database gets.
    assert everything() == readable


@pytest.mark.parametrize("revision", ["0005", "head"])
def test_an_older_sample_becomes_the_current_one(
    admin: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    revision: str,
) -> None:
    """The hosted demo is still at 0005. Its administrator is not a superuser."""
    password = token_hex(16)
    with admin.begin() as conn:
        conn.exec_driver_sql(f"CREATE ROLE hosted LOGIN PASSWORD '{password}'")
        conn.exec_driver_sql("ALTER SCHEMA public OWNER TO hosted")
        conn.exec_driver_sql("GRANT CREATE ON DATABASE postgres TO hosted")
    monkeypatch.setenv("POSTGRES_USER", "hosted")
    monkeypatch.setenv("POSTGRES_PASSWORD", password)
    command.upgrade(Config("database/alembic.ini"), revision)
    hosted = sa.create_engine(maintenance_url(), poolclass=sa.NullPool)
    with pytest.raises(SystemExit, match="no sample accounts"):
        update_samples(hosted)
    seed(hosted)
    seed_history(hosted)
    seed_portfolio(hosted)

    def stored() -> list[list[Any]]:
        """Without the time at which a row was written."""
        with admin.connect() as conn:
            return [
                sorted(map(repr, conn.exec_driver_sql(f"SELECT {columns}").all()))
                for columns in (
                    "owner_id, id, account_id, source_id, currency, amount, posted_on, "
                    "pending, merchant, provider_category FROM transactions",
                    "* FROM balance_observations",
                    "* FROM accounts",
                    "* FROM holding_snapshots",
                    "* FROM holdings",
                    "* FROM securities",
                )
            ]

    current = stored()
    assert update_samples(hosted) == (0, 0, 0)

    first, second, third, *_ = transactions()
    old = {
        "owner_id": DEMO,
        "account_id": first.account_id,
        "currency": "USD",
        "amount": Decimal(1300),
        "posted_on": date(2025, 1, 1),
        "pending": False,
        "merchant": "Payroll",
        "provider_category": "income",
    }
    row = sa.insert(TransactionRow)
    with admin.begin() as conn:
        conn.execute(sa.delete(TransactionRow).where(TransactionRow.id == first.id))
        for changed, values in ((second, {"amount": -1}), (third, {"merchant": "Old"})):
            conn.execute(
                sa.update(TransactionRow)
                .where(TransactionRow.id == changed.id)
                .values(values)
            )
        conn.execute(row.values(**old, id=UUID(int=900), source_id="synthetic/900"))
        conn.execute(
            sa.update(Observation)
            .where(
                Observation.account_id == first.account_id,
                Observation.as_of == date(2025, 6, 30),
            )
            .values(amount=1)
        )
        # Holdings never change, so an older sample has other ones at the same instant.
        year_end = datetime(2025, 12, 31, 21, tzinfo=UTC)
        note = {"owner_id": DEMO, "id": OLD_SECURITIES[1]}
        conn.execute(sa.insert(SecurityRow).values(**note, name="Private note"))
        conn.execute(
            sa.insert(HoldingRow).values(
                owner_id=DEMO,
                account_id=BROKERAGE,
                as_of=year_end,
                security_id=note["id"],
                quantity=1,
            )
        )
        conn.execute(
            sa.update(Observation)
            .where(
                Observation.account_id == UUID(int=104),
                Observation.as_of == date(2026, 1, 1),
            )
            .values(amount=None)
        )
    older = stored()
    # Seeding again never mixes two samples.
    seed(hosted)
    seed_history(hosted)
    seed_portfolio(hosted)
    assert stored() == older

    # An answer about a row that has to go stops it, and nothing changes.
    answer = {"owner": DEMO, "id": UUID(int=900)}
    with admin.begin() as conn:
        conn.execute(
            sa.text(
                "INSERT INTO category_overrides (owner_id, transaction_id, category) "
                "VALUES (:owner, :id, 'other')"
            ),
            answer,
        )
    with pytest.raises(sa.exc.IntegrityError):
        update_samples(hosted)
    assert stored() == older
    with admin.begin() as conn:
        conn.exec_driver_sql("DELETE FROM category_overrides")

    assert update_samples(hosted) == (1, 3, 2)
    assert stored() == current
    assert update_samples(hosted) == (0, 0, 0)

    # What the sample did not write stays.
    with admin.begin() as conn:
        conn.execute(row.values(**old, id=UUID(int=901), source_id="upload/1"))
    others = stored()
    assert update_samples(hosted) == (0, 0, 0)
    assert stored() == others != current


def test_every_demo_page_works_on_the_hosted_database(
    admin: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The hosted demo began at 0005. Its login got its rights there, not later."""
    command.upgrade(Config("database/alembic.ini"), "0005")
    seed(admin)
    seed_history(admin)
    seed_portfolio(admin)
    monkeypatch.setenv("DEMO_DB_PASSWORD", token_hex(16))
    provision()
    command.upgrade(Config("database/alembic.ini"), "head")
    rewards = "/v1/demo/card-rewards"
    with TestClient(app) as client:
        assert rewards in client.get("/openapi.json").json()["paths"]
        assert check_pages(client) > 10
        report = client.get(rewards).json()
        assert client.post(rewards, json={}).status_code == 405
    assert report.pop("as_of")
    always = {"starts_on": None, "ended_on": None}
    fixed = {"kind": "fixed", "limit": None} | always
    limit = {"amount": "1500", "period": "quarter"}
    assert report == {
        "currency": "USD",
        "year": 2025,
        "cards": [
            {
                "account_id": str(UUID(int=103)),
                "card": {
                    "id": "sample-quarterly-cash",
                    "name": "Quarterly Cash",
                    "issuer": "Sample Bank",
                    "annual_fee": "95",
                    "unit": "percent",
                    "listed": True,
                },
                "since": "2025-01-04",
                "earned": "148.52",
                "rates": [
                    {
                        "label": "Rotating quarterly categories",
                        "rate": "5",
                        "kind": "rotating",
                        "categories": [],
                        "limit": limit,
                        "earned": None,
                    }
                    | always,
                    {
                        "label": "Groceries",
                        "rate": "3",
                        "categories": ["groceries"],
                        "earned": "93.68",
                    }
                    | fixed,
                    {
                        "label": "Wholesale clubs",
                        "rate": "2",
                        "categories": [],
                        "earned": None,
                    }
                    | fixed,
                    {"label": None, "rate": "1", "categories": [], "earned": "36.54"}
                    | fixed,
                ],
                "added": [
                    {
                        "id": str(UUID(int=1)),
                        "rate": "5",
                        "categories": ["dining"],
                        "limit": limit,
                        "starts_on": "2025-10-01",
                        "ends_on": "2025-12-31",
                        "earned": "18.30",
                    }
                ],
            }
        ],
    }
