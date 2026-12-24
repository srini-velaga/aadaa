"""Let an account go on under a new ID from its provider, or ask its owner first."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY

revision = "0014"
down_revision = "0012"


def upgrade() -> None:
    op.add_column(
        "provider_accounts",
        sa.Column("retired", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.drop_constraint("one_source_per_account", "provider_accounts", type_="unique")
    op.create_index(
        "one_source_per_account",
        "provider_accounts",
        ["owner_id", "account_id"],
        unique=True,
        postgresql_where=sa.text("NOT retired"),
    )
    for table in ("provider_accounts", "transactions"):
        op.add_column(
            table,
            sa.Column("link_number", sa.Integer(), nullable=False, server_default="0"),
        )
    op.create_table(
        "possible_copies",
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("connection_id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("currency", sa.String(), nullable=False),
        sa.Column("may_be", ARRAY(sa.Uuid()), nullable=False),
        sa.PrimaryKeyConstraint("owner_id", "id"),
        sa.ForeignKeyConstraint(
            ["owner_id", "connection_id", "source_id"],
            [
                "provider_accounts.owner_id",
                "provider_accounts.connection_id",
                "provider_accounts.source_id",
            ],
        ),
        sa.UniqueConstraint(
            "owner_id", "connection_id", "source_id", name="one_question_per_account"
        ),
        sa.CheckConstraint("cardinality(may_be) > 0", name="names_an_account"),
    )
    owner = "NULLIF(current_setting('finance.owner_id', true), '')::uuid"
    op.execute("ALTER TABLE possible_copies ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE possible_copies FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY owner_only ON possible_copies "
        f"USING (owner_id = {owner}) WITH CHECK (owner_id = {owner})"
    )


def downgrade() -> None:
    # The accounts stay known and uncounted, and the next resume after an upgrade asks
    # again.
    op.drop_table("possible_copies")
    for table in ("provider_accounts", "transactions"):
        op.drop_column(table, "link_number")
    op.drop_index("one_source_per_account", "provider_accounts")
    # An old ID had the account of the new one. The older code allows one ID for each.
    # Without FORCE, the owner of the table sees every row.
    op.execute("ALTER TABLE provider_accounts NO FORCE ROW LEVEL SECURITY")
    op.execute("UPDATE provider_accounts SET account_id = NULL WHERE retired")
    op.execute("ALTER TABLE provider_accounts FORCE ROW LEVEL SECURITY")
    op.drop_column("provider_accounts", "retired")
    op.create_unique_constraint(
        "one_source_per_account", "provider_accounts", ["owner_id", "account_id"]
    )
