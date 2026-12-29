"""This month's spending beside the usual pace. See ADR 0051."""

from datetime import UTC, date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter
from financial_core.alerts import NEEDED_MONTHS
from financial_core.breakdown import Interval
from financial_core.pace import SpendingPace, spending_pace
from pydantic import BaseModel, Field

from database.balances import accounts_on
from database.ledger import load_ledger
from database.recurring import heard_until
from database.sync import load_ledger_and_gaps

from .accounts import Access, today
from .demo import DemoAccess
from .overview import Amount, _text
from .transactions import SIGN_IN

router = APIRouter(prefix="/v1", responses={503: {"description": "Unavailable"}})
Month = Annotated[str, Field(description="YYYY-MM, as the cash flow breakdown has it.")]


class PaceDay(BaseModel):
    day: date
    difference: Amount = Field(description="Positive when more was spent than usual.")
    spent: Amount = Field(
        description=(
            "From the first of the month until the end of this day. Null after the "
            "last day that is known. Negative when refunds are more."
        )
    )
    usual: Amount = Field(
        description=(
            "The middle one of what the full months before had spent by this day. The "
            "last day of the month stands for the end of those months. Null until "
            "there are enough, and when no day of this month is known."
        )
    )


class PaceMonth(BaseModel):
    month: Month
    by_now: str = Field(description="Spent by the same day.")
    total: str = Field(description="Spent in the whole month.")


class Pace(BaseModel):
    as_of: datetime = Field(description="When these were worked out.")
    currency: Literal["USD"] = "USD"
    month: Month
    through: date | None = Field(
        description=(
            "The last day on which every account that is spent from is known. Null "
            "when that was before this month, and when nothing was spent."
        )
    )
    days: list[PaceDay] = Field(description="Every day of the month.")
    months: list[PaceMonth] = Field(
        description="The full months that the usual pace comes from, newest first."
    )
    full_months: int = Field(
        description="How many the usual pace uses, or how many there are so far."
    )
    needed_months: int = Field(description="How many it takes.")
    ready_in: Month | None = Field(
        description=(
            "The month in which there will be enough. Null when there are, and when "
            "nothing was spent yet."
        )
    )
    held_back_by: list[UUID] = Field(
        description=(
            "The accounts that are known until that day only. When it is null, those "
            "that nothing is known about in this month."
        )
    )
    partial: bool = Field(
        description=(
            "Whether a bank transaction that could not be saved may be missing from "
            "this month or the months behind the usual pace."
        )
    )


def _answer(found: SpendingPace) -> Pace:
    label = Interval.MONTH.label
    return Pace(
        as_of=datetime.now(UTC),
        month=label(found.month),
        through=found.through,
        days=[
            PaceDay(
                day=each.day,
                spent=_text(each.spent),
                usual=_text(each.usual),
                difference=_text(each.difference),
            )
            for each in found.days
        ],
        months=[
            PaceMonth(
                month=label(each.month),
                by_now=_text(each.by_now) or "",
                total=_text(each.total) or "",
            )
            for each in found.months
        ],
        full_months=found.full_months,
        needed_months=NEEDED_MONTHS,
        ready_in=label(found.ready_in) if found.ready_in else None,
        held_back_by=list(found.held_back_by),
        partial=found.partial,
    )


@router.get("/cash-flow/pace", responses=SIGN_IN)
def cash_flow_pace(access: Access) -> Pace:
    """Compare what was spent so far this month with the usual pace."""
    # Asked before the ledger is read, so that no day counts as known too early.
    heard = heard_until(*access)
    ledger, decisions, unsaved = load_ledger_and_gaps(*access)
    accounts = accounts_on(*access, today())
    day = datetime.now(UTC).date()
    return _answer(
        spending_pace(access[1], accounts, ledger, decisions, day, unsaved, heard=heard)
    )


@router.get("/demo/cash-flow/pace")
def demo_cash_flow_pace(access: DemoAccess) -> Pace:
    """The same for the synthetic owner. No sign-in is needed."""
    ledger, decisions = load_ledger(*access, demo=True)
    accounts = accounts_on(*access, today(), demo=True)
    # The sample ends on a fixed day for all of its accounts, so that is its today.
    day = max((row.posted_on for row in ledger), default=today())
    heard = {account.id: day for account in accounts}
    return _answer(
        spending_pace(access[1], accounts, ledger, decisions, day, heard=heard)
    )
