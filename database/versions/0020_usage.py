"""Record which pages people open. See ADR 0032."""

import sqlalchemy as sa
from alembic import op

revision = "0020"
down_revision = "0019"


def upgrade() -> None:
    op.add_column(
        "owners",
        sa.Column("counted", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.create_table(
        "page_openings",
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column(
            "id", sa.Uuid(), nullable=False, server_default=sa.func.gen_random_uuid()
        ),
        sa.Column(
            "opened_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.clock_timestamp(),
        ),
        sa.Column("page", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("owner_id", "id"),
        sa.ForeignKeyConstraint(["owner_id"], ["owners.id"], ondelete="CASCADE"),
        sa.CheckConstraint("page ~ '^[a-z_]{1,40}$'", name="page_name"),
    )
    op.create_index("page_openings_by_time", "page_openings", ["opened_at"])
    op.create_table(
        "page_totals",
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("page", sa.String(), nullable=False),
        sa.Column("openings", sa.Integer(), nullable=False),
        sa.Column("people", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("day", "page"),
    )
    # The totals have no owner. Without a policy, no login of the apps can read them.
    for table in ("page_openings", "page_totals"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    owner = "NULLIF(current_setting('finance.owner_id', true), '')::uuid"
    op.execute(
        "CREATE POLICY owner_only ON page_openings "
        f"USING (owner_id = {owner}) WITH CHECK (owner_id = {owner})"
    )


def downgrade() -> None:
    # provision_worker adds this one, which reads the tables.
    op.execute("DROP FUNCTION IF EXISTS finance_sync.expire_pages()")
    op.drop_table("page_totals")
    op.drop_table("page_openings")
    op.drop_column("owners", "counted")
