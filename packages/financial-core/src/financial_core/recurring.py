"""Payments that come back every week, month or year. See ADR 0044.

They are worked out from the ledger whenever they are read. Only which ones the owner
dropped is stored. What is expected never enters income, spending or net worth.
"""

from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from enum import IntEnum, StrEnum
from itertools import count
from statistics import median, median_low
from uuid import UUID

from financial_core.accounts import Account, Money, continued_accounts
from financial_core.breakdown import month_shift, vendor_key
from financial_core.cash_flow import TransferDecision, cash_flow
from financial_core.ledger import Category, Transaction

CENT = Decimal("0.01")
# How often a merchant has to be paid. The owner approved three on 2026-12-27.
NEEDED = 3
NEEDED_YEARLY = 2
# Two amounts this close are similar, such as a price in another currency.
SIMILAR = Decimal("1.1")
# A new price, or the next bill, is at most this many times the one before.
CHANGED = Decimal(2)
# The next date and the usual bill come from this many of the newest payments.
RECENT = 6
# Banks can report a payment this much later than it usually comes.
LATE = timedelta(days=5)
# One that stopped is listed this long after it was due.
LISTED = timedelta(days=90)
# Without news from the account for longer than this, nothing is said about it.
SILENT = timedelta(days=62)
# So many rounds look for the payments of one merchant. Two or three are usual.
ROUNDS = 12
# Money back within this time undoes a payment of the same amount.
REFUNDED = timedelta(days=30)

# Their amounts vary from bill to bill.
BILLS = frozenset({Category.HOUSING, Category.UTILITIES, Category.LOAN_PAYMENTS})
# People go back to the same shop without having agreed to, so only one price counts.
SHOPPING = frozenset(
    {
        Category.GROCERIES,
        Category.DINING,
        Category.TRANSPORT,
        Category.SHOPPING,
        Category.TRAVEL,
    }
)
# These do not say whom the money went to.
NO_PAYEE = frozenset({Category.CASH_AND_CHECKS, Category.UNLINKED_CARDS})


class Rhythm(StrEnum):
    WEEKLY = "weekly"
    EVERY_TWO_WEEKS = "every_two_weeks"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    TWICE_A_YEAR = "twice_a_year"
    YEARLY = "yearly"

    @property
    def a_year(self) -> int:
        return _RULES[self].a_year

    @property
    def late(self) -> timedelta:
        """How long after the expected day it has not come."""
        return _RULES[self].slack + LATE

    def after(self, day: date, times: int = 1) -> date:
        """The same day of the week or month, some times later."""
        rule = _RULES[self]
        if rule.months:
            return month_shift(day, rule.months * times)
        return day + timedelta(days=rule.days * times)


@dataclass(frozen=True)
class _Rule:
    a_year: int
    # How far from the expected day it can come.
    slack: timedelta
    # How many payments a merchant can have each time before it is more like a shop.
    most: Decimal
    months: int = 0
    days: int = 0


_RULES = {
    Rhythm.WEEKLY: _Rule(52, timedelta(days=2), Decimal("1.25"), days=7),
    Rhythm.EVERY_TWO_WEEKS: _Rule(26, timedelta(days=3), Decimal("1.25"), days=14),
    Rhythm.MONTHLY: _Rule(12, timedelta(days=5), Decimal(3), months=1),
    Rhythm.QUARTERLY: _Rule(4, timedelta(days=10), Decimal(2), months=3),
    Rhythm.TWICE_A_YEAR: _Rule(2, timedelta(days=10), Decimal(2), months=6),
    Rhythm.YEARLY: _Rule(1, timedelta(days=10), Decimal(2), months=12),
}


@dataclass(frozen=True)
class RecurringPayment:
    rhythm: Rhythm
    # Oldest first.
    payments: tuple[Transaction, ...]
    # Whether it usually costs something else than the time before.
    varies: bool
    # What the next one probably costs.
    expected: Money
    # None when it seems to have stopped.
    next_on: date | None
    # The rows by which the owner dropped it, or an earlier part of it.
    dropped_by: frozenset[UUID]
    # Which time each payment was, because one can be missed.
    _times: tuple[int, ...]

    @property
    def id(self) -> UUID:
        """The ID of its first payment, which stays the same as it goes on."""
        return self.payments[0].id

    @property
    def name(self) -> str | None:
        return self.payments[-1].merchant

    @property
    def category(self) -> Category | UUID | None:
        return self.payments[-1].shown_category

    @property
    def amount(self) -> Money:
        """What the last one cost."""
        return _cost(self.payments[-1])

    @property
    def before(self) -> Money | None:
        """The price before the last payment, if that one had a new price."""
        earlier = _cost(self.payments[-2])
        return None if self.varies or earlier == self.amount else earlier

    @property
    def dropped(self) -> bool:
        return bool(self.dropped_by)

    @property
    def stopped(self) -> bool:
        return self.next_on is None

    @property
    def a_year(self) -> Money:
        return _usd(self.expected.amount * self.rhythm.a_year)

    @property
    def a_month(self) -> Money:
        """One that is not monthly is spread over the months."""
        return _usd(self.a_year.amount / 12)

    def due(self, start: date, end: date) -> Iterator[date]:
        """The expected days from start up to, but not including, end."""
        if self.next_on is None:
            return
        for time in count(1):
            day = _expected(self.rhythm, self.payments, self._times, time)
            if day >= end:
                return
            if day >= max(start, self.next_on):
                yield day


def due_payments(
    payments: Iterable[RecurringPayment], start: date, end: date
) -> list[tuple[date, RecurringPayment]]:
    """What is expected from start up to, but not including, end, soonest first.

    One that is late has its expected day, which can be in the past.
    """
    due = [(d, p) for p in payments if not p.dropped for d in p.due(start, end)]
    return sorted(due, key=lambda found: (found[0], found[1].id))


def recurring_payments(
    owner_id: UUID,
    accounts: Iterable[Account],
    transactions: Iterable[Transaction],
    decisions: Iterable[TransferDecision],
    today: date,
    *,
    last_day: date | None = None,
    heard: Mapping[UUID, date] | None = None,
    dropped: Collection[UUID] = (),
) -> list[RecurringPayment]:
    """Find the payments that come back, the most expensive first.

    Pass the whole ledger. Only rows that count as spending are looked at. Pass as
    heard the day until which each linked account is known. For the others, it is the
    day of their newest row. Pass as dropped one row of each payment that the owner
    dropped.
    """
    listed, _ = recurring_and_ended(
        owner_id,
        accounts,
        transactions,
        decisions,
        today,
        last_day=last_day,
        heard=heard,
        dropped=dropped,
    )
    return listed


def recurring_and_ended(
    owner_id: UUID,
    accounts: Iterable[Account],
    transactions: Iterable[Transaction],
    decisions: Iterable[TransferDecision],
    today: date,
    *,
    last_day: date | None = None,
    heard: Mapping[UUID, date] | None = None,
    dropped: Collection[UUID] = (),
) -> tuple[list[RecurringPayment], list[RecurringPayment]]:
    """The payments that recurring_payments lists, and those that ended before them.

    Those ended too long ago to be listed, or went on in another way.
    """
    accounts, transactions = list(accounts), list(transactions)
    end = (last_day or today) + timedelta(days=1)
    spent = cash_flow(owner_id, accounts, transactions, decisions, end=end).spent
    known = _known_until(accounts, transactions, today, heard or {})
    # Nothing more can come from a closed account.
    known |= {account.id: date.max for account in accounts if account.archived_at}

    merchants: dict[str, list[Transaction]] = defaultdict(list)
    for row in spent:
        key = vendor_key(row.merchant)
        if key and row.category not in NO_PAYEE:
            merchants[key].append(row)
    # These can be left out of spending since then.
    choices: dict[str, list[Transaction]] = defaultdict(list)
    for row in transactions:
        if row.id in dropped and (key := vendor_key(row.merchant)):
            choices[key].append(row)
    # The report moves rows of a typed-in account to the bank's account that goes on
    # with it. In the answer each keeps its own.
    own = {row.id: row.account_id for row in transactions}
    found: list[RecurringPayment] = []
    ended: list[RecurringPayment] = []
    for key, rows in merchants.items():
        here: list[RecurringPayment] = []
        every = list(_all_series(_without_refunds(rows)))
        drops = _drops(every, choices[key])
        for series, dropped_by in zip(every, drops, strict=True):
            until = known[series.rows[-1].account_id]
            due = _expected(series.rhythm, series.rows, series.times, 1)
            stopped = due + series.rhythm.late < until
            if not stopped and until < today - SILENT:
                continue
            payment = RecurringPayment(
                rhythm=series.rhythm,
                payments=tuple(
                    replace(row, account_id=own[row.id]) for row in series.rows
                ),
                varies=series.varies,
                expected=series.expected,
                next_on=None if stopped else _next(series, today),
                dropped_by=dropped_by,
                _times=tuple(series.times),
            )
            (ended if stopped and due < today - LISTED else here).append(payment)
        for payment in here:
            # One that goes on in another way has not stopped.
            goes_on = payment.stopped and any(
                not other.stopped
                and other.payments[0].posted_on > payment.payments[-1].posted_on
                for other in here
            )
            (ended if goes_on else found).append(payment)
    found.sort(key=lambda p: (-p.a_year.amount, p.name or "", p.id))
    return found, ended


def _usd(amount: Decimal) -> Money:
    return Money(amount.quantize(CENT, ROUND_HALF_UP), "USD")


def _cost(row: Transaction) -> Money:
    return Money(-row.amount.amount, "USD")


def _known_until(
    accounts: Iterable[Account],
    transactions: Iterable[Transaction],
    today: date,
    heard: Mapping[UUID, date],
) -> dict[UUID, date]:
    """Until when a payment from each account would be here."""
    continued = continued_accounts({a.id: a for a in accounts})
    known: dict[UUID, date] = dict(heard)
    for row in transactions:
        if not row.pending:
            account_id = continued.get(row.account_id, row.account_id)
            if account_id not in heard:
                newest = known.get(account_id, row.posted_on)
                known[account_id] = max(newest, row.posted_on)
    return {account_id: min(day, today) for account_id, day in known.items()}


def _without_refunds(rows: Iterable[Transaction]) -> list[Transaction]:
    """The payments of one merchant, without those that it paid back in full."""
    paid: list[Transaction] = []
    # On the same day, the money can only have come back after it was paid.
    for row in sorted(rows, key=lambda r: (r.posted_on, r.amount.amount > 0)):
        if row.amount.amount < 0:
            paid.append(row)
            continue
        for index in range(len(paid) - 1, -1, -1):
            if paid[index].posted_on < row.posted_on - REFUNDED:
                break
            if _cost(paid[index]) == row.amount:
                del paid[index]
                break
    return paid


class _Link(IntEnum):
    """How the amounts of two payments compare, the closest first."""

    SAME = 1
    SIMILAR = 2
    CHANGED = 3


@dataclass(frozen=True)
class _Series:
    rhythm: Rhythm
    rows: Sequence[Transaction]
    times: Sequence[int]
    # Between each payment and the next.
    links: Sequence[_Link]
    bill: bool

    @property
    def similar(self) -> Decimal:
        """How far apart two of its amounts can be without being a new price."""
        return CHANGED if self.bill else SIMILAR

    @property
    def varies(self) -> bool:
        links = self.links[1 - RECENT :]
        return len(links) > 1 and 2 * links.count(_Link.SAME) < len(links)

    @property
    def expected(self) -> Money:
        if self.varies and self.bill:
            return _usd(median(-r.amount.amount for r in self.rows[-RECENT:]))
        return _cost(self.rows[-1])


def _expected(
    rhythm: Rhythm, rows: Sequence[Transaction], times: Sequence[int], time: int
) -> date:
    """The day of a later time, the first or second or so after the last payment.

    Each recent payment names a day, and the middle one counts. So a late payment moves
    nothing, and the 31st stays the 31st after a shorter month.
    """
    recent = list(zip(rows, times, strict=True))[-RECENT:]
    return median_low(
        rhythm.after(row.posted_on, times[-1] - at + time) for row, at in recent
    )


def _next(series: _Series, today: date) -> date:
    """The first day on which it is not late yet."""
    for time in count(1):
        day = _expected(series.rhythm, series.rows, series.times, time)
        if day + series.rhythm.late >= today:
            return day
    raise AssertionError


def _kind(row: Transaction) -> Category | None:
    # The owner's own category does not say what kind of spending it is.
    if row.own_category:
        return row.provider_category or row.automatic_category
    return row.category


def _drops(
    every: Sequence[_Series], choices: Iterable[Transaction]
) -> list[frozenset[UUID]]:
    """The choices of the owner that drop each series of one merchant.

    A choice is one row. It covers the series with that row, and those that go on after
    it, because a habit that skips some weeks is soon more than one series.
    """
    drops: list[set[UUID]] = [set() for _ in every]
    where = {row.id: at for at, series in enumerate(every) for row in series.rows}
    for row in choices:
        at = where.get(row.id)
        if at is None:
            # That row was left out or paid back. The rest of its series is still here.
            fits = [
                (fit, at)
                for at, series in enumerate(every)
                if (fit := _lost(row, series))
            ]
            if not fits:
                continue
            _, at = min(fits)
        drops[at].add(row.id)
    order = sorted(range(len(every)), key=lambda at: every[at].rows[0].posted_on)
    for place, at in enumerate(order):
        for earlier in order[:place]:
            if drops[earlier] and _goes_on(every[earlier], every[at].rows[0]):
                drops[at] |= drops[earlier]
    return [frozenset(ids) for ids in drops]


def _ratio(one: Transaction, two: Transaction) -> Decimal:
    first, second = -one.amount.amount, -two.amount.amount
    if min(first, second) <= 0:
        return Decimal("Infinity")
    return max(first, second) / min(first, second)


def _goes_on(series: _Series, row: Transaction) -> bool:
    """Whether a later payment is still this one, although it is in another series.

    One that begins before this one is due again is something else.
    """
    due = _expected(series.rhythm, series.rows, series.times, 1)
    slack = _RULES[series.rhythm].slack
    ratio = _ratio(series.rows[-1], row)
    if ratio <= series.similar:
        return due - slack <= row.posted_on <= due + LISTED
    # Another new price, right after the last one.
    return ratio <= CHANGED and abs(row.posted_on - due) <= slack


def _lost(row: Transaction, series: _Series) -> tuple[Decimal, timedelta] | None:
    """How well this row fits where the series has none, the best fit first."""
    days = [paid.posted_on for paid in series.rows]
    at = bisect_right(days, row.posted_on)
    if at == len(days) or (at and series.times[at] - series.times[at - 1] == 1):
        return None
    ratio = _ratio(row, series.rows[at])
    # The next one can be missing too.
    apart = min(
        abs(series.rhythm.after(row.posted_on, time) - days[at]) for time in (1, 2)
    )
    if ratio > series.similar or apart > _RULES[series.rhythm].slack:
        return None
    return ratio, apart


def _all_series(rows: list[Transaction]) -> Iterator[_Series]:
    """Take the longest series of one merchant, then the longest of what is left."""
    for _ in range(ROUNDS):
        if len(rows) < NEEDED_YEARLY:
            return
        found = [series for rhythm in Rhythm for series in _series(rows, rhythm)]
        if not found:
            return
        found.sort(key=lambda s: (len(s.rows), s.rows[-1].posted_on), reverse=True)
        taken: set[UUID] = set()
        for series in found:
            ids = {row.id for row in series.rows}
            if taken.isdisjoint(ids):
                yield series
                taken |= ids
        rows = [row for row in rows if row.id not in taken]


def _series(rows: Sequence[Transaction], rhythm: Rhythm) -> Iterator[_Series]:
    rule = _RULES[rhythm]
    span = rows[-1].posted_on - rows[0].posted_on
    each_time = Decimal(span.days * rule.a_year) / 365 + 1
    # At a shop, chance finds equal amounts at almost any distance.
    shop = len(rows) > rule.most * each_time + 1
    if shop:
        if rhythm != Rhythm.MONTHLY:
            return
        # A fare that is paid every day is none, and has very many pairs to compare.
        times = Counter(row.amount.amount for row in rows)
        rows = [r for r in rows if times[r.amount.amount] <= 4 * (each_time + 1)]
        if not rows:
            return
    kind = _kind(rows[-1])
    bill = kind in BILLS and not shop
    needed = NEEDED_YEARLY if rhythm == Rhythm.YEARLY else NEEDED
    chains = _Chains(rows, rhythm, bill, shop, shop or kind in SHOPPING)
    for series in chains.series():
        steady = longest = 1
        for link, time, before in zip(
            series.links, series.times[1:], series.times, strict=False
        ):
            good = time - before == 1 and (bill or link != _Link.CHANGED)
            steady = steady + 1 if good else 1
            longest = max(longest, steady)
        if longest >= needed + shop and not _crowded(
            rows, series, Decimal("1.25") if shop else rule.most
        ):
            yield series


def _crowded(rows: Iterable[Transaction], series: _Series, most: Decimal) -> bool:
    """Whether the same amount is paid much more often than that, such as a fare."""
    first, last = series.rows[0].posted_on, series.rows[-1].posted_on
    amounts = {row.amount.amount for row in series.rows}
    same = sum(
        row.amount.amount in amounts and first <= row.posted_on <= last for row in rows
    )
    return same > most * len(series.rows) + 1


class _Chains:
    """Link each payment to the one that follows it in a rhythm."""

    def __init__(
        self,
        rows: Sequence[Transaction],
        rhythm: Rhythm,
        bill: bool,
        shop: bool,
        one_price: bool,
    ) -> None:
        self._rows = rows
        self._rhythm = rhythm
        self._bill = bill
        self._shop = shop
        self._one_price = one_price
        # The index of the next payment, how they compare and how many times later.
        self._after: dict[int, tuple[int, _Link, int]] = {}
        self._into: dict[int, _Link] = {}
        same: dict[Decimal, list[int]] = defaultdict(list)
        for index, row in enumerate(rows):
            same[row.amount.amount].append(index)
        # The closest amounts come first, so that a series never goes on in another
        # one that has its own next payment. A missed time comes last.
        for times in (1, 2):
            for amounts in same.values():
                self._link(_Link.SAME, times, amounts, amounts)
            for link in (_Link.SIMILAR, _Link.CHANGED):
                if link == _Link.SIMILAR and one_price:
                    continue
                ends = [i for i in range(len(rows)) if i not in self._after]
                starts = [i for i in range(len(rows)) if i not in self._into]
                if shop:
                    # Any other price was paid at least twice.
                    ends = [i for i in ends if i in self._into]
                    starts = [i for i in starts if i in self._after]
                self._link(link, times, ends, starts)

    def _link(
        self, link: _Link, times: int, ends: Sequence[int], starts: Sequence[int]
    ) -> None:
        """Link those that fit, the ones closest to the expected day first."""
        if len(starts) == 1 and starts == ends:
            return
        slack = _RULES[self._rhythm].slack
        days = [self._rows[i].posted_on for i in starts]
        pairs = []
        for one in ends:
            target = self._rhythm.after(self._rows[one].posted_on, times)
            first = bisect_left(days, target - slack)
            last = bisect_right(days, target + slack)
            for two, day in zip(starts[first:last], days[first:last], strict=True):
                if self._compare(one, two) == link:
                    apart = (
                        self._rows[one].amount.amount - self._rows[two].amount.amount
                    )
                    pairs.append((abs(day - target), abs(apart), one, two))
        for _, _, one, two in sorted(pairs):
            if one in self._after or two in self._into:
                continue
            if link != _Link.CHANGED or self._can_change(one, two):
                self._after[one] = two, link, times
                self._into[two] = link

    def _compare(self, first: int, second: int) -> _Link | None:
        one, two = (-self._rows[i].amount.amount for i in (first, second))
        if one == two:
            return _Link.SAME
        ratio = max(one, two) / min(one, two)
        if ratio <= SIMILAR and not self._one_price:
            return _Link.SIMILAR
        return _Link.CHANGED if ratio <= CHANGED else None

    def _can_change(self, one: int, two: int) -> bool:
        """Whether this can be a new price. The one before has to have lasted."""
        after = self._after.get(two)
        return self._bill or (
            self._into.get(one) != _Link.CHANGED
            and (after is None or after[1] != _Link.CHANGED)
        )

    def series(self) -> Iterator[_Series]:
        for start in range(len(self._rows)):
            if start in self._after and start not in self._into:
                yield from self._from(start)

    def _from(self, index: int) -> Iterator[_Series]:
        indexes, links, steps = [index], [], []
        while index in self._after:
            index, link, times = self._after[index]
            indexes.append(index)
            links.append(link)
            steps.append(times)
        # When every second time is missed, it is not that rhythm any more.
        cuts: list[int] = []
        for end in range(1, len(steps)):
            if steps[end - 1] == steps[end] == 2 and end not in cuts:
                cuts.append(end + 1)
        for start, end in zip([0, *cuts], [*cuts, len(indexes)], strict=True):
            at = [sum(steps[start:i]) for i in range(start, end)]
            yield _Series(
                self._rhythm,
                [self._rows[i] for i in indexes[start:end]],
                at,
                links[start : end - 1],
                self._bill,
            )
