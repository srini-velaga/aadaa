"""Keep owner-chosen labels separate from account names. See ADR 0062."""

import sqlalchemy as sa
from alembic import op

revision = "0037"
down_revision = "0036"


def upgrade() -> None:
    op.add_column("accounts", sa.Column("nickname", sa.String(100)))


def downgrade() -> None:
    # A constraint sees every owner even when row security hides their rows.
    op.create_check_constraint("downgrade_empty", "accounts", "nickname IS NULL")
    op.drop_column("accounts", "nickname")
