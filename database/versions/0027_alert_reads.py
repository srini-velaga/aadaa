"""Store which alerts an owner has read. See ADR 0043."""

import sqlalchemy as sa
from alembic import op

revision = "0027"
down_revision = "0026"

TABLE = "alert_reads"


def upgrade() -> None:
    op.create_table(
        TABLE,
        # An older worker does not know this table, and must still erase an owner.
        sa.Column(
            "owner_id",
            sa.Uuid(),
            sa.ForeignKey("owners.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("alert", sa.String(), nullable=False),
        sa.Column(
            "read_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("owner_id", "alert"),
        sa.CheckConstraint("char_length(alert) BETWEEN 1 AND 100", name="alert_length"),
    )
    owner = "NULLIF(current_setting('finance.owner_id', true), '')::uuid"
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY owner_only ON {TABLE} "
        f"USING (owner_id = {owner}) WITH CHECK (owner_id = {owner})"
    )


def downgrade() -> None:
    # Alerts that were read only show again, so nothing that matters is lost.
    op.drop_table(TABLE)
