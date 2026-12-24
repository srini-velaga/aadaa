"""Store how the last holdings refresh of each connection went."""

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"


def upgrade() -> None:
    op.add_column("provider_connections", sa.Column("holdings_state", sa.String()))
    op.add_column(
        "provider_connections",
        sa.Column(
            "holdings_failures", sa.Integer(), nullable=False, server_default="0"
        ),
    )
    op.add_column(
        "provider_connections",
        sa.Column("holdings_success_at", sa.DateTime(timezone=True)),
    )
    op.create_check_constraint(
        "holdings_state",
        "provider_connections",
        "holdings_state IN ('updated', 'failed', 'unsupported')",
    )
    op.create_check_constraint(
        "holdings_failure_count",
        "provider_connections",
        "holdings_failures >= 0 "
        "AND (holdings_failures > 0) = (holdings_state IS NOT DISTINCT FROM 'failed')",
    )


def downgrade() -> None:
    for name in ("holdings_failure_count", "holdings_state"):
        op.drop_constraint(name, "provider_connections", type_="check")
    for column in ("holdings_success_at", "holdings_failures", "holdings_state"):
        op.drop_column("provider_connections", column)
