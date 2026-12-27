"""Store which card an account is and the rates its owner added. See ADR 0047."""

import sqlalchemy as sa
from alembic import op

revision = "0030"
down_revision = "0029"

PICKED, ADDED = "picked_cards", "added_card_rates"
CATEGORIES = (
    "dining",
    "groceries",
    "gas",
    "travel",
    "flights",
    "hotels",
    "car_rentals",
    "transit",
    "streaming",
    "drugstores",
    "home_improvement",
    "office_supplies",
    "internet_and_phone",
    "utilities",
    "entertainment",
)


def upgrade() -> None:
    op.create_table(
        PICKED,
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("card_id", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("owner_id", "account_id"),
        # An older worker does not know this table, and must still erase an owner.
        sa.ForeignKeyConstraint(
            ["owner_id", "account_id"],
            ["accounts.owner_id", "accounts.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["card_id"], ["card_products.id"]),
    )
    known = ", ".join(f"'{category}'" for category in CATEGORIES)
    op.create_table(
        ADDED,
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("rate", sa.Numeric(), nullable=False),
        sa.Column("categories", sa.ARRAY(sa.String()), nullable=False),
        sa.Column("starts_on", sa.Date()),
        sa.Column("ends_on", sa.Date()),
        sa.PrimaryKeyConstraint("owner_id", "id"),
        # Without the card, nothing says what they belong to.
        sa.ForeignKeyConstraint(
            ["owner_id", "account_id"],
            [f"{PICKED}.owner_id", f"{PICKED}.account_id"],
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("rate > 0 AND rate <= 100", "added_rate"),
        sa.CheckConstraint(
            "cardinality(categories) > 0 AND array_position(categories, NULL) IS NULL "
            f"AND categories <@ ARRAY[{known}]::varchar[]",
            "added_categories",
        ),
        sa.CheckConstraint("ends_on >= starts_on", "added_dates"),
    )
    owner = "NULLIF(current_setting('finance.owner_id', true), '')::uuid"
    for table in (PICKED, ADDED):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY owner_only ON {table} "
            f"USING (owner_id = {owner}) WITH CHECK (owner_id = {owner})"
        )


def downgrade() -> None:
    # The owner's choices exist nowhere else, so stop while any are stored. A
    # constraint also sees the rows that row security hides. No rate is without a card.
    op.create_check_constraint("downgrade_empty", PICKED, "false")
    op.drop_table(ADDED)
    op.drop_table(PICKED)
