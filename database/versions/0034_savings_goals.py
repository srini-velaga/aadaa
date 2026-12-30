"""Store savings goals and their progress. See ADR 0057."""

import sqlalchemy as sa
from alembic import op

revision = "0034"
down_revision = "0033"

GOALS = "savings_goals"
PROGRESS = "goal_progress"


def upgrade() -> None:
    op.create_table(
        GOALS,
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("target", sa.Numeric(), nullable=False),
        sa.Column("start_amount", sa.Numeric(), nullable=False),
        sa.Column("starts_on", sa.Date(), nullable=False),
        sa.Column("due_on", sa.Date()),
        sa.Column("monthly", sa.Numeric()),
        sa.Column("paused", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("owner_id", "id"),
        # An older worker does not know these tables, and must still erase an owner.
        sa.ForeignKeyConstraint(["owner_id"], ["owners.id"], ondelete="CASCADE"),
        sa.CheckConstraint("target > 0 AND target < 'Infinity'", "goal_target"),
        sa.CheckConstraint(
            "start_amount >= 0 AND start_amount < 'Infinity'", "goal_start"
        ),
        sa.CheckConstraint("monthly > 0 AND monthly < 'Infinity'", "goal_monthly"),
        sa.CheckConstraint("extract(day FROM starts_on) = 1", "goal_starts_on"),
    )
    op.create_table(
        PROGRESS,
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("goal_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("amount", sa.Numeric(), nullable=False),
        sa.Column("made_on", sa.Date(), nullable=False),
        sa.PrimaryKeyConstraint("owner_id", "goal_id", "id"),
        sa.ForeignKeyConstraint(
            ["owner_id", "goal_id"],
            [f"{GOALS}.owner_id", f"{GOALS}.id"],
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "amount <> 0 AND amount > '-Infinity' AND amount < 'Infinity'",
            "goal_progress_amount",
        ),
    )
    owner = "NULLIF(current_setting('finance.owner_id', true), '')::uuid"
    for table in (GOALS, PROGRESS):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY owner_only ON {table} "
            f"USING (owner_id = {owner}) WITH CHECK (owner_id = {owner})"
        )


def downgrade() -> None:
    # What the owner typed exists nowhere else, so stop while any is stored. A
    # constraint also sees the rows that row security hides.
    op.create_check_constraint("downgrade_empty", GOALS, "false")
    op.drop_table(PROGRESS)
    op.drop_table(GOALS)
