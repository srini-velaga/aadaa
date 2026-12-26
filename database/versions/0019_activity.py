"""Keep one log of what each person changes. See ADR 0031."""

import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"

WRITER = (
    "CASE CURRENT_USER WHEN 'finance_private' THEN 'app' "
    "WHEN 'finance_worker' THEN 'worker' ELSE 'administrator' END"
)


def upgrade() -> None:
    op.create_table(
        "activity_events",
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "happened_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.clock_timestamp(),
        ),
        sa.Column("action", sa.String(), nullable=False),
        sa.Column("record_id", sa.Uuid()),
        sa.Column(
            "written_by", sa.String(), nullable=False, server_default=sa.text(WRITER)
        ),
        sa.PrimaryKeyConstraint("owner_id", "id"),
        sa.ForeignKeyConstraint(["owner_id"], ["owners.id"], ondelete="CASCADE"),
        sa.CheckConstraint("action ~ '^[a-z_]{1,40}$'", name="activity_name"),
        sa.CheckConstraint(
            "written_by IN ('app', 'worker', 'administrator')", name="activity_writer"
        ),
    )
    op.create_index("activity_by_time", "activity_events", ["happened_at"])
    owner = "NULLIF(current_setting('finance.owner_id', true), '')::uuid"
    op.execute("ALTER TABLE activity_events ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE activity_events FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY owner_only ON activity_events "
        f"USING (owner_id = {owner}) WITH CHECK (owner_id = {owner})"
    )


def downgrade() -> None:
    # provision_worker adds this one, which reads the table.
    op.execute("DROP FUNCTION IF EXISTS finance_sync.expire_activity()")
    op.drop_table("activity_events")
