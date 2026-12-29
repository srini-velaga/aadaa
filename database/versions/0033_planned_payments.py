"""Store the payments and transfers that an owner plans. See ADR 0056."""

import sqlalchemy as sa
from alembic import op

revision = "0033"
down_revision = "0032"

TABLE = "planned_payments"


def _of_account(column: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["owner_id", column], ["accounts.owner_id", "accounts.id"], ondelete="CASCADE"
    )


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("from_account_id", sa.Uuid(), nullable=False),
        sa.Column("to_account_id", sa.Uuid()),
        sa.Column("amount", sa.Numeric(), nullable=False),
        sa.Column("due_on", sa.Date(), nullable=False),
        sa.Column("made_on", sa.Date(), nullable=False),
        sa.PrimaryKeyConstraint("owner_id", "id"),
        # An older worker does not know this table, and must still erase an owner.
        sa.ForeignKeyConstraint(["owner_id"], ["owners.id"], ondelete="CASCADE"),
        _of_account("from_account_id"),
        _of_account("to_account_id"),
        sa.CheckConstraint("amount > 0 AND amount < 'Infinity'", "planned_amount"),
        sa.CheckConstraint("from_account_id <> to_account_id", "planned_accounts"),
    )
    owner = "NULLIF(current_setting('finance.owner_id', true), '')::uuid"
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY owner_only ON {TABLE} "
        f"USING (owner_id = {owner}) WITH CHECK (owner_id = {owner})"
    )


def downgrade() -> None:
    # What the owner planned exists nowhere else, so stop while any is stored. A
    # constraint also sees the rows that row security hides.
    op.create_check_constraint("downgrade_empty", TABLE, "false")
    op.drop_table(TABLE)
