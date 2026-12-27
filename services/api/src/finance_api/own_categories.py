"""Categories that the owner adds to the built-in ones. See ADR 0039."""

from typing import Annotated, Any, NoReturn
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from fastapi.exceptions import RequestValidationError
from financial_core.own_categories import MAX_NAME, CountsAs, OwnCategory
from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from database.category_rules import RuleConflict
from database.own_categories import (
    CategoryUse,
    NameTaken,
    add_category,
    categories_in_use,
    change_category,
    own_categories,
    remove_category,
)

from .accounts import NOT_FOUND, Access, _storable
from .category_rules import CONFLICT, _changed_meanwhile
from .storage import check_categories
from .transactions import SIGN_IN

router = APIRouter(
    prefix="/v1/categories", responses=SIGN_IN | {503: {"description": "Unavailable"}}
)


def _single_spaces(value: str) -> str:
    return " ".join(value.split())


CategoryName = Annotated[
    str,
    AfterValidator(_storable),
    AfterValidator(_single_spaces),
    Field(
        min_length=1,
        max_length=MAX_NAME,
        description=(
            "Unique among the owner's own categories and the built-in ones. Letter "
            "case and extra spaces make no difference."
        ),
    ),
]
Effect = Annotated[
    CountsAs,
    Field(
        description=(
            "Spending is money out, and money in lowers it. Income does not lower "
            "spending. What is not counted is neither, like a transfer."
        )
    ),
]


class NewOwnCategory(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: CategoryName
    counts_as: Effect


class OwnCategoryItem(BaseModel):
    id: UUID = Field(description="Use it wherever a category is asked for.")
    name: str
    counts_as: Effect


class OwnCategoryUse(OwnCategoryItem):
    transactions: int = Field(description="How many transactions are in it.")
    rules: int = Field(description="How many of the owner's rules set it.")


class ChangedOwnCategory(NewOwnCategory):
    agreed_changes: Annotated[int, Field(strict=True, ge=0)] | None = Field(
        None,
        description=(
            "The number of transactions in it that the owner has seen. Only needed to "
            "change how it counts."
        ),
    )


def _item(category: OwnCategory) -> OwnCategoryItem:
    return OwnCategoryItem(
        id=category.id, name=category.name, counts_as=category.counts_as
    )


def _use(use: CategoryUse) -> OwnCategoryUse:
    return OwnCategoryUse(
        **dict(_item(use.category)), transactions=use.transactions, rules=use.rules
    )


def _taken(error: NameTaken) -> NoReturn:
    problem: dict[str, Any] = {
        "type": "name_taken",
        "loc": ("body", "name"),
        "msg": str(error),
    }
    raise RequestValidationError([problem]) from None


@router.get("")
def categories(access: Access) -> list[OwnCategoryItem]:
    """List the owner's own categories in alphabetical order, without built-in ones."""
    return [_item(category) for category in own_categories(*access)]


@router.get("/use")
def use(access: Access) -> list[OwnCategoryUse]:
    """The same list, with what changes if one is removed."""
    return [_use(found) for found in categories_in_use(*access)]


@router.post("", status_code=201)
def add(body: NewOwnCategory, access: Access) -> OwnCategoryItem:
    """Add a category. A name that is taken is a 422 with the type name_taken."""
    try:
        added = add_category(*access, body.name, body.counts_as)
    except NameTaken as error:
        _taken(error)
    check_categories(*access)
    return _item(added)


@router.put("/{category_id}", responses=NOT_FOUND | CONFLICT)
def change(
    category_id: UUID, body: ChangedOwnCategory, access: Access
) -> OwnCategoryUse:
    """Rename a category, or change how it and its transactions count.

    Repeating it is safe. After a 409, read how it is used again.
    """
    try:
        changed = change_category(
            *access, category_id, body.name, body.counts_as, body.agreed_changes
        )
    except NameTaken as error:
        _taken(error)
    except RuleConflict:
        _changed_meanwhile()
    if changed is None:
        raise HTTPException(404, "Category not found")
    return _use(changed)


@router.delete("/{category_id}", status_code=204, responses=CONFLICT)
def remove(
    category_id: UUID, agreed_changes: Annotated[int, Query(ge=0)], access: Access
) -> None:
    """Remove a category, the choices of it and the rules that set it.

    Its transactions return to the category that they would have without those.
    `agreed_changes` is the number of transactions in it that the owner has seen. One
    that does not exist gives the same answer, so repeating it is safe. After a 409,
    read how it is used again.
    """
    try:
        remove_category(*access, category_id, agreed_changes)
    except RuleConflict:
        _changed_meanwhile()
