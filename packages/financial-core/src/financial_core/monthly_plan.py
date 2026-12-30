"""What is left of this month's income after its bills and goals. See ADR 0058.

It is a plan that the owner turned on, and no promise that money is safe to spend. No
other figure comes from it.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from financial_core.accounts import Money
from financial_core.cash_ahead import FRESH_BANK, paid_by, unmatched_spending
from financial_core.cash_flow import INTERNAL, CashFlow
from financial_core.goals import GoalAhead, month_of, reserved
from financial_core.ledger import Category, Transaction, Unsaved
from financial_core.paydays import ExpectedPay, Income, PaydayState, SuggestedPay
from financial_core.recurring import RecurringPayment, due_payments
from financial_core.schedules import cost

ZERO = Money(Decimal(0), "USD")
# One that is pending for longer never posts, such as after its bank was disconnected.
PENDING = timedelta(days=30)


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

    # Every bill that it counts, now or in another month.
    covered: tuple[RecurringPayment, ...]

    # What does not count, or not yet.
    # Pay that did not arrive, with each day that has passed.
    late_pay: tuple[tuple[date, ExpectedPay], ...]
    paused_pay: tuple[ExpectedPay, ...]
    # Bills that are not waited for any more, with every day of this month that it is
    # about. They counted as due until this month.
    given_up: tuple[tuple[date, RecurringPayment], ...]
    stopped: tuple[ExpectedPay, ...]
    unconfirmed: tuple[SuggestedPay, ...]
    silent: tuple[Bank, ...]
    # Charges only. A bill among them is still due.
    pending: tuple[Transaction, ...]
    # Rows that could be income, spending or a transfer.
    to_review: int
    # Posted rows that are not in dollars.
    other_currency: int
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


def waiting_payments(
    flow: CashFlow, transactions: Iterable[Transaction], income: Income, today: date
) -> list[Transaction]:
    """What will be spent, but is pending or could still be a transfer."""
    out = [
        row
        for row in transactions
        if row.amount.currency == "USD" and row.amount.amount < 0
    ]
    # What the owner pays to a card that is not linked counts, see ADR 0042.
    paid_cards = {
        row_id
        for card in flow.unlinked_cards
        if card.counted and not card.linked
        for row_id in card.payments
    }
    cards = {row.card for row in out if row.id in paid_cards}

    def will_count(row: Transaction) -> bool:
        if row.left_out or row.posted_on < today - PENDING:
            return False
        card = row.card in cards and row.user_category is None
        return row.category not in INTERNAL or card

    return [
        row
        for row in out
        if (will_count(row) if row.pending else row.id in income.unclear)
    ]


def as_if_spent(
    transactions: Iterable[Transaction], waiting: Iterable[Transaction]
) -> list[Transaction]:
    """The ledger once these have posted and are no transfers."""
    ids = {row.id for row in waiting}

    def spent(row: Transaction) -> Transaction:
        row = replace(row, pending=False)
        # Whether a payment to a card counts is up to the answer for that card.
        if row.card is not None:
            return row
        return replace(
            row,
            user_category=row.known_category or row.category or Category.OTHER,
            user_own_category=row.own_category,
        )

    return [spent(row) if row.id in ids else row for row in transactions]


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
    known today. Pass the bills as they would be with as_if_spent, so that the plan
    stays the same when a payment that waits posts or is answered.
    """
    transactions, bills = list(transactions), list(bills)
    start, end = month_of(today), month_after(today)
    pay = sorted(
        ((day, each) for each in income.paydays for day in each.due(end)),
        key=lambda found: (found[0], found[1].id),
    )
    every = waiting_payments(flow, transactions, income, today)
    waiting = {row.id: row for row in every if row.pending or row.posted_on >= start}
    ids = {row.id for row in every}
    # One that nobody set up and that has only such payments can be a transfer.
    counted = [
        bill
        for bill in bills
        if not bill.dropped
        and (bill.schedule or any(row.id not in ids for row in bill.payments))
    ]

    # A payment that waits is not spent yet, so its bill is due with what it costs.
    due = [
        (row.posted_on, replace(bill, expected=cost(row)))
        for bill in counted
        for row in bill.payments
        if row.id in waiting
    ]
    # They are in the plan with that bill, so they are not named as left out.
    taken = {row.id for bill in counted for row in bill.payments if row.id in waiting}
    # The owner ended the others, so nobody misses them. Those that stopped last month
    # are still news, because they may only have come in a way that was not found.
    news = month_of(start - timedelta(days=1))
    gone = []
    for bill in counted:
        if bill.schedule and bill.schedule.stopped_on:
            continue
        days = [day for day in bill.given_up(today) if day < end]
        since = news if bill.stopped else start
        if any(day + bill.rhythm.late >= since for day in days):
            days += bill.after_all(end)
        gone += [(day, bill) for day in days if day + bill.rhythm.late >= start]

    # A payment that is no spending, such as a transfer, moves no bill on. What is still
    # expected comes first, and then what was given up.
    known = income.spent | ids
    unspent = [
        row
        for row in transactions
        if row.amount.currency == "USD"
        and row.amount.amount < 0
        and row.id not in known
        # The bank forgot it, so it paid nothing.
        and not (row.pending and row.posted_on < today - PENDING)
    ]
    late = unmatched_spending(transactions, bills, known)
    never_came: list[tuple[date, RecurringPayment]] = []
    for expected, group in (
        (True, due_payments(counted, date.min, end)),
        (False, gone),
    ):
        paid = paid_by(group, unspent)
        used = {row.id for row in paid.values()}
        unspent = [row for row in unspent if row.id not in used]
        group = [each for at, each in enumerate(group) if at not in paid]
        paid = paid_by(group, late, spent=True)
        used = {row.id for row in paid.values()}
        late = [row for row in late if row.id not in used]
        for at, (day, bill) in enumerate(group):
            if at not in paid:
                (due if expected else never_came).append((day, bill))
            elif paid[at].id in waiting:
                due.append((day, replace(bill, expected=cost(paid[at]))))
                taken.add(paid[at].id)
    for found in (due, never_came):
        found.sort(key=lambda each: (each[0], each[1].id))
    pending = [row for row in every if row.pending and row.id not in taken]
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
        covered=tuple(
            bill
            for bill in counted
            if not bill.stopped or bill.id in {each.id for _, each in due}
        ),
        reserved=reserved(goals),
        goals=tuple(goal for goal in goals if goal.this_month.amount.amount),
        # Also yesterday's, which is not called late yet.
        late_pay=tuple(
            (day, each)
            for each in income.paydays
            if each not in stopped
            for day in each.late_days
        ),
        paused_pay=tuple(p for p in income.paydays if p.state == PaydayState.PAUSED),
        given_up=tuple(never_came),
        stopped=stopped,
        unconfirmed=income.suggested,
        silent=silent,
        pending=tuple(pending),
        to_review=sum(row_id not in taken for row_id in flow.unclassified),
        other_currency=len(flow.unsupported),
        cards_to_review=sum(
            not card.counted and not card.linked for card in flow.unlinked_cards
        ),
        incomplete=any(
            day is None or start <= day < end for gap in gaps for _, day in gap.places
        ),
    )
