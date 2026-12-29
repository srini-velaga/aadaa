"""Net worth over time and monthly cash flow, with what each figure leaves out.

The rules and their reasons are in docs/adr/0011-overview-and-coverage.md.
"""

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date
from decimal import Decimal
from fractions import Fraction
from itertools import pairwise
from operator import attrgetter
from uuid import UUID

from financial_core.accounts import (
    Account,
    Money,
    NetWorth,
    continued_accounts,
    usd_net_worth,
)
from financial_core.cash_flow import (
    MATCH_WINDOW,
    CashFlow,
    TransferDecision,
    cash_flows,
)
from financial_core.ledger import Transaction, Unsaved


@dataclass(frozen=True)
class DatedBalance:
    """The balance shown for one account and date. None means unknown."""

    account_id: UUID
    as_of: date
    amount: Decimal | None


@dataclass(frozen=True)
class DayTotals:
    """USD totals at the end of one day. Debts are positive amounts owed."""

    day: date
    total: Money | None
    assets: Money | None
    debts: Money | None
    included: frozenset[UUID]
    unavailable: tuple[UUID, ...]
    unsupported: tuple[UUID, ...]
    # Unavailable USD accounts whose balance was known on an earlier day.
    gaps: tuple[UUID, ...]
    oldest_balance: date | None
    # Included accounts whose balance is worked out from transactions. See ADR 0038.
    estimated: frozenset[UUID] = frozenset()

    @property
    def partial(self) -> bool:
        return bool(self.unavailable or self.unsupported)

    @property
    def trend(self) -> Money | None:
        """The total to compare with other days. A gap would read as a loss."""
        return None if self.gaps else self.total


@dataclass(frozen=True)
class NetWorthChange:
    """None means the two days cannot be compared."""

    amount: Money | None
    percent: Fraction | None  # A ratio, so 1/4 is 25%.


def _side(owner_id: UUID, accounts: list[Account]) -> Money | None:
    """One side's total. It is zero only when nothing on it was left out."""
    found = usd_net_worth(owner_id, accounts)
    if found.total is None and not found.unavailable and not found.unsupported:
        return Money(Decimal(0), "USD")
    return found.total


def net_worth_by_day(
    owner_id: UUID,
    accounts: Iterable[Account],
    balances: Iterable[DatedBalance],
    days: Sequence[date],
    estimates: Iterable[DatedBalance] = (),
) -> list[DayTotals]:
    """Total the latest balance of every account on each day, in order.

    Pass every shown balance up to the last day. The balances replace the one
    each account carries. An archived account counts on the days before the UTC
    day it was archived. A typed-in account that a bank's account continues counts
    until the day of the first known balance there, and the other one from then on.

    An estimate counts only before the first known balance of its account, and not on a
    day for which the owner typed one in.
    """
    if any(a >= b for a, b in pairwise(days)):
        raise ValueError("Expected distinct days in order")
    owned = list(accounts)
    usd_net_worth(owner_id, owned)  # Rejects duplicates and other owners.
    history = _by_account(owned, balances)
    guesses = _by_account(owned, estimates)
    for account_id, entries in guesses.items():
        reported = _first_known(history[account_id])
        if entries and entries[-1].as_of >= reported:
            raise ValueError("Expected estimates before the first known balance")
    # Per account, the first day that it counts and the first that it no longer does.
    starts: dict[UUID, date] = {}
    ends = {a.id: archived_on(a) for a in owned}
    continued = continued_accounts({a.id: a for a in owned})
    typed_in = {new_id: old_id for old_id, new_id in continued.items()}
    for old_id, new_id in continued.items():
        starts[new_id] = _first_known(history[new_id])
        ends[old_id] = min(starts[new_id], ends[new_id])

    totals = []
    for day in days:
        counted = {
            a.id for a in owned if starts.get(a.id, date.min) <= day < ends[a.id]
        }
        estimated: dict[UUID, DatedBalance] = {}
        for account_id, entries in guesses.items():
            guess = _latest(entries, day)
            if guess is None or day >= _first_known(history[account_id]):
                continue
            old = typed_in.get(account_id)
            if old is not None and old in counted:
                typed = _latest(history[old], day)
                if typed is not None and typed.amount is not None:
                    continue
                counted.remove(old)
            if day < ends[account_id]:
                counted.add(account_id)
                estimated[account_id] = guess
        accounts_then = [a for a in owned if a.id in counted]
        totals.append(_on(owner_id, accounts_then, history, day, estimated))
    return totals


def _by_account(
    accounts: Iterable[Account], balances: Iterable[DatedBalance]
) -> dict[UUID, list[DatedBalance]]:
    """Each account's balances, oldest first."""
    history: dict[UUID, list[DatedBalance]] = {a.id: [] for a in accounts}
    for entry in sorted(balances, key=attrgetter("as_of")):
        if entry.account_id not in history:
            raise ValueError("Expected balances in the owner's accounts")
        entries = history[entry.account_id]
        if entries and entries[-1].as_of == entry.as_of:
            raise ValueError("Expected one balance per account and date")
        entries.append(entry)
    return history


def _first_known(entries: Iterable[DatedBalance]) -> date:
    """The first day with a known balance, or the end of time."""
    return next((e.as_of for e in entries if e.amount is not None), date.max)


def _latest(entries: list[DatedBalance], day: date) -> DatedBalance | None:
    position = bisect_right(entries, day, key=attrgetter("as_of"))
    return entries[position - 1] if position else None


def archived_on(account: Account) -> date:
    """The first day that leaves an account out, or the end of time."""
    archived = account.archived_at
    return date.max if archived is None else archived.astimezone(UTC).date()


def _on(
    owner_id: UUID,
    accounts: Iterable[Account],
    history: dict[UUID, list[DatedBalance]],
    day: date,
    estimated: Mapping[UUID, DatedBalance],
) -> DayTotals:
    counted: list[Account] = []
    gaps: list[UUID] = []
    dates: dict[UUID, date] = {}
    for account in accounts:
        entries = history[account.id]
        latest = estimated.get(account.id) or _latest(entries, day)
        amount = None if latest is None else latest.amount
        counted.append(replace(account, balance=amount, archived_at=None))
        if latest is not None and amount is not None:
            dates[account.id] = latest.as_of
        elif account.currency == "USD" and any(
            entry.amount is not None for entry in entries if entry.as_of <= day
        ):
            gaps.append(account.id)
    net: NetWorth = usd_net_worth(owner_id, counted)
    left_out = {*net.unavailable, *net.unsupported}
    included = frozenset(a.id for a in counted if a.id not in left_out)
    assets = debts = None
    if net.total is not None:
        assets = _side(owner_id, [a for a in counted if not a.kind.is_debt])
        negated = _side(owner_id, [a for a in counted if a.kind.is_debt])
        if negated is not None:
            debts = Money(Decimal(0), "USD") - negated
    return DayTotals(
        day=day,
        total=net.total,
        assets=assets,
        debts=debts,
        included=included,
        unavailable=net.unavailable,
        unsupported=net.unsupported,
        gaps=tuple(gaps),
        oldest_balance=min((dates[i] for i in included), default=None),
        estimated=included & estimated.keys(),
    )


def net_worth_change(earlier: DayTotals, later: DayTotals) -> NetWorthChange:
    """Compare two days that total the same accounts.

    An account counted on one day only would show up as a gain or a loss.
    """
    first, last = earlier.trend, later.trend
    if first is None or last is None or earlier.included != later.included:
        return NetWorthChange(None, None)
    amount = last - first
    base = first.amount
    # A percentage of zero does not exist, and one of a net debt misleads.
    percent = Fraction(amount.amount) / Fraction(base) if base > 0 else None
    return NetWorthChange(amount, percent)


@dataclass(frozen=True)
class MonthFlow:
    """One calendar month. The flow is None when no USD row was posted in it."""

    month: date
    flow: CashFlow | None
    partial: bool
    # Whether that is also because of a transaction that could not be stored.
    unsaved: bool


@dataclass(frozen=True)
class CashFlowReport:
    months: tuple[MonthFlow, ...]
    # All months together, including what was left out of them.
    total: CashFlow | None
    period: CashFlow
    included: tuple[UUID, ...]
    unavailable: tuple[UUID, ...]
    unsupported: tuple[UUID, ...]
    # What could not be stored, with only the places that these months include.
    unsaved: tuple[Unsaved, ...]


def next_month(day: date) -> date:
    return date(day.year + day.month // 12, day.month % 12 + 1, 1)


def monthly_cash_flow(
    owner_id: UUID,
    accounts: Iterable[Account],
    transactions: Iterable[Transaction],
    decisions: Iterable[TransferDecision],
    months: Sequence[date],
    today: date,
    unsaved: Iterable[Unsaved] = (),
) -> CashFlowReport:
    """Report consecutive months, each given as its first day.

    Pass the whole ledger. An account covers the months from its first posted row
    to its last, because nothing shows that it reported outside them. A transaction
    that could not be stored makes every month partial in which it or the other side
    of its transfer can be, however far away the owner accepted one. It can also
    decide a match further away, through other transfers of the same amount, and that
    is not marked. Without a date, it could belong to any month before its account
    was archived. A bank's account also covers what the typed-in account that it
    continues had, which is not reported by itself.
    """
    if not months or any(next_month(a) != b for a, b in pairwise(months)):
        raise ValueError("Expected consecutive months")
    accounts, transactions = list(accounts), list(transactions)
    decisions = list(decisions)
    periods = [(month, next_month(month)) for month in months]
    start, end = periods[0][0], periods[-1][1]
    period, *flows = cash_flows(
        owner_id, accounts, transactions, decisions, [(start, end), *periods]
    )

    posted: dict[UUID, set[date]] = defaultdict(set)
    active: set[date] = set()
    continued = continued_accounts({a.id: a for a in accounts})
    for row in transactions:
        if not row.pending:
            month = row.posted_on.replace(day=1)
            posted[continued.get(row.account_id, row.account_id)].add(month)
            if row.amount.currency == "USD":
                active.add(month)

    included: list[UUID] = []
    unavailable: list[UUID] = []
    unsupported: list[UUID] = []
    uncovered: set[date] = set()
    last_open: dict[UUID | None, date] = {}
    for account in accounts:
        if account.id in continued:
            continue
        seen = posted.get(account.id)
        covered = [m for m in months if seen and min(seen) <= m <= max(seen)]
        archived = account.archived_at
        if archived:
            last_open[account.id] = archived.astimezone(UTC).date()
        # Archiving later does not complete the months before it.
        expected = [
            m for m in months if not archived or m < archived.astimezone(UTC).date()
        ]
        if not expected and not covered:
            continue
        if account.currency != "USD":
            unsupported.append(account.id)
        elif covered:
            included.append(account.id)
        else:
            unavailable.append(account.id)
        if account.currency != "USD":
            uncovered.update(expected)
        else:
            uncovered.update(set(expected) - set(covered))

    dates = {row.id: row.posted_on for row in transactions}
    accepted: dict[UUID, set[UUID]] = defaultdict(set)
    for decision in decisions:
        if decision.accepted:
            accepted[decision.pair.outflow_id].add(decision.pair.inflow_id)
            accepted[decision.pair.inflow_id].add(decision.pair.outflow_id)

    missing: list[Unsaved] = []
    lacking: set[date] = set()
    for gap in unsaved:
        # Accepted transfers can compete for a row, so follow them all.
        linked, waiting = set(gap.stored), list(gap.stored)
        while waiting:
            found = accepted[waiting.pop()] - linked
            linked |= found
            waiting += found
        far = {dates[i].replace(day=1) for i in linked if i in dates} & set(months)
        lacking |= far
        places = set()
        for account_id, day in gap.places:
            # It may also be the other side of a transfer in a month close by.
            touched = [
                month
                for month, finish in periods
                if (
                    month - MATCH_WINDOW <= last_open.get(account_id, end)
                    if day is None
                    else month - MATCH_WINDOW <= day < finish + MATCH_WINDOW
                )
            ]
            if touched:
                lacking.update(touched)
                places.add((account_id, day))
        if places or far:
            missing.append(replace(gap, places=frozenset(places) or gap.places))

    return CashFlowReport(
        months=tuple(
            MonthFlow(
                month=month,
                flow=flow if month in active else None,
                partial=month in uncovered | lacking
                or month not in active
                or today < finish
                or bool(
                    flow.pending
                    or flow.unsupported
                    or flow.one_sided
                    or flow.unclassified
                    or flow.transfers.review
                    or flow.transfers.unlisted
                ),
                unsaved=month in lacking,
            )
            for (month, finish), flow in zip(periods, flows, strict=True)
        ),
        total=period if active & set(months) else None,
        period=period,
        included=tuple(included),
        unavailable=tuple(unavailable),
        unsupported=tuple(unsupported),
        unsaved=tuple(missing),
    )
