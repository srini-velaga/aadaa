"""Categories that the owner always wants for a merchant. See ADR 0030."""

from typing import Annotated, Any, NoReturn
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from financial_core.ledger import SPENDING, Category
from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from database.category_rules import (
    Rule,
    RuleConflict,
    change_rule,
    load_rules,
    preview_rule,
    remove_rule,
    save_rule,
)

from .accounts import NOT_FOUND, Access
from .transactions import SIGN_IN

router = APIRouter(
    prefix="/v1", responses=SIGN_IN | {503: {"description": "Unavailable"}}
)
CONFLICT: dict[int | str, dict[str, Any]] = {
    409: {"description": "Another number of transactions would change now"}
}
OF_TRANSACTION = "/transactions/{transaction_id}/category-rule"


def _spending(value: Category) -> Category:
    if value not in SPENDING:
        raise ValueError("Only a spending category can be used every time")
    return value


Spending = Annotated[
    Category,
    AfterValidator(_spending),
    Field(description="Any category but income, transfer and card_payment."),
]


class CategoryRulePreview(BaseModel):
    merchant: str
    rule_category: Category | None = Field(
        description="What the owner always uses for this merchant now, if anything."
    )
    changes: int = Field(
        description=(
            "How many existing transactions would get another category. Those that the "
            "owner gave a category of their own never change."
        )
    )


class NewCategoryRule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: Spending
    agreed_changes: Annotated[int, Field(strict=True, ge=0)] | None = Field(
        description=(
            "How many existing transactions the owner agreed to change, from the "
            "preview. Null keeps them all as they are, which is only possible while "
            "the merchant has no other rule."
        )
    )


class CategoryRuleItem(BaseModel):
    id: UUID
    merchant: str
    category: Category
    transactions: int = Field(
        description="How many transactions have their category from this rule."
    )


class ChangedCategoryRule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: Spending
    agreed_changes: int = Field(
        strict=True,
        ge=0,
        description="The number of transactions of the rule that the owner has seen.",
    )


def _item(rule: Rule | None, missing: str) -> CategoryRuleItem:
    if rule is None:
        raise HTTPException(404, missing)
    return CategoryRuleItem(**vars(rule))


def _changed_meanwhile() -> NoReturn:
    raise HTTPException(
        409, "Another number of transactions would change now"
    ) from None


@router.get(OF_TRANSACTION, responses=NOT_FOUND)
def preview(
    transaction_id: UUID, category: Annotated[Spending, Query()], access: Access
) -> CategoryRulePreview:
    """Say what would change if this category were always used for the merchant.

    404 also for a transaction without a merchant.
    """
    change = preview_rule(*access, transaction_id, category)
    if change is None:
        raise HTTPException(404, "Transaction not found")
    return CategoryRulePreview(
        merchant=change.merchant,
        rule_category=change.rule_category,
        changes=change.transactions,
    )


@router.put(OF_TRANSACTION, responses=NOT_FOUND | CONFLICT)
def always_use(
    transaction_id: UUID, body: NewCategoryRule, access: Access
) -> CategoryRuleItem:
    """Always use a category for the merchant of this transaction.

    It then also applies to every new transaction with the same merchant name. Letter
    case and extra spaces make no difference. It never changes one that its source calls
    income, a transfer or a card payment. Repeating a save is safe. After a 409, ask for
    the preview again.
    """
    try:
        saved = save_rule(*access, transaction_id, body.category, body.agreed_changes)
    except RuleConflict:
        _changed_meanwhile()
    return _item(saved, "Transaction not found")


@router.get("/category-rules")
def rules(access: Access) -> list[CategoryRuleItem]:
    """List every rule by merchant name."""
    return [_item(rule, "") for rule in load_rules(*access)]


@router.put("/category-rules/{rule_id}", responses=NOT_FOUND | CONFLICT)
def change(
    rule_id: UUID, body: ChangedCategoryRule, access: Access
) -> CategoryRuleItem:
    """Use another category, also for the transactions that have theirs from the rule.

    Repeating it is safe. After a 409, list the rules again.
    """
    try:
        saved = change_rule(*access, rule_id, body.category, body.agreed_changes)
    except RuleConflict:
        _changed_meanwhile()
    return _item(saved, "Rule not found")


@router.delete("/category-rules/{rule_id}", status_code=204, responses=CONFLICT)
def remove(
    rule_id: UUID, agreed_changes: Annotated[int, Query(ge=0)], access: Access
) -> None:
    """Forget a rule. Its transactions return to the category that they had before.

    `agreed_changes` is the number of transactions of the rule that the owner has seen.
    A rule that does not exist gives the same answer, so repeating it is safe. After a
    409, list the rules again.
    """
    try:
        remove_rule(*access, rule_id, agreed_changes)
    except RuleConflict:
        _changed_meanwhile()
