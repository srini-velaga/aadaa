"""Store securities and dated holdings snapshots."""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"

CURRENCIES = (
    "'AUD', 'CAD', 'CHF', 'CNY', 'EUR', 'GBP', 'HKD', 'INR', 'JPY', 'KWD', 'MXN', "
    "'NZD', 'SGD', 'USD'"
)
TABLES = ("securities", "holding_snapshots", "holdings")


def upgrade() -> None:
    op.create_table(
        "securities",
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("symbol", sa.String()),
        sa.PrimaryKeyConstraint("owner_id", "id"),
        sa.ForeignKeyConstraint(["owner_id"], ["owners.id"]),
    )
    # The primary key also finds an account's latest snapshot.
    op.create_table(
        "holding_snapshots",
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("currency", sa.String(), nullable=False),
        sa.Column("cash", sa.Numeric()),
        sa.PrimaryKeyConstraint("owner_id", "account_id", "as_of"),
        sa.ForeignKeyConstraint(
            ["owner_id", "account_id", "currency"],
            ["accounts.owner_id", "accounts.id", "accounts.currency"],
        ),
        sa.CheckConstraint(
            "cash > '-Infinity'::numeric AND cash < 'Infinity'::numeric",
            name="finite_cash",
        ),
    )
    op.create_table(
        "holdings",
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("security_id", sa.Uuid(), nullable=False),
        sa.Column("quantity", sa.Numeric(), nullable=False),
        sa.Column("price", sa.Numeric()),
        sa.Column("price_currency", sa.String()),
        sa.PrimaryKeyConstraint("owner_id", "account_id", "as_of", "security_id"),
        sa.ForeignKeyConstraint(
            ["owner_id", "account_id", "as_of"],
            [
                "holding_snapshots.owner_id",
                "holding_snapshots.account_id",
                "holding_snapshots.as_of",
            ],
        ),
        sa.ForeignKeyConstraint(
            ["owner_id", "security_id"], ["securities.owner_id", "securities.id"]
        ),
        sa.CheckConstraint(
            "quantity <> 0 AND quantity > '-Infinity'::numeric "
            "AND quantity < 'Infinity'::numeric",
            name="usable_quantity",
        ),
        # PostgreSQL sorts NaN above infinity, so this refuses both.
        sa.CheckConstraint(
            "price >= 0 AND price < 'Infinity'::numeric", name="usable_price"
        ),
        sa.CheckConstraint(
            "(price IS NULL) = (price_currency IS NULL)", name="price_has_currency"
        ),
        sa.CheckConstraint(
            f"price_currency IN ({CURRENCIES})", name="price_currency_code"
        ),
    )
    owner = "NULLIF(current_setting('finance.owner_id', true), '')::uuid"
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY owner_only ON {table} "
            f"USING (owner_id = {owner}) WITH CHECK (owner_id = {owner})"
        )


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_table(table)
