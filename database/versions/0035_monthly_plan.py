"""Store that an owner turned the monthly plan on. See ADR 0058."""

import sqlalchemy as sa
from alembic import op

revision = "0035"
down_revision = "0034"

TABLE = "monthly_plans"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("checked_on", sa.Date(), nullable=False),
        sa.Column("no_income", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("owner_id"),
        # An older worker does not know this table, and must still erase an owner.
        sa.ForeignKeyConstraint(["owner_id"], ["owners.id"], ondelete="CASCADE"),
    )
    owner = "NULLIF(current_setting('finance.owner_id', true), '')::uuid"
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY owner_only ON {TABLE} "
        f"USING (owner_id = {owner}) WITH CHECK (owner_id = {owner})"
    )


def downgrade() -> None:
    # What the owner said exists nowhere else, so stop while any is stored. A
    # constraint also sees the rows that row security hides.
    op.create_check_constraint("downgrade_empty", TABLE, "false")
    op.drop_table(TABLE)
