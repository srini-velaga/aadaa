"""Provision a fresh login on a database with Supabase Auth tables."""

import os

import psycopg
from psycopg import sql

from database.connection import maintenance_url
from database.provision_demo import close_api_roles

LOGIN = "finance_private"


# A login that exists already needs a change by hand, see ADR 0004.
ACTIVE_SESSION = """
CREATE OR REPLACE VIEW finance_auth.active_session WITH (security_barrier=true) AS
SELECT s.id, s.user_id, EXISTS (
    SELECT FROM auth.mfa_factors f
    WHERE f.id = s.factor_id AND f.user_id = s.user_id
        AND f.created_at < s.created_at
) AS has_older_factor
FROM auth.sessions s JOIN auth.users u ON u.id = s.user_id
WHERE s.id = nullif(current_setting('finance.session', true), '')::uuid
  AND u.id = nullif(current_setting('finance.subject', true), '')::uuid
  AND u.email_confirmed_at IS NOT NULL AND u.deleted_at IS NULL
  AND (u.banned_until IS NULL OR u.banned_until <= now())
  AND (s.not_after IS NULL OR s.not_after > now())
  AND s.created_at > now() - interval '7 days'
"""


# A login that exists already needs this and the rights below by hand, see ADR 0036.
PASSKEYS = """
CREATE OR REPLACE VIEW finance_auth.passkeys WITH (security_barrier=true) AS
SELECT id, credential_id, public_key FROM auth.webauthn_credentials
WHERE user_id = nullif(current_setting('finance.subject', true), '')::uuid
"""
PASSKEY_RIGHTS = """
GRANT SELECT ON finance_auth.passkeys TO finance_private;
GRANT SELECT, INSERT (owner_id, id), DELETE ON public.passkeys TO finance_private;
GRANT SELECT, INSERT (owner_id, session_id, passkey_id, proof)
    ON public.passkey_sessions TO finance_private;
"""


def provision_private() -> None:
    password = os.environ["PRIVATE_DB_PASSWORD"]
    if not password or password in (
        os.environ["POSTGRES_PASSWORD"],
        os.getenv("DEMO_DB_PASSWORD"),
    ):
        raise ValueError("Provide a separate private password")
    url = maintenance_url().set(drivername="postgresql")
    with psycopg.connect(url.render_as_string(hide_password=False)) as conn:
        conn.execute("CREATE ROLE finance_private LOGIN NOSUPERUSER NOBYPASSRLS")
        conn.execute(
            sql.SQL("ALTER ROLE finance_private PASSWORD {}").format(
                sql.Literal(password)
            )
        )
        # Keep auth tables, refresh tokens and email addresses inaccessible.
        conn.execute("CREATE SCHEMA finance_auth")
        conn.execute(ACTIVE_SESSION)
        conn.execute("GRANT USAGE ON SCHEMA finance_auth TO finance_private")
        conn.execute(PASSKEYS)
        conn.execute(PASSKEY_RIGHTS)
        conn.execute("""
            GRANT SELECT ON finance_auth.active_session, public.identities,
                public.accounts, public.balance_observations, public.transactions,
                public.category_overrides, public.transfer_links, public.securities,
                public.holding_snapshots, public.holdings, public.import_previews,
                public.imports, public.provider_accounts, public.balance_snapshots,
                public.left_out_transactions, public.unreadable_transactions,
                public.category_rules, public.confirmations, public.erasures,
                public.possible_copies, public.own_categories
                TO finance_private
        """)
        # Linking, repairing and disconnecting a bank, ADRs 0021 and 0022. It cannot
        # read the sync cursor. It sets it only to clear it.
        conn.execute("""
            GRANT SELECT (owner_id, id, provider, source_id, institution_id,
                institution_name, state, failures, next_attempt_at, last_success_at,
                withdrawn_at, revoked_at, holdings_state, holdings_failures,
                holdings_success_at, access_expires_at),
                INSERT (owner_id, id, provider, source_id, institution_id,
                    institution_name),
                UPDATE (state, failures, next_attempt_at, withdrawn_at, cursor,
                    holdings_state, holdings_failures)
                ON public.provider_connections TO finance_private
        """)
        # How many banks the owner can link, ADR 0029. It cannot change that.
        conn.execute("""
            GRANT SELECT (id, extra_bank_links) ON public.owners TO finance_private
        """)
        conn.execute("""
            GRANT INSERT, UPDATE (account_id, retired, link_number, name, mask)
                ON public.provider_accounts TO finance_private
        """)
        conn.execute("""
            GRANT INSERT, DELETE, UPDATE (kind, currency, may_be, answered_at,
                same_as, holdings_until, change_asked_at, change_to, closed)
                ON public.possible_copies TO finance_private
        """)
        conn.execute("""
            GRANT SELECT, INSERT (owner_id, connection_id, key_id, sealed)
                ON public.connection_credentials TO finance_private
        """)
        # Leaving out granted_at keeps the time of a consent under the database clock.
        conn.execute("""
            GRANT SELECT, INSERT (owner_id, id, provider, version, scopes),
                UPDATE (connection_id, claimed_at, withdrawn_at)
                ON public.bank_consents TO finance_private
        """)
        conn.execute("""
            GRANT INSERT (owner_id, id, connection_id, cause)
                ON public.sync_jobs TO finance_private
        """)
        conn.execute("""
            GRANT INSERT (owner_id, job_id, number)
                ON public.job_outbox TO finance_private
        """)
        # The owner can withdraw consent, and only a new link can give it again.
        for table in ("provider_connections", "bank_consents"):
            conn.execute(
                sql.SQL("""
                    CREATE POLICY private_keeps_withdrawal ON public.{}
                        AS RESTRICTIVE FOR UPDATE TO finance_private
                        USING (withdrawn_at IS NULL) WITH CHECK (true)
                """).format(sql.Identifier(table))
            )
        # Leaving out created_at keeps the time limit under the database clock.
        conn.execute("""
            GRANT INSERT (owner_id, id, session_id, action, connection_id),
                UPDATE (proven_at, used_at) ON public.confirmations TO finance_private
        """)
        # The log, ADR 0031. Events are only added, and the database fills in the rest.
        conn.execute("""
            GRANT SELECT, INSERT (owner_id, id, action, record_id)
                ON public.activity_events TO finance_private
        """)
        # Which pages were opened, ADR 0032. The rest is filled in too.
        conn.execute("""
            GRANT SELECT, INSERT (owner_id, page) ON public.page_openings
                TO finance_private
        """)
        # Which alerts were read, ADR 0043.
        conn.execute("""
            GRANT SELECT, INSERT (owner_id, alert), DELETE ON public.alert_reads
                TO finance_private
        """)
        # Which recurring payments were dropped, ADR 0044.
        conn.execute("""
            GRANT SELECT, INSERT, DELETE ON public.not_recurring TO finance_private
        """)
        # The bills whose schedule the owner set, ADR 0048.
        conn.execute("""
            GRANT SELECT, INSERT, DELETE ON public.bill_schedules, public.bill_payments
                TO finance_private
        """)
        # The paydays that the owner confirmed or dismissed, ADR 0055.
        conn.execute("""
            GRANT SELECT, INSERT, DELETE ON public.paydays, public.payday_deposits,
                public.not_paydays TO finance_private
        """)
        # The payments and transfers that the owner plans, ADR 0056.
        conn.execute("""
            GRANT SELECT, INSERT, UPDATE, DELETE ON public.planned_payments
                TO finance_private
        """)
        # Savings goals and their progress, ADR 0057.
        conn.execute("""
            GRANT SELECT, INSERT, UPDATE, DELETE
                ON public.savings_goals, public.goal_progress TO finance_private
        """)
        # Whether the monthly plan is on, ADR 0058.
        conn.execute("""
            GRANT SELECT, INSERT, UPDATE, DELETE ON public.monthly_plans
                TO finance_private
        """)
        # Which card an account is, and the rates that the owner added, ADR 0047. The
        # list of cards is public, and only the worker changes it.
        conn.execute("""
            GRANT SELECT ON public.card_products, public.card_rates TO finance_private
        """)
        for table in ("card_products", "card_rates"):
            conn.execute(
                sql.SQL("""
                    CREATE POLICY private_reads ON public.{} FOR SELECT
                        TO finance_private USING (true)
                """).format(sql.Identifier(table))
            )
        conn.execute("""
            GRANT SELECT, INSERT, DELETE, UPDATE (card_id) ON public.picked_cards
                TO finance_private
        """)
        conn.execute("""
            GRANT SELECT, INSERT, DELETE ON public.added_card_rates TO finance_private
        """)
        # It can ask for the deletion. Only the worker can carry it out.
        conn.execute("GRANT INSERT (owner_id) ON public.erasures TO finance_private")
        conn.execute("""
            GRANT INSERT, UPDATE (name, archived_at, nickname)
                ON public.accounts TO finance_private
        """)
        # Entries are append-only, so a correction can never overwrite one. Leaving
        # out observed_at keeps the entry time under the database clock.
        conn.execute("""
            GRANT INSERT (owner_id, account_id, currency, amount, as_of, note,
                request_id) ON public.balance_observations TO finance_private
        """)
        # The owner's answers live beside the imported facts, which stay read-only.
        conn.execute("""
            GRANT INSERT, DELETE, UPDATE (category, own_category_id)
                ON public.category_overrides TO finance_private
        """)
        conn.execute("""
            GRANT INSERT (owner_id, id, name, counts_as), DELETE,
                UPDATE (name, counts_as) ON public.own_categories TO finance_private
        """)
        # What the owner watches, ADR 0059.
        conn.execute("""
            GRANT SELECT, INSERT, DELETE, UPDATE (name, target) ON public.watches
                TO finance_private
        """)
        conn.execute("""
            GRANT SELECT, INSERT, DELETE ON public.watch_members TO finance_private
        """)
        conn.execute("""
            GRANT INSERT, DELETE, UPDATE (accepted)
                ON public.transfer_links TO finance_private
        """)
        conn.execute("""
            GRANT INSERT, DELETE ON public.left_out_transactions TO finance_private
        """)
        conn.execute("""
            GRANT INSERT (owner_id, id, merchant, keyword, category, own_category_id,
                only_after), DELETE, UPDATE (category, own_category_id, only_after)
                ON public.category_rules TO finance_private
        """)
        # Leaving out expires_at keeps the deadline of a raw file under the database.
        conn.execute("""
            GRANT DELETE, INSERT (owner_id, id, account_id, file_name, content, mapping)
                ON public.import_previews TO finance_private
        """)
        conn.execute("""
            GRANT INSERT (owner_id, id, account_id, file_name, skipped_lines),
                UPDATE (undone_at) ON public.imports TO finance_private
        """)
        # An import adds rows and an undo hides them. The policies keep this login
        # away from every row that did not come from an import.
        conn.execute("""
            GRANT INSERT (owner_id, id, account_id, source_id, currency, amount,
                posted_on, pending, merchant, import_id),
                UPDATE (removed_at, current) ON public.transactions TO finance_private
        """)
        conn.execute("""
            CREATE POLICY private_adds_imports ON public.transactions AS RESTRICTIVE
                FOR INSERT TO finance_private WITH CHECK (import_id IS NOT NULL)
        """)
        conn.execute("""
            CREATE POLICY private_hides_imports ON public.transactions AS RESTRICTIVE
                FOR UPDATE TO finance_private USING (import_id IS NOT NULL)
        """)
        close_api_roles(conn)


if __name__ == "__main__":
    provision_private()
