"""Bills whose schedule the owner set. See ADR 0048.

The owner picks payments and says how often they come. Others that fit belong to the
bill too, and that is worked out whenever it is read. A schedule never changes a
transaction.
"""

import re
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from itertools import count
from statistics import median, median_low
from typing import Protocol
from uuid import UUID

from financial_core.accounts import Money
from financial_core.breakdown import month_shift, vendor_key
from financial_core.ledger import Category, Transaction
from financial_core.rhythms import RULES, Rhythm

CENT = Decimal("0.01")
# Two amounts this close are similar, such as a price in another currency.
SIMILAR = Decimal("1.1")
# A new price, or the next bill, is at most this many times the one before.
CHANGED = Decimal(2)
# The usual bill comes from this many of the newest payments.
RECENT = 6
# After so many missed times in a row, a bill has stopped.
MISSED = 2
# Money back within this time undoes a payment of the same amount.
REFUNDED = timedelta(days=30)
# Their amounts vary from bill to bill.
BILLS = frozenset({Category.HOUSING, Category.UTILITIES, Category.LOAN_PAYMENTS})
# Banks send at most two years.
LOOK_BACK = 24
MAX_CANDIDATES = 60

# How far from the expected day a payment can come.
_SLACK = {
    Rhythm.WEEKLY: timedelta(days=3),
    Rhythm.EVERY_TWO_WEEKS: timedelta(days=5),
    Rhythm.MONTHLY: timedelta(days=10),
    Rhythm.QUARTERLY: timedelta(days=20),
    Rhythm.TWICE_A_YEAR: timedelta(days=20),
    Rhythm.YEARLY: timedelta(days=20),
}
_MONTHS = re.compile(
    r"jan(uary)?|feb(ruary)?|mar(ch)?|apr(il)?|may|june?|july?|aug(ust)?"
    r"|sept?(ember)?|oct(ober)?|nov(ember)?|dec(ember)?"
)
# They say how something was paid, and never to whom.
_ANYONE = frozenset(
    "ach autopay bill billpay card check checkcard co com company corp debit des "
    "direct ebill epay id inc llc mobile monthly of on online pay paymt payment "
    "payments pmt pos ppd purchase recurring the web withdrawal www".split()
)


@dataclass(frozen=True)
class Schedule:
    id: UUID
    rhythm: Rhythm
    # When the next one was expected when it was saved. All other days follow from it.
    due_on: date
    # Whether it costs something else each time.
    varies: bool
    # The payments that the owner picked.
    chosen: frozenset[UUID]
    # Those that seemed to fit, but the owner said that they don't belong to it.
    refused: frozenset[UUID] = frozenset()
    # What the next one costs, if the owner said so.
    amount: Money | None = None
    stopped_on: date | None = None
    # The day that is meant if due_on is the last one of a shorter month.
    month_day: int | None = None
    # Among all of the owner's. The one that was saved last gets its payments last.
    turn: int = 0


@dataclass(frozen=True)
class Claim:
    """The payments that belong to a schedule, oldest first."""

    schedule: Schedule
    rows: tuple[Transaction, ...]
    # Which expected day each payment was for. The next one after saving is 0.
    _times: tuple[int, ...]
    month_day: int

    def day(self, time: int) -> date:
        return _day(self.schedule, self.month_day, time)

    @property
    def next_time(self) -> int:
        """The first one that is still expected."""
        return max(0, *(time + 1 for time in self._times))

    def missed(self, until: date) -> bool:
        """Whether it did not come the last times, if everything until then is known."""
        last = self.day(self.next_time + MISSED - 1)
        return last + self.schedule.rhythm.late < until

    @property
    def expected(self) -> Money:
        if self.schedule.varies:
            costs = [cost(row).amount for row in self.rows[-RECENT:]]
            return Money(median(costs).quantize(CENT, ROUND_HALF_UP), "USD")
        if self.schedule.amount and self._times[-1] < 0:
            return self.schedule.amount
        return cost(self.rows[-1])


def cost(row: Transaction) -> Money:
    return Money(-row.amount.amount, "USD")


def _day(schedule: Schedule, month_day: int, time: int) -> date:
    rule = RULES[schedule.rhythm]
    if not rule.months:
        return schedule.due_on + timedelta(days=rule.days * time)
    # The 31st is the last day of a shorter month, and the 31st again after it.
    first = month_shift(schedule.due_on.replace(day=1), rule.months * time)
    end = month_shift(first, 1) - timedelta(days=1)
    return first.replace(day=min(month_day, end.day))


def _month_day(schedule: Schedule, rows: Iterable[Transaction]) -> int:
    """The last day of a shorter month can stand for a later one.

    That is the day that most payments came on, so a late one says nothing.
    """
    day = schedule.due_on
    if (day + timedelta(days=1)).day != 1:
        return day.day
    if schedule.month_day:
        return max(day.day, schedule.month_day)
    paid = [row.posted_on for row in rows]

    def fits(month_day: int) -> int:
        ends = (month_shift(p.replace(day=1), 1) - timedelta(days=1) for p in paid)
        return sum(
            p.day == min(month_day, end.day) for p, end in zip(paid, ends, strict=True)
        )

    later = {p.day for p in paid if p.day > day.day}
    if not later or fits(day.day) >= max(fits(each) for each in later):
        return day.day
    return max(later, key=lambda each: (fits(each), each))


def follow(
    schedule: Schedule, rows: Collection[Transaction], today: date
) -> tuple[date, int]:
    """The next day after these payments, and the day of the month that is meant.

    It keeps the day that the owner set, whenever the payments were posted.
    """
    month_day = _month_day(schedule, rows)
    known = [row for row in rows if row.id in schedule.chosen]
    times = expected_times(known, rows, lambda day: _nearest(schedule, month_day, day))
    return next(
        (day, month_day)
        for time in count(max(times.values()) + 1)
        if (day := _day(schedule, month_day, time)) + schedule.rhythm.late >= today
    )


def change_rhythm(
    schedule: Schedule, rhythm: Rhythm, rows: Collection[Transaction], today: date
) -> tuple[date, int | None]:
    """The next day at another rhythm, and the day of the month that is meant.

    It is counted from the payments, but the day of the month that the owner set stays.
    """
    guess = suggestion(rows, today, rhythm).due_on
    if not RULES[schedule.rhythm].months or not RULES[rhythm].months:
        return guess, None
    month_day = _month_day(schedule, rows)
    around = replace(schedule, rhythm=Rhythm.MONTHLY, due_on=guess)
    last = max(row.posted_on for row in rows)
    days = (_day(around, month_day, time) for time in (-1, 0, 1))
    return min(
        (day for day in days if day > last and day + rhythm.late >= today),
        key=lambda day: abs(day - guess),
    ), month_day


def _nearest(schedule: Schedule, month_day: int, day: date) -> int:
    """The time whose expected day is closest."""
    period = 365 / schedule.rhythm.a_year
    about = round((day - schedule.due_on).days / period)
    return min(
        range(about - 1, about + 2),
        key=lambda time: (abs(_day(schedule, month_day, time) - day), time),
    )


def expected_times(
    chosen: Iterable[Transaction],
    rows: Iterable[Transaction],
    nearest: Callable[[date], int],
) -> dict[UUID, int]:
    """Which expected day each payment was for. The next one after the save is 0.

    What the owner picked was paid before that one. If a picked payment is closest to
    it all the same, it was for the day before, and so on for all that are older.
    """
    chosen = list(chosen)
    last = max((row.posted_on for row in chosen), default=date.min)
    close = {day: nearest(day) for day in {row.posted_on for row in (*chosen, *rows)}}
    moved = max([0, *(close[row.posted_on] + 1 for row in chosen)])
    return {
        row.id: close[row.posted_on] - (moved if row.posted_on <= last else 0)
        for row in rows
    }


def payee_words(merchant: str | None) -> frozenset[str]:
    """The words of a description that can name whom the money went to."""
    return frozenset(
        word
        for word in (vendor_key(merchant) or "").split()
        if len(word) > 2 and word not in _ANYONE and not _MONTHS.fullmatch(word)
    )


def _names_nobody(name: str) -> bool:
    """Such as a check, whose number is all that tells it apart from the others."""
    return all(word in _ANYONE or _MONTHS.fullmatch(word) for word in name.split())


class Payee:
    """Whom the picked payments went to, or came from.

    That is by the words that all their descriptions have. Without such a word, each
    description stands for itself.
    """

    def __init__(
        self,
        rows: Iterable[Transaction],
        words_of: Callable[[str | None], frozenset[str]] = payee_words,
    ) -> None:
        rows = list(rows)
        self._names = {
            name
            for row in rows
            if (name := vendor_key(row.merchant)) and not _names_nobody(name)
        }
        words = [words_of(row.merchant) for row in rows]
        shared = frozenset.intersection(*words)
        self._words = {shared} if shared else set(words) - {frozenset()}

    def fits(self, name: str | None, words: frozenset[str]) -> bool:
        return name in self._names or any(each <= words for each in self._words)


def ratio(one: Transaction, two: Transaction) -> Decimal:
    return times_as_much(-one.amount.amount, -two.amount.amount)


def times_as_much(one: Decimal, two: Decimal) -> Decimal:
    if min(one, two) <= 0:
        return Decimal("Infinity")
    return max(one, two) / min(one, two)


def without_refunds(rows: Iterable[Transaction]) -> list[Transaction]:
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
            if cost(paid[index]) == row.amount:
                del paid[index]
                break
    return paid


def claims(
    schedules: Iterable[Schedule],
    transactions: Iterable[Transaction],
    spent: Iterable[Transaction],
) -> list[Claim]:
    """Give each schedule its payments. No payment belongs to two of them.

    Pass the whole ledger, and of it what counts as spending. A schedule without any
    payment is left out, because nothing says whom it is for.
    """
    schedules = sorted(schedules, key=lambda s: (s.turn, s.id))
    if not schedules:
        return []
    known = {row.id: row for row in transactions}
    # Looked at once, because a long history has few descriptions but many rows.
    merchants: dict[str | None, list[Transaction]] = {}
    for row in spent:
        merchants.setdefault(row.merchant, []).append(row)
    names = {each: (vendor_key(each), payee_words(each)) for each in merchants}
    taken = {row_id for schedule in schedules for row_id in schedule.chosen}
    found = []
    for schedule in schedules:
        chosen = [known[row_id] for row_id in schedule.chosen if row_id in known]
        if not chosen:
            continue
        payee = Payee(chosen)
        # One that the owner picked by hand can have any description.
        fitting = {name for name, facts in names.items() if payee.fits(*facts)}
        own = {row.merchant for row in chosen} - fitting
        rows = without_refunds(
            row
            for name in fitting | (own & merchants.keys())
            for row in merchants[name]
            if name in fitting or row.id in schedule.chosen
        )
        claim = _claim(schedule, chosen, rows, taken)
        if claim:
            taken |= {row.id for row in claim.rows}
            found.append(claim)
    return found


def _claim(
    schedule: Schedule,
    chosen: Sequence[Transaction],
    rows: Sequence[Transaction],
    taken: Collection[UUID],
) -> Claim | None:
    month_day = _month_day(schedule, chosen)
    pairs = fill(
        rows,
        chosen,
        schedule,
        taken,
        day=lambda time: _day(schedule, month_day, time),
        nearest=lambda day: _nearest(schedule, month_day, day),
        slack=_SLACK[schedule.rhythm],
        paid=lambda row: -row.amount.amount,
        until=schedule.stopped_on,
    )
    if not pairs:
        return None
    return Claim(
        schedule,
        tuple(row for row, _ in pairs),
        tuple(time for _, time in pairs),
        month_day,
    )


class Chosen(Protocol):
    """What the owner said about something that comes back."""

    @property
    def chosen(self) -> frozenset[UUID]: ...
    @property
    def refused(self) -> frozenset[UUID]: ...
    @property
    def varies(self) -> bool: ...
    @property
    def amount(self) -> Money | None: ...


def closest_to_usual(
    groups: Collection[Sequence[Transaction]], paid: Callable[[Transaction], Decimal]
) -> list[Transaction]:
    """One of each group, which has what was paid at one time.

    What is split has its largest part, and with something else beside it, such as a
    bonus, it is the one that is most like the others.
    """
    if not groups:
        return []
    usual = median(max(map(paid, group)) for group in groups)
    return [
        min(group, key=lambda row: (times_as_much(paid(row), usual), -paid(row)))
        for group in groups
    ]


def fill(
    rows: Sequence[Transaction],
    chosen: Iterable[Transaction],
    said: Chosen,
    taken: Collection[UUID],
    *,
    day: Callable[[int], date],
    nearest: Callable[[date], int],
    slack: timedelta,
    paid: Callable[[Transaction], Decimal],
    until: date | None = None,
) -> list[tuple[Transaction, int]]:
    """The rows that belong to it, oldest first, each with its expected time.

    The picked ones always do. Each other time takes the row that fits best. Pass as
    chosen all picked ones, also those that don't count, and as paid what a row is
    worth, above zero if it counts.
    """
    times = expected_times(chosen, rows, nearest)
    apart = {on: abs(on - day(nearest(on))) for on in {row.posted_on for row in rows}}
    held: dict[int, list[Transaction]] = {}
    others: dict[int, list[Transaction]] = {}
    for row in rows:
        group = held if row.id in said.chosen else others
        group.setdefault(times[row.id], []).append(row)
    if not held:
        return []
    # The one that says how much it is, where the owner picked more for one time.
    main = dict(zip(held, closest_to_usual(held.values(), paid), strict=True))

    def ratio_of(one: Transaction, two: Transaction) -> Decimal:
        return times_as_much(paid(one), paid(two))

    typed = None if said.varies or not said.amount else said.amount.amount

    def known(time: int, near: int) -> list[Decimal]:
        """The amounts that the payment for this time can be like."""
        last = main[near]
        amounts = [paid(last)]
        if typed is None:
            return amounts
        # A later payment takes the place of the typed amount.
        if near < 0 <= time:
            amounts.append(typed)
        # What fit only because the owner typed it can be a single one, such as a
        # bonus, or the new price. So the amounts on both sides of that change count.
        earlier = max((t for t in held if t < near), default=None)
        if earlier is not None:
            before = main[earlier]
            like_typed = min(times_as_much(paid(row), typed) for row in (last, before))
            if ratio_of(last, before) > CHANGED >= like_typed:
                amounts.append(paid(before))
        return amounts

    def fit(time: int, near: int) -> Transaction | None:
        """The payment for this time, if one fits. The closest amount comes first."""
        amounts = known(time, near)
        beside = [row for at in others.keys() & held for row in others[at]]
        beside = [row for row in beside if row.id not in own]

        def changed(row: Transaction) -> Decimal:
            return min(times_as_much(paid(row), amount) for amount in amounts)

        earlier = max((t for t in held if t < near), default=None)

        def usual(row: Transaction, other: Transaction) -> bool:
            """Whether the other one is what came last, and an odd one was picked."""
            if earlier is None or times[other.id] != near:
                return False
            return ratio_of(row, main[earlier]) <= ratio_of(row, other)

        def elsewhere(row: Transaction) -> bool:
            """Whether it is like what the payee charged beside this one."""
            return any(
                ratio_of(row, other) < changed(row) and not usual(row, other)
                for other in beside
            )

        fits = [
            (changed(row), apart[row.posted_on], row.id, row)
            for row in others[time]
            if row.id not in taken
            and row.id not in said.refused
            and apart[row.posted_on] <= slack
            and not (until and row.posted_on > until)
            and changed(row) <= CHANGED
            # What the payee also charged beside this bill is something else.
            and not elsewhere(row)
        ]
        return min(fits)[-1] if fits else None

    start = min(held)
    own = set(said.chosen)
    # From the first picked payment on, then back from it.
    later = sorted(time for time in others if time > start)
    earlier = sorted((time for time in others if time < start), reverse=True)
    for time in (*later, *earlier):
        if time in held:
            continue
        near = max(t for t in held if t < time) if time > start else min(held)
        if best := fit(time, near):
            held[time] = [best]
            main[time] = best
            own.add(best.id)
    return sorted(
        ((row, time) for time, here in held.items() for row in here),
        key=lambda pair: (pair[0].posted_on, pair[1], pair[0].id),
    )


@dataclass(frozen=True)
class Suggestion:
    rhythm: Rhythm
    due_on: date
    varies: bool


def differ(rows: Iterable[Transaction]) -> bool:
    """Whether a bill with these payments seems to vary."""
    return len({row.amount.amount for row in rows}) > 1


def suggestion(
    rows: Iterable[Transaction], today: date, rhythm: Rhythm | None = None
) -> Suggestion:
    """The schedule that these payments look like. One alone looks monthly.

    Give the rhythm if the owner knows it.
    """
    rows = sorted(rows, key=lambda row: (row.posted_on, row.id))
    days = sorted({row.posted_on for row in rows})
    if rhythm is None and len(days) > 1:
        gap = median(
            (later - day).days for day, later in zip(days, days[1:], strict=False)
        )
        rhythm = min(Rhythm, key=lambda r: abs(gap * r.a_year / 365 - 1))
    rhythm = rhythm or Rhythm.MONTHLY
    period = 365 / rhythm.a_year
    # Each payment names a day, and the middle one counts, as in ADR 0044.
    recent = [(day, round((days[-1] - day).days / period)) for day in days[-RECENT:]]
    for time in count(1):
        due_on = median_low(rhythm.after(day, ago + time) for day, ago in recent)
        if due_on + rhythm.late >= today:
            return Suggestion(rhythm, due_on, differ(rows))
    raise AssertionError


def candidates(
    chosen: Collection[Transaction],
    spent: Iterable[Transaction],
    taken: Collection[UUID],
    today: date,
) -> list[Transaction]:
    """Other payments that could be the same bill, the newest first.

    They share a word with one that was picked. For housing, utilities and loans, the
    same category is enough, because the description of a bill can change completely.
    """
    words = frozenset[str]().union(*(payee_words(row.merchant) for row in chosen))
    names = {vendor_key(row.merchant) for row in chosen} - {None}
    kinds = {row.category for row in chosen} & BILLS
    picked = {row.id for row in chosen}
    since = month_shift(today, -LOOK_BACK)
    found = [
        row
        for row in spent
        if row.amount.amount < 0
        and row.posted_on >= since
        and row.id not in picked
        and row.id not in taken
        and (
            row.category in kinds
            or words & payee_words(row.merchant)
            or vendor_key(row.merchant) in names
        )
    ]
    found.sort(key=lambda row: (row.posted_on, row.id), reverse=True)
    return found[:MAX_CANDIDATES]
