"""Store a public list of credit cards with their rates and fees. See ADR 0046."""

import sqlalchemy as sa
from alembic import op

revision = "0029"
down_revision = "0028"

TABLES = ("card_products", "card_rates", "card_list_refresh")


def upgrade() -> None:
    op.create_table(
        "card_products",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("issuer", sa.String(), nullable=False),
        sa.Column("annual_fee", sa.Numeric()),
        sa.Column("unit", sa.String(), nullable=False),
        sa.Column("listed", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("unit IN ('percent', 'points', 'miles')", "reward_unit"),
        sa.CheckConstraint(
            "annual_fee >= 0 AND annual_fee < 'Infinity'::numeric", "usable_fee"
        ),
    )
    op.create_table(
        "card_rates",
        sa.Column("card_id", sa.String(), nullable=False),
        sa.Column(
            "id", sa.Uuid(), nullable=False, server_default=sa.func.gen_random_uuid()
        ),
        sa.Column("label", sa.String()),
        sa.Column("rate", sa.Numeric(), nullable=False),
        sa.Column("limit_amount", sa.Numeric()),
        sa.Column("limit_currency", sa.String()),
        sa.Column("limit_period", sa.String()),
        sa.Column("starts_on", sa.Date()),
        sa.Column("ended_on", sa.Date()),
        sa.PrimaryKeyConstraint("card_id", "id"),
        sa.ForeignKeyConstraint(["card_id"], ["card_products.id"]),
        sa.CheckConstraint("rate >= 0 AND rate < 'Infinity'::numeric", "usable_rate"),
        sa.CheckConstraint("ended_on >= starts_on", "ends_after_it_starts"),
    )
    op.create_table(
        "card_list_refresh",
        sa.Column("single", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("next_try_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("succeeded_at", sa.DateTime(timezone=True)),
        sa.PrimaryKeyConstraint("single"),
        sa.CheckConstraint("single", "one_row"),
    )
    # None has an owner. Without a policy, no login of the apps can read them.
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_table(table)
