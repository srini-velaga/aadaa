"""Next month's estimate and what was saved last month. See ADR 0045."""

from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter
from financial_core.accounts import Money
from financial_core.alerts import NEEDED_MONTHS
from financial_core.breakdown import Interval
from financial_core.looking_ahead import (
    Expected,
    LookingAhead,
    Saved,
    looking_ahead,
)
from pydantic import BaseModel, Field

from database.balances import accounts_on
from database.ledger import load_ledger
from database.recurring import dropped_payments, heard_until
from database.sync import load_ledger_and_gaps

from .accounts import Access, today
from .demo import DemoAccess
from .overview import _percent, _text
from .transactions import SIGN_IN

router = APIRouter(prefix="/v1", responses={503: {"description": "Unavailable"}})
Month = Annotated[str, Field(description="YYYY-MM, as the cash flow breakdown has it.")]


class ExpectedCosts(BaseModel):
    total: str = Field(description="Both parts together. It is in no other total.")
    recurring: str = Field(
        description="The recurring payments that are due in that month."
    )
    other: str = Field(
        description=(
            "A usual month of everything else: the middle one of the last six full "
            "months, or of at least three."
        )
    )


class SavedMonth(BaseModel):
    month: Month
    income: str
    spending: str
    saved: str | None = Field(
        description="Income minus spending. Null when the month cost more."
    )
    overspent: str | None = Field(
        description="How much more the month cost than it brought in. Null otherwise."
    )
    percent: str | None = Field(
        description=(
            "Of the income that was saved, rounded to two decimals, so 12.5% is 12.50. "
            "Null without income, and when nothing was saved."
        )
    )
    moved: str | None = Field(
        description=(
            "What went from cash to savings and investments, less what came back. "
            "Below zero when more came back. Null when nothing was saved."
        )
    )
    in_cash: str | None = Field(
        description=(
            "The rest, so both add up to what was saved. Below zero when more was "
            "moved than saved. Null when nothing was saved."
        )
    )
    partial: bool = Field(
        description="An account may be missing, as in the cash flow of this month."
    )


class Ahead(BaseModel):
    as_of: datetime = Field(description="When these were worked out.")
    currency: Literal["USD"] = "USD"
    next_month: Month
    expected: ExpectedCosts | None = Field(
        description="Null until there are enough full months."
    )
    full_months: int = Field(
        description="How many the estimate uses, or how many there are so far."
    )
    needed_months: int = Field(description="How many it takes.")
    ready_in: Month | None = Field(
        description=(
            "The month in which there will be enough. Null when there are, and when "
            "nothing was spent yet."
        )
    )
    saved: SavedMonth | None = Field(
        description=(
            "In the month before this one. Null when not all of it is known, such as "
            "when an account began in the middle of it."
        )
    )


def _amount(amount: Money) -> str:
    return _text(amount) or ""


def _saved(saved: Saved) -> SavedMonth:
    return SavedMonth(
        month=Interval.MONTH.label(saved.month),
        income=_amount(saved.income),
        spending=_amount(saved.spending),
        saved=_text(saved.amount),
        overspent=_text(saved.overspent),
        percent=_percent(saved.share),
        moved=_text(saved.moved),
        in_cash=_text(saved.in_cash),
        partial=saved.partial,
    )


def _expected(expected: Expected) -> ExpectedCosts:
    return ExpectedCosts(
        total=_amount(expected.total),
        recurring=_amount(expected.recurring),
        other=_amount(expected.other),
    )


def _answer(found: LookingAhead) -> Ahead:
    label = Interval.MONTH.label
    return Ahead(
        as_of=datetime.now(UTC),
        next_month=label(found.next_month),
        expected=_expected(found.expected) if found.expected else None,
        full_months=found.full_months,
        needed_months=NEEDED_MONTHS,
        ready_in=label(found.ready_in) if found.ready_in else None,
        saved=_saved(found.saved) if found.saved else None,
    )


@router.get("/looking-ahead", responses=SIGN_IN)
def own_looking_ahead(access: Access) -> Ahead:
    """Estimate what next month will cost, and tell what was saved last month."""
    conn, owner_id = access
    # Asked before the ledger is read, as for the list of recurring payments.
    heard = heard_until(conn, owner_id)
    ledger, decisions, unsaved = load_ledger_and_gaps(conn, owner_id)
    return _answer(
        looking_ahead(
            owner_id,
            accounts_on(conn, owner_id, today()),
            ledger,
            decisions,
            datetime.now(UTC).date(),
            unsaved,
            last_day=today(),
            heard=heard,
            dropped=dropped_payments(conn, owner_id),
        )
    )


@router.get("/demo/looking-ahead")
def demo_looking_ahead(access: DemoAccess) -> Ahead:
    """The same for the synthetic owner. No sign-in is needed."""
    conn, owner_id = access
    ledger, decisions = load_ledger(conn, owner_id, demo=True)
    accounts = accounts_on(conn, owner_id, today(), demo=True)
    # The sample ends on a fixed day, so that is its today.
    day = max((row.posted_on for row in ledger), default=today())
    return _answer(looking_ahead(owner_id, accounts, ledger, decisions, day))
