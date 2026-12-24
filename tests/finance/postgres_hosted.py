"""Set up the demo the way a hosted database allows. Run by make check-database.

Hosted administrators are not superusers, and Supabase grants its own API roles
access to every new table.
"""

from secrets import token_hex

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from postgres import admin  # noqa: F401
from sqlalchemy import Engine

from database.connection import maintenance_url
from database.demo import checking, reader_engine
from database.history import seed_history
from database.portfolio import seed_portfolio
from database.provision_demo import provision
from database.seed import seed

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
    assert account is not None and account.name == "Synthetic checking 101"
