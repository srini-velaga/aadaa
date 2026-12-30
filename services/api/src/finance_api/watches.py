"""Spending that the owner watches. See ADR 0059."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from fastapi.exceptions import RequestValidationError
from financial_core.accounts import Money
from financial_core.breakdown import Interval, PeriodFlow, vendor_key
from financial_core.watches import MAX_MEMBERS, MAX_NAME, Watch, watched
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import Connection

from database.ledger import UnknownCategory
from database.watches import WatchChanged, load_watches, remove_watch, save_watch

from .accounts import NOT_FOUND, Access, _storable
from .breakdown import _own
from .overview import Amount, _text
from .own_categories import _single_spaces
from .storage import check_watches
from .transactions import SIGN_IN, AnyCategory

router = APIRouter(
    prefix="/v1/watches", responses=SIGN_IN | {503: {"description": "Unavailable"}}
)

CHANGED: dict[int | str, dict[str, Any]] = {
    409: {"description": "It is not as the owner saw it"}
}

WatchName = Annotated[
    str,
    AfterValidator(_storable),
    AfterValidator(_single_spaces),
    Field(min_length=1, max_length=MAX_NAME),
]
Merchant = Annotated[
    str,
    AfterValidator(_storable),
    Field(
        min_length=1,
        max_length=500,
        description=(
            "As one of its transactions writes it. Other spellings that the breakdown "
            "takes for the same vendor count too."
        ),
    ),
]


class WatchChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: WatchName
    target: (
        Annotated[
            Decimal,
            Field(gt=0, le=1_000_000_000, decimal_places=2),
            # The database refuses more than two places, also when they are zeros.
            AfterValidator(Decimal.normalize),
        ]
        | None
    ) = Field(None, description="In USD for one month. Null only shows what was spent.")
    merchants: list[Merchant] = Field(default=[], max_length=MAX_MEMBERS)
    categories: list[AnyCategory] = Field(
        default=[],
        max_length=MAX_MEMBERS,
        description="Those that count as spending, also the owner's own.",
    )

    @model_validator(mode="after")
    def _something(self) -> Self:
        if not 1 <= len(self.merchants) + len(self.categories) <= MAX_MEMBERS:
            raise ValueError(f"Watch between 1 and {MAX_MEMBERS} at once")
        return self


class NewWatch(WatchChoice):
    request_id: UUID = Field(
        description="Made up by the caller, and the ID of the watch. Safe to repeat."
    )


class ChangedWatch(WatchChoice):
    version: str = Field(description="Of the watch as the owner saw it.")


class WatchItem(BaseModel):
    id: UUID
    version: str = Field(description="Another one after every change. Send it back.")
    name: str
    target: Amount = Field(description="Null without one.")
    merchants: list[str]
    merchant_keys: list[str] = Field(
        description="One for each merchant, as the vendors of the breakdown have them."
    )
    categories: list[AnyCategory] = Field(
        description=(
            "One of the owner's own that they remove, or that no longer counts as "
            "spending, is gone here too. Without any merchant and category the watch "
            "finds nothing."
        )
    )


class WatchedSpending(WatchItem):
    amount: Amount = Field(
        description=(
            "Refunds lower it, so it can be negative. A transaction counts once, also "
            "when its merchant and its category are both watched. Null when nothing is "
            "known about the month."
        )
    )
    before: Amount = Field(
        description="In the month before. Null when the two cannot be compared."
    )
    change: Amount = Field(description="Positive when more was spent than before.")
    left: Amount = Field(
        description="The target minus the amount, negative when over. Null without one."
    )


class Watches(BaseModel):
    as_of: datetime = Field(description="When these figures were read.")
    currency: Literal["USD"] = "USD"
    period: str | None = Field(
        description="YYYY-MM. Null without any posted transaction and without a query."
    )
    start: date | None = Field(description="Null when the breakdown has no such month.")
    partial: bool = Field(description="True when some transactions may be missing.")
    compared_until: date | None = Field(
        description=(
            "First day that the comparison leaves out. Within the month before while "
            "this one has not ended, so that both have the same days."
        )
    )
    watches: list[WatchedSpending] = Field(
        description=(
            "In alphabetical order. Two can count the same transaction, so don't add "
            "them up."
        )
    )


class MonthQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    period: str | None = Field(
        None,
        pattern="^[0-9]{4}-(0[1-9]|1[0-2])$",
        description="YYYY-MM. The latest month with a transaction when left out.",
    )


def _item(watch: Watch) -> WatchItem:
    return WatchItem(
        id=watch.id,
        version=watch.version,
        name=watch.name,
        target=_text(None if watch.target is None else Money(watch.target, "USD")),
        merchants=list(watch.merchants),
        merchant_keys=[vendor_key(merchant) or "" for merchant in watch.merchants],
        categories=list(watch.categories),
    )


def _spending(watch: Watch, month: PeriodFlow | None) -> WatchedSpending:
    share = watched(month, watch) if month else None
    target = None if watch.target is None else Money(watch.target, "USD")
    return WatchedSpending(
        **dict(_item(watch)),
        amount=_text(share.amount if share else None),
        before=_text(share.before if share else None),
        change=_text(share.change if share else None),
        left=_text(target - share.amount if target and share else None),
    )


@router.get("")
def watches(access: Access, query: Annotated[MonthQuery, Query()]) -> Watches:
    """Read what the owner watches, with what was spent on it in one month.

    It counts what the cash flow breakdown counts, by the same rules.
    """
    found = load_watches(*access)
    # Without any, nothing else is read.
    periods = _own(access, Interval.MONTH) if found else []
    label = query.period or (periods[-1].label if periods else None)
    month = next((period for period in periods if period.label == label), None)
    return Watches(
        as_of=datetime.now(UTC),
        period=label,
        start=month.start if month else None,
        partial=month.partial if month else False,
        compared_until=month.compared_until if month else None,
        watches=[_spending(watch, month) for watch in found],
    )


def _save(
    access: tuple[Connection, UUID],
    watch_id: UUID,
    body: WatchChoice,
    seen: str | None,
) -> WatchItem | None:
    try:
        saved = save_watch(
            *access,
            watch_id,
            body.name,
            body.target,
            body.merchants,
            body.categories,
            seen=seen,
        )
    except WatchChanged as error:
        raise HTTPException(409, str(error)) from None
    except UnknownCategory as error:
        raise HTTPException(422, str(error)) from None
    except ValueError as error:
        problem = {"type": "no_name", "loc": ("body", "merchants"), "msg": str(error)}
        raise RequestValidationError([problem]) from None
    return _item(saved) if saved else None


@router.post("", status_code=201, responses=CHANGED)
def add(body: NewWatch, access: Access) -> WatchItem:
    """Watch one or more merchants or categories. Repeating it is safe.

    After a 409 it was already added, and has changed since or was sent differently.
    """
    added = _save(access, body.request_id, body, None)
    assert added
    check_watches(*access)
    return added


@router.put("/{watch_id}", responses={**NOT_FOUND, **CHANGED})
def change(watch_id: UUID, body: ChangedWatch, access: Access) -> WatchItem:
    """Replace the name, the target and everything in a watch. Repeating it is safe.

    After a 409 nothing was saved, so read the watches again.
    """
    if changed := _save(access, watch_id, body, body.version):
        return changed
    raise HTTPException(404, "Watch not found")


@router.delete("/{watch_id}", status_code=204)
def remove(watch_id: UUID, access: Access) -> None:
    """Stop watching. No transaction changes, and repeating it is safe."""
    remove_watch(*access, watch_id)
