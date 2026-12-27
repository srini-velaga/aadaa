"""Let a category rule look for a keyword in the description. See ADR 0037."""

import sqlalchemy as sa
from alembic import op

revision = "0023"
down_revision = "0022"

RULES = "category_rules"
KEY = r"NULLIF(btrim(lower(regexp_replace(keyword, '\s+', ' ', 'g'))), '')"
SPENDING = (
    "category IN ('housing', 'utilities', 'groceries', 'dining', 'transport', "
    "'shopping', 'health', 'entertainment', 'travel', 'fees', 'other')"
)


def upgrade() -> None:
    op.add_column(RULES, sa.Column("keyword", sa.String()))
    op.add_column(
        RULES, sa.Column("keyword_key", sa.String(), sa.Computed(KEY, persisted=True))
    )
    op.alter_column(RULES, "merchant", nullable=True)
    op.alter_column(RULES, "merchant_key", nullable=True)
    op.create_unique_constraint(
        "one_rule_per_keyword", RULES, ["owner_id", "keyword_key"]
    )
    op.create_check_constraint(
        "merchant_or_keyword", RULES, "num_nonnulls(merchant_key, keyword_key) = 1"
    )
    op.drop_constraint("rule_sets_spending", RULES, type_="check")
    op.create_check_constraint(
        "rule_sets_category",
        RULES,
        f"{SPENDING} OR keyword_key IS NOT NULL "
        "AND category IN ('income', 'transfer', 'card_payment')",
    )


def downgrade() -> None:
    # The owner's keywords exist nowhere else, so this stops while any are stored. A
    # constraint also sees the rows that row security hides.
    op.alter_column(RULES, "merchant", nullable=False)
    op.alter_column(RULES, "merchant_key", nullable=False)
    op.drop_constraint("rule_sets_category", RULES, type_="check")
    op.create_check_constraint("rule_sets_spending", RULES, SPENDING)
    op.drop_constraint("merchant_or_keyword", RULES, type_="check")
    op.drop_constraint("one_rule_per_keyword", RULES, type_="unique")
    op.drop_column(RULES, "keyword_key")
    op.drop_column(RULES, "keyword")
