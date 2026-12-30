"""What is left of this month's income after its bills and goals. See ADR 0058.

It is a plan that the owner turned on, and no promise that money is safe to spend. No
other figure comes from it.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from financial_core.accounts import Money
from financial_core.cash_ahead import FRESH_BANK, without_paid
from financial_core.cash_flow import INTERNAL, CashFlow
from financial_core.goals import GoalAhead, month_of, reserved
from financial_core.ledger import Transaction, Unsaved
from financial_core.paydays import ExpectedPay, Income, PaydayState, SuggestedPay
from financial_core.recurring import RecurringPayment, due_payments

ZERO = Money(Decimal(0), "USD")


@dataclass(frozen=True)
class Checked:
    """The owner looked over their paydays, bills and goals, and turned the plan on."""

    on: date
    # Without any payday, they expect none.
    no_income: bool = False


@dataclass(frozen=True)
class Bank:
    """A sign-in whose accounts the owner uses."""

    id: UUID
    name: str | None
    # The day on which it last sent something. None if it never did.
    heard: date | None


class Missing(StrEnum):
    """Why nobody can say what is left."""

    PAYDAY = "payday"
    PAY_STOPPED = "pay_stopped"
    BANK_NEWS = "bank_news"


@dataclass(frozen=True)
class MonthlyPlan:
    start: date
    # The last day of the month.
    until: date
    # None while the plan is off.
    checked: Checked | None
    missing: tuple[Missing, ...]

    # Each line with what it adds up, soonest first.
    earned: Money
    earned_rows: tuple[Transaction, ...]
    expected: Money
    pay: tuple[tuple[date, ExpectedPay], ...]
    spent: Money
    spent_rows: tuple[Transaction, ...]
    due: Money
    # One that is late has its expected day, which can be before today.
    bills: tuple[tuple[date, RecurringPayment], ...]
    reserved: Money
    goals: tuple[GoalAhead, ...]

    # What does not count, or not yet.
    late_pay: tuple[ExpectedPay, ...]
    paused_pay: tuple[ExpectedPay, ...]
    # Bills with the day on which each never came. Until this month they counted as due.
    given_up: tuple[tuple[date, RecurringPayment], ...]
    stopped: tuple[ExpectedPay, ...]
    unconfirmed: tuple[SuggestedPay, ...]
    silent: tuple[Bank, ...]
    # Charges only. A bill among them is still due.
    pending: tuple[Transaction, ...]
    # Rows that could be income, spending or a transfer.
    to_review: int
    # Cards whose purchases are missing, and nobody said what their payments are.
    cards_to_review: int
    # A bank listed a transaction of this month that could not be stored.
    incomplete: bool

    @property
    def income(self) -> Money:
        return self.earned + self.expected

    @property
    def remaining(self) -> Money | None:
        """Below zero is over plan. None if it is off or something is missing."""
        if not self.checked or self.missing:
            return None
        return self.income - self.spent - self.due - self.reserved


def month_after(day: date) -> date:
    return month_of(month_of(day) + timedelta(days=31))


def monthly_plan(
    flow: CashFlow,
    transactions: Iterable[Transaction],
    income: Income,
    bills: Iterable[RecurringPayment],
    goals: Sequence[GoalAhead],
    banks: Iterable[Bank],
    today: date,
    *,
    checked: Checked | None,
    gaps: Iterable[Unsaved] = (),
) -> MonthlyPlan:
    """Plan the calendar month of today.

    Pass the cash flow of that whole month, the whole ledger, and the rest as it is
    known today.
    """
    transactions, bills = list(transactions), list(bills)
    start, end = month_of(today), month_after(today)
    pay = sorted(
        ((day, each) for each in income.paydays for day in each.due(end)),
        key=lambda found: (found[0], found[1].id),
    )
    gone = [
        (day, bill)
        for bill in bills
        if not bill.dropped and not (bill.schedule and bill.schedule.stopped_on)
        for day in bill.given_up(today)
        if day + bill.rhythm.late >= start and day < end
    ]
    # One that posted and is no spending, such as a transfer, moves no bill on.
    other = [
        row
        for row in transactions
        if row.amount.currency == "USD"
        and row.amount.amount < 0
        and not row.pending
        and row.id not in income.spent
    ]
    unspent = [row for row in other if row.id not in income.unclear]
    left = list(without_paid([*gone, *due_payments(bills, date.min, end)], unspent))
    # While nobody knows what a payment of this month is, it is not spent yet. So its
    # bill stays due for as long as that takes.
    unclear = [r for r in other if r.id in income.unclear and r.posted_on >= start]
    unpaid = list(without_paid(left, unclear))
    dropped = {
        (day, bill.id)
        for day, bill in unpaid
        if bill.stopped or day + bill.rhythm.late < today
    }
    due = [(day, bill) for day, bill in left if (day, bill.id) not in dropped]
    stopped = tuple(p for p in income.paydays if p.state == PaydayState.STOPPED)
    silent = tuple(b for b in banks if not b.heard or today - b.heard > FRESH_BANK)

    missing = []
    if not income.paydays and not (checked and checked.no_income):
        missing.append(Missing.PAYDAY)
    if stopped:
        missing.append(Missing.PAY_STOPPED)
    if silent:
        missing.append(Missing.BANK_NEWS)

    return MonthlyPlan(
        start=start,
        until=end - timedelta(days=1),
        checked=checked,
        missing=tuple(missing),
        earned=flow.income,
        earned_rows=flow.earned,
        expected=sum((each.expected for _, each in pay), ZERO),
        pay=tuple(pay),
        spent=flow.spending,
        spent_rows=flow.spent,
        due=sum((bill.expected for _, bill in due), ZERO),
        bills=tuple(due),
        reserved=reserved(goals),
        goals=tuple(goal for goal in goals if goal.this_month.amount.amount),
        # Also yesterday's, which is not called late yet.
        late_pay=tuple(p for p in income.paydays if p.late_on and p not in stopped),
        paused_pay=tuple(p for p in income.paydays if p.state == PaydayState.PAUSED),
        given_up=tuple(each for each in left if (each[0], each[1].id) in dropped),
        stopped=stopped,
        unconfirmed=income.suggested,
        silent=silent,
        pending=tuple(
            row
            for row in transactions
            if row.pending
            and row.amount.currency == "USD"
            and row.amount.amount < 0
            and not row.left_out
            and row.category not in INTERNAL
        ),
        to_review=len(flow.unclassified),
        cards_to_review=sum(
            not card.counted and not card.linked for card in flow.unlinked_cards
        ),
        incomplete=any(
            day is None or start <= day < end for gap in gaps for _, day in gap.places
        ),
    )
