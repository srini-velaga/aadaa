"""Create the login of the nightly backup. It can read everything and change nothing.

See ADR 0024.
"""

import os

import psycopg
from psycopg import sql

from database.backup import LEFT_OUT, LOGIN
from database.connection import maintenance_url
from database.provision_demo import close_api_roles

OTHER_PASSWORDS = (
    "POSTGRES_PASSWORD",
    "DEMO_DB_PASSWORD",
    "PRIVATE_DB_PASSWORD",
    "WORKER_DB_PASSWORD",
    "WEBHOOK_DB_PASSWORD",
    "USAGE_DB_PASSWORD",
)

# A copy needs the rows of every owner, so this login bypasses row security. It can also
# read tables that a later migration adds. Without that, the next backup would fail.
GRANTS = """
GRANT USAGE ON SCHEMA public TO finance_backup;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO finance_backup;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO finance_backup;
CREATE SCHEMA finance_backup;
CREATE VIEW finance_backup.sign_ins AS
    SELECT i.issuer, i.subject, u.email
    FROM public.identities i JOIN auth.users u ON u.id = i.subject;
GRANT USAGE ON SCHEMA finance_backup TO finance_backup;
GRANT SELECT ON finance_backup.sign_ins TO finance_backup;
"""


def provision_backup() -> None:
    password = os.environ["BACKUP_DB_PASSWORD"]
    if not password or password in {os.getenv(name) for name in OTHER_PASSWORDS}:
        raise ValueError("Give the backup its own password")
    url = maintenance_url().set(drivername="postgresql")
    with psycopg.connect(url.render_as_string(hide_password=False)) as conn:
        role = sql.Identifier(LOGIN)
        conn.execute(
            sql.SQL(
                "CREATE ROLE {} LOGIN NOSUPERUSER BYPASSRLS CONNECTION LIMIT 2"
            ).format(role)
        )
        conn.execute(
            sql.SQL("ALTER ROLE {} PASSWORD {}").format(role, sql.Literal(password))
        )
        # The grants already allow no change. This also catches one added by mistake.
        conn.execute(
            sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(role)
        )
        conn.execute(GRANTS)
        for table in LEFT_OUT:
            conn.execute(
                sql.SQL("REVOKE SELECT ON public.{} FROM {}").format(
                    sql.Identifier(table), role
                )
            )
        close_api_roles(conn)


if __name__ == "__main__":
    provision_backup()
