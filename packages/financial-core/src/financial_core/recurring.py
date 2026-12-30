"""Payments that come back every week, month or year. See ADR 0044.

They are worked out from the ledger whenever they are read. Only which ones the owner
dropped is stored. What is expected never enters income, spending or net worth.
"""

from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from enum import IntEnum
from functools import partial
from itertools import count, takewhile
from statistics import median, median_low
from uuid import UUID

from financial_core.accounts import Account, Money, continued_accounts
from financial_core.breakdown import vendor_key
from financial_core.cash_flow import TransferDecision, cash_flow
from financial_core.ledger import Category, Transaction
from financial_core.rhythms import RULES, Rhythm
from financial_core.schedules import (
    BILLS,
    CENT,
    CHANGED,
    RECENT,
    SIMILAR,
    Claim,
    Schedule,
    claims,
    cost,
    ratio,
    without_refunds,
)

# How often a merchant has to be paid. The owner approved three on 2026-12-27.
NEEDED = 3
NEEDED_YEARLY = 2
# One that stopped is listed this long after it was due.
LISTED = timedelta(days=90)
# Without news from the account for longer than this, nothing is said about it.
SILENT = timedelta(days=62)
# So many rounds look for the payments of one merchant. Two or three are usual.
ROUNDS = 12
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
    # The expected day of the next time after the last payment, the second and so on.
    _day: Callable[[int], date] = field(compare=False, repr=False)
    # Set when the owner said how often it comes. See ADR 0048.
    schedule: Schedule | None = None

    @property
    def id(self) -> UUID:
        """The ID of its first payment, which stays the same as it goes on.

        One with a schedule has the ID of that.
        """
        return self.schedule.id if self.schedule else self.payments[0].id

    @property
    def name(self) -> str | None:
        return self.payments[-1].merchant

    @property
    def category(self) -> Category | UUID | None:
        return self.payments[-1].shown_category

    @property
    def amount(self) -> Money:
        """What the last one cost."""
        return cost(self.payments[-1])

    @property
    def before(self) -> Money | None:
        """The price before the last payment, if that one had a new price."""
        if len(self.payments) == 1:
            return None
        earlier = cost(self.payments[-2])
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

    @property
    def following(self) -> date:
        """The next expected day after the payments, also if it has stopped."""
        return self._day(1)

    def due(self, start: date, end: date) -> Iterator[date]:
        """The expected days from start up to, but not including, end."""
        if self.next_on is None:
            return
        for time in count(1):
            day = self._day(time)
            if day >= end:
                return
            if day >= max(start, self.next_on):
                yield day

    def given_up(self, today: date) -> Iterator[date]:
        """The expected days on which it never came, so that nobody waits any more.

        They can still be ahead if its account was closed.
        """
        if self.next_on is None:
            yield from (self._day(time) for time in range(1, self._waited + 1))
            return
        for time in count(1):
            day = self._day(time)
            if day + self.rhythm.late >= today or day >= self.next_on:
                return
            yield day

    def after_all(self, end: date) -> Iterator[date]:
        """The later days up to end on which one that has stopped can still come."""
        if self.next_on is None:
            days = (self._day(time) for time in count(self._waited + 1))
            yield from takewhile(lambda day: day < end, days)

    def closed(self, today: date) -> bool:
        """Whether nobody waits for it because its account was closed."""
        given_up_after = self._day(self._waited) + self.rhythm.late
        return self.stopped and given_up_after >= today

    @property
    def _waited(self) -> int:
        """One with a schedule stops at the second missed time, others at the first."""
        return 2 if self.schedule else 1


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
    schedules: Collection[Schedule] = (),
) -> list[RecurringPayment]:
    """Find the payments that come back, the most expensive first.

    Pass the whole ledger. Only rows that count as spending are looked at. Pass as
    heard the day until which each linked account is known. For the others, it is the
    day of their newest row. Pass as dropped one row of each payment that the owner
    dropped. What belongs to a schedule of the owner is not looked at.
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
        schedules=schedules,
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
    schedules: Collection[Schedule] = (),
) -> tuple[list[RecurringPayment], list[RecurringPayment]]:
    """The payments that recurring_payments lists, and those that ended before them.

    Those ended too long ago to be listed, or went on in another way.
    """
    accounts, transactions = list(accounts), list(transactions)
    end = (last_day or today) + timedelta(days=1)
    spent = cash_flow(owner_id, accounts, transactions, decisions, end=end).spent
    known = known_until(accounts, transactions, today, heard or {})
    # Nothing more can come from a closed account.
    known |= {account.id: date.max for account in accounts if account.archived_at}

    # The report moves rows of a typed-in account to the bank's account that goes on
    # with it. In the answer each keeps its own.
    own = {row.id: row.account_id for row in transactions}
    found: list[RecurringPayment] = []
    ended: list[RecurringPayment] = []
    claimed: set[UUID] = set()
    for claim in claims(schedules, transactions, spent):
        claimed |= {row.id for row in claim.rows}
        until = known[claim.rows[-1].account_id]
        # A closed account can't have missed what is still to come, perhaps elsewhere.
        found.append(_scheduled(claim, own, min(until, today), today))

    merchants: dict[str, list[Transaction]] = defaultdict(list)
    for row in spent:
        if row.id in claimed:
            continue
        key = vendor_key(row.merchant)
        if key and row.category not in NO_PAYEE:
            merchants[key].append(row)
    # These can be left out of spending since then.
    choices: dict[str, list[Transaction]] = defaultdict(list)
    for row in transactions:
        # One with a schedule is recurring, whatever the owner said before.
        if (
            row.id in dropped
            and row.id not in claimed
            and (key := vendor_key(row.merchant))
        ):
            choices[key].append(row)
    for key, rows in merchants.items():
        here: list[RecurringPayment] = []
        every = list(_all_series(without_refunds(rows)))
        drops = _drops(every, choices[key])
        for series, dropped_by in zip(every, drops, strict=True):
            until = known[series.rows[-1].account_id]
            due = _expected(series.rhythm, series.rows, series.times, 1)
            stopped = due + series.rhythm.late < until
            if not stopped and until < today - SILENT:
                continue
            payment = RecurringPayment(
                rhythm=series.rhythm,
                payments=_with_own_accounts(series.rows, own),
                varies=series.varies,
                expected=series.expected,
                next_on=None if stopped else _next(series, today),
                dropped_by=dropped_by,
                _day=partial(_expected, series.rhythm, series.rows, series.times),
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


def _with_own_accounts(
    rows: Iterable[Transaction], own: Mapping[UUID, UUID]
) -> tuple[Transaction, ...]:
    return tuple(replace(row, account_id=own[row.id]) for row in rows)


def _scheduled(
    claim: Claim, own: Mapping[UUID, UUID], until: date, today: date
) -> RecurringPayment:
    """The owner says how it goes on, whatever the ledger looks like."""
    schedule = replace(claim.schedule, month_day=claim.month_day)
    first = claim.next_time
    next_on = None
    if not schedule.stopped_on and not claim.missed(until):
        next_on = next(
            day
            for time in count(first)
            if (day := claim.day(time)) + schedule.rhythm.late >= today
        )
    return RecurringPayment(
        rhythm=schedule.rhythm,
        payments=_with_own_accounts(claim.rows, own),
        varies=schedule.varies,
        expected=claim.expected,
        next_on=next_on,
        dropped_by=frozenset(),
        _day=lambda time: claim.day(first + time - 1),
        schedule=schedule,
    )


def _usd(amount: Decimal) -> Money:
    return Money(amount.quantize(CENT, ROUND_HALF_UP), "USD")


def known_until(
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
        return cost(self.rows[-1])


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


def _goes_on(series: _Series, row: Transaction) -> bool:
    """Whether a later payment is still this one, although it is in another series.

    One that begins before this one is due again is something else.
    """
    due = _expected(series.rhythm, series.rows, series.times, 1)
    slack = RULES[series.rhythm].slack
    change = ratio(series.rows[-1], row)
    if change <= series.similar:
        return due - slack <= row.posted_on <= due + LISTED
    # Another new price, right after the last one.
    return change <= CHANGED and abs(row.posted_on - due) <= slack


def _lost(row: Transaction, series: _Series) -> tuple[Decimal, timedelta] | None:
    """How well this row fits where the series has none, the best fit first."""
    days = [paid.posted_on for paid in series.rows]
    at = bisect_right(days, row.posted_on)
    if at == len(days) or (at and series.times[at] - series.times[at - 1] == 1):
        return None
    change = ratio(row, series.rows[at])
    # The next one can be missing too.
    apart = min(
        abs(series.rhythm.after(row.posted_on, time) - days[at]) for time in (1, 2)
    )
    if change > series.similar or apart > RULES[series.rhythm].slack:
        return None
    return change, apart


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
    rule = RULES[rhythm]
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
        slack = RULES[self._rhythm].slack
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
