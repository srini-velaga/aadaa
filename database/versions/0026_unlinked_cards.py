"""Let an owner count payments to a card that isn't linked. See ADR 0042."""

import sqlalchemy as sa
from alembic import op

revision = "0026"
down_revision = "0025"

RULES = "category_rules"
SPENDING = (
    "'housing', 'utilities', 'groceries', 'dining', 'transport', 'shopping', "
    "'health', 'entertainment', 'travel', 'fees', 'other', 'sent_to_people', "
    "'cash_and_checks', 'loan_payments'"
)
OTHERS = "'income', 'transfer', 'card_payment', 'received_from_people'"
CARDS = "'unlinked_cards'"


def _check(others: str) -> None:
    op.drop_constraint("rule_sets_category", RULES, type_="check")
    op.create_check_constraint(
        "rule_sets_category",
        RULES,
        f"category IN ({SPENDING}) OR keyword_key IS NOT NULL "
        f"AND category IN ({others})",
    )


def upgrade() -> None:
    _check(f"{OTHERS}, {CARDS}")
    # The same words can be a keyword and the name of a card, which never meet.
    op.drop_constraint("one_rule_per_keyword", RULES, type_="unique")
    for name, equals in (("one_rule_per_keyword", "<>"), ("one_answer_per_card", "=")):
        op.create_index(
            name,
            RULES,
            ["owner_id", "keyword_key"],
            unique=True,
            postgresql_where=sa.text(f"category {equals} {CARDS}"),
        )


def downgrade() -> None:
    # Older code cannot read these answers, so this stops while any is stored. A
    # constraint also sees the rows that row security hides.
    _check(OTHERS)
    op.drop_index("one_answer_per_card", RULES)
    op.drop_index("one_rule_per_keyword", RULES)
    op.create_unique_constraint(
        "one_rule_per_keyword", RULES, ["owner_id", "keyword_key"]
    )
