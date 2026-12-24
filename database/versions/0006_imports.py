"""Store CSV previews and import batches, and link imported transactions to them."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0006"
down_revision = "0005"

TABLES = ("import_previews", "imports")


def upgrade() -> None:
    op.create_table(
        "import_previews",
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("file_name", sa.String(), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.Column("mapping", postgresql.JSONB(), nullable=False),
        sa.Column(
            "expires_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now() + interval '24 hours'"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("owner_id", "id"),
        sa.ForeignKeyConstraint(
            ["owner_id", "account_id"], ["accounts.owner_id", "accounts.id"]
        ),
        sa.UniqueConstraint("owner_id", "account_id", name="one_preview_per_account"),
        sa.CheckConstraint(
            "octet_length(content) BETWEEN 1 AND 1000000", name="preview_size"
        ),
        sa.CheckConstraint(
            "char_length(file_name) BETWEEN 1 AND 255", name="preview_name_length"
        ),
    )
    op.create_table(
        "imports",
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("file_name", sa.String(), nullable=False),
        sa.Column("skipped_lines", postgresql.ARRAY(sa.Integer()), nullable=False),
        sa.Column(
            "confirmed_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("undone_at", sa.DateTime(timezone=True)),
        sa.PrimaryKeyConstraint("owner_id", "id"),
        sa.ForeignKeyConstraint(
            ["owner_id", "account_id"], ["accounts.owner_id", "accounts.id"]
        ),
        sa.UniqueConstraint("owner_id", "account_id", "id", name="import_account"),
        sa.CheckConstraint(
            "char_length(file_name) BETWEEN 1 AND 255", name="import_name_length"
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
    op.add_column("transactions", sa.Column("import_id", sa.Uuid()))
    # The account is part of the key, so a batch cannot reach another account.
    op.create_foreign_key(
        "transaction_import",
        "transactions",
        "imports",
        ["owner_id", "account_id", "import_id"],
        ["owner_id", "account_id", "id"],
    )
    op.create_index(
        "transactions_import",
        "transactions",
        ["owner_id", "import_id"],
        postgresql_where=sa.text("import_id IS NOT NULL"),
    )


def downgrade() -> None:
    # Without its batch an imported row could never be undone, so stop while any
    # batch is stored. A constraint also sees the rows that row security hides.
    op.create_check_constraint("downgrade_empty", "imports", "false")
    # provision_private adds this access and its limits. Without the limits, the login
    # could write rows from a provider, so take the access away as well.
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'finance_private') THEN
                REVOKE INSERT, UPDATE ON transactions FROM finance_private;
            END IF;
        END $$
    """)
    for policy in ("private_adds_imports", "private_hides_imports"):
        op.execute(f"DROP POLICY IF EXISTS {policy} ON transactions")
    op.drop_index("transactions_import", "transactions")
    op.drop_constraint("transaction_import", "transactions", type_="foreignkey")
    op.drop_column("transactions", "import_id")
    for table in reversed(TABLES):
        op.drop_table(table)
