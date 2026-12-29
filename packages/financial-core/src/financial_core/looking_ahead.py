"""What next month will probably cost, and what was saved last month. See ADR 0045.

Both are worked out from the ledger whenever they are read. The estimate never enters
income, spending or net worth.
"""

from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from fractions import Fraction
from uuid import UUID

from financial_core.accounts import (
    Account,
    AccountType,
    Money,
    continued_accounts,
)
from financial_core.alerts import NEEDED_MONTHS, USUAL_MONTHS, usual_month
from financial_core.breakdown import FIRST_DAYS, ZERO, first_days, month_shift
from financial_core.cash_flow import CashFlow, TransferDecision
from financial_core.ledger import Category, Transaction, Unsaved
from financial_core.overview import MonthFlow, monthly_cash_flow
from financial_core.recurring import (
    RecurringPayment,
    due_payments,
    recurring_and_ended,
)
from financial_core.schedules import Schedule

# The full months are looked for among this many. Banks send at most two years.
LOOK_BACK = 24

CASH = frozenset({AccountType.CHECKING, AccountType.CASH})
PUT_ASIDE = frozenset({AccountType.SAVINGS, AccountType.INVESTMENT})
# Plaid's detailed codes, stored with a transaction since ADR 0028. They are the only
# sign of where a transfer went when the other account isn't in aadaa.
_OUTSIDE = frozenset(
    {
        "TRANSFER_OUT_SAVINGS",
        "TRANSFER_OUT_INVESTMENT_AND_RETIREMENT_FUNDS",
        "TRANSFER_IN_SAVINGS",
        "TRANSFER_IN_INVESTMENT_AND_RETIREMENT_FUNDS",
    }
)


@dataclass(frozen=True)
class OtherMonth:
    """What was spent in one full month, apart from the recurring payments."""

    # Its first day.
    month: date
    purchases: tuple[Transaction, ...]
    # Whether the usual month is this one, or halfway between this and another.
    middle: bool

    @property
    def amount(self) -> Money:
        """Below zero when refunds are more than the purchases."""
        return _spent_on(self.purchases)

    @property
    def categories(self) -> tuple[tuple[Category | UUID | None, Money], ...]:
        """Largest first."""
        found: dict[Category | UUID | None, list[Transaction]] = defaultdict(list)
        for row in self.purchases:
            found[row.shown_category].append(row)
        totals = [(category, _spent_on(rows)) for category, rows in found.items()]
        return tuple(sorted(totals, key=lambda t: (-t[1].amount, str(t[0]))))


@dataclass(frozen=True)
class Expected:
    # The recurring payments that are due.
    recurring: Money
    # A usual month of everything else.
    other: Money
    # What makes up the two: each time a payment is due, soonest first, and the months
    # that the usual one comes from, newest first.
    due: tuple[tuple[date, RecurringPayment], ...]
    months: tuple[OtherMonth, ...]

    @property
    def total(self) -> Money:
        return self.recurring + self.other


@dataclass(frozen=True)
class Saved:
    # The first day of the month.
    month: date
    income: Money
    spending: Money
    # What went from cash to savings and investments, less what came back.
    _moved: Money
    # Whether an account has no transactions that show that it covers the month.
    partial: bool

    @property
    def amount(self) -> Money | None:
        """None when the month cost more than it brought in."""
        left = self.income - self.spending
        return None if left.amount < 0 else left

    @property
    def overspent(self) -> Money | None:
        """How much more it cost than it brought in, if it did."""
        return self.spending - self.income if self.amount is None else None

    @property
    def share(self) -> Fraction | None:
        """Of the income, so 1/4 is 25%."""
        if self.amount is None or self.income.amount <= 0:
            return None
        return Fraction(self.amount.amount) / Fraction(self.income.amount)

    @property
    def moved(self) -> Money | None:
        """Below zero when more came back to cash than went."""
        return None if self.amount is None else self._moved

    @property
    def in_cash(self) -> Money | None:
        """Below zero when more was moved than the month had left."""
        return None if self.amount is None else self.amount - self._moved


@dataclass(frozen=True)
class LookingAhead:
    # The first day of the month that the estimate is for.
    next_month: date
    # None until there are enough full months.
    expected: Expected | None
    # How many the estimate uses, or how many there are so far.
    full_months: int
    # The first day of the month in which there will be enough, if there aren't yet.
    # None as well when nothing was ever spent.
    ready_in: date | None
    # The month before this one. None when what is known about it is not all of it.
    saved: Saved | None


def looking_ahead(
    owner_id: UUID,
    accounts: Iterable[Account],
    transactions: Iterable[Transaction],
    decisions: Iterable[TransferDecision],
    today: date,
    unsaved: Iterable[Unsaved] = (),
    *,
    last_day: date | None = None,
    heard: Mapping[UUID, date] | None = None,
    dropped: Collection[UUID] = (),
    schedules: Collection[Schedule] = (),
) -> LookingAhead:
    """Estimate next month, and tell what was saved in the month before this one.

    Takes the same as recurring_payments, and what could not be stored.
    """
    accounts, transactions = list(accounts), list(transactions)
    decisions = list(decisions)
    this_month = today.replace(day=1)
    next_month = month_shift(this_month, 1)
    *earlier, now = monthly_cash_flow(
        owner_id,
        accounts,
        transactions,
        decisions,
        [month_shift(this_month, ago) for ago in range(-LOOK_BACK, 1)],
        today,
        unsaved,
    ).months
    first = first_days(accounts, transactions)

    full = full_months(earlier, now, first)
    expected = ready_in = None
    if len(full) >= NEEDED_MONTHS:
        listed, ended = recurring_and_ended(
            owner_id,
            accounts,
            transactions,
            decisions,
            today,
            last_day=last_day,
            heard=heard,
            dropped=dropped,
            schedules=schedules,
        )
        due = due_payments(listed, next_month, month_shift(next_month, 1))
        # A payment is in one part only. One that ended is in none, because it was not
        # ordinary spending and will not come again.
        apart = {
            row.id
            for payment in (*listed, *ended)
            if not payment.dropped
            for row in payment.payments
        }
        months = _other_months(full, apart)
        expected = Expected(
            recurring=sum((payment.expected for _, payment in due), ZERO),
            other=Money(usual_month(m.amount.amount for m in months), "USD"),
            due=tuple(due),
            months=months,
        )
    else:
        ready_in = enough_months_in(earlier, now, first, len(full))
    return LookingAhead(
        next_month=next_month,
        expected=expected,
        full_months=len(full),
        ready_in=ready_in,
        saved=_saved(accounts, transactions, earlier[-1], now, first),
    )


def _spent_on(rows: Iterable[Transaction]) -> Money:
    # Refunds are inflows, so they lower it.
    return sum((ZERO - row.amount for row in rows), ZERO)


def _other_months(
    full: Sequence[tuple[date, CashFlow]], apart: Collection[UUID]
) -> tuple[OtherMonth, ...]:
    months = [
        OtherMonth(month, tuple(r for r in flow.spent if r.id not in apart), False)
        for month, flow in full
    ]
    # The median is the middle one by size, or halfway between the middle two.
    by_size = sorted(months, key=lambda m: (m.amount.amount, m.month))
    middle = {by_size[i].month for i in ((len(months) - 1) // 2, len(months) // 2)}
    return tuple(replace(m, middle=m.month in middle) for m in months)


def _spent(*months: MonthFlow) -> list[Transaction]:
    return [row for month in months if month.flow for row in month.flow.spent]


def _known(
    month: date, rows: Iterable[Transaction], first: Mapping[UUID, date]
) -> bool:
    """Whether the accounts of these rows began by the first week of the month."""
    return all(first[row.account_id] < month + FIRST_DAYS for row in rows)


def enough_months_in(
    earlier: Sequence[MonthFlow],
    now: MonthFlow,
    first: Mapping[UUID, date],
    full: int,
) -> date | None:
    """The first month that has enough full ones before it. None without spending."""
    if not _spent(*earlier, now):
        return None
    # This month will be one of them, unless an account began too late in it.
    known = _known(now.month, _spent(earlier[-1], now), first)
    begins = now.month if known else month_shift(now.month, 1)
    return month_shift(begins, NEEDED_MONTHS - full)


def full_months(
    earlier: Sequence[MonthFlow], now: MonthFlow, first: Mapping[UUID, date]
) -> list[tuple[date, CashFlow]]:
    """The last six in which all spending is known, the newest first.

    This is the rule of ADR 0043 for everything that was spent. The month before this
    one counts like this one, so that nothing changes on the first of a month.
    """
    spending = [index for index, month in enumerate(earlier) if _spent(month)]
    if not spending:
        return []
    recent = _spent(earlier[-1], now)
    return [
        (month.month, month.flow)
        # Before anything was spent, there is nothing to learn about spending.
        for month in reversed(earlier[spending[0] :])
        if month.flow and _known(month.month, [*recent, *month.flow.spent], first)
    ][:USUAL_MONTHS]


def _saved(
    accounts: Iterable[Account],
    transactions: Iterable[Transaction],
    month: MonthFlow,
    now: MonthFlow,
    first: Mapping[UUID, date],
) -> Saved | None:
    flow = month.flow
    if flow is None:
        return None
    used = [*flow.earned, *_spent(month, now), *(now.flow.earned if now.flow else ())]
    if not _known(month.month, used, first):
        return None
    return Saved(
        month=month.month,
        income=flow.income,
        spending=flow.spending,
        _moved=_moved(accounts, transactions, month.month, flow),
        partial=month.partial,
    )


def _moved(
    accounts: Iterable[Account],
    transactions: Iterable[Transaction],
    month: date,
    flow: CashFlow,
) -> Money:
    """What went from cash to savings and investments, less what came back.

    Each transfer counts on the day it left or reached cash.
    """
    owned = {account.id: account for account in accounts}
    continued = continued_accounts(owned)
    rows = {row.id: row for row in transactions}
    end = month_shift(month, 1)

    def counts(row: Transaction) -> bool:
        return (
            month <= row.posted_on < end
            and row.amount.currency == "USD"
            and kind(row) in CASH
            and not row.left_out
        )

    def kind(row: Transaction) -> AccountType:
        return owned[continued.get(row.account_id, row.account_id)].kind

    moved = ZERO
    for pair in flow.transfers.matched:
        sides = rows[pair.outflow_id], rows[pair.inflow_id]
        for cash, other in (sides, sides[::-1]):
            if counts(cash) and kind(other) in PUT_ASIDE and not other.left_out:
                moved -= cash.amount
    # Those without their other side. The owner's own category for a transfer does not
    # say where the money went, so the bank's still does.
    for row_id in (*flow.one_sided, *flow.not_counted):
        row = rows[row_id]
        if (
            row.category == Category.TRANSFER
            and row.category_detail in _OUTSIDE
            and counts(row)
        ):
            moved -= row.amount
    return moved
