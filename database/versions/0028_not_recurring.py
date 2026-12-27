"""Store which recurring payments the owner dropped. See ADR 0044."""

import sqlalchemy as sa
from alembic import op

revision = "0028"
down_revision = "0027"

TABLE = "not_recurring"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("transaction_id", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("owner_id", "transaction_id"),
        # An older worker does not know this table, and must still erase an owner.
        sa.ForeignKeyConstraint(
            ["owner_id", "transaction_id"],
            ["transactions.owner_id", "transactions.id"],
            ondelete="CASCADE",
        ),
    )
    owner = "NULLIF(current_setting('finance.owner_id', true), '')::uuid"
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY owner_only ON {TABLE} "
        f"USING (owner_id = {owner}) WITH CHECK (owner_id = {owner})"
    )


def downgrade() -> None:
    # The owner's choices exist nowhere else, so stop while any are stored. A
    # constraint also sees the rows that row security hides.
    op.create_check_constraint("downgrade_empty", TABLE, "false")
    op.drop_table(TABLE)
