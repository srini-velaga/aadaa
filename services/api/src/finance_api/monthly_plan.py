"""What is left of this month after bills and goals, once it is on. See ADR 0058."""

from collections.abc import Iterable
from dataclasses import replace
from datetime import UTC, date, datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter
from financial_core import monthly_plan as rules
from financial_core.accounts import Money
from financial_core.cash_ahead import PlanState
from financial_core.cash_flow import cash_flow
from financial_core.goals import GoalState, month_of
from financial_core.ledger import Transaction
from financial_core.monthly_plan import Checked, Missing, month_after
from financial_core.paydays import PaydayState
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection

from database.ledger import lock_ledger
from database.linking import possible_copies
from database.monthly_plan import banks_in_use, load_plan, remove_plan, save_plan

from .accounts import Access
from .cash_ahead import LatePay, known_today, project
from .goals import _today, goals_ahead
from .overview import DataWarning, _possible_copies
from .recurring import _amount, _row
from .transactions import SIGN_IN, LedgerRow

router = APIRouter(
    prefix="/v1/monthly-plan",
    responses=SIGN_IN | {503: {"description": "Unavailable"}},
)


class PlanChoice(BaseModel):
    """The owner looked over their paydays, bills and goals, and they are complete."""

    model_config = ConfigDict(extra="forbid")
    no_income: bool = Field(
        description="No regular income is expected. It counts while there is no payday."
    )


class ExpectedThisMonth(BaseModel):
    id: UUID = Field(description="Of the payday or the recurring payment.")
    name: str
    due_on: date
    amount: str = Field(description="Always above zero.")
    about: bool = Field(description="The amount is about what it will be.")
    late: bool = Field(description="Its day has passed.")


class IncomeLine(BaseModel):
    amount: str = Field(description="Both parts. It stays when expected pay arrives.")
    posted: str
    transactions: list[LedgerRow]
    expected: str
    paydays: list[ExpectedThisMonth] = Field(
        description="Confirmed paydays still to come this month."
    )


class SpentLine(BaseModel):
    amount: str = Field(description="Purchases less refunds, as in the cash flow.")
    transactions: list[LedgerRow]


class BillsLine(BaseModel):
    amount: str
    bills: list[ExpectedThisMonth] = Field(
        description="From any account or card, until the end of the month."
    )


class ReservedGoal(BaseModel):
    id: UUID
    name: str
    amount: str = Field(description="All of this month's, already added or not.")
    added: str


class SavingsLine(BaseModel):
    amount: str
    goals: list[ReservedGoal]


class SilentBank(BaseModel):
    id: UUID = Field(description="Of the bank connection.")
    name: str | None
    heard_on: date | None = Field(description="Null if it never sent anything.")


class Shortfall(BaseModel):
    account_id: UUID
    below_zero_on: date
    recovers_on: date | None
    below_again_on: date | None


class MissedBill(BaseModel):
    id: UUID
    name: str
    due_on: date
    amount: str
    closed: bool = Field(
        description=(
            "Whether its account was closed, so that it can't come from there any more."
        )
    )


class PlannedThisMonth(BaseModel):
    id: UUID
    due_on: date
    amount: str


class PlanCovers(BaseModel):
    """What the owner looks over before they turn it on."""

    paydays: list[str]
    bills: list[str]
    goals: list[str] = Field(description="Those with an amount for this month.")
    paused_goals: list[str]
    idle_goals: list[str] = Field(
        description=(
            "Nothing is reserved for them. They start later, their date has passed, or "
            "they have neither a date nor a monthly amount."
        )
    )


class MonthlyPlan(BaseModel):
    as_of: datetime = Field(description="When this was worked out.")
    month: date = Field(description="The first day of this month.")
    until: date
    currency: Literal["USD"] = "USD"
    checked_on: date | None = Field(
        description="When the owner turned it on or checked it. Null while it is off."
    )
    no_income: bool
    remaining: str | None = Field(
        description=(
            "Income less what is spent, still due and reserved. Below zero it is over "
            "plan. Null while it is off or something is missing. It is no promise that "
            "money is safe to spend."
        )
    )
    missing: list[Missing] = Field(
        description=(
            "Why there is no amount: no payday is confirmed, one has stopped, or a "
            "bank had no news for more than 2 days."
        )
    )
    income: IncomeLine
    spent: SpentLine
    bills_due: BillsLine
    savings: SavingsLine
    late_pay: list[LatePay] = Field(
        description="Each day that passed without it. It does not count until it posts."
    )
    stopped_pay: list[str]
    paused_pay: list[str] = Field(description="Nothing is expected until they go on.")
    missed_bills: list[MissedBill] = Field(
        description=(
            "Every day of this month on which one is not due any more, soonest first. "
            "It did not come, or its account was closed. The day can be ahead."
        )
    )
    unconfirmed_pay: list[str] = Field(
        description="Who seems to pay regularly. It does not count until confirmed."
    )
    silent_banks: list[SilentBank]
    pending: list[LedgerRow] = Field(
        description="Charges that count as spent once they post."
    )
    to_review: int = Field(
        description="Transactions of this month that count only after an answer."
    )
    cards_to_review: int = Field(
        description="Cards that are paid here, but whose purchases are missing."
    )
    other_currency: int = Field(
        description="Transactions of this month that are not in dollars."
    )
    planned: list[PlannedThisMonth] = Field(
        description=(
            "Payments to someone else that the owner planned for this month. Each "
            "counts as spent once it posts."
        )
    )
    warnings: list[DataWarning] = Field(
        description=(
            "Accounts that count nowhere until the owner says whether they are a copy "
            "of one that is already here."
        )
    )
    incomplete: bool = Field(
        description="A bank sent something for this month that could not be stored."
    )
    shortfalls: list[Shortfall] = Field(
        description=(
            "Each cash account that falls below zero in its next 30 days, whatever is "
            "left in the plan."
        )
    )
    covers: PlanCovers


def _newest(rows: Iterable[Transaction]) -> list[LedgerRow]:
    return [
        _row(row)
        for row in sorted(rows, key=lambda r: (r.posted_on, r.id), reverse=True)
    ]


def _item(
    record_id: UUID,
    name: str | None,
    day: date,
    amount: Money,
    about: bool,
    today: date,
) -> ExpectedThisMonth:
    return ExpectedThisMonth(
        id=record_id,
        name=name or "",
        due_on=day,
        amount=_amount(amount),
        about=about,
        late=day < today,
    )


def _answer(conn: Connection, owner_id: UUID) -> MonthlyPlan:
    # Asked before the ledger is read, so that no bank seems to have sent more than it
    # did.
    banks = banks_in_use(conn, owner_id)
    known = known_today(conn, owner_id)
    copies = possible_copies(conn, owner_id)
    found = known.income
    ledger, day = found.ledger, found.ledger.day
    goals = goals_ahead(conn, owner_id)
    checked = load_plan(conn, owner_id)
    flow = cash_flow(
        owner_id,
        ledger.accounts,
        ledger.ledger,
        ledger.decisions,
        start=month_of(day),
        end=month_after(day),
    )
    waiting = rules.waiting_payments(flow, ledger.ledger, found.current, day)
    # Worked out again only if it can differ.
    settled = ledger
    if waiting:
        rows = rules.as_if_spent(ledger.ledger, waiting)
        settled = replace(ledger, ledger=rows)
    plan = rules.monthly_plan(
        flow,
        ledger.ledger,
        found.current,
        settled.current,
        goals,
        banks,
        day,
        checked=checked,
        # What waits for the answer about a copy could be read.
        gaps=[
            gap
            for gap in known.gaps
            if not copies or all(account for account, _ in gap.places)
        ],
    )
    ahead = project(conn, owner_id, known)
    return MonthlyPlan(
        as_of=datetime.now(UTC),
        month=plan.start,
        until=plan.until,
        checked_on=checked.on if checked else None,
        no_income=bool(checked and checked.no_income),
        remaining=_amount(plan.remaining) if plan.remaining else None,
        missing=list(plan.missing),
        income=IncomeLine(
            amount=_amount(plan.income),
            posted=_amount(plan.earned),
            transactions=_newest(plan.earned_rows),
            expected=_amount(plan.expected),
            paydays=[
                _item(pay.id, pay.name, due, pay.expected, pay.payday.varies, day)
                for due, pay in plan.pay
            ],
        ),
        spent=SpentLine(
            amount=_amount(plan.spent), transactions=_newest(plan.spent_rows)
        ),
        bills_due=BillsLine(
            amount=_amount(plan.due),
            bills=[
                _item(bill.id, bill.name, due, bill.expected, bill.varies, day)
                for due, bill in plan.bills
            ],
        ),
        savings=SavingsLine(
            amount=_amount(plan.reserved),
            goals=[
                ReservedGoal(
                    id=each.goal.id,
                    name=each.goal.name,
                    amount=_amount(each.this_month.amount),
                    added=_amount(each.this_month.added),
                )
                for each in plan.goals
            ],
        ),
        late_pay=[
            LatePay(
                id=pay.id,
                name=pay.name or "",
                late_on=late,
                amount=_amount(pay.expected),
            )
            for late, pay in plan.late_pay
        ],
        stopped_pay=[pay.name or "" for pay in plan.stopped],
        paused_pay=[pay.name or "" for pay in plan.paused_pay],
        missed_bills=[
            MissedBill(
                id=bill.id,
                name=bill.name or "",
                due_on=missed,
                amount=_amount(bill.expected),
                closed=bill.closed,
            )
            for missed, bill in plan.given_up
        ],
        unconfirmed_pay=[pay.name or "" for pay in plan.unconfirmed],
        silent_banks=[
            SilentBank(id=bank.id, name=bank.name, heard_on=bank.heard)
            for bank in plan.silent
        ],
        pending=_newest(plan.pending),
        to_review=plan.to_review,
        cards_to_review=plan.cards_to_review,
        other_currency=plan.other_currency,
        planned=[
            PlannedThisMonth(
                id=planned.id, due_on=planned.due_on, amount=_amount(planned.amount)
            )
            for planned, state in ahead.planned
            # Others are transfers, have posted, or are among the pending charges.
            if planned.to_account is None
            and planned.due_on <= plan.until
            and state in (PlanState.UPCOMING, PlanState.LATE)
        ],
        warnings=_possible_copies(copies),
        incomplete=plan.incomplete,
        shortfalls=[
            Shortfall(
                account_id=account.account_id,
                below_zero_on=account.below_zero.day,
                recovers_on=account.recovers.day if account.recovers else None,
                below_again_on=(
                    account.below_again.day if account.below_again else None
                ),
            )
            for account in ahead.accounts
            if account.below_zero
        ],
        covers=PlanCovers(
            paydays=[
                pay.name or ""
                for pay in found.current.paydays
                if pay.state not in (PaydayState.STOPPED, PaydayState.PAUSED)
            ],
            bills=[bill.name or "" for bill in plan.covered],
            goals=[g.goal.name for g in plan.goals],
            paused_goals=[
                g.goal.name
                for g in goals
                if g.state == GoalState.PAUSED and g not in plan.goals
            ],
            idle_goals=[
                g.goal.name
                for g in goals
                if g.state in (GoalState.ACTIVE, GoalState.OVERDUE)
                and g not in plan.goals
            ],
        ),
    )


@router.get("")
def monthly_plan(access: Access) -> MonthlyPlan:
    """The plan of this calendar month. No other figure counts it.

    While it is off, it has the lines to look over and no amount.
    """
    return _answer(*access)


@router.put("")
def set_monthly_plan(body: PlanChoice, access: Access) -> MonthlyPlan:
    """Turn it on, or say again that paydays, bills and goals are complete.

    Repeating it is safe.
    """
    conn, owner_id = access
    lock_ledger(conn, owner_id)
    save_plan(conn, owner_id, Checked(_today(), body.no_income))
    return _answer(conn, owner_id)


@router.delete("")
def delete_monthly_plan(access: Access) -> MonthlyPlan:
    """Turn it off. Paydays, bills, goals and transactions stay."""
    conn, owner_id = access
    lock_ledger(conn, owner_id)
    remove_plan(conn, owner_id)
    return _answer(conn, owner_id)
