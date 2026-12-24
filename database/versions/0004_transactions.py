"""Store ledger transactions, category overrides and transfer links."""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"

CATEGORIES = (
    "'income', 'transfer', 'card_payment', 'housing', 'utilities', 'groceries', "
    "'dining', 'transport', 'shopping', 'health', 'entertainment', 'travel', "
    "'fees', 'other'"
)
ANSWERS = ("transfer_links", "category_overrides")


def upgrade() -> None:
    op.create_table(
        "transactions",
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.String(), nullable=False),
        sa.Column("predecessor_source_id", sa.String()),
        sa.Column("currency", sa.String(), nullable=False),
        sa.Column("amount", sa.Numeric(), nullable=False),
        sa.Column("posted_on", sa.Date(), nullable=False),
        sa.Column("pending", sa.Boolean(), nullable=False),
        sa.Column("merchant", sa.String()),
        sa.Column("provider_category", sa.String()),
        sa.Column("removed_at", sa.DateTime(timezone=True)),
        sa.Column("current", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.PrimaryKeyConstraint("owner_id", "id"),
        sa.ForeignKeyConstraint(
            ["owner_id", "account_id", "currency"],
            ["accounts.owner_id", "accounts.id", "accounts.currency"],
        ),
        sa.UniqueConstraint(
            "owner_id", "account_id", "source_id", name="transaction_source"
        ),
        sa.CheckConstraint(
            "amount > '-Infinity'::numeric AND amount < 'Infinity'::numeric",
            name="finite_transaction_amount",
        ),
        sa.CheckConstraint(
            "char_length(source_id) BETWEEN 1 AND 255", name="source_id_length"
        ),
        sa.CheckConstraint(
            "predecessor_source_id <> source_id", name="predecessor_differs"
        ),
        sa.CheckConstraint(
            "char_length(predecessor_source_id) BETWEEN 1 AND 255",
            name="predecessor_source_id_length",
        ),
        sa.CheckConstraint(
            "NOT (current AND removed_at IS NOT NULL)", name="removed_is_not_current"
        ),
        sa.CheckConstraint(
            f"provider_category IN ({CATEGORIES})", name="provider_category"
        ),
    )
    # Read backwards for newest first. The ID settles the order within a day.
    op.create_index(
        "transactions_newest", "transactions", ["owner_id", "posted_on", "id"]
    )
    # Every write looks for the rows that replace the one it stores.
    op.create_index(
        "transactions_predecessor",
        "transactions",
        ["owner_id", "account_id", "predecessor_source_id"],
        postgresql_where=sa.text("predecessor_source_id IS NOT NULL"),
    )
    op.create_table(
        "category_overrides",
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("transaction_id", sa.Uuid(), nullable=False),
        sa.Column("category", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("owner_id", "transaction_id"),
        sa.ForeignKeyConstraint(
            ["owner_id", "transaction_id"], ["transactions.owner_id", "transactions.id"]
        ),
        sa.CheckConstraint(f"category IN ({CATEGORIES})", name="override_category"),
    )
    op.create_table(
        "transfer_links",
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("outflow_id", sa.Uuid(), nullable=False),
        sa.Column("inflow_id", sa.Uuid(), nullable=False),
        sa.Column("accepted", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("owner_id", "outflow_id", "inflow_id"),
        sa.ForeignKeyConstraint(
            ["owner_id", "outflow_id"], ["transactions.owner_id", "transactions.id"]
        ),
        sa.ForeignKeyConstraint(
            ["owner_id", "inflow_id"], ["transactions.owner_id", "transactions.id"]
        ),
        sa.CheckConstraint("outflow_id <> inflow_id", name="two_transactions"),
    )
    owner = "NULLIF(current_setting('finance.owner_id', true), '')::uuid"
    for table in ("transactions", "category_overrides", "transfer_links"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY owner_only ON {table} "
            f"USING (owner_id = {owner}) WITH CHECK (owner_id = {owner})"
        )


def downgrade() -> None:
    # An owner's answers exist nowhere else, so stop while any are stored. A
    # constraint also sees the rows that row security hides.
    for table in ANSWERS:
        op.create_check_constraint("downgrade_empty", table, "false")
    for table in (*ANSWERS, "transactions"):
        op.drop_table(table)
