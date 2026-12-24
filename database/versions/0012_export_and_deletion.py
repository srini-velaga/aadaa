"""Store consent withdrawal, confirmed actions and requests to delete an owner."""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"

STATES = "'active', 'paused', 'reauth_required', 'disconnected'"


# What database.provision_worker created before this revision.
OWNERS_WITH_WORK = """
    CREATE OR REPLACE FUNCTION finance_sync.owners_with_work() RETURNS SETOF uuid
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = ''
        AS $f$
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
        $f$;
"""


def _limit_states(states: str, scheduled: str, name: str) -> None:
    op.create_check_constraint(
        "connection_state", "provider_connections", f"state IN ({states})"
    )
    op.create_check_constraint(
        name,
        "provider_connections",
        f"(state IN ({scheduled})) = (next_attempt_at IS NOT NULL)",
    )


def upgrade() -> None:
    for column in ("withdrawn_at", "revoked_at"):
        op.add_column(
            "provider_connections", sa.Column(column, sa.DateTime(timezone=True))
        )
    op.add_column(
        "bank_consents", sa.Column("withdrawn_at", sa.DateTime(timezone=True))
    )
    for name in ("connection_state", "only_active_is_scheduled"):
        op.drop_constraint(name, "provider_connections", type_="check")
    _limit_states(
        f"{STATES}, 'disconnecting'",
        "'active', 'disconnecting'",
        "only_open_is_scheduled",
    )
    op.create_table(
        "confirmations",
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(), nullable=False),
        sa.Column("connection_id", sa.Uuid()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.clock_timestamp(),
        ),
        sa.Column("proven_at", sa.DateTime(timezone=True)),
        sa.Column("used_at", sa.DateTime(timezone=True)),
        sa.PrimaryKeyConstraint("owner_id", "id"),
        sa.ForeignKeyConstraint(["owner_id"], ["owners.id"]),
        sa.ForeignKeyConstraint(
            ["owner_id", "connection_id"],
            ["provider_connections.owner_id", "provider_connections.id"],
        ),
        sa.UniqueConstraint(
            "owner_id", "session_id", "proven_at", name="one_action_per_code"
        ),
        sa.CheckConstraint(
            "action IN ('export', 'disconnect', 'delete')", name="confirmed_action"
        ),
        sa.CheckConstraint(
            "(action = 'disconnect') = (connection_id IS NOT NULL)",
            name="disconnect_names_a_connection",
        ),
        sa.CheckConstraint(
            "(used_at IS NULL) = (proven_at IS NULL)", name="used_with_a_code"
        ),
    )
    op.create_table(
        "erasures",
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column(
            "requested_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.clock_timestamp(),
        ),
        sa.Column("erased_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.PrimaryKeyConstraint("owner_id"),
    )
    owner = "NULLIF(current_setting('finance.owner_id', true), '')::uuid"
    for table in ("confirmations", "erasures"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY owner_only ON {table} "
            f"USING (owner_id = {owner}) WITH CHECK (owner_id = {owner})"
        )


def downgrade() -> None:
    # The older code would sync a connection again whose owner withdrew consent, and
    # would lose track of an unfinished deletion. A constraint also sees the rows that
    # row security hides.
    op.create_check_constraint(
        "downgrade_empty", "provider_connections", "state <> 'disconnecting'"
    )
    op.create_check_constraint("downgrade_empty", "erasures", "false")
    op.drop_constraint("downgrade_empty", "provider_connections", type_="check")
    # provision_worker adds functions and policies that read the table of erasures.
    # The older worker still needs the first function.
    op.execute(f"""
        DO $$ DECLARE found record; BEGIN
            IF to_regprocedure('finance_sync.owners_with_work()') IS NOT NULL THEN
                {OWNERS_WITH_WORK}
            END IF;
            IF to_regprocedure('finance_sync.erase_login(uuid)') IS NOT NULL THEN
                DROP FUNCTION finance_sync.erase_login(uuid);
            END IF;
            FOR found IN SELECT tablename FROM pg_policies
                WHERE schemaname = 'public' AND policyname = 'worker_erases'
            LOOP
                EXECUTE format('REVOKE DELETE ON public.%I FROM finance_worker',
                    found.tablename);
                EXECUTE format('DROP POLICY worker_erases ON public.%I',
                    found.tablename);
            END LOOP;
        END $$
    """)
    # provision_private adds this one, which reads the columns dropped below.
    for table in ("provider_connections", "bank_consents"):
        op.execute(f"DROP POLICY IF EXISTS private_keeps_withdrawal ON {table}")
    op.drop_table("erasures")
    op.drop_table("confirmations")
    for name in ("connection_state", "only_open_is_scheduled"):
        op.drop_constraint(name, "provider_connections", type_="check")
    _limit_states(STATES, "'active'", "only_active_is_scheduled")
    op.drop_column("bank_consents", "withdrawn_at")
    for column in ("revoked_at", "withdrawn_at"):
        op.drop_column("provider_connections", column)
