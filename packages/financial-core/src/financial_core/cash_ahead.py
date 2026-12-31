"""What one account will hold on each of the next 30 days. See ADR 0056.

It starts from a balance that is known and adds only movements that have a date. What it
expects never enters a balance, income, spending or net worth.
"""

from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from enum import StrEnum
from itertools import accumulate
from uuid import UUID

from financial_core.accounts import (
    Account,
    AccountType,
    Money,
    continued_accounts,
)
from financial_core.breakdown import ZERO, vendor_key
from financial_core.ledger import Transaction, Unsaved
from financial_core.paydays import ExpectedPay, Income, SuggestedPay
from financial_core.recurring import RecurringPayment, due_payments
from financial_core.rhythms import RULES
from financial_core.schedules import (
    CHANGED,
    SIMILAR,
    SLACK,
    Payee,
    payee_words,
    ratio,
    times_as_much,
    without_refunds,
)

DAYS = 30
CASH = frozenset({AccountType.CHECKING, AccountType.SAVINGS, AccountType.CASH})
# A projection from an older balance says nothing.
FRESH_BANK = timedelta(days=2)
FRESH_TYPED = timedelta(days=7)
# How far from its day a planned payment can post. After that, nobody knows.
NEAR = timedelta(days=5)


@dataclass(frozen=True)
class PlannedPayment:
    """Money that the owner will move or pay, as they said."""

    id: UUID
    amount: Money
    due_on: date
    from_account: UUID
    # None if it leaves for something that is not one of their accounts.
    to_account: UUID | None
    # The first day on which it can post. What posted before is something else.
    made_on: date


class PlanState(StrEnum):
    UPCOMING = "upcoming"
    # The bank has it, but it has not posted.
    PENDING = "pending"
    # Its day has passed. It counts as due today.
    LATE = "late"
    # It has left, and the owner's other account still waits for it.
    LEFT = "left"
    # It never came, so only the owner can tell what happened.
    MISSED = "missed"
    DONE = "done"


@dataclass(frozen=True)
class Reading:
    """The last balance of an account, and where it comes from."""

    amount: Money | None
    as_of: date
    # By a bank, and not typed in.
    linked: bool
    # The bank itself says that it is old, whatever its day.
    stale: bool = False
    # The bank's transactions are older than it.
    ahead: bool = False


class Withheld(StrEnum):
    """Why an account has no projection."""

    UNKNOWN_BALANCE = "unknown_balance"
    OLD_BALANCE = "old_balance"
    CURRENCY = "currency"


class EventKind(StrEnum):
    PENDING = "pending"
    BILL = "bill"
    PAY = "pay"
    PLANNED = "planned"


@dataclass(frozen=True)
class Event:
    kind: EventKind
    # The day on which it counts. One that is late counts today.
    day: date
    due_on: date
    # Below zero when it leaves the account.
    amount: Money
    # Of the pending transaction, recurring payment, payday or planned payment.
    id: UUID
    name: str | None
    # The amount is about what it will be.
    about: bool = False
    # The other account of a planned one, if there is one.
    other_account: UUID | None = None

    @property
    def late(self) -> bool:
        return self.due_on < self.day and self.kind != EventKind.PENDING


@dataclass(frozen=True)
class Closing:
    day: date
    balance: Money


@dataclass(frozen=True)
class AccountAhead:
    account_id: UUID
    # The last balance, whether it can be used or not.
    balance: Money | None
    as_of: date | None
    withheld: Withheld | None
    # What posted after the balance. With it, the balance is what there is today.
    since: tuple[Transaction, ...] = ()
    # Soonest first.
    events: tuple[Event, ...] = ()
    # From today on, without a gap. Empty if it is withheld.
    closings: tuple[Closing, ...] = ()
    # What is known of, but not counted.
    pending_in: tuple[Transaction, ...] = ()
    late_pay: tuple[ExpectedPay, ...] = ()
    unconfirmed: tuple[SuggestedPay, ...] = ()
    # Transactions may not be here yet, so a payment can count twice or not at all.
    incomplete: bool = False

    @property
    def today(self) -> Money | None:
        """What there is before anything that is expected."""
        if self.withheld or self.balance is None:
            return None
        return sum((row.amount for row in self.since), self.balance)

    @property
    def lowest(self) -> Closing | None:
        """The first day with the lowest balance."""
        return min(self.closings, key=lambda c: c.balance.amount, default=None)

    @property
    def below_zero(self) -> Closing | None:
        return next((c for c in self.closings if c.balance.amount < 0), None)

    @property
    def recovers(self) -> Closing | None:
        """The first day that is not below zero any more."""
        first = self.below_zero
        return next(
            (
                c
                for c in self.closings
                if first and c.day > first.day and c.balance.amount >= 0
            ),
            None,
        )

    @property
    def below_again(self) -> Closing | None:
        back = self.recovers
        return next(
            (
                c
                for c in self.closings
                if back and c.day > back.day and c.balance.amount < 0
            ),
            None,
        )


@dataclass(frozen=True)
class CashAhead:
    today: date
    # The last day that is shown.
    until: date
    accounts: tuple[AccountAhead, ...]
    # Without those that are done, soonest first.
    planned: tuple[tuple[PlannedPayment, PlanState], ...]
    # Those that are done, so nobody needs them any more.
    done: frozenset[UUID]
    # Those that left or arrived already, or are about to leave.
    begun: frozenset[UUID]


@dataclass(frozen=True)
class _Side:
    """A planned payment as one of its accounts sees it."""

    plan: PlannedPayment
    account_id: UUID
    amount: Money
    other: UUID | None

    @property
    def leaves(self) -> bool:
        return self.amount.amount < 0


def cash_ahead(
    accounts: Iterable[Account],
    transactions: Iterable[Transaction],
    bills: Iterable[RecurringPayment],
    income: Income,
    planned: Iterable[PlannedPayment],
    readings: Mapping[UUID, Reading],
    today: date,
    *,
    gaps: Iterable[Unsaved] = (),
) -> CashAhead:
    """Project each open cash account on its own.

    Pass the whole ledger, the recurring payments and the expected income of the same
    day, the last reading of each account, and the bank's transactions that could not
    be saved.
    """
    accounts, bills, planned = list(accounts), list(bills), list(planned)
    rows = [row for row in transactions if row.amount.currency == "USD"]
    until = today + timedelta(days=DAYS)
    end = until + timedelta(days=1)
    known = {account.id: account for account in accounts}
    goes_on = continued_accounts(known)

    leaving = [_side(plan, goes_on, leaves=True) for plan in planned]
    arriving = [_side(plan, goes_on, leaves=False) for plan in planned]
    sides = [side for side in (*leaving, *arriving) if side]
    posted = _settle(sides, [row for row in rows if not row.pending], goes_on)
    waiting = [side for side in sides if side not in posted]
    # What is on its way in does not count until it posts, but the plan still does.
    pending = _settle(
        (side for side in waiting if side.leaves),
        [row for row in rows if row.pending],
        goes_on,
    )

    seen = {(side.plan.id, side.leaves): row.posted_on for side, row in posted.items()}
    usable = {a.id for a in accounts if not a.archived_at}

    def counts(side: _Side) -> bool:
        """Whether the account still waits for it."""
        plan = side.plan
        # An account may never show it, so that has an end.
        if side in posted or today > plan.due_on + NEAR:
            return False
        reading, day = (
            readings.get(side.account_id),
            seen.get((plan.id, not side.leaves)),
        )
        # A balance that was typed in after the other account had it has it too.
        if day and reading and not reading.linked and reading.as_of >= day:
            return False
        # From a closed account, nothing can leave any more.
        start = side.account_id if side.leaves else side.other
        return start in usable or bool(day and not side.leaves)

    coming = {
        side.plan.id
        for side in waiting
        if not side.leaves
        and counts(side)
        and side.account_id in usable
        and known[side.account_id].kind in CASH
    }

    def state_of(side: _Side) -> PlanState:
        plan = side.plan
        if side in posted:
            return PlanState.LEFT if plan.id in coming else PlanState.DONE
        if side in pending:
            return PlanState.PENDING
        if counts(side):
            return PlanState.LATE if today > plan.due_on else PlanState.UPCOMING
        return PlanState.DONE if (plan.id, False) in seen else PlanState.MISSED

    states = [(_as_seen(side), state_of(side)) for side in leaving if side]
    # Also one that is planned, since the same payment can be a bill too. One that is
    # no spending, such as a transfer, moves no bill on, but the balance has it.
    leaves = [
        row
        for row in rows
        if row.amount.amount < 0 and (row.pending or row.id not in income.spent)
    ]
    due = without_paid(due_payments(bills, date.min, end), leaves)
    late = unmatched_spending(rows, bills, income.spent)
    due = without_paid(due, late, spent=True)

    events: dict[UUID, list[Event]] = {}

    def add(account_id: UUID, event: Event) -> None:
        events.setdefault(account_id, []).append(event)

    for row in rows:
        if row.pending and row.amount.amount < 0:
            add(
                row.account_id,
                Event(
                    EventKind.PENDING,
                    today,
                    row.posted_on,
                    row.amount,
                    row.id,
                    row.merchant,
                ),
            )
    for day, bill in due:
        last = bill.payments[-1].account_id
        add(
            goes_on.get(last, last),
            Event(
                EventKind.BILL,
                max(day, today),
                day,
                ZERO - bill.expected,
                bill.id,
                bill.name,
                about=bill.varies,
            ),
        )
    for pay in income.paydays:
        for day in pay.due(end):
            add(
                pay.account_id,
                Event(
                    EventKind.PAY,
                    day,
                    day,
                    pay.expected,
                    pay.id,
                    pay.name,
                    about=pay.payday.varies,
                ),
            )
    for side in waiting:
        plan = side.plan
        if side not in pending and counts(side) and plan.due_on < end:
            add(
                side.account_id,
                Event(
                    EventKind.PLANNED,
                    max(plan.due_on, today),
                    plan.due_on,
                    side.amount,
                    plan.id,
                    None,
                    other_account=side.other,
                ),
            )

    gaps = list(gaps)
    return CashAhead(
        today=today,
        until=until,
        accounts=tuple(
            _account(
                account,
                readings.get(account.id),
                [row for row in rows if row.account_id == account.id],
                events.get(account.id, []),
                income,
                today,
                gaps,
            )
            for account in accounts
            if account.kind in CASH and not account.archived_at
        ),
        planned=tuple(
            sorted(
                ((plan, state) for plan, state in states if state != PlanState.DONE),
                key=lambda each: (each[0].due_on, each[0].id),
            )
        ),
        done=frozenset(plan.id for plan, state in states if state == PlanState.DONE),
        begun=frozenset(side.plan.id for side in (*posted, *pending)),
    )


def _side(
    plan: PlannedPayment, goes_on: Mapping[UUID, UUID], *, leaves: bool
) -> _Side | None:
    start = goes_on.get(plan.from_account, plan.from_account)
    end = plan.to_account and goes_on.get(plan.to_account, plan.to_account)
    if leaves:
        return _Side(plan, start, ZERO - plan.amount, end)
    # Two accounts that became one have nothing to move.
    return _Side(plan, end, plan.amount, start) if end and end != start else None


def _settle(
    sides: Iterable[_Side],
    rows: Iterable[Transaction],
    goes_on: Mapping[UUID, UUID],
) -> dict[_Side, Transaction]:
    """The transaction that each one became. It has the same amount to the cent.

    No transaction is two of them. The closest day comes first, unless another choice
    leaves fewer of them without one.
    """
    same: dict[tuple[UUID, Money], list[Transaction]] = {}
    for row in rows:
        place = goes_on.get(row.account_id, row.account_id)
        same.setdefault((place, row.amount), []).append(row)
    pairs = sorted(
        (
            (abs(row.posted_on - side.plan.due_on), side.plan.id, row.id, side, row)
            for side in sides
            for row in same.get((side.account_id, side.amount), ())
            if abs(row.posted_on - side.plan.due_on) <= NEAR
            and row.posted_on >= side.plan.made_on
        ),
        key=lambda pair: pair[:3],
    )
    found: dict[_Side, Transaction] = {}
    holder: dict[UUID, _Side] = {}
    fitting: dict[_Side, list[Transaction]] = {}

    def take(side: _Side, row: Transaction) -> None:
        found[side] = row
        holder[row.id] = side

    def make_room(side: _Side, asked: set[UUID]) -> bool:
        """Give it one, also one of another that can do with a different one."""
        for row in fitting[side]:
            if row.id in asked:
                continue
            asked.add(row.id)
            if row.id not in holder or make_room(holder[row.id], asked):
                take(side, row)
                return True
        return False

    for _, _, _, side, row in pairs:
        fitting.setdefault(side, []).append(row)
        if side not in found and row.id not in holder:
            take(side, row)
    for side in fitting:
        if side not in found:
            make_room(side, set())
    return found


def _as_seen(side: _Side) -> PlannedPayment:
    """A typed-in account can go on as a bank's. Then it is about that one."""
    end = side.other if side.other != side.account_id else None
    return replace(side.plan, from_account=side.account_id, to_account=end)


def paid_by(
    due: Sequence[tuple[date, RecurringPayment]],
    rows: Iterable[Transaction],
    *,
    spent: bool = False,
) -> dict[int, Transaction]:
    """Find what each of these bills was paid with, from whichever account.

    Set spent for rows that count as spending and were not found as a payment of a bill.
    They can be another purchase there. So one is only a bill that it came too late to
    be found for, and has its price, or a similar one if that varies.
    """
    payees = {bill.id: Payee(bill.payments) for _, bill in due}
    known: dict[UUID, Transaction] = {}
    pairs = []
    for row in rows:
        known[row.id] = row
        name, words = vendor_key(row.merchant), payee_words(row.merchant)
        for at, (day, bill) in enumerate(due):
            apart = abs(row.posted_on - day)
            # One that is late can still come for as long as it is waited for.
            late = row.posted_on > day
            near = SLACK[bill.rhythm]
            if late:
                near = max(near, bill.rhythm.late)
            if apart > near:
                continue
            # Any closer, it was looked at already and is something else.
            looked = SLACK[bill.rhythm] if bill.schedule else RULES[bill.rhythm].slack
            if spent and row.posted_on <= day + looked:
                continue
            if not payees[bill.id].fits(name, words):
                continue
            # The owner said that it is something else.
            if bill.schedule and row.id in bill.schedule.refused:
                continue
            # Like the last one, or like what is expected now, such as a typed amount.
            change = min(
                ratio(row, bill.payments[-1]),
                times_as_much(-row.amount.amount, bill.expected.amount),
            )
            most = (SIMILAR if bill.varies else 1) if spent else CHANGED
            if change <= most:
                pairs.append((change, not late, apart, row.id, at))
    found: dict[int, Transaction] = {}
    used: set[UUID] = set()
    for _, _, _, row_id, at in sorted(pairs):
        if at not in found and row_id not in used:
            found[at] = known[row_id]
            used.add(row_id)
    return found


def without_paid(
    due: Sequence[tuple[date, RecurringPayment]],
    rows: Iterable[Transaction],
    *,
    spent: bool = False,
) -> list[tuple[date, RecurringPayment]]:
    """Leave out each bill that one of these is already."""
    found = paid_by(due, rows, spent=spent)
    return [each for at, each in enumerate(due) if at not in found]


def unmatched_spending(
    transactions: Iterable[Transaction],
    bills: Iterable[RecurringPayment],
    spent: Collection[UUID],
) -> list[Transaction]:
    """What was spent and kept, and was not found as a payment of one of these bills.

    One of them can be a bill that came too late. It would be taken off twice.
    """
    found = {row.id for bill in bills for row in bill.payments}
    payees: dict[str | None, list[Transaction]] = defaultdict(list)
    for row in transactions:
        if row.id in spent:
            payees[vendor_key(row.merchant)].append(row)
    kept = (row for rows in payees.values() for row in without_refunds(rows))
    return [row for row in kept if row.id not in found]


def _account(
    account: Account,
    reading: Reading | None,
    rows: Sequence[Transaction],
    events: Iterable[Event],
    income: Income,
    today: date,
    gaps: Iterable[Unsaved],
) -> AccountAhead:
    balance = reading.amount if reading else None
    as_of = reading.as_of if reading else None
    withheld = None
    if account.currency != "USD":
        withheld = Withheld.CURRENCY
    elif balance is None or not reading:
        withheld = Withheld.UNKNOWN_BALANCE
    else:
        fresh = FRESH_BANK if reading.linked else FRESH_TYPED
        if reading.stale or today - reading.as_of > fresh:
            withheld = Withheld.OLD_BALANCE
    events = sorted(events, key=lambda e: (e.day, e.due_on, e.kind, e.id))
    if withheld or balance is None or not reading:
        # What is expected has a day and an amount also without a balance.
        known = () if withheld == Withheld.CURRENCY else tuple(events)
        return AccountAhead(account.id, balance, as_of, withheld, events=known)
    since = sorted(
        (row for row in rows if not row.pending and row.posted_on > reading.as_of),
        key=lambda row: (row.posted_on, row.id),
    )
    changes = {today + timedelta(days=ahead): ZERO for ahead in range(DAYS + 1)}
    for event in events:
        changes[event.day] += event.amount
    start = sum((row.amount for row in since), balance)
    closings = zip(
        changes, list(accumulate(changes.values(), initial=start))[1:], strict=True
    )
    # What was due by the day of the balance can be in it already.
    waited = [
        event.due_on
        for event in events
        if event.kind != EventKind.PENDING and event.due_on <= reading.as_of
    ]
    after = reading.as_of + timedelta(days=1)
    unsure = min([after, *(day - NEAR for day in waited)])
    missing = any(
        place == account.id and (day is None or day >= unsure)
        for gap in gaps
        for place, day in gap.places
    )
    return AccountAhead(
        account_id=account.id,
        balance=balance,
        as_of=reading.as_of,
        withheld=None,
        since=tuple(since),
        events=tuple(events),
        closings=tuple(Closing(day, amount) for day, amount in closings),
        pending_in=tuple(row for row in rows if row.pending and row.amount.amount > 0),
        # Also yesterday's, which is not called late yet.
        late_pay=tuple(
            p for p in income.paydays if p.account_id == account.id and p.late_on
        ),
        unconfirmed=tuple(p for p in income.suggested if p.account_id == account.id),
        # Nobody may have uploaded what a typed-in balance has.
        incomplete=reading.ahead or missing or bool(waited and not reading.linked),
    )
