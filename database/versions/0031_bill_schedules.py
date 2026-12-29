"""Store the bills whose schedule an owner set. See ADR 0048."""

import sqlalchemy as sa
from alembic import op

revision = "0031"
down_revision = "0030"

SCHEDULES, PAYMENTS = "bill_schedules", "bill_payments"
RHYTHMS = (
    "weekly",
    "every_two_weeks",
    "monthly",
    "quarterly",
    "twice_a_year",
    "yearly",
)


def upgrade() -> None:
    known = ", ".join(f"'{rhythm}'" for rhythm in RHYTHMS)
    op.create_table(
        SCHEDULES,
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("rhythm", sa.String(), nullable=False),
        sa.Column("due_on", sa.Date(), nullable=False),
        sa.Column("varies", sa.Boolean(), nullable=False),
        sa.Column("amount", sa.Numeric()),
        sa.Column("saved_on", sa.Date(), nullable=False),
        sa.Column("turn", sa.Integer(), nullable=False),
        sa.Column("stopped_on", sa.Date()),
        sa.Column("month_day", sa.SmallInteger()),
        sa.PrimaryKeyConstraint("owner_id", "id"),
        # An older worker does not know this table, and must still erase an owner.
        sa.ForeignKeyConstraint(["owner_id"], ["owners.id"], ondelete="CASCADE"),
        sa.CheckConstraint(f"rhythm IN ({known})", "bill_rhythm"),
        sa.CheckConstraint("amount > 0 AND amount < 'Infinity'", "bill_amount"),
        sa.CheckConstraint("month_day BETWEEN 1 AND 31", "bill_month_day"),
    )
    op.create_table(
        PAYMENTS,
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("schedule_id", sa.Uuid(), nullable=False),
        sa.Column("transaction_id", sa.Uuid(), nullable=False),
        sa.Column("belongs", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("owner_id", "schedule_id", "transaction_id"),
        sa.ForeignKeyConstraint(
            ["owner_id", "schedule_id"],
            [f"{SCHEDULES}.owner_id", f"{SCHEDULES}.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["owner_id", "transaction_id"],
            ["transactions.owner_id", "transactions.id"],
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        "one_bill",
        PAYMENTS,
        ["owner_id", "transaction_id"],
        unique=True,
        postgresql_where=sa.text("belongs"),
    )
    owner = "NULLIF(current_setting('finance.owner_id', true), '')::uuid"
    for table in (SCHEDULES, PAYMENTS):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY owner_only ON {table} "
            f"USING (owner_id = {owner}) WITH CHECK (owner_id = {owner})"
        )


def downgrade() -> None:
    # What the owner set exists nowhere else, so stop while any is stored. A constraint
    # also sees the rows that row security hides. No payment is without a schedule.
    op.create_check_constraint("downgrade_empty", SCHEDULES, "false")
    op.drop_table(PAYMENTS)
    op.drop_table(SCHEDULES)
