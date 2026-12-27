"""Let an owner choose the categories that our own labels use. See ADR 0040."""

from alembic import op

revision = "0025"
down_revision = "0023"

SPENDING = (
    "'housing', 'utilities', 'groceries', 'dining', 'transport', 'shopping', "
    "'health', 'entertainment', 'travel', 'fees', 'other'"
)
NOT_SPENDING = "'income', 'transfer', 'card_payment'"
SPENDING_LABELS = "'sent_to_people', 'cash_and_checks', 'loan_payments'"
OTHER_LABELS = "'received_from_people'"


def _check(spending: str, others: str) -> None:
    op.drop_constraint("override_category", "category_overrides", type_="check")
    op.create_check_constraint(
        "override_category", "category_overrides", f"category IN ({spending}, {others})"
    )
    op.drop_constraint("rule_sets_category", "category_rules", type_="check")
    op.create_check_constraint(
        "rule_sets_category",
        "category_rules",
        f"category IN ({spending}) OR keyword_key IS NOT NULL "
        f"AND category IN ({others})",
    )


def upgrade() -> None:
    _check(f"{SPENDING}, {SPENDING_LABELS}", f"{NOT_SPENDING}, {OTHER_LABELS}")


def downgrade() -> None:
    # Older code cannot read the new categories, so this stops while any is stored. A
    # constraint also sees the rows that row security hides.
    _check(SPENDING, NOT_SPENDING)
