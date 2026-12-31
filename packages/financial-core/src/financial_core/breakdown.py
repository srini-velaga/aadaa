"""Cash flow by category, period and vendor, with its change. See ADR 0041."""

from calendar import monthrange
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from financial_core.accounts import Account, Money, continued_accounts
from financial_core.cash_flow import CashFlow, TransferDecision
from financial_core.category_rules import party
from financial_core.ledger import Category, Transaction, Unsaved
from financial_core.overview import monthly_cash_flow

MAX_MONTHS = 120
# The newest transactions of one vendor. Its amount and its count include all of them.
MAX_LISTED = 50
# Few accounts have a transaction on the first day of a period.
FIRST_DAYS = timedelta(days=7)
ZERO = Money(Decimal(0), "USD")


class Interval(StrEnum):
    MONTH = "month"
    QUARTER = "quarter"
    YEAR = "year"

    @property
    def months(self) -> int:
        return {"month": 1, "quarter": 3, "year": 12}[self]

    def label(self, start: date) -> str:
        if self == Interval.MONTH:
            return f"{start:%Y-%m}"
        if self == Interval.QUARTER:
            return f"{start:%Y}-Q{start.month // 3 + 1}"
        return f"{start:%Y}"


@dataclass(frozen=True)
class Share:
    amount: Money
    # In the period before. None where the two cannot be compared.
    before: Money | None

    @property
    def change(self) -> Money | None:
        return None if self.before is None else self.amount - self.before


@dataclass(frozen=True)
class PeriodFlow:
    label: str
    start: date
    end: date
    partial: bool
    # None when no USD row was posted in the period.
    income: Money | None
    spending: Money | None
    sources: tuple[tuple[str | None, Money], ...]
    # Largest first, with those that only the period before has.
    categories: tuple[tuple[Category | UUID | None, Share], ...]
    spending_before: Money | None
    # In the same days as the spending. None where the two cannot be compared.
    income_before: Money | None
    # The first day that the comparison leaves out. Earlier than the start while this
    # period has not ended.
    compared_until: date | None
    # The accounts with income or spending in it that begin more than a week into it,
    # each with its first day. What they had earlier in the period is not known.
    late: tuple[tuple[UUID, date], ...]
    # The rows behind the income and the spending, oldest first.
    earned: tuple[Transaction, ...]
    spent: tuple[Transaction, ...]
    spent_before: tuple[Transaction, ...]


@dataclass(frozen=True)
class Vendor:
    name: str | None
    share: Share
    # How many there are in both periods, and the newest of them.
    count: int
    transactions: tuple[Transaction, ...]


def month_shift(day: date, months: int) -> date:
    """The same day some months away, or the last one of a shorter month."""
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    return date(year, month + 1, min(day.day, monthrange(year, month + 1)[1]))


def spent_in(rows: Iterable[Transaction]) -> Money:
    # Refunds are inflows, so they lower it.
    return sum((ZERO - row.amount for row in rows), ZERO)


def vendor_key(merchant: str | None) -> str | None:
    """Equal for one vendor, whatever the store or reference number."""
    words = " ".join((merchant or "").casefold().split())
    return party(words) if words else None


def _grouped[K](
    rows: Iterable[Transaction], key: Callable[[Transaction], K]
) -> dict[K, list[Transaction]]:
    found: dict[K, list[Transaction]] = defaultdict(list)
    for row in rows:
        found[key(row)].append(row)
    return found


def _category(row: Transaction) -> Category | UUID | None:
    return row.shown_category


def vendor_of(row: Transaction) -> str | None:
    # Two cards of one bank can differ only in their digits.
    if row.shown_category == Category.UNLINKED_CARDS:
        return row.card
    return vendor_key(row.merchant)


def _sources(rows: Iterable[Transaction]) -> tuple[tuple[str | None, Money], ...]:
    found = [
        (same[-1].merchant, sum((row.amount for row in same), ZERO))
        for same in _grouped(rows, vendor_of).values()
    ]
    return tuple(sorted(found, key=lambda s: (-s[1].amount, s[0] or "")))


def _categories(
    now: Iterable[Transaction], before: Iterable[Transaction] | None
) -> tuple[tuple[Category | UUID | None, Share], ...]:
    current = _grouped(now, _category)
    earlier = None if before is None else _grouped(before, _category)
    shares = {
        category: Share(
            spent_in(current.get(category, ())),
            None if earlier is None else spent_in(earlier.get(category, ())),
        )
        for category in {*current, *(earlier or ())}
    }
    return tuple(sorted(shares.items(), key=lambda c: (*_order(c[1]), str(c[0] or ""))))


def _order(share: Share) -> tuple[Decimal, Decimal]:
    return -share.amount.amount, -(share.before or ZERO).amount


def _total(amounts: Iterable[Money]) -> Money:
    return sum(amounts, ZERO)


def first_days(
    accounts: Iterable[Account], transactions: Iterable[Transaction]
) -> dict[UUID, date]:
    """When each account's posted rows begin. Nothing is known about it before.

    A typed-in account and the bank's account that goes on with it have the same day.
    """
    continued = continued_accounts({a.id: a for a in accounts})
    first: dict[UUID, date] = {}
    for row in transactions:
        if not row.pending:
            account_id = continued.get(row.account_id, row.account_id)
            first[account_id] = min(row.posted_on, first.get(account_id, row.posted_on))
    for old_id, new_id in continued.items():
        if new_id in first:
            first[old_id] = first[new_id]
    return first


def breakdown(
    owner_id: UUID,
    accounts: Iterable[Account],
    transactions: Iterable[Transaction],
    decisions: Iterable[TransferDecision],
    interval: Interval,
    today: date,
    unsaved: Iterable[Unsaved] = (),
    *,
    last_day: date | None = None,
) -> list[PeriodFlow]:
    """Report every period from the first posted row to the latest, oldest first.

    Pass the whole ledger. The amounts are those of monthly_cash_flow. While a period
    has not ended, it is compared with the same days of the one before. There is no
    comparison when an account that was spent from has its first row later than a week
    into the earlier period: its earlier spending is not known, and would look like a
    rise. Income has the same rule, by the accounts that it came to.

    Pass as last_day the latest date that a row can have by now. It can be after today,
    because a day begins earlier in other time zones.
    """
    last_day = last_day or today
    accounts, transactions = list(accounts), list(transactions)
    first = first_days(accounts, transactions)
    if not first or min(first.values()) > last_day:
        return []
    latest = min(max(r.posted_on for r in transactions if not r.pending), last_day)
    reached = max(today, latest)
    size = interval.months

    def start_of(day: date) -> date:
        return date(day.year, (day.month - 1) // size * size + 1, 1)

    starts = [start_of(latest)]
    while starts[-1] > min(first.values()) and len(starts) < MAX_MONTHS // size:
        starts.append(month_shift(starts[-1], -size))
    starts.reverse()
    months = [month_shift(start, n) for start in starts for n in range(size)]
    flows = monthly_cash_flow(
        owner_id, accounts, transactions, decisions, months, today, unsaved
    ).months

    # The report moves rows of a typed-in account to the bank's account that goes on
    # with it. Here each keeps its own.
    own = {row.id: row.account_id for row in transactions}
    periods: list[PeriodFlow] = []
    for index, start in enumerate(starts):
        here = flows[index * size : (index + 1) * size]
        known = [month.flow for month in here if month.flow]
        spent = tuple(
            replace(row, account_id=own[row.id]) for flow in known for row in flow.spent
        )
        earned = tuple(row for flow in known for row in flow.earned)
        end, until = month_shift(start, size), start
        before = received = None
        if reached + timedelta(days=1) < end:
            until = min(start, month_shift(reached, -size) + timedelta(days=1))
        if known and periods:
            earlier = periods[-1]
            before = _comparable(earlier, earlier.spent, until, spent, first)
            received = _comparable(earlier, earlier.earned, until, earned, first)
        periods.append(
            PeriodFlow(
                label=interval.label(start),
                start=start,
                end=end,
                partial=any(month.partial for month in here),
                income=_total(f.income for f in known) if known else None,
                spending=_total(f.spending for f in known) if known else None,
                sources=_sources(earned),
                categories=_categories(spent, before),
                spending_before=None if before is None else spent_in(before),
                income_before=(
                    None
                    if before is None or received is None
                    else _total(row.amount for row in received)
                ),
                compared_until=None if before is None else until,
                late=_late(known, start, first),
                earned=earned,
                spent=spent,
                spent_before=before or (),
            )
        )
    return periods


def _comparable(
    earlier: PeriodFlow,
    theirs: Iterable[Transaction],
    until: date,
    ours: Iterable[Transaction],
    first: dict[UUID, date],
) -> tuple[Transaction, ...] | None:
    """Those of the earlier period before that day, unless an account began too late."""
    before = tuple(row for row in theirs if row.posted_on < until)
    late = earlier.start + FIRST_DAYS
    if earlier.spending is None or any(
        first[row.account_id] >= late for row in (*ours, *before)
    ):
        return None
    return before


def _late(
    flows: Iterable[CashFlow], start: date, first: dict[UUID, date]
) -> tuple[tuple[UUID, date], ...]:
    used = {row.account_id for flow in flows for row in (*flow.earned, *flow.spent)}
    found = [(i, first[i]) for i in used if first[i] >= start + FIRST_DAYS]
    return tuple(sorted(found, key=lambda account: (account[1], account[0])))


def vendors(period: PeriodFlow, category: Category | UUID | None) -> list[Vendor]:
    """Who the spending in one category went to, largest first. None is uncategorized.

    Transactions of the period before are listed too, because they explain a fall.
    """
    return _parties(
        (row for row in period.spent if _category(row) == category),
        (row for row in period.spent_before if _category(row) == category),
        spent_in,
        compared=period.spending_before is not None,
    )


def income_sources(period: PeriodFlow, earlier: PeriodFlow) -> list[Vendor]:
    """Who the income came from in two whole periods, largest first."""

    def received(rows: Iterable[Transaction]) -> Money:
        return _total(row.amount for row in rows)

    return _parties(period.earned, earlier.earned, received, compared=True)


def _parties(
    current: Iterable[Transaction],
    earlier: Iterable[Transaction],
    total: Callable[[Iterable[Transaction]], Money],
    *,
    compared: bool,
) -> list[Vendor]:
    now, before = _grouped(current, vendor_of), _grouped(earlier, vendor_of)
    found = []
    for key in {**now, **before}:
        rows = [*before.get(key, ()), *now.get(key, ())][::-1]
        share = Share(
            total(now.get(key, ())), total(before.get(key, ())) if compared else None
        )
        found.append(
            Vendor(rows[0].merchant, share, len(rows), tuple(rows[:MAX_LISTED]))
        )
    return sorted(found, key=lambda v: (*_order(v.share), v.name or ""))
