"""Let an owner watch merchants and categories. See ADR 0059."""

import sqlalchemy as sa
from alembic import op

revision = "0036"
down_revision = "0035"

WATCHES, MEMBERS = "watches", "watch_members"
CATEGORIES = (
    "housing",
    "utilities",
    "groceries",
    "dining",
    "transport",
    "shopping",
    "health",
    "entertainment",
    "travel",
    "fees",
    "sent_to_people",
    "cash_and_checks",
    "loan_payments",
    "unlinked_cards",
    "other",
)


def upgrade() -> None:
    op.create_table(
        WATCHES,
        # An older worker does not know these tables, and must still erase an owner.
        sa.Column(
            "owner_id",
            sa.Uuid(),
            sa.ForeignKey("owners.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("target", sa.Numeric()),
        sa.PrimaryKeyConstraint("owner_id", "id"),
        sa.CheckConstraint("char_length(name) BETWEEN 1 AND 40", name="watch_name"),
        sa.CheckConstraint(
            "target > 0 AND target <= 1000000000 AND scale(target) <= 2",
            name="watch_target",
        ),
    )
    known = ", ".join(f"'{category}'" for category in CATEGORIES)
    op.create_table(
        MEMBERS,
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("watch_id", sa.Uuid(), nullable=False),
        sa.Column("merchant", sa.String()),
        sa.Column("category", sa.String()),
        sa.Column("own_category_id", sa.Uuid()),
        sa.PrimaryKeyConstraint("owner_id", "id"),
        sa.ForeignKeyConstraint(
            ["owner_id", "watch_id"],
            [f"{WATCHES}.owner_id", f"{WATCHES}.id"],
            ondelete="CASCADE",
        ),
        # A category that the owner removes leaves every watch.
        sa.ForeignKeyConstraint(
            ["owner_id", "own_category_id"],
            ["own_categories.owner_id", "own_categories.id"],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "owner_id",
            "watch_id",
            "merchant",
            "category",
            "own_category_id",
            name="once_in_a_watch",
            postgresql_nulls_not_distinct=True,
        ),
        sa.CheckConstraint(
            "num_nonnulls(merchant, category, own_category_id) = 1",
            name="one_kind_of_member",
        ),
        sa.CheckConstraint(f"category IN ({known})", name="watched_category"),
    )
    owner = "NULLIF(current_setting('finance.owner_id', true), '')::uuid"
    for table in (WATCHES, MEMBERS):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY owner_only ON {table} "
            f"USING (owner_id = {owner}) WITH CHECK (owner_id = {owner})"
        )


def downgrade() -> None:
    # What someone watches exists nowhere else, so stop while anything is stored. A
    # constraint also sees the rows that row security hides. No member is without one.
    op.create_check_constraint("downgrade_empty", WATCHES, "false")
    op.drop_table(MEMBERS)
    op.drop_table(WATCHES)
