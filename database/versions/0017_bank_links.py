"""Let an administrator give one person more bank links. See ADR 0029."""

import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"


def upgrade() -> None:
    op.add_column(
        "owners",
        sa.Column("extra_bank_links", sa.Integer(), server_default="0", nullable=False),
    )
    op.create_check_constraint(
        "only_adds_bank_links", "owners", "extra_bank_links >= 0"
    )


def downgrade() -> None:
    op.drop_constraint("only_adds_bank_links", "owners", type_="check")
    op.drop_column("owners", "extra_bank_links")
