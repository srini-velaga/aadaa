"""Let people sign in with a passkey. See ADR 0036."""

import sqlalchemy as sa
from alembic import op

revision = "0022"
down_revision = "0021"

TABLES = ("passkeys", "passkey_sessions")


def _allow(*actions: str) -> None:
    named = ", ".join(f"'{action}'" for action in actions)
    op.drop_constraint("confirmed_action", "confirmations", type_="check")
    op.create_check_constraint(
        "confirmed_action", "confirmations", f"action IN ({named})"
    )


def upgrade() -> None:
    op.create_table(
        "passkeys",
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "added_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.clock_timestamp(),
        ),
        sa.PrimaryKeyConstraint("owner_id", "id"),
        sa.ForeignKeyConstraint(["owner_id"], ["owners.id"], ondelete="CASCADE"),
    )
    op.create_table(
        "passkey_sessions",
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("passkey_id", sa.Uuid(), nullable=False),
        sa.Column("proof", sa.LargeBinary(), nullable=False),
        sa.Column(
            "signed_in_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.clock_timestamp(),
        ),
        sa.PrimaryKeyConstraint("owner_id", "session_id"),
        sa.UniqueConstraint("proof"),
        sa.ForeignKeyConstraint(["owner_id"], ["owners.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["owner_id", "passkey_id"],
            ["passkeys.owner_id", "passkeys.id"],
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("length(proof) = 32", name="passkey_proof_is_a_hash"),
    )
    owner = "NULLIF(current_setting('finance.owner_id', true), '')::uuid"
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY owner_only ON {table} "
            f"USING (owner_id = {owner}) WITH CHECK (owner_id = {owner})"
        )
    _allow("export", "disconnect", "delete", "add_passkey")


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_table(table)
    op.execute("DELETE FROM confirmations WHERE action = 'add_passkey'")
    _allow("export", "disconnect", "delete")
