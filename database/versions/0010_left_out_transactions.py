"""Store which transactions the owner leaves out of income and spending."""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"

TABLE = "left_out_transactions"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("transaction_id", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("owner_id", "transaction_id"),
        sa.ForeignKeyConstraint(
            ["owner_id", "transaction_id"], ["transactions.owner_id", "transactions.id"]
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
