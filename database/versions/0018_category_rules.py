"""Remember the category that an owner always wants for a merchant. See ADR 0030."""

import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"

RULES = "category_rules"
KEY = r"NULLIF(btrim(lower(regexp_replace(merchant, '\s+', ' ', 'g'))), '')"


def upgrade() -> None:
    # The database derives it, so that a rule and a transaction always agree on it.
    op.add_column(
        "transactions",
        sa.Column("merchant_key", sa.String(), sa.Computed(KEY, persisted=True)),
    )
    # Older rows get the time of this migration, which is before every rule.
    known_since = sa.Column(
        "known_since",
        sa.DateTime(timezone=True),
        server_default=sa.func.now(),
        nullable=False,
    )
    op.add_column("transactions", known_since)
    op.alter_column(
        "transactions", "known_since", server_default=sa.func.clock_timestamp()
    )
    op.create_table(
        RULES,
        # An older worker does not know this table, and must still erase an owner.
        sa.Column(
            "owner_id",
            sa.Uuid(),
            sa.ForeignKey("owners.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("merchant", sa.String(), nullable=False),
        sa.Column(
            "merchant_key",
            sa.String(),
            sa.Computed(KEY, persisted=True),
            nullable=False,
        ),
        sa.Column("category", sa.String(), nullable=False),
        sa.Column("only_after", sa.DateTime(timezone=True)),
        sa.PrimaryKeyConstraint("owner_id", "id"),
        sa.UniqueConstraint("owner_id", "merchant_key", name="one_rule_per_merchant"),
        sa.CheckConstraint(
            "category IN ('housing', 'utilities', 'groceries', 'dining', 'transport', "
            "'shopping', 'health', 'entertainment', 'travel', 'fees', 'other')",
            name="rule_sets_spending",
        ),
    )
    owner = "NULLIF(current_setting('finance.owner_id', true), '')::uuid"
    op.execute(f"ALTER TABLE {RULES} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {RULES} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY owner_only ON {RULES} "
        f"USING (owner_id = {owner}) WITH CHECK (owner_id = {owner})"
    )


def downgrade() -> None:
    # The owner's rules exist nowhere else, so stop while any are stored. A constraint
    # also sees the rows that row security hides.
    op.create_check_constraint("downgrade_empty", RULES, "false")
    op.drop_table(RULES)
    op.drop_column("transactions", "known_since")
    op.drop_column("transactions", "merchant_key")
