"""Store each day's closing balance reading and the state of every connection."""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"

STATES = "'active', 'paused', 'reauth_required', 'disconnected'"


def upgrade() -> None:
    # Connections that exist already are active and due now.
    op.add_column(
        "provider_connections",
        sa.Column("state", sa.String(), nullable=False, server_default="active"),
    )
    op.add_column(
        "provider_connections",
        sa.Column("failures", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "provider_connections",
        sa.Column(
            "next_attempt_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.clock_timestamp(),
        ),
    )
    op.add_column(
        "provider_connections",
        sa.Column("last_success_at", sa.DateTime(timezone=True)),
    )
    op.create_check_constraint(
        "connection_state", "provider_connections", f"state IN ({STATES})"
    )
    op.create_check_constraint(
        "only_active_is_scheduled",
        "provider_connections",
        "(state = 'active') = (next_attempt_at IS NOT NULL)",
    )
    op.create_check_constraint("failure_count", "provider_connections", "failures >= 0")
    op.create_table(
        "balance_snapshots",
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("as_of", sa.Date(), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("owner_id", "account_id", "as_of"),
        sa.ForeignKeyConstraint(
            ["owner_id", "account_id", "observed_at"],
            [
                "balance_observations.owner_id",
                "balance_observations.account_id",
                "balance_observations.observed_at",
            ],
        ),
    )
    owner = "NULLIF(current_setting('finance.owner_id', true), '')::uuid"
    op.execute("ALTER TABLE balance_snapshots ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE balance_snapshots FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY owner_only ON balance_snapshots "
        f"USING (owner_id = {owner}) WITH CHECK (owner_id = {owner})"
    )


def downgrade() -> None:
    # The balances stay in balance_observations. Only their source times are lost.
    op.drop_table("balance_snapshots")
    for constraint in ("failure_count", "only_active_is_scheduled", "connection_state"):
        op.drop_constraint(constraint, "provider_connections")
    for column in ("last_success_at", "next_attempt_at", "failures", "state"):
        op.drop_column("provider_connections", column)
