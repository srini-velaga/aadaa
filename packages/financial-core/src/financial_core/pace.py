"""What was spent so far this month, beside the usual pace. See ADR 0051."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from itertools import accumulate
from uuid import UUID

from financial_core.accounts import Account, Money
from financial_core.alerts import NEEDED_MONTHS, usual_month
from financial_core.breakdown import first_days, month_shift
from financial_core.cash_flow import CashFlow, TransferDecision
from financial_core.ledger import Transaction, Unsaved
from financial_core.looking_ahead import LOOK_BACK, enough_months_in, full_months
from financial_core.overview import monthly_cash_flow
from financial_core.recurring import known_until


@dataclass(frozen=True)
class PaceDay:
    """What was spent from the first of the month until the end of this day."""

    day: date
    # None after the last day that is known.
    spent: Money | None
    # None until there are enough full months, and when no day of this month is known.
    usual: Money | None

    @property
    def difference(self) -> Money | None:
        """Above zero when more was spent than usual."""
        if self.spent is None or self.usual is None:
            return None
        return self.spent - self.usual


@dataclass(frozen=True)
class PaceMonth:
    """One of the months that the usual pace comes from."""

    # Its first day.
    month: date
    # Until the same day as this month.
    by_now: Money
    total: Money


@dataclass(frozen=True)
class SpendingPace:
    # The first day of the month.
    month: date
    # The last day on which every account that is spent from is known. None when that
    # was before this month, or when there are no transactions.
    through: date | None
    # Every day of the month.
    days: tuple[PaceDay, ...]
    # Newest first. Empty when there is no usual pace.
    months: tuple[PaceMonth, ...]
    # How many the usual pace uses, or how many there are so far.
    full_months: int
    # The first day of the month in which there will be enough, if there aren't yet.
    ready_in: date | None
    # The accounts that are known until that day only, if that is before today. Without
    # such a day, those that nothing is known about in this month.
    held_back_by: tuple[UUID, ...]
    # Whether a transaction that could not be stored may be missing from what is shown.
    partial: bool

    @property
    def now(self) -> PaceDay | None:
        """The last day that is known."""
        return self.days[self.through.day - 1] if self.through else None


def spending_pace(
    owner_id: UUID,
    accounts: Iterable[Account],
    transactions: Iterable[Transaction],
    decisions: Iterable[TransferDecision],
    today: date,
    unsaved: Iterable[Unsaved] = (),
    *,
    heard: Mapping[UUID, date] | None = None,
) -> SpendingPace:
    """Compare the month of this day with the full months before it, day by day.

    Pass the whole ledger. Pass as heard the day until which each linked account is
    known. For the others, it is the day of their newest row.
    """
    accounts, transactions = list(accounts), list(transactions)
    this_month = today.replace(day=1)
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
    enough = len(full) >= NEEDED_MONTHS

    known = known_until(accounts, transactions, today, heard or {})
    # Nothing more can come from a closed account.
    known |= {account.id: today for account in accounts if account.archived_at}
    flows = [earlier[-1].flow, now.flow]
    if enough:
        # Also what only the usual pace has. Without news from there, less spent than
        # usual would mean nothing.
        flows += [flow for _, flow in full]
    used = {row.account_id for flow in flows if flow for row in flow.spent}
    # Without any spending, no account stands for it. Then all of them have to be known
    # before it counts as zero.
    used = used or {
        account.id
        for account in accounts
        if account.currency == "USD"
        and account.archived_at is None
        and account.id in first
        and account.id in known
    }
    until = min((known[account_id] for account_id in used), default=None)
    # From then on, every month before this one is known to its end.
    through = until if until and until >= this_month else None

    length = (month_shift(this_month, 1) - this_month).days
    spent = _by_day(now.flow, length)
    # The last day stands for the end of the other months too, however long they are.
    before = [_by_day(flow, length) for _, flow in full] if enough and through else []
    shown = {this_month, *(month for (month, _), _ in zip(full, before, strict=False))}
    return SpendingPace(
        month=this_month,
        through=through,
        days=tuple(
            PaceDay(
                day=this_month + timedelta(days=at),
                spent=spent[at] if through and at < through.day else None,
                usual=Money(usual_month(month[at].amount for month in before), "USD")
                if before
                else None,
            )
            for at in range(length)
        ),
        months=tuple(
            PaceMonth(month=month, by_now=days[through.day - 1], total=flow.spending)
            for (month, flow), days in zip(full, before, strict=False)
            if through
        ),
        full_months=len(full),
        ready_in=None if enough else enough_months_in(earlier, now, first, len(full)),
        held_back_by=tuple(
            sorted(
                account_id
                for account_id in used
                # Without a day in this month, each of these has to be heard from.
                if (
                    known[account_id] == until
                    if through
                    else known[account_id] < this_month
                )
            )
        )
        if until and until < today
        else (),
        partial=any(m.unsaved for m in (*earlier, now) if m.month in shown),
    )


def _by_day(flow: CashFlow | None, length: int) -> list[Money]:
    """What was spent until the end of each day. The last one has all of the month."""
    # Money adds exactly, however many digits there are.
    each = [Money(Decimal(0), "USD")] * length
    for row in flow.spent if flow else ():
        # Refunds are inflows, so they lower it.
        each[min(row.posted_on.day, length) - 1] -= row.amount
    return list(accumulate(each))
