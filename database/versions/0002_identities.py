"""Map invited Supabase subjects independently of application owner IDs."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade() -> None:
    op.create_table(
        "identities",
        sa.Column("issuer", sa.String(), primary_key=True),
        sa.Column("subject", sa.Uuid(), primary_key=True),
        sa.Column(
            "owner_id",
            sa.Uuid(),
            sa.ForeignKey("owners.id"),
            unique=True,
            nullable=False,
        ),
        sa.CheckConstraint(
            "owner_id <> '00000000-0000-0000-0000-000000000001'",
            name="exclude_demo",
        ),
    )
    op.execute("ALTER TABLE identities ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE identities FORCE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY verified_identity ON identities
        USING (issuer = current_setting('finance.issuer', true)
            AND subject = nullif(current_setting('finance.subject', true), '')::uuid)
    """)


def downgrade() -> None:
    op.drop_table("identities")
