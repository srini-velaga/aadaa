"""Income that comes back, and when the next is expected. See ADR 0055.

A pattern is only a suggestion. A payday counts after the owner confirmed it, and it
never enters income, spending or net worth.
"""

import re
from collections import Counter
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from itertools import count
from statistics import median
from uuid import UUID

from financial_core.accounts import Account, Money, continued_accounts
from financial_core.breakdown import month_shift, vendor_key
from financial_core.cash_flow import TransferDecision, cash_flow
from financial_core.ledger import Transaction
from financial_core.recurring import known_until
from financial_core.rhythms import LATE
from financial_core.schedules import (
    CENT,
    CHANGED,
    LOOK_BACK,
    MAX_CANDIDATES,
    MISSED,
    RECENT,
    Payee,
    closest_to_usual,
    expected_times,
    fill,
    payee_words,
    times_as_much,
)

SMALLEST_PAY = Decimal(100)
# So many paydays in a row make a pattern.
NEEDED = 3
# What comes from one source on two days in a row is one payday.
NEXT_DAY = timedelta(days=1)
FOUR_WEEKS = timedelta(days=28)
# The two paydays of a month are at least this far apart, on either side.
APART = 10
# Sources that paid this recently are offered for a new payday.
OFFERED = timedelta(days=100)

# Names that say what it is. The first that is found decides, so the short ones, which
# can mean something else, come last.
_NAMES = (
    (re.compile(r"\b(payroll|salary|wages)\b"), True),
    (re.compile(r"\b(interest|intrst|dividend)"), False),
    (re.compile(r"\b(pensions?|dir(ect)? dep(osit)?)\b"), True),
    (re.compile(r"\bint\b(?!')|\bdiv\b(?! of\b)"), False),
)
# They say that it is pay, and never from whom.
_ANY_PAY = frozenset(
    "credit dep deposit dir earnings income pay paycheck payroll salary sal wage "
    "wages".split()
)

# The account that a deposit went into, and who paid it.
type _Source = tuple[UUID, str | None]


class PayRhythm(StrEnum):
    WEEKLY = "weekly"
    EVERY_TWO_WEEKS = "every_two_weeks"
    TWICE_A_MONTH = "twice_a_month"
    MONTHLY = "monthly"


@dataclass(frozen=True)
class _Rule:
    # How far from the expected day a deposit can come.
    slack: timedelta
    # The same for one that nobody confirmed yet.
    regular: timedelta
    # Days between two, or days of the month that have to be named.
    days: int = 0
    a_month: int = 0


_RULES = {
    PayRhythm.WEEKLY: _Rule(timedelta(days=3), timedelta(days=2), days=7),
    PayRhythm.EVERY_TWO_WEEKS: _Rule(timedelta(days=5), timedelta(days=3), days=14),
    PayRhythm.TWICE_A_MONTH: _Rule(timedelta(days=5), timedelta(days=3), a_month=2),
    PayRhythm.MONTHLY: _Rule(timedelta(days=10), timedelta(days=5), a_month=1),
}


def _month_end(day: date) -> date:
    return month_shift(day.replace(day=1), 1) - timedelta(days=1)


def _last_day(first: date) -> int:
    return _month_end(first).day


def _workday(day: date) -> date:
    """The Friday before a weekend, when most pay arrives."""
    return day - timedelta(days=max(0, day.weekday() - 4))


def _ends_month(day: date) -> bool:
    """Whether it is the last day of a month, or the Friday before that."""
    return _workday(_month_end(day)) <= day


@dataclass(frozen=True)
class Calendar:
    """The expected days, before and after one of them. That one is time 0."""

    rhythm: PayRhythm
    due_on: date
    # For the two that go by the month. The 31st is the last day of a shorter one.
    month_days: tuple[int, ...] = ()

    def __post_init__(self) -> None:
        days = self.month_days
        if len(days) != _RULES[self.rhythm].a_month or list(days) != sorted(set(days)):
            raise ValueError("Expected a day of the month for each payday in it")
        if not all(1 <= day <= 31 for day in days):
            raise ValueError("Expected days of a month")
        if len(days) == 2 and not APART <= days[1] - days[0] <= 31 - APART:
            raise ValueError("The two paydays of a month are too close")
        if days and self._place is None:
            raise ValueError("The next payday is on none of these days of the month")

    @property
    def _place(self) -> int | None:
        end = _last_day(self.due_on.replace(day=1))
        capped = [min(day, end) for day in self.month_days]
        return capped.index(self.due_on.day) if self.due_on.day in capped else None

    def day(self, time: int) -> date:
        if not self.month_days:
            return self.due_on + timedelta(days=_RULES[self.rhythm].days * time)
        months, place = divmod((self._place or 0) + time, len(self.month_days))
        first = month_shift(self.due_on.replace(day=1), months)
        return first.replace(day=min(self.month_days[place], _last_day(first)))

    def nearest(self, day: date) -> int:
        """The time whose expected day is closest."""
        period = _RULES[self.rhythm].days or Decimal(365) / 12 / len(self.month_days)
        about = round((day - self.due_on).days / period)
        return min(
            range(about - 2, about + 3),
            key=lambda time: (abs(self.day(time) - day), time),
        )

    def has(self, day: date) -> bool:
        """Whether this day is one of them."""
        return self.day(self.nearest(day)) == day

    def after(self, day: date) -> int:
        """The first time on this day or later."""
        about = self.nearest(day)
        return about if self.day(about) >= day else about + 1


@dataclass(frozen=True)
class Payday:
    """What the owner confirmed."""

    id: UUID
    # Time 0 is the next one when it was saved.
    calendar: Calendar
    # Whether it is another amount each time.
    varies: bool
    # The deposits that the owner picked. They say from whom and into which account.
    chosen: frozenset[UUID]
    # Those that seemed to fit, but the owner said that they don't belong to it.
    refused: frozenset[UUID] = frozenset()
    # How much the next one is, if the owner said so.
    amount: Money | None = None
    paused_on: date | None = None
    # Expected days that the owner left out.
    skipped: frozenset[date] = frozenset()
    # Among all of the owner's. The one that was saved last gets its deposits last.
    turn: int = 0


class PaydayState(StrEnum):
    EXPECTED = "expected"
    # Its day has passed, and the account shows no deposit.
    LATE = "late"
    # Its day has passed, and there is no news from the account since.
    UNKNOWN = "unknown"
    PAUSED = "paused"
    # It did not come the last times, or its account was closed.
    STOPPED = "stopped"


@dataclass(frozen=True)
class ExpectedPay:
    payday: Payday
    # The bank's account, if a typed-in one goes on as that.
    account_id: UUID
    # Oldest first. Each has the account that it is in.
    deposits: tuple[Transaction, ...]
    expected: Money
    # What the owner said, while it still counts.
    typed: Money | None
    state: PaydayState
    # The day that has passed without a deposit. Such pay is not counted on.
    late_on: date | None
    _first: int
    _today: date

    @property
    def id(self) -> UUID:
        return self.payday.id

    @property
    def name(self) -> str | None:
        return self.deposits[-1].merchant

    @property
    def following(self) -> date:
        """The next day from today on, also if it is paused or stopped."""
        return next(self._days())

    @property
    def next_on(self) -> date | None:
        return None if self.nothing_due else self.following

    @property
    def nothing_due(self) -> bool:
        return self.state in (PaydayState.PAUSED, PaydayState.STOPPED)

    @property
    def late_days(self) -> list[date]:
        """Each day from late_on until today that has passed without a deposit."""
        if self.late_on is None:
            return []
        calendar = self.payday.calendar
        times = range(self._first, calendar.after(self._today))
        days = (calendar.day(time) for time in times)
        skipped = self.payday.skipped
        return [day for day in days if day >= self.late_on and day not in skipped]

    @property
    def open_skips(self) -> list[date]:
        """The skipped days from today on that no deposit arrived for."""
        calendar = self.payday.calendar
        start = max(self._first, calendar.after(self._today))
        return sorted(
            day for day in self.payday.skipped if calendar.nearest(day) >= start
        )

    def due(self, end: date) -> Iterator[date]:
        """The expected days from today up to, but not including, end."""
        if self.nothing_due:
            return
        for day in self._days():
            if day >= end:
                return
            yield day

    def _days(self) -> Iterator[date]:
        calendar = self.payday.calendar
        for time in count(max(self._first, calendar.after(self._today))):
            if (day := calendar.day(time)) not in self.payday.skipped:
                yield day


@dataclass(frozen=True)
class Pattern:
    """What some deposits look like."""

    calendar: Calendar
    varies: bool
    expected: Money


@dataclass(frozen=True)
class SuggestedPay:
    """Regular deposits that the owner said nothing about."""

    account_id: UUID
    # Oldest first.
    deposits: tuple[Transaction, ...]
    pattern: Pattern
    # Another rhythm that fits as well, so only the owner can tell.
    other: PayRhythm | None
    # Later ones that the next payday would take, such as a bonus just before it.
    left_out: tuple[Transaction, ...] = ()

    @property
    def name(self) -> str | None:
        return self.deposits[-1].merchant


@dataclass(frozen=True)
class Income:
    """All that is known about expected income. Unsure patterns are left out."""

    # As the owner saved them, the next one first.
    paydays: tuple[ExpectedPay, ...]
    suggested: tuple[SuggestedPay, ...]
    # Suggestions that the owner dismissed.
    dismissed: tuple[SuggestedPay, ...]
    # The newest deposit of each other source, for a payday that wasn't found.
    sources: tuple[Transaction, ...]
    # Every deposit that counts as income, oldest first. Those of a typed-in account
    # that goes on as a bank's are in that one.
    earned: tuple[Transaction, ...]
    # The transactions that count as spending.
    spent: frozenset[UUID]
    # Those that count as nothing until the owner says what they are.
    unclear: frozenset[UUID]
    # The source of each deposit that stands for a dismissal, also if it doesn't count
    # any more.
    _dismissed: Mapping[UUID, _Source]

    def due(self, start: date, end: date) -> list[tuple[date, ExpectedPay]]:
        """The confirmed pay of these days, soonest first and without the end."""
        found = [(day, pay) for pay in self.paydays for day in pay.due(end)]
        return sorted(
            (each for each in found if each[0] >= start),
            key=lambda each: (each[0], each[1].id),
        )

    def like(self, deposit_id: UUID) -> frozenset[UUID]:
        """The deposits of the same source and account, with this one."""
        sources = {
            **{row.id: _source(row) for row in self.earned},
            **self._dismissed,
        }
        source = sources.get(deposit_id)
        return frozenset(i for i, one in sources.items() if source and one == source)


def _source(row: Transaction) -> _Source:
    return row.account_id, vendor_key(row.merchant)


def is_pay(name: str) -> bool:
    text = name.casefold()
    return next((pay for word, pay in _NAMES if word.search(text)), True)


def without_reversals(rows: Iterable[Transaction]) -> list[Transaction]:
    """What came in, without what the same source took back later."""
    kept: list[Transaction] = []
    for row in sorted(rows, key=lambda r: (r.posted_on, -r.amount.amount)):
        if row.amount.amount > 0:
            kept.append(row)
            continue
        undone = [r for r in kept if r.amount.amount == -row.amount.amount]
        if undone:
            kept.remove(undone[-1])
    return kept


def expected_income(
    owner_id: UUID,
    accounts: Iterable[Account],
    transactions: Iterable[Transaction],
    decisions: Iterable[TransferDecision],
    today: date,
    *,
    last_day: date | None = None,
    heard: Mapping[UUID, date] | None = None,
    paydays: Iterable[Payday] = (),
    dismissed: Collection[UUID] = (),
) -> Income:
    """Give each payday its deposits, and suggest one for other regular income.

    Pass the whole ledger. Only what counts as income is looked at. Pass as heard the
    day until which each linked account is known, and as dismissed one deposit of each
    suggestion that the owner dismissed.
    """
    accounts, transactions = list(accounts), list(transactions)
    end = (last_day or today) + timedelta(days=1)
    flow = cash_flow(owner_id, accounts, transactions, decisions, end=end)
    known = known_until(accounts, transactions, today, heard or {})
    closed = {account.id for account in accounts if account.archived_at}
    own = {row.id: row.account_id for row in transactions}
    # The one that stands for a source can stop counting, such as after a reversal.
    goes_on = continued_accounts({account.id: account for account in accounts})
    declines = {
        row.id: _source(
            replace(row, account_id=goes_on.get(row.account_id, row.account_id))
        )
        for row in transactions
        if row.id in dismissed
    }

    # A reversal belongs to the same source and account.
    sources: dict[_Source, list[Transaction]] = {}
    for row in flow.earned:
        sources.setdefault(_source(row), []).append(row)
    sources = {key: without_reversals(rows) for key, rows in sources.items()}
    deposits = sorted(
        (row for rows in sources.values() for row in rows),
        key=lambda row: (row.posted_on, row.id),
    )

    paydays = sorted(paydays, key=lambda p: (p.turn, p.id))
    taken = {row_id for payday in paydays for row_id in payday.chosen}
    found = []
    # What a payday already stands for makes no suggestion, until it has stopped.
    covered: set[_Source] = set()
    for payday in paydays:
        picked = [row for row in deposits if row.id in payday.chosen]
        if not picked:
            continue
        account_id = picked[-1].account_id
        # Two accounts can turn out not to be one. The newest deposit says which it is.
        strays = {row.id for row in picked if row.account_id != account_id}
        payday = replace(payday, chosen=payday.chosen - strays)
        here = [row for row in deposits if row.account_id == account_id]
        picked = [row for row in picked if row.id in payday.chosen]
        rows = _from_same(picked, here)
        pairs = fill(
            rows,
            picked,
            payday,
            taken,
            day=payday.calendar.day,
            nearest=payday.calendar.nearest,
            slack=_RULES[payday.calendar.rhythm].slack,
            paid=lambda row: row.amount.amount,
        )
        belongs = [row for row, _ in pairs]
        taken |= {row.id for row in belongs}
        found.append(
            _status(
                payday,
                account_id,
                [replace(row, account_id=own[row.id]) for row in belongs],
                [time for _, time in pairs],
                known[account_id],
                account_id in closed,
                today,
            )
        )

        if found[-1].state != PaydayState.STOPPED:
            # A deposit that was picked from someone else says nothing about the others.
            [(source, _)] = Counter(map(_source, belongs)).most_common(1)
            covered.add(source)
    used = {row.id for pay in found for row in pay.deposits}
    refused = {row_id for payday in paydays for row_id in payday.refused}

    suggested: list[SuggestedPay] = []
    declined: list[SuggestedPay] = []
    offered: list[Transaction] = []
    for (account_id, name), rows in sources.items():
        # Someone else can be paid by the same source.
        rows = [row for row in rows if row.id not in used]
        if not rows or account_id in closed:
            continue
        newest = rows[-1]
        said_no = (account_id, name) in declines.values()
        new = name and (account_id, name) not in covered
        free = [row for row in rows if row.id not in refused]
        pay = _suggest(account_id, free, today) if new else None
        if pay:
            here = [
                row
                for row in deposits
                if row.account_id == account_id and row.id not in used
            ]
            pay = replace(pay, left_out=_left_out(pay, _from_same(pay.deposits, here)))
            (declined if said_no else suggested).append(pay)
        if (not pay or said_no) and newest.posted_on >= today - OFFERED:
            offered.append(replace(newest, account_id=own[newest.id]))
    found.sort(key=lambda p: (p.nothing_due, p.following, p.id))
    for each in (suggested, declined):
        each.sort(key=lambda p: (p.pattern.calendar.due_on, p.deposits[-1].id))
    offered.sort(key=lambda row: (row.posted_on, row.id), reverse=True)
    return Income(
        paydays=tuple(found),
        suggested=tuple(suggested),
        dismissed=tuple(declined),
        sources=tuple(offered),
        earned=tuple(deposits),
        spent=frozenset(row.id for row in flow.spent),
        unclear=frozenset(flow.unclassified),
        _dismissed=declines,
    )


def _from_same(
    picked: Sequence[Transaction], here: Iterable[Transaction]
) -> list[Transaction]:
    """The deposits in this account that these say are from the same source."""
    payee = Payee(picked, _source_words)
    # Pay can come with a name that says nothing, such as “direct deposit”.
    names = {vendor_key(row.merchant) for row in picked} - {None}
    chosen = {row.id for row in picked}
    return [
        row
        for row in here
        if row.id in chosen
        or vendor_key(row.merchant) in names
        or payee.fits(vendor_key(row.merchant), _source_words(row.merchant))
    ]


def _left_out(
    pay: SuggestedPay, rows: Iterable[Transaction]
) -> tuple[Transaction, ...]:
    """What came for a later payday than the last one, but too early to be regular."""
    nearest, last = pay.pattern.calendar.nearest, pay.deposits[-1]
    return tuple(
        row
        for row in rows
        if nearest(row.posted_on) > nearest(last.posted_on)
        and times_as_much(row.amount.amount, last.amount.amount) <= CHANGED
    )


def _source_words(merchant: str | None) -> frozenset[str]:
    return payee_words(merchant) - _ANY_PAY


def _status(
    payday: Payday,
    account_id: UUID,
    deposits: Sequence[Transaction],
    times: Sequence[int],
    known: date,
    closed: bool,
    today: date,
) -> ExpectedPay:
    calendar = payday.calendar
    # The first one that is still expected.
    first = max(0, *(time + 1 for time in times))
    window = _RULES[calendar.rhythm].slack + LATE
    # Those whose day has passed without a deposit.
    passed = [
        day
        for time in range(first, calendar.after(today))
        if (day := calendar.day(time)) not in payday.skipped
    ]
    # An account without news can't say that a payday was missed.
    missed = [day for day in passed if day + window < known]
    waiting = passed[len(missed) :]
    # Yesterday's can still be today's where the owner is.
    sure = [day for day in waiting if today - day > NEXT_DAY]
    late_on = None
    if payday.paused_on:
        state = PaydayState.PAUSED
    elif closed or len(missed) >= MISSED:
        state = PaydayState.STOPPED
    elif late := [*missed, *sure]:
        # After one that was missed, it is late until a deposit arrives.
        late_on = late[0]
        state = PaydayState.LATE if known > late_on else PaydayState.UNKNOWN
    else:
        late_on = waiting[0] if waiting else None
        state = PaydayState.EXPECTED
    # A payday can have more than one, if the owner picked them.
    each: dict[int, list[Transaction]] = {}
    for row, time in zip(deposits, times, strict=True):
        each.setdefault(time, []).append(row)
    main = closest_to_usual(each.values(), lambda row: row.amount.amount)
    # What the owner typed counts until a deposit arrives.
    typed = None
    if not payday.varies and times[-1] < 0:
        typed = payday.amount and _usd(payday.amount.amount)
    return ExpectedPay(
        payday=payday,
        account_id=account_id,
        deposits=tuple(deposits),
        expected=typed or _expected(main, payday.varies),
        typed=typed,
        state=state,
        late_on=late_on,
        _first=first,
        _today=today,
    )


def _expected(deposits: Sequence[Transaction], varies: bool) -> Money:
    """The last amount, or the middle one of the last six."""
    if not varies:
        return _usd(deposits[-1].amount.amount)
    recent = [row.amount.amount for row in deposits[-RECENT:]]
    return _usd(median(recent))


def _usd(amount: Decimal) -> Money:
    return Money(amount.quantize(CENT, ROUND_HALF_UP), "USD")


def _suggest(
    account_id: UUID, rows: Sequence[Transaction], today: date
) -> SuggestedPay | None:
    """A payday for one source in one account, if it is clear enough."""
    paid = [
        row
        for row in rows
        if row.amount.amount >= SMALLEST_PAY and is_pay(row.merchant or "")
    ]
    fits = [fit for rhythm in PayRhythm for fit in _fits(_whole(paid), rhythm)]
    fits = [
        fit
        for fit in fits
        if len(fit.rows) >= NEEDED and fit.steady and not fit.four_weekly
    ]
    if not fits:
        return None
    best = min(fits, key=lambda fit: fit.rank)
    calendar = best.calendar
    others = [
        fit.calendar.rhythm
        for fit in fits
        if fit.rank == best.rank and fit.calendar.rhythm != calendar.rhythm
    ]
    if early := _came_early(best, paid):
        best = replace(best, rows=(*best.rows, early))
    newest = best.rows[-1].posted_on
    # Another one should be here by now, so it seems to have ended.
    due = calendar.day(calendar.nearest(newest) + 1)
    if due + _RULES[calendar.rhythm].slack + LATE < today:
        return None
    # One whose day has passed is still the next one, so it is late once confirmed.
    found = _pattern(best, today)
    found = replace(found, calendar=replace(calendar, due_on=due))
    return SuggestedPay(
        account_id=account_id,
        deposits=best.rows,
        pattern=found,
        other=others[0] if others else None,
    )


def _came_early(fit: "_Fit", paid: Iterable[Transaction]) -> Transaction | None:
    """The usual pay for the next payday, such as before a holiday."""
    calendar, last = fit.calendar, fit.rows[-1]
    time = calendar.nearest(last.posted_on) + 1
    usual = {row.amount.amount for row in fit.rows}
    return next(
        (
            row
            for row in paid
            if row.posted_on - last.posted_on > NEXT_DAY
            and calendar.nearest(row.posted_on) == time
            and abs(row.posted_on - calendar.day(time)) <= _RULES[calendar.rhythm].slack
            and min(usual) <= row.amount.amount <= max(usual)
        ),
        None,
    )


def pattern(
    rows: Iterable[Transaction], today: date, rhythm: PayRhythm | None = None
) -> Pattern:
    """What these deposits look like. One alone looks like every two weeks.

    Give the rhythm if the owner knows it.
    """
    whole = _whole(rows)
    if not rhythm and len(whole) == 1:
        rhythm = PayRhythm.EVERY_TWO_WEEKS
    fits = [
        fit
        for each in ([rhythm] if rhythm else PayRhythm)
        for fit in _fits(whole, each)
    ]
    best = min(fits, key=lambda fit: fit.rank)
    # The owner picked all of them, whether they fit or not.
    return _pattern(replace(best, rows=tuple(whole)), today)


def calendar_on(
    rhythm: PayRhythm,
    next_on: date,
    rows: Iterable[Transaction],
    month_days: tuple[int, ...] = (),
) -> Calendar:
    """The days that are meant if the owner only says the rhythm and the next day.

    Pass the days of the month that they set before, if any. The next day can be on none
    of them.
    """
    if not _RULES[rhythm].a_month:
        return Calendar(rhythm, next_on)
    rows = list(rows)
    if month_days:
        # They have to go together.
        _around(rhythm, month_days, next_on)
    elif rhythm == PayRhythm.TWICE_A_MONTH:
        month_days = pattern(rows, next_on, rhythm).calendar.month_days
    last = _last_day(next_on)
    if any(min(day, last) == next_on.day for day in month_days):
        return Calendar(rhythm, next_on, month_days)
    named = next_on.day
    if named == last and _means_the_end(next_on, rows):
        named = 31
    if rhythm == PayRhythm.MONTHLY:
        return Calendar(rhythm, next_on, (named,))

    def apart(day: int) -> int:
        """The end of one month is next to the start of another."""
        return min(abs(day - named), 31 - abs(day - named))

    # It takes the place of the closer one of the two days, and the other one stays.
    other = max(month_days, key=apart)
    days = min(named, other), max(named, other)
    if not _paired(*days):
        days = _half_a_month(named)
    return Calendar(rhythm, next_on, days)


def _means_the_end(day: date, rows: Iterable[Transaction]) -> bool:
    """Whether the last day of a month is meant as that, going by the deposits."""
    regular = _RULES[PayRhythm.MONTHLY].regular.days
    on_day, on_end = (
        Calendar(PayRhythm.MONTHLY, day, (named,)) for named in (day.day, 31)
    )
    # Those of the other half of the month say nothing about this day.
    off = [
        (_off(on_day, row.posted_on), _off(on_end, row.posted_on))
        for row in rows
        if _off(on_end, row.posted_on) <= regular
    ]
    return bool(off) and sum(end for _, end in off) <= sum(same for same, _ in off)


def _off(calendar: Calendar, posted: date) -> int:
    """How many days a deposit is off, also from the Friday before a weekend."""
    day = calendar.day(calendar.nearest(posted))
    return min(abs(posted - day), abs(posted - _workday(day))).days


def follow_payday(
    payday: Payday, rows: Collection[Transaction], today: date
) -> Calendar:
    """The next day after these deposits, on the days that the owner set."""
    calendar = payday.calendar
    known = [row for row in rows if row.id in payday.chosen]
    times = expected_times(known, rows, calendar.nearest)
    # Time 0 can be further ahead than the next period.
    time = max(0, max(times.values()) + 1)
    coming = calendar.after(today)
    # One that is late stays the next one, unless nothing came for longer.
    if payday.paused_on or coming - time > MISSED:
        time = max(time, coming)
    return replace(calendar, due_on=calendar.day(time))


def _pattern(fit: "_Fit", today: date) -> Pattern:
    calendar = fit.calendar
    newest = fit.rows[-1].posted_on
    time = max(calendar.nearest(newest) + 1, calendar.after(today))
    varies = seems_to_vary(fit.rows)
    return Pattern(
        replace(calendar, due_on=calendar.day(time)),
        varies,
        _expected(fit.rows, varies),
    )


def seems_to_vary(rows: Iterable[Transaction]) -> bool:
    """Whether the last two were different. After a raise, two are alike again."""
    amounts = [row.amount.amount for row in _whole(rows)]
    return len(set(amounts[-2:])) > 1


def _whole(rows: Iterable[Transaction]) -> list[Transaction]:
    """One of those that came on the same day or the next, oldest first."""
    groups: list[list[Transaction]] = []
    for row in sorted(rows, key=lambda r: (r.posted_on, r.id)):
        if groups and row.posted_on - groups[-1][0].posted_on <= NEXT_DAY:
            groups[-1].append(row)
        else:
            groups.append([row])
    return closest_to_usual(groups, lambda row: row.amount.amount)


@dataclass(frozen=True)
class _Fit:
    """How well the newest deposits go with some expected days."""

    calendar: Calendar
    # Those on a payday, without a gap up to the newest. Oldest first.
    rows: tuple[Transaction, ...]
    # How many days they are off, all together.
    off: int
    # The others since the first of them, such as a bonus.
    extra: int

    @property
    def rank(self) -> tuple[int, int]:
        return -len(self.rows), self.off

    @property
    def steady(self) -> bool:
        return self.extra * NEEDED <= len(self.rows)

    @property
    def four_weekly(self) -> bool:
        """Whether it only looks monthly, and moves ahead by days each time."""
        if self.calendar.rhythm != PayRhythm.MONTHLY:
            return False
        # Where the first one would be, going by each of them.
        starts = [
            (row.posted_on - time * FOUR_WEEKS).toordinal()
            for time, row in enumerate(self.rows)
        ]
        return sum(abs(start - median(starts)) for start in starts) < self.off


def _fits(rows: Sequence[Transaction], rhythm: PayRhythm) -> Iterator[_Fit]:
    recent = rows[-RECENT:]
    for calendar in _calendars({row.posted_on for row in recent}, rhythm):
        yield _fit(calendar, recent)


def _calendars(days: Iterable[date], rhythm: PayRhythm) -> Iterator[Calendar]:
    """Every one that has one of these days as a payday."""
    ordered = sorted(days, reverse=True)
    if not ordered:
        return
    if not _RULES[rhythm].a_month:
        for day in ordered:
            yield Calendar(rhythm, day)
        return
    named: list[int] = []
    for day in ordered:
        # The last day of a month can stand for the 31st.
        named += [31, day.day] if _ends_month(day) else [day.day]
    newest = ordered[0]
    for one in dict.fromkeys(named):
        if rhythm == PayRhythm.MONTHLY:
            yield _around(rhythm, (one,), newest)
            continue
        second = [two for two in dict.fromkeys(named) if _paired(one, two)]
        # Only one of the two was seen. The other is half a month away.
        if not any(_paired(one, two) or _paired(two, one) for two in named):
            yield _around(rhythm, _half_a_month(one), newest)
        for two in second:
            yield _around(rhythm, (one, two), newest)


def _half_a_month(day: int) -> tuple[int, int]:
    other = {1: 15, 15: 31, 16: 1, 31: 15}.get(day, day + 15 if day <= 15 else day - 15)
    return min(day, other), max(day, other)


def _paired(one: int, two: int) -> bool:
    return APART <= two - one <= 31 - APART


def _around(rhythm: PayRhythm, month_days: tuple[int, ...], day: date) -> Calendar:
    first = day.replace(day=1)
    due_on = first.replace(day=min(month_days[0], _last_day(first)))
    return Calendar(rhythm, due_on, month_days)


def _fit(calendar: Calendar, rows: Sequence[Transaction]) -> _Fit:
    regular = _RULES[calendar.rhythm].regular.days
    held: dict[int, tuple[int, Transaction]] = {}
    for row in rows:
        time = calendar.nearest(row.posted_on)
        off = _off(calendar, row.posted_on)
        if off <= regular and (time not in held or off < held[time][0]):
            held[time] = off, row
    found: list[tuple[int, Transaction]] = []
    if held:
        for time in count(max(held), -1):
            if time not in held:
                break
            off_days, row = held[time]
            if found:
                one, two = sorted((row.amount.amount, found[-1][1].amount.amount))
                if two > CHANGED * one:
                    break
            found.append((off_days, row))
    belongs = tuple(row for _, row in reversed(found))
    since = belongs[0].posted_on if belongs else date.max
    return _Fit(
        calendar,
        belongs,
        sum(off for off, _ in found),
        sum(row.posted_on >= since for row in rows) - len(belongs),
    )


def candidates(
    income: Income, account_id: UUID, taken: Collection[UUID], today: date
) -> list[Transaction]:
    """Other income in this account that could be the same pay, the newest first.

    A new employer or another description looks like something else, so it is all.
    """
    since = month_shift(today, -LOOK_BACK)
    found = [
        row
        for row in reversed(income.earned)
        if row.account_id == account_id
        and row.posted_on >= since
        and row.id not in taken
    ]
    return found[:MAX_CANDIDATES]
