"""Next month's estimate and what was saved last month. See ADR 0045."""

from datetime import UTC, date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from financial_core.accounts import Money
from financial_core.alerts import NEEDED_MONTHS
from financial_core.breakdown import Interval
from financial_core.ledger import Category
from financial_core.looking_ahead import (
    Expected,
    LookingAhead,
    OtherMonth,
    Saved,
    looking_ahead,
)
from financial_core.recurring import RecurringPayment
from pydantic import BaseModel, Field
from sqlalchemy import Connection

from database.balances import accounts_on
from database.bill_schedules import load_schedules
from database.ledger import load_ledger
from database.recurring import dropped_payments, heard_until
from database.sync import load_ledger_and_gaps

from .accounts import NOT_FOUND, Access, today
from .demo import DemoAccess
from .overview import Month as MonthPath
from .overview import _percent, _text
from .transactions import SIGN_IN, LedgerRow

router = APIRouter(prefix="/v1", responses={503: {"description": "Unavailable"}})
Month = Annotated[str, Field(description="YYYY-MM, as the cash flow breakdown has it.")]


class DuePayment(BaseModel):
    id: UUID = Field(description="Of the recurring payment, as that list has it.")
    name: str
    category: Category | UUID | None
    due_on: date
    amount: str
    varies: bool = Field(description="The amount is about what it will cost.")


class CategorySpent(BaseModel):
    category: Category | UUID | None = Field(
        description="Null is uncategorized. An ID is one of the owner's own categories."
    )
    amount: str = Field(description="Below zero when refunds are more.")


class HistoryMonth(BaseModel):
    month: Month
    amount: str = Field(
        description=(
            "What was spent apart from the recurring payments. Below zero when "
            "refunds are more."
        )
    )
    middle: bool = Field(
        description="The usual month is this one, or halfway between this and another."
    )
    transactions: int = Field(description="How many make it up, refunds among them.")
    categories: list[CategorySpent] = Field(description="Largest first.")


class MonthPurchases(BaseModel):
    month: Month
    amount: str
    transactions: list[LedgerRow] = Field(description="Newest first.")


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
    due: list[DuePayment] = Field(
        description="Each time one is due, soonest first. They add up to recurring."
    )
    months: list[HistoryMonth] = Field(
        description="The full months that other comes from, newest first."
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


def _due(day: date, payment: RecurringPayment) -> DuePayment:
    return DuePayment(
        id=payment.id,
        name=payment.name or "",
        category=payment.category,
        due_on=day,
        amount=_amount(payment.expected),
        varies=payment.varies,
    )


def _month(month: OtherMonth) -> HistoryMonth:
    return HistoryMonth(
        month=Interval.MONTH.label(month.month),
        amount=_amount(month.amount),
        middle=month.middle,
        transactions=len(month.purchases),
        categories=[
            CategorySpent(category=category, amount=_amount(amount))
            for category, amount in month.categories
        ],
    )


def _expected(expected: Expected) -> ExpectedCosts:
    return ExpectedCosts(
        total=_amount(expected.total),
        recurring=_amount(expected.recurring),
        other=_amount(expected.other),
        due=[_due(day, payment) for day, payment in expected.due],
        months=[_month(month) for month in expected.months],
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


def _own(conn: Connection, owner_id: UUID) -> LookingAhead:
    # Asked before the ledger is read, as for the list of recurring payments.
    heard = heard_until(conn, owner_id)
    ledger, decisions, unsaved = load_ledger_and_gaps(conn, owner_id)
    return looking_ahead(
        owner_id,
        accounts_on(conn, owner_id, today()),
        ledger,
        decisions,
        datetime.now(UTC).date(),
        unsaved,
        last_day=today(),
        heard=heard,
        dropped=dropped_payments(conn, owner_id),
        schedules=load_schedules(conn, owner_id),
    )


def _demo(conn: Connection, owner_id: UUID) -> LookingAhead:
    ledger, decisions = load_ledger(conn, owner_id, demo=True)
    accounts = accounts_on(conn, owner_id, today(), demo=True)
    # The sample ends on a fixed day, so that is its today.
    day = max((row.posted_on for row in ledger), default=today())
    return looking_ahead(owner_id, accounts, ledger, decisions, day)


def _purchases(found: LookingAhead, month: date) -> MonthPurchases:
    months = found.expected.months if found.expected else ()
    for used in months:
        if used.month == month:
            break
    else:
        raise HTTPException(404, "The estimate does not use this month")
    newest = sorted(used.purchases, key=lambda r: (r.posted_on, r.id), reverse=True)
    return MonthPurchases(
        month=Interval.MONTH.label(used.month),
        amount=_amount(used.amount),
        transactions=[
            LedgerRow(
                id=row.id,
                account_id=row.account_id,
                posted_on=row.posted_on,
                merchant=row.merchant,
                amount=_amount(row.amount),
                currency=row.amount.currency,
            )
            for row in newest
        ],
    )


@router.get("/looking-ahead", responses=SIGN_IN)
def own_looking_ahead(access: Access) -> Ahead:
    """Estimate what next month will cost, and tell what was saved last month."""
    return _answer(_own(*access))


@router.get("/looking-ahead/months/{month}", responses=SIGN_IN | NOT_FOUND)
def own_looking_ahead_month(month: MonthPath, access: Access) -> MonthPurchases:
    """The purchases behind one month of the estimate."""
    return _purchases(_own(*access), month)


@router.get("/demo/looking-ahead")
def demo_looking_ahead(access: DemoAccess) -> Ahead:
    """The same for the synthetic owner. No sign-in is needed."""
    return _answer(_demo(*access))


@router.get("/demo/looking-ahead/months/{month}", responses=NOT_FOUND)
def demo_looking_ahead_month(month: MonthPath, access: DemoAccess) -> MonthPurchases:
    """The same for the synthetic owner. No sign-in is needed."""
    return _purchases(_demo(*access), month)
