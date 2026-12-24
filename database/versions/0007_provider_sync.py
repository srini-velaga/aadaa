"""Store provider connections, their accounts, sync cursors and unreadable rows."""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"

TABLES = ("provider_connections", "provider_accounts", "unreadable_transactions")


def upgrade() -> None:
    op.create_table(
        "provider_connections",
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(), nullable=False),
        sa.Column("source_id", sa.String(), nullable=False),
        sa.Column("cursor", sa.String()),
        sa.PrimaryKeyConstraint("owner_id", "id"),
        sa.ForeignKeyConstraint(["owner_id"], ["owners.id"]),
        sa.UniqueConstraint(
            "owner_id", "provider", "source_id", name="connection_source"
        ),
    )
    op.create_table(
        "provider_accounts",
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("connection_id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.String(), nullable=False),
        sa.Column("account_id", sa.Uuid()),
        sa.PrimaryKeyConstraint("owner_id", "connection_id", "source_id"),
        sa.ForeignKeyConstraint(
            ["owner_id", "connection_id"],
            ["provider_connections.owner_id", "provider_connections.id"],
        ),
        sa.ForeignKeyConstraint(
            ["owner_id", "account_id"], ["accounts.owner_id", "accounts.id"]
        ),
        sa.UniqueConstraint("owner_id", "account_id", name="one_source_per_account"),
    )
    op.create_table(
        "unreadable_transactions",
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("connection_id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.String(), nullable=False),
        sa.Column("source_account_id", sa.String(), nullable=False),
        sa.Column("posted_on", sa.Date()),
        sa.PrimaryKeyConstraint("owner_id", "connection_id", "source_id"),
        sa.ForeignKeyConstraint(
            ["owner_id", "connection_id", "source_account_id"],
            [
                "provider_accounts.owner_id",
                "provider_accounts.connection_id",
                "provider_accounts.source_id",
            ],
        ),
    )
    owner = "NULLIF(current_setting('finance.owner_id', true), '')::uuid"
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY owner_only ON {table} "
            f"USING (owner_id = {owner}) WITH CHECK (owner_id = {owner})"
        )


def downgrade() -> None:
    # Without its connection a synced row could never be corrected or removed, so
    # stop while any is stored. A constraint also sees rows that row security hides.
    op.create_check_constraint("downgrade_empty", "provider_connections", "false")
    # ADR 0016 limits the worker's login to synced rows. Take its access away together
    # with those limits, which would also stop 0006 from dropping its column.
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'finance_worker') THEN
                REVOKE INSERT, UPDATE ON transactions FROM finance_worker;
            END IF;
        END $$
    """)
    for policy in ("worker_adds_synced", "worker_changes_synced"):
        op.execute(f"DROP POLICY IF EXISTS {policy} ON transactions")
    for table in reversed(TABLES):
        op.drop_table(table)
