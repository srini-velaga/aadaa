"""What each finished month brought in, cost and left over. See ADR 0052."""

from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping, Set
from dataclasses import dataclass, replace
from datetime import date, timedelta
from fractions import Fraction
from itertools import pairwise
from uuid import UUID

from financial_core.accounts import Account, AccountType, Money, continued_accounts
from financial_core.breakdown import (
    FIRST_DAYS,
    Interval,
    breakdown,
    first_days,
    month_shift,
)
from financial_core.cash_flow import TransferDecision, cash_flow
from financial_core.estimated_rewards import HeldCard, rewards_by_month
from financial_core.ledger import Transaction, Unsaved
from financial_core.overview import (
    DatedBalance,
    DayTotals,
    MonthFlow,
    monthly_cash_flow,
    net_worth_by_day,
    net_worth_change,
)
from financial_core.recurring import known_until
from financial_core.what_changed import WhatChanged, what_changed

# How many finished months can be read back.
MONTHS = 12
# How long an account without a bank is waited for after it was last used. The usual
# pace looks as far back.
WAITED_FOR = 6


@dataclass(frozen=True)
class RecapChange:
    """The difference from the month before. Above zero is more."""

    income: Money
    spending: Money
    kept: Money
    # Where it came from.
    parts: WhatChanged | None = None


@dataclass(frozen=True)
class NetWorthMonth:
    """From the end of the month before to the end of this one."""

    change: Money
    since: date
    day: date
    # The date of the oldest balance behind either day. None when none is older than
    # its day.
    oldest_balance: date | None
    # Whether an account is in neither day, because its balance is not known there or is
    # in another currency.
    partial: bool


@dataclass(frozen=True)
class MonthRecap:
    # Its first day.
    month: date
    income: Money
    spending: Money
    # The accounts that are not known from its start to its end.
    missing: tuple[UUID, ...]
    # Whether a transaction that could not be stored may be missing from it.
    unsaved: bool
    # Whether transactions of it are pending or need a category or an answer, so that
    # they are in no total yet.
    undecided: bool
    # Transfers with only one side here. They are in neither total.
    one_sided: tuple[UUID, ...]
    # Whether transactions in another currency are left out of it.
    other_currencies: bool
    # None when the month before is not known as well as this one.
    change: RecapChange | None
    # None unless both days have reported balances of the same accounts.
    net_worth: NetWorthMonth | None
    # An estimate. None without a card that is known, or when the month isn't.
    rewards: Money | None

    @property
    def complete(self) -> bool:
        return not (self.missing or self.unsaved or self.other_currencies)

    @property
    def kept(self) -> Money | None:
        """Below zero when it cost more. None when the month isn't known."""
        return None if self.missing else self.income - self.spending

    @property
    def share(self) -> Fraction | None:
        """What was kept of the income, so 1/4 is 25%."""
        if not self.complete or self.undecided or self.kept is None:
            return None
        if self.income.amount <= 0 or self.kept.amount < 0:
            return None
        return Fraction(self.kept.amount) / Fraction(self.income.amount)


def month_recaps(
    owner_id: UUID,
    accounts: Iterable[Account],
    transactions: Iterable[Transaction],
    decisions: Iterable[TransferDecision],
    balances: Iterable[DatedBalance],
    today: date,
    unsaved: Iterable[Unsaved] = (),
    *,
    heard: Mapping[UUID, date] | None = None,
    unlisted: Collection[UUID] = (),
    cards: Iterable[HeldCard] = (),
    copies: bool = False,
) -> list[MonthRecap]:
    """Sum up the finished months that have transactions, the newest first.

    Pass the whole ledger and every shown balance. Pass as heard the day until which
    each linked account is known. For the others, it is the day of their newest row.
    Pass as unlisted those that a bank stopped reporting while it still answers.
    Copies says whether accounts are left out until the owner says if they are copies.
    """
    accounts, transactions = list(accounts), list(transactions)
    decisions, heard = list(decisions), dict(heard or {})
    this_month = today.replace(day=1)
    # A month is read with the one after it and with those before it.
    flows = monthly_cash_flow(
        owner_id,
        accounts,
        transactions,
        decisions,
        [month_shift(this_month, ago) for ago in range(-MONTHS - WAITED_FOR, 1)],
        today,
        unsaved,
    ).months
    missing = _missing(
        accounts,
        transactions,
        flows,
        today,
        heard,
        set(unlisted),
        _used_before(owner_id, accounts, transactions, decisions, flows, heard),
    )
    finished = flows[-MONTHS - 1 : -1]
    ends = [month.month - timedelta(days=1) for month in flows[-MONTHS - 1 :]]
    worth = {
        month.month: NetWorthMonth(
            change=change,
            since=before.day,
            day=after.day,
            oldest_balance=_oldest(before, after),
            partial=before.partial or after.partial,
        )
        for month, (before, after) in zip(
            finished,
            pairwise(net_worth_by_day(owner_id, accounts, balances, ends)),
            strict=True,
        )
        if (change := net_worth_change(before, after).amount) is not None
    }
    earned = rewards_by_month(
        owner_id,
        accounts,
        transactions,
        decisions,
        cards,
        [month.month for month in finished if not missing[month.month]],
    )
    recaps: list[MonthRecap] = []
    before: MonthRecap | None = None
    for month in finished:
        flow = month.flow
        if flow is None:
            before = None
            continue
        transfers = flow.transfers
        # Their purchases are missing until the owner says that the payments count.
        card_payments = {
            payment
            for card in flow.unlinked_cards
            if not card.counted and not card.linked
            for payment in card.payments
        }
        found = MonthRecap(
            month=month.month,
            income=flow.income,
            spending=flow.spending,
            missing=missing[month.month],
            unsaved=month.unsaved,
            undecided=copies
            or bool(
                flow.pending
                or flow.unclassified
                or transfers.review
                or transfers.unlisted
                or card_payments.intersection(flow.one_sided)
            ),
            one_sided=tuple(
                row_id
                for row_id in flow.one_sided
                # These wait for an answer.
                if all(
                    row_id not in (pair.outflow_id, pair.inflow_id)
                    for pair in transfers.review
                )
            ),
            other_currencies=bool(flow.unsupported),
            change=None,
            net_worth=worth.get(month.month),
            rewards=earned.get(month.month),
        )
        before, found = found, _compared(found, before)
        recaps.append(found)
    # The same comparison as in Cash flow, so that the two always agree.
    periods = breakdown(
        owner_id, accounts, transactions, decisions, Interval.MONTH, today, unsaved
    )
    compared = {recap.month for recap in recaps if recap.change}
    parts = {
        month.start: what_changed(month, earlier)
        for earlier, month in pairwise(periods)
        if month.start in compared
    }
    return [
        replace(r, change=replace(r.change, parts=parts.get(r.month)))
        if r.change
        else r
        for r in reversed(recaps)
    ]


def _oldest(*days: DayTotals) -> date | None:
    older = [
        d.oldest_balance for d in days if d.oldest_balance and d.oldest_balance < d.day
    ]
    return min(older, default=None)


def _compared(month: MonthRecap, before: MonthRecap | None) -> MonthRecap:
    if before is None or not (month.complete and before.complete):
        return month
    income = month.income - before.income
    spending = month.spending - before.spending
    return replace(month, change=RecapChange(income, spending, income - spending))


def _used(*months: MonthFlow) -> set[UUID]:
    return {
        row.account_id
        for month in months
        if month.flow
        for row in (*month.flow.earned, *month.flow.spent)
    }


def _used_before(
    owner_id: UUID,
    accounts: list[Account],
    transactions: list[Transaction],
    decisions: list[TransferDecision],
    flows: tuple[MonthFlow, ...],
    heard: Mapping[UUID, date],
) -> set[UUID]:
    """The linked accounts that were last used before these months."""
    start = flows[0].month
    unused = heard.keys() - _used(*flows)
    continued = continued_accounts({a.id: a for a in accounts})
    older = {
        continued.get(row.account_id, row.account_id)
        for row in transactions
        if row.posted_on < start
    }
    # Few people have one, and the whole ledger takes a while.
    if not unused & older:
        return set()
    earlier = cash_flow(owner_id, accounts, transactions, decisions, end=start)
    return {row.account_id for row in (*earlier.earned, *earlier.spent)}


def _paid_before_its_history(
    accounts: Iterable[Account],
    transactions: Iterable[Transaction],
    flows: Iterable[MonthFlow],
    first: Mapping[UUID, date],
) -> dict[date, set[UUID]]:
    """The linked cards that each month has a payment to from before their first row.

    The bank sent less of the card than of the account that paid it, so what the
    payment was for is missing. See ADR 0042 for how a payment names its card.
    """
    continued = continued_accounts({a.id: a for a in accounts})
    rows = {row.id: row for row in transactions}
    known = [(month.month, month.flow) for month in flows if month.flow]
    named: dict[str, set[UUID]] = defaultdict(set)
    for _, flow in known:
        for pair in flow.transfers.matched:
            card, account_id = (
                rows[pair.outflow_id].card,
                rows[pair.inflow_id].account_id,
            )
            if card is not None:
                named[card].add(continued.get(account_id, account_id))
    return {
        month: {
            account_id
            for row_id in flow.one_sided
            if (row := rows[row_id]).card is not None and row.card in named
            # Two cards can share a name. One with its history here has the other side.
            for account_id in named[row.card]
            if row.posted_on < first[account_id]
        }
        for month, flow in known
    }


def _between_file_and_bank(
    accounts: Iterable[Account],
    transactions: Iterable[Transaction],
    closed: Mapping[UUID, date],
) -> dict[UUID, tuple[date, date]]:
    """The last typed-in day of an account and the first day that its bank sent.

    While the bank has sent nothing, it is waited for like for another file.
    """
    days: dict[UUID, list[date]] = defaultdict(list)
    for row in transactions:
        if not row.pending:
            days[row.account_id].append(row.posted_on)
    found = {}
    for old, new in continued_accounts({a.id: a for a in accounts}).items():
        if days[old]:
            last = max(days[old])
            waited = month_shift(last.replace(day=1), WAITED_FOR + 1)
            until = min(waited, closed.get(new, waited))
            found[new] = last, min(days[new], default=until)
    return found


def _missing(
    accounts: Iterable[Account],
    transactions: Iterable[Transaction],
    flows: tuple[MonthFlow, ...],
    today: date,
    heard: Mapping[UUID, date],
    unlisted: Set[UUID],
    used_before: set[UUID],
) -> dict[date, tuple[UUID, ...]]:
    """The accounts of each finished month that are not known for all of it."""
    first = first_days(accounts, transactions)
    known = known_until(accounts, transactions, today, heard)
    closed = {a.id: a.archived_at.date() for a in accounts if a.archived_at}
    used = _used(*flows) | used_before
    linked = used & heard.keys()
    # These are for spending, also when their bank stopped before it sent any.
    spending = {
        a.id
        for a in accounts
        if a.currency == "USD"
        and a.kind in (AccountType.CHECKING, AccountType.CREDIT_CARD)
    }
    silent = spending & heard.keys() - used
    continued = continued_accounts({a.id: a for a in accounts})
    rows = [row for row in transactions if not row.pending]
    posted = {
        (continued.get(row.account_id, row.account_id), row.posted_on.replace(day=1))
        for row in rows
    }
    # The newest transaction that no bank sent.
    filed: dict[UUID, date] = {}
    for row in rows:
        if row.account_id not in heard:
            account_id = continued.get(row.account_id, row.account_id)
            filed[account_id] = max(row.posted_on, filed.get(account_id, row.posted_on))
    # A file can go on after its bank stopped.
    outlived = {a for a, last in filed.items() if a in known and last > known[a]}
    known = {**known, **{a: filed[a] for a in outlived}}
    paid = _paid_before_its_history(accounts, transactions, flows, first)
    between = {
        account_id: (last, start)
        for account_id, (last, start) in _between_file_and_bank(
            accounts, transactions, closed
        ).items()
        if account_id in used and start - last > FIRST_DAYS
    }

    def ends_early(account_id: UUID, end: date) -> bool:
        day, last = closed.get(account_id), known[account_id]
        # A bank answers every day. Without one, few accounts have a transaction on the
        # last day of a month.
        by_bank = account_id in heard and account_id not in outlived
        early = last < (end if by_bank else end - FIRST_DAYS)
        if day is not None:
            # Nothing more can come from a closed account. But closing it does not bring
            # back what is missing until then. The last answer or transaction can be
            # from some days before.
            quiet = last < day - FIRST_DAYS
            return quiet and early and day >= month_shift(end, -1)
        return early

    def skipped(account_id: UUID, month: date) -> bool:
        # The file of one month can be forgotten and that of a later one be there.
        return (
            account_id in spending
            and account_id in filed
            and first[account_id] < month <= filed[account_id]
            and (account_id, month) not in posted
        )

    def waited_for(account_id: UUID, month: date) -> bool:
        # The owner can't close an account while its bank is connected.
        last = known[account_id].replace(day=1)
        return account_id not in unlisted or month <= month_shift(last, WAITED_FOR)

    found = {}
    for index, month in enumerate(flows[:-1]):
        after = flows[index + 1]
        end = after.month
        around = _used(*flows[max(index - WAITED_FOR, 0) : index + 2])
        around |= {account_id for account_id in linked if first[account_id] < end}
        around |= silent
        around = {
            account_id for account_id in around if waited_for(account_id, month.month)
        }
        found[month.month] = tuple(
            sorted(
                {a for a in _used(month, after) if first[a] >= month.month + FIRST_DAYS}
                | {a for a in around if ends_early(a, end) or skipped(a, month.month)}
                # A payment is mostly for what was bought in the month before.
                | paid.get(month.month, set())
                | paid.get(after.month, set())
                | {
                    account_id
                    for account_id, (last, start) in between.items()
                    if last < end - FIRST_DAYS and start >= month.month + FIRST_DAYS
                }
            )
        )
    return found
