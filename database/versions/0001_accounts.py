"""Owner-scoped accounts and observations."""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0001"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "owners",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "accounts",
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("currency", sa.String(), nullable=False),
        sa.Column("source", sa.String(), nullable=False),
        sa.CheckConstraint(
            "currency IN ('AUD', 'CAD', 'CHF', 'CNY', 'EUR', 'GBP', 'HKD', "
            "'INR', 'JPY', 'KWD', 'MXN', 'NZD', 'SGD', 'USD')",
            name="account_currency",
        ),
        sa.CheckConstraint(
            "kind IN ('checking', 'savings', 'credit_card')", name="account_kind"
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["owners.id"],
        ),
        sa.PrimaryKeyConstraint("owner_id", "id"),
        sa.UniqueConstraint("owner_id", "id", "currency"),
    )
    op.create_table(
        "balance_observations",
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("currency", sa.String(), nullable=False),
        sa.Column("amount", sa.Numeric(), nullable=True),
        sa.CheckConstraint(
            "amount > '-Infinity'::numeric AND amount < 'Infinity'::numeric",
            name="finite_amount",
        ),
        sa.ForeignKeyConstraint(
            ["owner_id", "account_id", "currency"],
            ["accounts.owner_id", "accounts.id", "accounts.currency"],
        ),
        sa.PrimaryKeyConstraint("owner_id", "account_id", "observed_at"),
    )
    for table in ("owners", "accounts", "balance_observations"):
        key = "id" if table == "owners" else "owner_id"
        # A transaction-local custom setting can reset to an empty string.
        owner = "NULLIF(current_setting('finance.owner_id', true), '')::uuid"
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY owner_only ON {table} "
            f"USING ({key} = {owner}) WITH CHECK ({key} = {owner})"
        )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("balance_observations")
    op.drop_table("accounts")
    op.drop_table("owners")
