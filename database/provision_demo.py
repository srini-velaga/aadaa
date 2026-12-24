"""Create a separate local reader. Never repurpose an existing login."""

import os

import psycopg
from psycopg import sql

from database.demo import READER


def provision() -> None:
    password = os.environ.get("DEMO_DB_PASSWORD")
    if not password or password == os.environ["POSTGRES_PASSWORD"]:
        raise ValueError("Set a separate DEMO_DB_PASSWORD in .env")
    with psycopg.connect(
        host="127.0.0.1",
        port=os.environ["POSTGRES_PORT"],
        user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        dbname=os.environ["POSTGRES_DB"],
    ) as conn:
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


if __name__ == "__main__":
    provision()
