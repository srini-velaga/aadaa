"""Store refresh jobs and the outbox of tasks that start them."""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"

CAUSES = "'event', 'repaired', 'scheduled'"
STATES = "'queued', 'running', 'succeeded', 'failed', 'exhausted', 'blocked'"
REASONS = (
    "'provider', 'error', 'no_result', 'paused', 'reauth_required', 'disconnected'"
)


def upgrade() -> None:
    op.create_table(
        "sync_jobs",
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("connection_id", sa.Uuid(), nullable=False),
        sa.Column("cause", sa.String(), nullable=False),
        sa.Column("state", sa.String(), nullable=False, server_default="queued"),
        sa.Column("reason", sa.String()),
        sa.Column("attempt", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.clock_timestamp(),
        ),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column(
            "expected_by",
            sa.DateTime(timezone=True),
            server_default=sa.func.clock_timestamp(),
        ),
        sa.PrimaryKeyConstraint("owner_id", "id"),
        sa.ForeignKeyConstraint(
            ["owner_id", "connection_id"],
            ["provider_connections.owner_id", "provider_connections.id"],
        ),
        sa.CheckConstraint(f"cause IN ({CAUSES})", name="job_cause"),
        sa.CheckConstraint(f"state IN ({STATES})", name="job_state"),
        sa.CheckConstraint(f"reason IN ({REASONS})", name="job_reason"),
        sa.CheckConstraint(
            "(state IN ('queued', 'running')) = (expected_by IS NOT NULL) "
            "AND (expected_by IS NULL) = (finished_at IS NOT NULL)",
            name="only_open_jobs_are_expected",
        ),
    )
    op.create_index(
        "one_queued_job",
        "sync_jobs",
        ["owner_id", "connection_id", "cause"],
        unique=True,
        postgresql_where=sa.text("state = 'queued'"),
    )
    op.create_index(
        "open_jobs",
        "sync_jobs",
        ["owner_id", "connection_id"],
        postgresql_where=sa.text("expected_by IS NOT NULL"),
    )
    op.create_table(
        "job_outbox",
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.clock_timestamp(),
        ),
        sa.Column("dispatched_at", sa.DateTime(timezone=True)),
        sa.PrimaryKeyConstraint("owner_id", "job_id", "number"),
        sa.ForeignKeyConstraint(
            ["owner_id", "job_id"], ["sync_jobs.owner_id", "sync_jobs.id"]
        ),
        sa.CheckConstraint("number BETWEEN 1 AND 10", name="task_number"),
    )
    op.create_index(
        "undispatched_tasks",
        "job_outbox",
        ["owner_id"],
        postgresql_where=sa.text("dispatched_at IS NULL"),
    )
    owner = "NULLIF(current_setting('finance.owner_id', true), '')::uuid"
    for table in ("sync_jobs", "job_outbox"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY owner_only ON {table} "
            f"USING (owner_id = {owner}) WITH CHECK (owner_id = {owner})"
        )


def downgrade() -> None:
    # Jobs are a log of attempts. Connections that are due are found again.
    op.drop_table("job_outbox")
    op.drop_table("sync_jobs")
