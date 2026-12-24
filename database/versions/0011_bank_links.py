"""Store consents and sealed bank tokens, and what identifies a linked bank."""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"

TABLES = ("connection_credentials", "bank_consents")
CAUSES = "'event', 'repaired', 'scheduled'"


def upgrade() -> None:
    for table, column in (
        ("provider_connections", "institution_id"),
        ("provider_connections", "institution_name"),
        ("provider_accounts", "name"),
        ("provider_accounts", "mask"),
    ):
        op.add_column(table, sa.Column(column, sa.String()))
    op.drop_constraint("job_cause", "sync_jobs")
    op.create_check_constraint(
        "job_cause", "sync_jobs", f"cause IN ({CAUSES}, 'owner')"
    )
    op.create_table(
        "connection_credentials",
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("connection_id", sa.Uuid(), nullable=False),
        sa.Column("key_id", sa.String(), nullable=False),
        sa.Column("sealed", sa.LargeBinary(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.clock_timestamp(),
        ),
        sa.PrimaryKeyConstraint("owner_id", "connection_id"),
        sa.ForeignKeyConstraint(
            ["owner_id", "connection_id"],
            ["provider_connections.owner_id", "provider_connections.id"],
        ),
    )
    op.create_table(
        "bank_consents",
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("connection_id", sa.Uuid()),
        sa.Column("provider", sa.String(), nullable=False),
        sa.Column("version", sa.String(), nullable=False),
        sa.Column("scopes", sa.ARRAY(sa.String()), nullable=False),
        sa.Column(
            "granted_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.clock_timestamp(),
        ),
        sa.Column("claimed_at", sa.DateTime(timezone=True)),
        sa.PrimaryKeyConstraint("owner_id", "id"),
        sa.ForeignKeyConstraint(["owner_id"], ["owners.id"]),
        sa.ForeignKeyConstraint(
            ["owner_id", "connection_id"],
            ["provider_connections.owner_id", "provider_connections.id"],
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
    # A lost token leaves access open at the bank that nobody here can close, and a
    # consent exists nowhere else. So stop while any is stored. A constraint also
    # sees the rows that row security hides.
    for table in TABLES:
        op.create_check_constraint("downgrade_empty", table, "false")
    for table in reversed(TABLES):
        op.drop_table(table)
    # Jobs are a log of attempts. The older revision cannot hold these.
    op.execute("""
        DELETE FROM job_outbox o USING sync_jobs j
        WHERE j.owner_id = o.owner_id AND j.id = o.job_id AND j.cause = 'owner'
    """)
    op.execute("DELETE FROM sync_jobs WHERE cause = 'owner'")
    op.drop_constraint("job_cause", "sync_jobs")
    op.create_check_constraint("job_cause", "sync_jobs", f"cause IN ({CAUSES})")
    for table, column in (
        ("provider_accounts", "mask"),
        ("provider_accounts", "name"),
        ("provider_connections", "institution_name"),
        ("provider_connections", "institution_id"),
    ):
        op.drop_column(table, column)
