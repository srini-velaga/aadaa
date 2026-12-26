"""Create the login that reads the usage numbers and the costs, and nothing else.

See ADRs 0032 and 0033.
"""

import os

import psycopg
from psycopg import sql

from database.connection import maintenance_url
from database.provision_demo import close_api_roles
from database.usage import LOGIN

OTHER_PASSWORDS = (
    "POSTGRES_PASSWORD",
    "DEMO_DB_PASSWORD",
    "PRIVATE_DB_PASSWORD",
    "WORKER_DB_PASSWORD",
    "WEBHOOK_DB_PASSWORD",
    "BACKUP_DB_PASSWORD",
)

# The views hold when a bank was linked and ended, not which bank it is. The only thing
# that this login can add is a month.
COSTS = """
GRANT USAGE ON SCHEMA finance_costs TO finance_usage;
GRANT SELECT ON finance_costs.banks, finance_costs.bank_months,
    finance_costs.update_months TO finance_usage;
GRANT SELECT ON public.deleted_account_costs TO finance_usage;
GRANT SELECT, INSERT ON public.cost_months TO finance_usage;
CREATE POLICY usage_reads ON public.deleted_account_costs
    FOR SELECT TO finance_usage USING (true);
CREATE POLICY usage_reads ON public.cost_months
    FOR SELECT TO finance_usage USING (true);
CREATE POLICY usage_adds ON public.cost_months
    FOR INSERT TO finance_usage WITH CHECK (true);
"""
# It counts across people, so it may see the rows of all of them in these tables. It
# cannot read what an event was about.
GRANTS = """
GRANT SELECT (id, counted) ON public.owners TO finance_usage;
GRANT SELECT (owner_id, happened_at, action, written_by)
    ON public.activity_events TO finance_usage;
GRANT SELECT (owner_id, opened_at, page) ON public.page_openings TO finance_usage;
GRANT SELECT ON public.page_totals TO finance_usage;
CREATE POLICY usage_reads ON public.owners FOR SELECT TO finance_usage USING (true);
CREATE POLICY usage_reads ON public.activity_events
    FOR SELECT TO finance_usage USING (true);
CREATE POLICY usage_reads ON public.page_openings
    FOR SELECT TO finance_usage USING (true);
CREATE POLICY usage_reads ON public.page_totals
    FOR SELECT TO finance_usage USING (true);
"""


def provision_usage() -> None:
    password = os.environ["USAGE_DB_PASSWORD"]
    if not password or password in {os.getenv(name) for name in OTHER_PASSWORDS}:
        raise ValueError("Give the usage numbers their own password")
    url = maintenance_url().set(drivername="postgresql")
    with psycopg.connect(url.render_as_string(hide_password=False)) as conn:
        role = sql.Identifier(LOGIN)
        conn.execute(
            sql.SQL(
                "CREATE ROLE {} LOGIN NOSUPERUSER NOBYPASSRLS CONNECTION LIMIT 2"
            ).format(role)
        )
        conn.execute(
            sql.SQL("ALTER ROLE {} PASSWORD {}").format(role, sql.Literal(password))
        )
        # Only saving a month asks for more, so this catches a grant added by mistake.
        conn.execute(
            sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(role)
        )
        conn.execute(GRANTS)
        conn.execute(COSTS)
        close_api_roles(conn)


if __name__ == "__main__":
    provision_usage()
