"""Savings goals, and what each of them needs this month. See ADR 0057.

A goal is only a plan. It never moves money, and no other figure comes from it.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_CEILING, Decimal
from enum import StrEnum
from uuid import UUID

from financial_core.accounts import Money

ZERO = Money(Decimal(0), "USD")
CENT = Decimal("0.01")
# Two amounts of 12 digits and some progress stay far below the 28 digits of a Decimal.


@dataclass(frozen=True)
class Progress:
    """What the owner says they added, or took out if it is below zero."""

    id: UUID
    amount: Money
    made_on: date


@dataclass(frozen=True)
class Goal:
    id: UUID
    name: str
    target: Money
    # What there was before the first progress.
    start: Money
    # The first day of the first month in which something is set aside.
    starts_on: date
    due_on: date | None = None
    # Used instead of the suggestion.
    monthly: Money | None = None
    paused: bool = False
    progress: tuple[Progress, ...] = ()

    @property
    def saved(self) -> Money:
        return sum((each.amount for each in self.progress), self.start)


class GoalState(StrEnum):
    ACTIVE = "active"
    PAUSED = "paused"
    # The date has passed, and something is still missing.
    OVERDUE = "overdue"
    REACHED = "reached"


@dataclass(frozen=True)
class ThisMonth:
    """`amount` is all of this month's, and stays the same when it is added."""

    amount: Money
    # Never below zero. What was taken out only makes more of the goal missing.
    added: Money
    left: Money


@dataclass(frozen=True)
class GoalAhead:
    goal: Goal
    state: GoalState
    saved: Money
    missing: Money
    # Those that still count. One in which something was added does not any more.
    months: int | None
    # For each of them, and for the last one, which takes only the rest.
    suggested: Money | None
    last: Money | None
    this_month: ThisMonth


def month_of(day: date) -> date:
    return day.replace(day=1)


def _months(first: date, last: date) -> int:
    """Both included, and none if the last one is before the first one."""
    return max(0, (last.year - first.year) * 12 + last.month - first.month + 1)


def _least(*amounts: Money) -> Money:
    return min(amounts, key=lambda each: each.amount)


def _most(*amounts: Money) -> Money:
    return max(amounts, key=lambda each: each.amount)


def _each(missing: Money, months: int) -> Money:
    amount = (missing.amount / months).quantize(CENT, ROUND_CEILING)
    return _least(Money(amount, missing.currency), missing)


def goal_ahead(goal: Goal, today: date) -> GoalAhead:
    month = month_of(today)
    saved = goal.saved
    missing = _most(goal.target - saved, ZERO)
    net = sum((p.amount for p in goal.progress if month_of(p.made_on) >= month), ZERO)
    added = _most(net, ZERO)
    started = goal.starts_on <= month
    count = _months(max(goal.starts_on, month), goal.due_on) if goal.due_on else None

    # As the month began, so that adding this month's amount does not change it.
    before = _most(goal.target - (saved - added), ZERO)
    planned = ZERO
    if started and not goal.paused:
        if goal.monthly:
            planned = _least(goal.monthly, before)
        elif count:
            planned = _each(before, count)

    months = count
    if count and started and added.amount:
        months = count - 1
    suggested = last = None
    if months and missing.amount:
        suggested = _each(missing, months)
        rest = Money(suggested.amount * (months - 1), "USD")
        last = _most(missing - rest, ZERO)

    if not missing.amount:
        state = GoalState.REACHED
    elif goal.paused:
        state = GoalState.PAUSED
    elif goal.due_on and goal.due_on < today:
        state = GoalState.OVERDUE
    else:
        state = GoalState.ACTIVE
    left = _least(_most(planned - added, ZERO), missing)
    return GoalAhead(
        goal=goal,
        state=state,
        saved=saved,
        missing=missing,
        months=months,
        suggested=suggested,
        last=last,
        this_month=ThisMonth(amount=added + left, added=added, left=left),
    )


def reserved(goals: Iterable[GoalAhead]) -> Money:
    """What all goals together need this month, already added or not."""
    return sum((goal.this_month.amount for goal in goals), ZERO)


def in_order(goals: Iterable[GoalAhead]) -> Sequence[GoalAhead]:
    """Those that need something first, and the soonest date first."""
    order = list(GoalState)
    last = date.max
    return sorted(
        goals,
        key=lambda each: (
            order.index(each.state) if each.state != GoalState.OVERDUE else -1,
            each.goal.due_on or last,
            each.goal.name,
            each.goal.id.int,
        ),
    )
