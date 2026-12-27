"""Net worth before a bank reported its first balance, worked out from transactions.

The rules and their reasons are in docs/adr/0038-estimated-net-worth.md.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from financial_core.accounts import Account, AccountType, Money, continued_accounts
from financial_core.overview import (
    DatedBalance,
    DayTotals,
    NetWorthChange,
    archived_on,
    net_worth_by_day,
    net_worth_change,
)

# The value of anything else changes without a transaction.
ESTIMATED = frozenset(
    {AccountType.CHECKING, AccountType.SAVINGS, AccountType.CREDIT_CARD}
)
CASH_AND_CARDS = ESTIMATED | {AccountType.CASH}


@dataclass(frozen=True)
class PostedTotal:
    """What posted in one bank account on one day. Inflows are positive."""

    account_id: UUID
    posted_on: date
    amount: Decimal


class Covers(StrEnum):
    NET_WORTH = "net_worth"
    CASH_AND_CARDS = "cash_and_cards"


@dataclass(frozen=True)
class EstimatedHistory:
    """The accounts that count on the last day, on that day and the ones before it."""

    covers: Covers
    # Accounts that count on the last day but whose earlier balances are not known.
    left_out: tuple[UUID, ...]
    # From this day on every account has a reported balance.
    reported_from: date
    # One for each day that was asked for.
    days: tuple[DayTotals, ...]
    # The first of them that can be compared with the last, unless that is the last.
    since: DayTotals | None
    change: NetWorthChange


def estimate_balances(
    accounts: Iterable[Account],
    balances: Iterable[DatedBalance],
    posted: Iterable[PostedTotal],
) -> list[DatedBalance]:
    """Work back from each account's first known balance, to its first transaction.

    That balance closes its day, so it includes what posted on that day. The result has
    a balance for each earlier day with a transaction, which holds until the next one.
    Pass only what a bank reported, and all of it.
    """
    owned = {a.id: a for a in accounts if a.kind in ESTIMATED and a.currency == "USD"}
    first = _first_known(balances)
    rows: dict[UUID, dict[date, Decimal]] = {}
    for row in posted:
        days = rows.setdefault(row.account_id, {})
        if row.posted_on in days:
            raise ValueError("Expected one total per account and day")
        days[row.posted_on] = row.amount
    found: list[DatedBalance] = []
    for account_id, days in rows.items():
        account, known = owned.get(account_id), first.get(account_id)
        if account is None or known is None or known.amount is None:
            continue
        balance = Money(known.amount, account.currency)
        for day in sorted(days, reverse=True):
            if day > known.as_of:
                continue
            if day < known.as_of:
                found.append(DatedBalance(account_id, day, balance.amount))
            # The day before is without what came in on this day. A debt is the amount
            # owed, so it was higher then.
            amount = Money(days[day], account.currency)
            balance = balance + amount if account.kind.is_debt else balance - amount
    return found


def _first_known(balances: Iterable[DatedBalance]) -> dict[UUID, DatedBalance]:
    first: dict[UUID, DatedBalance] = {}
    for entry in balances:
        if entry.amount is not None and (
            entry.account_id not in first or entry.as_of < first[entry.account_id].as_of
        ):
            first[entry.account_id] = entry
    return first


def estimated_history(
    owner_id: UUID,
    accounts: Iterable[Account],
    balances: Iterable[DatedBalance],
    posted: Iterable[PostedTotal],
    days: Sequence[date],
) -> EstimatedHistory | None:
    """Total the same accounts on every day, or None when no day needs an estimate.

    The first day is only there to compare with. Investments, loans and accounts without
    transactions are left out where their balance on the earliest estimated day is not
    known, because their start would look like a gain or a loss. The rest is then cash
    minus cards.
    """
    owned = list(accounts)
    known = list(balances)
    last = days[-1]
    old_of = {
        new: old for old, new in continued_accounts({a.id: a for a in owned}).items()
    }
    # A typed-in account that a bank's one continues comes along with that one.
    counted = [
        a for a in owned if a.id not in old_of.values() and archived_on(a) > last
    ]
    ids = {a.id for a in counted}
    estimates = estimate_balances(
        counted, [b for b in known if b.account_id in ids], posted
    )
    estimates = [e for e in estimates if e.as_of <= last]
    if not estimates:
        return None

    first = {
        account_id: entry.as_of
        for account_id, entry in _first_known(known).items()
        if entry.as_of <= last
    }
    estimated = {entry.account_id for entry in estimates}
    begins = max(days[0], min(entry.as_of for entry in estimates))

    def starts(account: Account) -> date | None:
        """The first day with a reported or typed-in balance."""
        both = (first.get(account.id), first.get(old_of.get(account.id, account.id)))
        return min((day for day in both if day is not None), default=None)

    reported = {a.id: start for a in counted if (start := starts(a)) is not None}
    late = {
        a.id
        for a in counted
        if a.currency == "USD"
        and a.id not in estimated
        and reported.get(a.id, begins) > begins
    }
    covered = counted
    if late:
        covered = [a for a in counted if a.kind in CASH_AND_CARDS and a.id not in late]
    kept = {a.id for a in covered}
    kept |= {old_of[i] for i in kept if i in old_of}
    totals = net_worth_by_day(
        owner_id,
        [a for a in owned if a.id in kept],
        [b for b in known if b.account_id in kept],
        days,
        estimates,
    )
    if not any(total.estimated for total in totals[1:]):
        return None
    shown = frozenset[UUID]().union(*(total.estimated for total in totals))
    now = totals[-1]
    since = next(
        (t for t in totals[:-1] if net_worth_change(t, now).amount is not None), None
    )
    return EstimatedHistory(
        covers=Covers.CASH_AND_CARDS if late else Covers.NET_WORTH,
        left_out=tuple(
            a.id
            for a in counted
            if a.id not in kept and a.id in reported and a.currency == "USD"
        ),
        reported_from=max(_first_known(known)[i].as_of for i in shown),
        days=tuple(totals),
        since=since,
        change=NetWorthChange(None, None)
        if since is None
        else net_worth_change(since, now),
    )
