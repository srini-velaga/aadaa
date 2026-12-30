"""Create the logins of the private sync worker and of the webhook receiver.

The reasons for each grant are in ADRs 0016 to 0019, 0021, 0022, 0025, 0028, 0030
to 0033, 0044 and 0046.
"""

import os

import psycopg
from psycopg import sql

from database.connection import maintenance_url
from database.provision_demo import close_api_roles

WORKER = "finance_worker"
RECEIVER = "finance_webhooks"
OTHER_PASSWORDS = ("POSTGRES_PASSWORD", "DEMO_DB_PASSWORD", "PRIVATE_DB_PASSWORD")

# The first two are the only reads that span owners. They return IDs and nothing else.
# The last one but one adds what an account cost to the totals of nobody. The others
# delete: uploads, events and page openings past their deadline, and the
# sign-in of an owner who asked for it.
FUNCTIONS = """
CREATE SCHEMA finance_sync;
CREATE FUNCTION finance_sync.route(provider text, source_id text)
    RETURNS TABLE (owner_id uuid, connection_id uuid)
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = ''
    AS $$
        SELECT c.owner_id, c.id FROM public.provider_connections c
        WHERE c.provider = $1 AND c.source_id = $2
    $$;
CREATE FUNCTION finance_sync.owners_with_work() RETURNS SETOF uuid
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = ''
    AS $$
        SELECT c.owner_id FROM public.provider_connections c
        WHERE c.next_attempt_at <= clock_timestamp() AND NOT EXISTS (
            SELECT FROM public.sync_jobs j
            WHERE j.owner_id = c.owner_id AND j.connection_id = c.id
                AND j.expected_by IS NOT NULL
        )
        UNION
        SELECT o.owner_id FROM public.job_outbox o WHERE o.dispatched_at IS NULL
        UNION
        SELECT j.owner_id FROM public.sync_jobs j
        WHERE j.expected_by <= clock_timestamp()
        UNION
        SELECT e.owner_id FROM public.erasures e WHERE e.completed_at IS NULL
    $$;
CREATE FUNCTION finance_sync.expire_imports() RETURNS void
    LANGUAGE sql SECURITY DEFINER SET search_path = ''
    AS $$
        DELETE FROM public.import_previews WHERE expires_at <= clock_timestamp()
    $$;
CREATE FUNCTION finance_sync.expire_activity() RETURNS void
    LANGUAGE sql SECURITY DEFINER SET search_path = ''
    AS $$
        DELETE FROM public.activity_events
        WHERE happened_at <= now() - interval '1 year'
    $$;
CREATE FUNCTION finance_sync.expire_pages() RETURNS void
    LANGUAGE sql SECURITY DEFINER SET search_path = '' SET timezone = 'UTC'
    AS $$
        -- Only whole days, so that each day is counted once and complete.
        WITH expired AS (
            DELETE FROM public.page_openings
            WHERE opened_at < date_trunc('day', now()) - interval '89 days'
            RETURNING owner_id, page, opened_at::date AS day
        )
        INSERT INTO public.page_totals (day, page, openings, people)
        SELECT day, page, count(*), count(DISTINCT owner_id)
        FROM expired JOIN public.owners o ON o.id = owner_id
        WHERE o.counted
            AND NOT EXISTS (SELECT FROM public.erasures e WHERE e.owner_id = o.id)
        GROUP BY day, page
        ON CONFLICT DO NOTHING
    $$;
CREATE FUNCTION finance_sync.keep_costs(owner uuid) RETURNS void
    LANGUAGE sql SECURITY DEFINER SET search_path = ''
    AS $$
        INSERT INTO public.deleted_account_costs AS kept
            (month, banks, investments, updates)
        SELECT month, sum(banks), sum(investments), sum(updates)
        FROM (
            SELECT month, 1 AS banks, investments::int, 0 AS updates
            FROM finance_costs.bank_months WHERE owner_id = owner
            UNION ALL
            SELECT month, 0, 0, updates
            FROM finance_costs.update_months WHERE owner_id = owner
        ) used
        WHERE EXISTS (SELECT FROM public.erasures e WHERE e.owner_id = owner)
        GROUP BY month
        ON CONFLICT (month) DO UPDATE SET
            banks = kept.banks + excluded.banks,
            investments = kept.investments + excluded.investments,
            updates = kept.updates + excluded.updates
    $$;
CREATE FUNCTION finance_sync.erase_login(owner uuid) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = ''
    AS $$ BEGIN
        IF NOT EXISTS (
            SELECT FROM public.erasures e
            WHERE e.owner_id = $1 AND e.completed_at IS NULL
        ) THEN
            RAISE EXCEPTION 'This owner did not ask to be deleted';
        END IF;
        -- Supabase deletes the sessions and authenticators with the user.
        DELETE FROM auth.users u USING public.identities i
            WHERE i.owner_id = $1 AND u.id = i.subject;
        DELETE FROM public.identities i WHERE i.owner_id = $1;
    END $$;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA finance_sync FROM PUBLIC;
"""

GRANTS = """
-- Transaction sync, ADR 0016.
GRANT SELECT ON public.accounts, public.provider_accounts TO finance_worker;
GRANT SELECT, UPDATE (cursor) ON public.provider_connections TO finance_worker;
GRANT SELECT, INSERT, UPDATE (predecessor_source_id, currency, amount, posted_on,
    pending, merchant, provider_category, removed_at, current, link_number,
    authorized_on, merchant_source_id, category_detail, category_confidence,
    known_since)
    ON public.transactions TO finance_worker;
CREATE POLICY worker_adds_synced ON public.transactions AS RESTRICTIVE
    FOR INSERT TO finance_worker WITH CHECK (import_id IS NULL);
CREATE POLICY worker_changes_synced ON public.transactions AS RESTRICTIVE
    FOR UPDATE TO finance_worker USING (import_id IS NULL);
GRANT SELECT, INSERT, DELETE ON public.category_overrides,
    public.transfer_links TO finance_worker;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.unreadable_transactions
    TO finance_worker;
-- The owner's choices follow a row that is replaced, ADRs 0019, 0044, 0048 and 0055.
GRANT SELECT, INSERT, DELETE ON public.left_out_transactions, public.not_recurring,
    public.bill_payments, public.payday_deposits, public.not_paydays
    TO finance_worker;
-- Balance snapshots and connection state, ADR 0017.
GRANT UPDATE (state, failures, next_attempt_at, last_success_at, access_expires_at)
    ON public.provider_connections TO finance_worker;
GRANT SELECT, INSERT (owner_id, account_id, currency, amount, as_of, note,
    request_id) ON public.balance_observations TO finance_worker;
GRANT SELECT, INSERT, UPDATE (observed_at, source_at, credit_limit)
    ON public.balance_snapshots TO finance_worker;
-- The bank's token, which it opens but never changes, ADR 0021.
GRANT SELECT ON public.connection_credentials TO finance_worker;
-- Jobs, ADR 0018.
GRANT SELECT, INSERT (owner_id, id, connection_id, cause),
    UPDATE (state, reason, attempt, started_at, finished_at, expected_by)
    ON public.sync_jobs TO finance_worker;
GRANT SELECT, INSERT (owner_id, job_id, number), UPDATE (dispatched_at)
    ON public.job_outbox TO finance_worker;
GRANT USAGE ON SCHEMA finance_sync TO finance_worker, finance_webhooks;
GRANT EXECUTE ON FUNCTION finance_sync.owners_with_work() TO finance_worker;
-- Uploads that nobody confirmed, ADR 0014.
GRANT EXECUTE ON FUNCTION finance_sync.expire_imports() TO finance_worker;
-- The activity log, ADR 0031.
GRANT SELECT, INSERT (owner_id, id, action, record_id) ON public.activity_events
    TO finance_worker;
GRANT EXECUTE ON FUNCTION finance_sync.expire_activity() TO finance_worker;
-- Page openings, ADR 0032.
GRANT EXECUTE ON FUNCTION finance_sync.expire_pages() TO finance_worker;
-- The receiver answers the public internet, so it can only add jobs.
GRANT EXECUTE ON FUNCTION finance_sync.route(text, text) TO finance_webhooks;
GRANT INSERT (owner_id, id, connection_id, cause)
    ON public.sync_jobs TO finance_webhooks;
GRANT INSERT (owner_id, job_id, number) ON public.job_outbox TO finance_webhooks;
-- Holdings, ADR 0025. A stored snapshot never changes.
GRANT SELECT, INSERT ON public.securities, public.holding_snapshots, public.holdings
    TO finance_worker;
GRANT UPDATE (name, symbol, type, sector) ON public.securities TO finance_worker;
GRANT UPDATE (holdings_state, holdings_failures, holdings_success_at)
    ON public.provider_connections TO finance_worker;
-- Another answer about an account that may be a copy, ADR 0021. The worker moves what
-- the bank reported between two accounts, and only when the owner asked for that.
GRANT INSERT ON public.accounts TO finance_worker;
CREATE POLICY worker_adds_copies ON public.accounts AS RESTRICTIVE
    FOR INSERT TO finance_worker WITH CHECK (EXISTS (
        SELECT FROM public.possible_copies c
        WHERE c.owner_id = accounts.owner_id AND c.id = accounts.id
    ));
-- A trigger from migration 0015 refuses it without an open change.
GRANT UPDATE (account_id) ON public.transactions TO finance_worker;
GRANT UPDATE (account_id, retired, link_number) ON public.provider_accounts
    TO finance_worker;
-- What the owner planned follows an account that turned out to be another, ADR 0056.
GRANT SELECT, UPDATE (from_account_id, to_account_id) ON public.planned_payments
    TO finance_worker;
GRANT SELECT, UPDATE (answered_at, same_as, holdings_until, change_asked_at, change_to)
    ON public.possible_copies TO finance_worker;
CREATE POLICY worker_ends_changes ON public.possible_copies AS RESTRICTIVE
    FOR UPDATE TO finance_worker USING (true) WITH CHECK (change_asked_at IS NULL);
-- Withdrawn consent and deletion, ADR 0022.
GRANT UPDATE (withdrawn_at, revoked_at) ON public.provider_connections
    TO finance_worker;
GRANT SELECT (owner_id, connection_id, withdrawn_at, scopes), UPDATE (withdrawn_at)
    ON public.bank_consents TO finance_worker;
GRANT SELECT, UPDATE (erased_at, completed_at) ON public.erasures TO finance_worker;
-- A token can go only after its connection has ended.
GRANT DELETE ON public.connection_credentials TO finance_worker;
CREATE POLICY worker_erases ON public.connection_credentials AS RESTRICTIVE
    FOR DELETE TO finance_worker USING (EXISTS (
        SELECT FROM public.provider_connections c
        WHERE c.owner_id = connection_credentials.owner_id
            AND c.id = connection_credentials.connection_id
            AND c.state = 'disconnected'
    ));
GRANT EXECUTE ON FUNCTION finance_sync.keep_costs(uuid) TO finance_worker;
GRANT EXECUTE ON FUNCTION finance_sync.erase_login(uuid) TO finance_worker;
-- The public list of credit cards, ADR 0046. What a rate was never changes.
GRANT SELECT, INSERT, UPDATE (name, issuer, annual_fee, unit, listed)
    ON public.card_products TO finance_worker;
GRANT SELECT, INSERT, UPDATE (ended_on) ON public.card_rates TO finance_worker;
GRANT SELECT, INSERT, UPDATE ON public.card_list_refresh TO finance_worker;
CREATE POLICY worker_keeps ON public.card_products TO finance_worker
    USING (true) WITH CHECK (true);
CREATE POLICY worker_keeps ON public.card_rates TO finance_worker
    USING (true) WITH CHECK (true);
CREATE POLICY worker_keeps ON public.card_list_refresh TO finance_worker
    USING (true) WITH CHECK (true);
"""
# The worker may delete from these tables, but only for an owner who asked for it.
ERASABLE = (
    "accounts",
    "activity_events",
    "added_card_rates",
    "alert_reads",
    "balance_observations",
    "balance_snapshots",
    "bank_consents",
    "bill_schedules",
    "category_rules",
    "confirmations",
    "goal_progress",
    "holding_snapshots",
    "holdings",
    "import_previews",
    "monthly_plans",
    "imports",
    "job_outbox",
    "own_categories",
    "owners",
    "page_openings",
    "passkey_sessions",
    "passkeys",
    "paydays",
    "picked_cards",
    "planned_payments",
    "possible_copies",
    "provider_accounts",
    "provider_connections",
    "savings_goals",
    "securities",
    "sync_jobs",
    "transactions",
    "watch_members",
    "watches",
)
ERASE = """
GRANT SELECT ({key}), DELETE ON public.{table} TO finance_worker;
CREATE POLICY worker_erases ON public.{table} AS RESTRICTIVE
    FOR DELETE TO finance_worker
    USING (EXISTS (SELECT FROM public.erasures e WHERE e.owner_id = {table}.{key}));
"""
# It may also delete what it has moved to the right account after another answer. That
# is a copy that turned out to be the same account, or the part of an account that
# belongs to the copy.
MOVABLE = {
    "accounts": "accounts.id = c.id",
    "transactions": "transactions.account_id = c.id",
    "balance_observations": "balance_observations.account_id IN (c.id, c.same_as)",
    "balance_snapshots": "balance_snapshots.account_id IN (c.id, c.same_as)",
    "holding_snapshots": "holding_snapshots.account_id IN (c.id, c.same_as)",
    "holdings": "holdings.account_id IN (c.id, c.same_as)",
}
MOVE = """
ALTER POLICY worker_erases ON public.{table}
    USING (EXISTS (SELECT FROM public.erasures e WHERE e.owner_id = {table}.owner_id)
        OR EXISTS (
            SELECT FROM public.possible_copies c
            WHERE c.owner_id = {table}.owner_id AND c.change_asked_at IS NOT NULL
                AND {moved}
        ));
"""


def provision_worker() -> None:
    passwords = {
        WORKER: os.environ["WORKER_DB_PASSWORD"],
        RECEIVER: os.environ["WEBHOOK_DB_PASSWORD"],
    }
    chosen = [*passwords.values(), *(os.getenv(name) for name in OTHER_PASSWORDS)]
    known = [password for password in chosen if password]
    if not all(passwords.values()) or len(known) != len(set(known)):
        raise ValueError("Give each login its own password")
    url = maintenance_url().set(drivername="postgresql")
    with psycopg.connect(url.render_as_string(hide_password=False)) as conn:
        # The lookups run as their creator. Without this right they would find
        # nothing, and events would be lost without an error.
        able = conn.execute("""
            SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user
        """).fetchone()
        if able != (True,):
            raise PermissionError("Use an administrator that bypasses row security")
        conn.execute(FUNCTIONS)
        for login, password in passwords.items():
            role = sql.Identifier(login)
            conn.execute(
                sql.SQL("CREATE ROLE {} LOGIN NOSUPERUSER NOBYPASSRLS").format(role)
            )
            conn.execute(
                sql.SQL("ALTER ROLE {} PASSWORD {}").format(role, sql.Literal(password))
            )
        conn.execute(GRANTS)
        for table in ERASABLE:
            key = sql.Identifier("id" if table == "owners" else "owner_id")
            conn.execute(sql.SQL(ERASE).format(table=sql.Identifier(table), key=key))
        for table, moved in MOVABLE.items():
            conn.execute(
                sql.SQL(MOVE).format(table=sql.Identifier(table), moved=sql.SQL(moved))
            )
        close_api_roles(conn)


if __name__ == "__main__":
    provision_worker()
