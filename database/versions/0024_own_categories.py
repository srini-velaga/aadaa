"""Let an owner add their own categories. See ADR 0039."""

import sqlalchemy as sa
from alembic import op

revision = "0024"
down_revision = "0023"

OWN = "own_categories"
# Each table that refers to one, with the name of its reference.
REFERENCES = {
    "category_overrides": "override_own_category",
    "category_rules": "rule_own_category",
}
KEY = r"NULLIF(btrim(lower(regexp_replace(name, '\s+', ' ', 'g'))), '')"


def upgrade() -> None:
    op.create_table(
        OWN,
        # An older worker does not know this table, and must still erase an owner.
        sa.Column(
            "owner_id",
            sa.Uuid(),
            sa.ForeignKey("owners.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column(
            "name_key", sa.String(), sa.Computed(KEY, persisted=True), nullable=False
        ),
        sa.Column("counts_as", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("owner_id", "id"),
        sa.UniqueConstraint("owner_id", "name_key", name="one_category_per_name"),
        sa.UniqueConstraint("owner_id", "id", "counts_as", name="own_category_counts"),
        sa.CheckConstraint("char_length(name) <= 40", name="own_category_name"),
        sa.CheckConstraint(
            "counts_as IN ('other', 'income', 'transfer')", name="own_category_effect"
        ),
    )
    owner = "NULLIF(current_setting('finance.owner_id', true), '')::uuid"
    op.execute(f"ALTER TABLE {OWN} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {OWN} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY owner_only ON {OWN} "
        f"USING (owner_id = {owner}) WITH CHECK (owner_id = {owner})"
    )
    for table, reference in REFERENCES.items():
        op.add_column(table, sa.Column("own_category_id", sa.Uuid()))
        # With what it counts as, so that the two can never disagree.
        op.create_foreign_key(
            reference,
            table,
            OWN,
            ["owner_id", "own_category_id", "category"],
            ["owner_id", "id", "counts_as"],
            onupdate="CASCADE",
            ondelete="CASCADE",
        )
    op.create_check_constraint(
        "own_category_needs_keyword",
        "category_rules",
        "own_category_id IS NULL OR keyword_key IS NOT NULL",
    )


def downgrade() -> None:
    # The owner's categories exist nowhere else, so stop while any are stored. A
    # constraint also sees the rows that row security hides.
    op.create_check_constraint("downgrade_empty", OWN, "false")
    op.drop_constraint("own_category_needs_keyword", "category_rules", type_="check")
    for table, reference in REFERENCES.items():
        op.drop_constraint(reference, table, type_="foreignkey")
        op.drop_column(table, "own_category_id")
    op.drop_table(OWN)
