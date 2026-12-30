"""Store the paydays that an owner confirmed or dismissed. See ADR 0055."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY

revision = "0032"
down_revision = "0031"

PAYDAYS, DEPOSITS, DISMISSED = "paydays", "payday_deposits", "not_paydays"
RHYTHMS = "'weekly', 'every_two_weeks', 'twice_a_month', 'monthly'"


def _of_transaction() -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["owner_id", "transaction_id"],
        ["transactions.owner_id", "transactions.id"],
        ondelete="CASCADE",
    )


def upgrade() -> None:
    op.create_table(
        PAYDAYS,
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("rhythm", sa.String(), nullable=False),
        sa.Column("due_on", sa.Date(), nullable=False),
        sa.Column("month_days", ARRAY(sa.SmallInteger()), nullable=False),
        sa.Column("varies", sa.Boolean(), nullable=False),
        sa.Column("amount", sa.Numeric()),
        sa.Column("turn", sa.Integer(), nullable=False),
        sa.Column("paused_on", sa.Date()),
        sa.Column("skipped", ARRAY(sa.Date()), nullable=False),
        sa.PrimaryKeyConstraint("owner_id", "id"),
        # An older worker does not know this table, and must still erase an owner.
        sa.ForeignKeyConstraint(["owner_id"], ["owners.id"], ondelete="CASCADE"),
        sa.CheckConstraint(f"rhythm IN ({RHYTHMS})", "payday_rhythm"),
        sa.CheckConstraint(
            "cardinality(month_days) = CASE rhythm WHEN 'twice_a_month' THEN 2 "
            "WHEN 'monthly' THEN 1 ELSE 0 END "
            "AND 1 <= ALL (month_days) AND 31 >= ALL (month_days)",
            "payday_month_days",
        ),
        sa.CheckConstraint("amount > 0 AND amount < 'Infinity'", "payday_amount"),
    )
    op.create_table(
        DEPOSITS,
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("payday_id", sa.Uuid(), nullable=False),
        sa.Column("transaction_id", sa.Uuid(), nullable=False),
        sa.Column("belongs", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("owner_id", "payday_id", "transaction_id"),
        sa.ForeignKeyConstraint(
            ["owner_id", "payday_id"],
            [f"{PAYDAYS}.owner_id", f"{PAYDAYS}.id"],
            ondelete="CASCADE",
        ),
        _of_transaction(),
    )
    op.create_index(
        "one_payday",
        DEPOSITS,
        ["owner_id", "transaction_id"],
        unique=True,
        postgresql_where=sa.text("belongs"),
    )
    op.create_table(
        DISMISSED,
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("transaction_id", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("owner_id", "transaction_id"),
        _of_transaction(),
    )
    owner = "NULLIF(current_setting('finance.owner_id', true), '')::uuid"
    for table in (PAYDAYS, DEPOSITS, DISMISSED):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY owner_only ON {table} "
            f"USING (owner_id = {owner}) WITH CHECK (owner_id = {owner})"
        )


def downgrade() -> None:
    # What the owner set exists nowhere else, so stop while any is stored. A constraint
    # also sees the rows that row security hides. No deposit is without a payday.
    for table in (PAYDAYS, DISMISSED):
        op.create_check_constraint("downgrade_empty", table, "false")
    for table in (DISMISSED, DEPOSITS, PAYDAYS):
        op.drop_table(table)
