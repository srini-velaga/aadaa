"""What was spent so far this month, beside the usual pace. See ADR 0048."""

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
from financial_core.ledger import Transaction
from financial_core.looking_ahead import LOOK_BACK, enough_months_in, full_months
from financial_core.overview import monthly_cash_flow
from financial_core.recurring import known_until


@dataclass(frozen=True)
class PaceDay:
    """What was spent from the first of the month until the end of this day."""

    day: date
    # None after the last day that is known.
    spent: Money | None
    # None until there are enough full months.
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
    # Until the same day as this month. None when that day isn't known.
    by_now: Money | None
    total: Money


@dataclass(frozen=True)
class SpendingPace:
    # The first day of the month.
    month: date
    # The last day on which every account that is spent from is known. None when that
    # was before this month, or when nothing was spent.
    through: date | None
    # Every day of the month.
    days: tuple[PaceDay, ...]
    # Newest first. Empty until there are enough.
    months: tuple[PaceMonth, ...]
    # How many the usual pace uses, or how many there are so far.
    full_months: int
    # The first day of the month in which there will be enough, if there aren't yet.
    ready_in: date | None
    # The accounts that are known until that day only, if that is before today.
    held_back_by: tuple[UUID, ...]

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
    ).months
    first = first_days(accounts, transactions)
    full = full_months(earlier, now, first)

    known = known_until(accounts, transactions, today, heard or {})
    # Nothing more can come from a closed account.
    known |= {account.id: today for account in accounts if account.archived_at}
    # Also those that only the usual pace has. Without news from them, less spent than
    # usual would mean nothing.
    flows = [earlier[-1].flow, now.flow, *(flow for _, flow in full)]
    used = {row.account_id for flow in flows if flow for row in flow.spent}
    until = min((known[account_id] for account_id in used), default=None)
    through = until if until and until >= this_month else None
    # A month is not full while the end of it is missing.
    full = [
        (month, flow)
        for month, flow in full
        if until and month_shift(month, 1) <= until
    ]
    enough = len(full) >= NEEDED_MONTHS

    length = (month_shift(this_month, 1) - this_month).days
    spent = _by_day(now.flow, length)
    # The last day stands for the end of the other months too, however long they are.
    before = [_by_day(flow, length) for _, flow in full] if enough else []
    return SpendingPace(
        month=this_month,
        through=through,
        days=tuple(
            PaceDay(
                day=this_month + timedelta(days=at),
                spent=spent[at] if through and at < through.day else None,
                usual=Money(usual_month(month[at].amount for month in before), "USD")
                if enough
                else None,
            )
            for at in range(length)
        ),
        months=tuple(
            PaceMonth(
                month=month,
                by_now=days[through.day - 1] if through else None,
                total=flow.spending,
            )
            for (month, flow), days in zip(full, before, strict=False)
        ),
        full_months=len(full),
        ready_in=None if enough else enough_months_in(earlier, now, first, len(full)),
        held_back_by=tuple(
            sorted(account_id for account_id in used if known[account_id] == until)
        )
        if until and until < today
        else (),
    )


def _by_day(flow: CashFlow | None, length: int) -> list[Money]:
    """What was spent until the end of each day. The last one has all of the month."""
    each = [Decimal(0)] * length
    for row in flow.spent if flow else ():
        # Refunds are inflows, so they lower it.
        each[min(row.posted_on.day, length) - 1] -= row.amount.amount
    return [Money(total, "USD") for total in accumulate(each)]
