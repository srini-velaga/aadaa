"""Categories that the owner always wants for a keyword. See ADRs 0030 and 0037."""

from datetime import date
from typing import Annotated, Any, NoReturn
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from financial_core.category_rules import MAX_KEYWORD, MIN_KEYWORD
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from database.category_rules import (
    KeywordMissing,
    RuleConflict,
    RuleUse,
    change_rule,
    preview_rule,
    remove_rule,
    rules_in_use,
    save_rule,
)
from database.ledger import UnknownCategory

from .accounts import NOT_FOUND, Access, _storable
from .transactions import SIGN_IN, AnyCategory, CategorizedTransaction, _saved

router = APIRouter(
    prefix="/v1", responses=SIGN_IN | {503: {"description": "Unavailable"}}
)
CONFLICT: dict[int | str, dict[str, Any]] = {
    409: {"description": "Another number of transactions would change now"}
}
OF_TRANSACTION = "/transactions/{transaction_id}/category-rule"
# The count is always complete. A list of thousands would help nobody.
MAX_LISTED = 100
MAX_PARTIES = 3

Keyword = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=MIN_KEYWORD, max_length=MAX_KEYWORD
    ),
    AfterValidator(_storable),
    Field(
        description=(
            "Part of the description of this transaction. Letter case and extra "
            "spaces make no difference, and no sign has a special meaning."
        )
    ),
]


class CategoryRuleQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: AnyCategory
    keyword: Keyword | None = Field(
        None, description="Null asks for one that is suggested from the description."
    )


class CategoryRuleMatch(BaseModel):
    id: UUID
    merchant: str
    amount: str = Field(description="Exact decimal string. Money out is negative.")
    currency: str
    posted_on: date
    changes: bool = Field(
        description=(
            "Whether it would get another category. One does not if the owner gave it "
            "a category of its own, if another rule comes first, or if its original "
            "category is income, transfer or card_payment."
        )
    )


class CategoryRulePreview(BaseModel):
    keyword: str
    rule_category: AnyCategory | None = Field(
        description="What the owner always uses for this keyword now, if anything."
    )
    matches: int = Field(
        description="How many existing transactions contain the keyword."
    )
    changes: int = Field(
        description=(
            "How many of them would get another category, this transaction included."
        )
    )
    transactions: list[CategoryRuleMatch] = Field(
        description=f"The newest {MAX_LISTED} matches, those that change first."
    )
    parties: int = Field(
        description=(
            "How many different people or merchants the matches seem to name, as far "
            "as their words tell. Numbers are ignored."
        )
    )
    examples: list[str] = Field(
        description=f"One description for each of the newest {MAX_PARTIES} of those."
    )


class NewCategoryRule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: AnyCategory
    keyword: Keyword
    agreed_changes: Annotated[int, Field(strict=True, ge=0)] | None = Field(
        description=(
            "How many existing transactions the owner agreed to change, from the "
            "preview. Null keeps all but this one as they are, which is only possible "
            "while the keyword has no rule for another category."
        )
    )


class CategoryRuleItem(BaseModel):
    """A rule for a keyword, or for exactly one merchant name if it is an older one."""

    id: UUID
    merchant: str | None
    keyword: str | None
    category: AnyCategory
    transactions: int = Field(
        description="How many transactions have their category from this rule."
    )


class SavedCategoryRule(CategoryRuleItem):
    transaction: CategorizedTransaction = Field(
        description="The transaction that the owner started from, as it is now."
    )


class ChangedCategoryRule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: AnyCategory = Field(
        description=(
            "A rule for a merchant takes any built-in one but income, transfer and "
            "card_payment."
        )
    )
    agreed_changes: int = Field(
        strict=True,
        ge=0,
        description="The number of transactions of the rule that the owner has seen.",
    )


def _item(use: RuleUse) -> CategoryRuleItem:
    rule = use.rule
    return CategoryRuleItem(
        id=rule.id,
        merchant=rule.written if rule.whole else None,
        keyword=rule.keyword,
        category=rule.shown_category,
        transactions=use.transactions,
    )


def _changed_meanwhile() -> NoReturn:
    raise HTTPException(
        409, "Another number of transactions would change now"
    ) from None


def _refuse(error: ValueError) -> NoReturn:
    raise HTTPException(422, str(error)) from None


@router.post(f"{OF_TRANSACTION}/preview", responses=NOT_FOUND)
def preview(
    transaction_id: UUID, body: CategoryRuleQuestion, access: Access
) -> CategoryRulePreview:
    """Say what would change if this category were always used for the keyword.

    Nothing is saved. It is a POST, because servers keep a record of addresses and the
    keyword must not be in one. 404 also for a transaction without a description.
    """
    try:
        change = preview_rule(*access, transaction_id, body.category, body.keyword)
    except (KeywordMissing, UnknownCategory) as error:
        _refuse(error)
    if change is None:
        raise HTTPException(404, "Transaction not found")
    # Sorting keeps the newest first within each half.
    listed = sorted(change.matches, key=lambda match: match.before == match.after)
    return CategoryRulePreview(
        keyword=change.keyword,
        rule_category=change.rule.shown_category if change.rule else None,
        matches=len(change.matches),
        changes=change.changes,
        transactions=[
            CategoryRuleMatch(
                id=match.id,
                merchant=match.merchant,
                amount=format(match.amount.amount, "f"),
                currency=match.amount.currency,
                posted_on=match.posted_on,
                changes=match.before != match.after,
            )
            for match in listed[:MAX_LISTED]
        ],
        parties=len(change.parties),
        examples=list(change.parties[:MAX_PARTIES]),
    )


@router.put(OF_TRANSACTION, responses=NOT_FOUND | CONFLICT)
def always_use(
    transaction_id: UUID, body: NewCategoryRule, access: Access
) -> SavedCategoryRule:
    """Always use a category for transactions whose description contains the keyword.

    It then also applies to every new one. It never changes one that its source calls
    income, a transfer or a card payment, or that has a category of its own. An older
    rule for exactly this merchant comes first, then the longest keyword. This
    transaction always gets the category, if need be as its own. Repeating a save is
    safe. After a 409, ask for the preview again.
    """
    conn, owner = access
    try:
        saved = save_rule(
            conn,
            owner,
            transaction_id,
            body.category,
            body.keyword,
            body.agreed_changes,
        )
    except (KeywordMissing, UnknownCategory) as error:
        _refuse(error)
    except RuleConflict:
        _changed_meanwhile()
    transaction = _saved(conn, owner, transaction_id, saved is not None)
    assert saved is not None
    return SavedCategoryRule(**dict(_item(saved)), transaction=transaction)


@router.get("/category-rules")
def rules(access: Access) -> list[CategoryRuleItem]:
    """List every rule in alphabetical order."""
    return [_item(use) for use in rules_in_use(*access)]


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
    except ValueError as error:
        _refuse(error)
    if saved is None:
        raise HTTPException(404, "Rule not found")
    return _item(saved)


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
