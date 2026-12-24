"""Create a separate demo reader. Never repurpose an existing login."""

import os

import psycopg
from psycopg import sql

from database.connection import maintenance_url
from database.demo import READER

# Supabase grants these every new table, for a REST API that this project never uses.
API_ROLES = ("anon", "authenticated", "service_role")


def close_api_roles(conn: psycopg.Connection) -> None:
    """Take away what Supabase grants its own roles on every table."""
    for name in API_ROLES:
        if not conn.execute(
            "SELECT 1 FROM pg_roles WHERE rolname = %s", (name,)
        ).fetchone():
            continue
        for statement in (
            "REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {}",
            "ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM {}",
        ):
            conn.execute(sql.SQL(statement).format(sql.Identifier(name)))


def provision() -> None:
    password = os.environ.get("DEMO_DB_PASSWORD")
    if not password or password == os.environ["POSTGRES_PASSWORD"]:
        raise ValueError("Set a separate DEMO_DB_PASSWORD in .env")
    url = maintenance_url().set(drivername="postgresql")
    with psycopg.connect(url.render_as_string(hide_password=False)) as conn:
        role = sql.Identifier(READER)
        conn.execute(
            sql.SQL("CREATE ROLE {} LOGIN NOSUPERUSER NOBYPASSRLS").format(role)
        )
        conn.execute(
            sql.SQL("ALTER ROLE {} PASSWORD {}").format(role, sql.Literal(password))
        )
        conn.execute(
            sql.SQL(
                "GRANT SELECT ON accounts, balance_observations, transactions, "
                "category_overrides, transfer_links, securities, holding_snapshots, "
                "holdings TO {}"
            ).format(role)
        )
        close_api_roles(conn)


if __name__ == "__main__":
    provision()
