"""Work out what each person costs a month. See ADR 0033."""

import sqlalchemy as sa
from alembic import op

revision = "0021"
down_revision = "0020"

# The views and the function run as their creator, who sees every owner. So the login
# that reads them needs no access to the tables behind them, and learns no bank. An
# owner whose data is deleted is in deleted_account_costs, even with a bank still open.
VIEWS = """
CREATE SCHEMA finance_costs;
CREATE VIEW finance_costs.banks AS
    SELECT * FROM (
        SELECT c.owner_id,
            -- Linking a bank stores its first job in the same transaction.
            (
                SELECT min(j.created_at) FROM public.sync_jobs j
                WHERE j.owner_id = c.owner_id AND j.connection_id = c.id
            ) AS linked_at,
            (
                SELECT min(b.granted_at) FROM public.bank_consents b
                WHERE b.owner_id = c.owner_id AND b.connection_id = c.id
                    AND 'investments' = ANY (b.scopes)
            ) AS investments_at,
            coalesce(c.access_ended_at, c.revoked_at) AS ended_at,
            c.state = 'disconnected'
                AND coalesce(c.access_ended_at, c.revoked_at) IS NULL AS unconfirmed
        FROM public.provider_connections c
        UNION ALL
        -- Linked at Plaid, but refused by us and removed at once.
        SELECT e.owner_id, e.happened_at, NULL, e.happened_at, false
        FROM public.activity_events e WHERE e.action = 'bank_link_not_kept'
    ) b
    WHERE NOT EXISTS (
        SELECT FROM public.erasures e
        WHERE e.owner_id = b.owner_id AND e.erased_at IS NOT NULL
    );
CREATE VIEW finance_costs.bank_months AS
    SELECT b.owner_id, m.month::date AS month,
        coalesce(
            b.investments_at AT TIME ZONE 'UTC' < m.month + interval '1 month', false
        ) AS investments,
        b.unconfirmed
    FROM finance_costs.banks b
    CROSS JOIN LATERAL generate_series(
        date_trunc('month', b.linked_at AT TIME ZONE 'UTC'),
        date_trunc(
            'month', coalesce(b.ended_at, clock_timestamp()) AT TIME ZONE 'UTC'
        ),
        interval '1 month'
    ) AS m (month);
CREATE VIEW finance_costs.update_months AS
    SELECT j.owner_id,
        date_trunc('month', j.created_at AT TIME ZONE 'UTC')::date AS month,
        count(*) AS updates
    FROM public.sync_jobs j
    WHERE NOT EXISTS (
        SELECT FROM public.erasures e
        WHERE e.owner_id = j.owner_id AND e.erased_at IS NOT NULL
    )
    GROUP BY 1, 2;
"""
# When the bank or the person ended the access there, whoever notices it. A trigger also
# works for a worker and an API from before this.
ENDED = """
CREATE FUNCTION note_access_ended() RETURNS trigger
    LANGUAGE plpgsql SET search_path = ''
    AS $$
        BEGIN
            NEW.access_ended_at = clock_timestamp();
            RETURN NEW;
        END
    $$;
CREATE TRIGGER note_access_ended BEFORE UPDATE OF state ON provider_connections
    FOR EACH ROW WHEN (
        NEW.state = 'disconnected' AND OLD.state <> 'disconnected'
        AND NEW.withdrawn_at IS NULL
    )
    EXECUTE FUNCTION note_access_ended();
"""


def upgrade() -> None:
    counts = ("banks", "investments", "updates")
    op.create_table(
        "deleted_account_costs",
        sa.Column("month", sa.Date(), nullable=False),
        *(sa.Column(name, sa.Integer(), nullable=False) for name in counts),
        sa.PrimaryKeyConstraint("month"),
    )
    op.create_table(
        "cost_months",
        sa.Column("month", sa.Date(), nullable=False),
        *(sa.Column(name, sa.Integer(), nullable=False) for name in counts),
        *(
            sa.Column(name, sa.Numeric(), nullable=False)
            for name in ("bank_price", "investments_price")
        ),
        *(
            sa.Column(name, sa.Numeric(), nullable=False)
            for name in ("google", "supabase", "vercel", "resend")
        ),
        sa.Column("plaid_bill", sa.Numeric(), nullable=False),
        sa.Column(
            "saved_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.clock_timestamp(),
        ),
        sa.PrimaryKeyConstraint("month"),
    )
    # Neither has an owner. Without a policy, no login of the apps can read them.
    for table in ("deleted_account_costs", "cost_months"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.add_column(
        "provider_connections",
        sa.Column("access_ended_at", sa.DateTime(timezone=True)),
    )
    # Until now, the last job is what tells best when it was noticed.
    op.execute("""
        UPDATE provider_connections c SET access_ended_at = (
            SELECT max(coalesce(j.finished_at, j.created_at)) FROM sync_jobs j
            WHERE j.owner_id = c.owner_id AND j.connection_id = c.id
        ) WHERE state = 'disconnected' AND withdrawn_at IS NULL
    """)
    op.execute(ENDED)
    op.execute(VIEWS)


def downgrade() -> None:
    # provision_worker adds this one, which reads the views.
    op.execute("DROP FUNCTION IF EXISTS finance_sync.keep_costs(uuid)")
    op.execute("DROP SCHEMA finance_costs CASCADE")
    op.execute("DROP TRIGGER note_access_ended ON provider_connections")
    op.execute("DROP FUNCTION note_access_ended()")
    op.drop_column("provider_connections", "access_ended_at")
    op.drop_table("cost_months")
    op.drop_table("deleted_account_costs")
