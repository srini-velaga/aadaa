"""Store more of what a provider reports, for later features. See ADR 0028."""

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"

COLUMNS: dict[str, dict[str, sa.types.TypeEngine[Any]]] = {
    "transactions": {
        "authorized_on": sa.Date(),
        "merchant_source_id": sa.String(),
        "category_detail": sa.String(),
        "category_confidence": sa.String(),
    },
    "balance_snapshots": {"credit_limit": sa.Numeric()},
    "provider_connections": {"access_expires_at": sa.DateTime(timezone=True)},
    "securities": {"type": sa.String(), "sector": sa.String()},
    "holding_snapshots": {"margin_loan": sa.Numeric()},
    "holdings": {"cost_basis": sa.Numeric(), "cost_currency": sa.String()},
}
FINITE = {
    "balance_snapshots": "credit_limit",
    "holding_snapshots": "margin_loan",
    "holdings": "cost_basis",
}


def upgrade() -> None:
    # Every column is empty in the rows that exist, so no row is rewritten.
    for table, columns in COLUMNS.items():
        for name, kind in columns.items():
            op.add_column(table, sa.Column(name, kind))
    for table, name in FINITE.items():
        op.create_check_constraint(
            f"finite_{name}",
            table,
            f"{name} > '-Infinity'::numeric AND {name} < 'Infinity'::numeric",
        )
    op.create_check_constraint(
        "cost_has_currency",
        "holdings",
        "(cost_basis IS NULL) = (cost_currency IS NULL)",
    )
    op.create_check_constraint(
        "cost_currency_code",
        "holdings",
        "cost_currency IN ('AUD', 'CAD', 'CHF', 'CNY', 'EUR', 'GBP', 'HKD', 'INR', "
        "'JPY', 'KWD', 'MXN', 'NZD', 'SGD', 'USD')",
    )


def downgrade() -> None:
    op.drop_constraint("cost_currency_code", "holdings", type_="check")
    op.drop_constraint("cost_has_currency", "holdings", type_="check")
    for table, name in FINITE.items():
        op.drop_constraint(f"finite_{name}", table, type_="check")
    for table, columns in COLUMNS.items():
        for name in columns:
            op.drop_column(table, name)
