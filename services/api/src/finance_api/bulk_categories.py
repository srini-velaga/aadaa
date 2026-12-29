"""Give several transactions one category. See ADR 0049."""

from typing import Annotated, Any, Self
from uuid import UUID

from fastapi import APIRouter, HTTPException
from financial_core.bulk_categories import MAX_SELECTED, Outcome
from pydantic import BaseModel, ConfigDict, Field, model_validator

from database.bulk_categories import (
    SelectionChanged,
    preview_categories,
    set_categories,
)
from database.ledger import UnknownCategory, load_ledger

from .accounts import Access
from .transactions import (
    SIGN_IN,
    AnyCategory,
    TransactionItem,
    _ledger,
    _same_size,
)

router = APIRouter(
    prefix="/v1", responses=SIGN_IN | {503: {"description": "Unavailable"}}
)
CONFLICT: dict[int | str, dict[str, Any]] = {
    409: {"description": "One of them is no longer as the owner saw it"}
}


class SelectionQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: AnyCategory
    transaction_ids: list[UUID] = Field(min_length=1, max_length=MAX_SELECTED)


class SelectedTransaction(BaseModel):
    id: UUID
    category: AnyCategory | None = Field(
        description="The one in effect now. Null without one, or when not found."
    )
    outcome: Outcome = Field(
        description=(
            "Only those that say changes would change. Same has the category already. "
            "Transfer and card_payment move money between accounts, or may do so, and "
            "are changed one at a time. Not_found was replaced by a newer version."
        )
    )


class SelectionPreview(BaseModel):
    transactions: list[SelectedTransaction] = Field(
        description="Each one that was asked about, once and in the same order."
    )


class AgreedChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    category: AnyCategory | None = Field(
        description="The one in effect when the owner agreed, from the preview."
    )


class CategoriesChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: AnyCategory
    transactions: Annotated[
        list[AgreedChange], Field(min_length=1, max_length=MAX_SELECTED)
    ]

    @model_validator(mode="after")
    def _once_each(self) -> Self:
        if len({change.id for change in self.transactions}) < len(self.transactions):
            raise ValueError("Name each transaction once")
        return self


class CategorizedTransactions(BaseModel):
    transactions: list[TransactionItem] = Field(
        description=(
            "The chosen ones, and every other one that they can match or part as the "
            "two sides of a transfer."
        )
    )


@router.post("/transactions/categories/preview")
def preview(body: SelectionQuestion, access: Access) -> SelectionPreview:
    """Say which of these would get another category. Nothing is saved."""
    try:
        found = preview_categories(*access, body.transaction_ids, body.category)
    except UnknownCategory as error:
        raise HTTPException(422, str(error)) from None
    return SelectionPreview(
        transactions=[
            SelectedTransaction(id=one.id, category=one.before, outcome=one.outcome)
            for one in found
        ]
    )


@router.put("/transactions/categories", responses=CONFLICT)
def choose_categories(
    body: CategoriesChoice, access: Access
) -> CategorizedTransactions:
    """Save one category as the owner's choice for each of these, or for none.

    It sets no rule, so no other transaction changes. Repeating a save is safe. After a
    409 nothing was saved, so read the transactions and ask for the preview again.
    """
    conn, owner = access
    agreed = {change.id: change.category for change in body.transactions}
    try:
        set_categories(conn, owner, agreed, body.category)
    except UnknownCategory as error:
        raise HTTPException(422, str(error)) from None
    except SelectionChanged:
        raise HTTPException(
            409, "One of them is no longer as the owner saw it"
        ) from None
    ledger = _ledger(conn, owner, *load_ledger(conn, owner))
    return CategorizedTransactions(transactions=_same_size(ledger, *agreed))
