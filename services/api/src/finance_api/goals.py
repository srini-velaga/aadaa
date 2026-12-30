"""Savings goals that an owner sets for themselves. See ADR 0057."""

from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from financial_core.accounts import Money
from financial_core.connections import closing_day
from financial_core.goals import (
    Goal,
    GoalAhead,
    GoalState,
    Progress,
    goal_ahead,
    in_order,
    month_of,
    reserved,
)
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import Connection

from database.goals import (
    load_goals,
    remove_goal,
    remove_progress,
    save_goal,
    save_progress,
)
from database.ledger import lock_ledger

from .accounts import NOT_FOUND, Access, Day, _storable
from .own_categories import _single_spaces
from .recurring import _amount
from .transactions import SIGN_IN

router = APIRouter(
    prefix="/v1/savings-goals",
    responses=SIGN_IN | {503: {"description": "Unavailable"}},
)
MAX_GOALS = 20
MAX_PROGRESS = 500
MAX_NAME = 60
FURTHEST = timedelta(days=50 * 366)
CONFLICT: dict[int | str, dict[str, Any]] = {
    409: {
        "description": (
            "The date has passed, is before the first month or too far ahead, more was "
            "taken out than there is, or there are too many"
        )
    }
}


def _not_zero(value: str) -> str:
    if not Decimal(value):
        raise ValueError("An amount can't be zero")
    return value


Amount = Annotated[str, StringConstraints(pattern=r"^[0-9]{1,12}(\.[0-9]{1,2})?$")]
Positive = Annotated[Amount, AfterValidator(_not_zero)]


class GoalChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[
        str,
        AfterValidator(_storable),
        AfterValidator(_single_spaces),
        Field(min_length=1, max_length=MAX_NAME),
    ]
    target: Positive = Field(description="In USD, as every amount of a goal.")
    start_amount: Amount = Field(description="What there was before any progress.")
    starts_on: Day = Field(
        description="Any day of the first month in which something is set aside."
    )
    due_on: Day | None = Field(description="Its month counts too. Null for no date.")
    monthly: Positive | None = Field(
        description="The owner's own amount for each month, instead of the suggestion."
    )
    paused: bool
    is_new: bool = Field(
        False,
        description=(
            "Whether to add it. Otherwise it has to be there, so that a goal that was "
            "removed elsewhere does not come back."
        ),
    )


class ProgressChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount: Annotated[
        str,
        StringConstraints(pattern=r"^-?[0-9]{1,12}(\.[0-9]{1,2})?$"),
        AfterValidator(_not_zero),
        Field(description="Below zero for what was taken out."),
    ]
    made_on: Day = Field(description="Not in the future.")


class ProgressItem(BaseModel):
    id: UUID
    amount: str
    made_on: date


class MonthOfGoal(BaseModel):
    amount: str = Field(
        description="All that is set aside this month. It stays when it is added."
    )
    added: str
    left: str


class SavingsGoalItem(BaseModel):
    id: UUID
    name: str
    target: str
    start_amount: str
    starts_on: date
    due_on: date | None
    monthly: str | None
    paused: bool
    state: GoalState = Field(
        description="Overdue when the date has passed. It needs a new one."
    )
    saved: str
    missing: str = Field(description="Never below zero.")
    months: int | None = Field(
        description=(
            "Those that still count, the month of the date included. This month does "
            "not once something was added in it. Null without a date."
        )
    )
    suggested: str | None = Field(
        description="What is missing, spread over those months and rounded up."
    )
    last_amount: str | None = Field(
        description="What the last of those months takes. It is only the rest."
    )
    this_month: MonthOfGoal
    progress: list[ProgressItem] = Field(description="Newest first.")


class SavingsGoals(BaseModel):
    as_of: datetime = Field(description="When these were worked out.")
    month: date = Field(description="The first day of this month.")
    currency: Literal["USD"] = "USD"
    reserved: str = Field(description="What all goals together set aside this month.")
    goals: list[SavingsGoalItem] = Field(
        description="Those that need a new date first, then the soonest date."
    )


def _today() -> date:
    """The same calendar as that of the balances, see ADR 0017."""
    return closing_day(datetime.now(UTC))


def goals_ahead(conn: Connection, owner_id: UUID) -> Sequence[GoalAhead]:
    day = _today()
    return in_order(goal_ahead(goal, day) for goal in load_goals(conn, owner_id))


def _optional(amount: Money | None) -> str | None:
    return _amount(amount) if amount else None


def _item(found: GoalAhead) -> SavingsGoalItem:
    goal, month = found.goal, found.this_month
    return SavingsGoalItem(
        id=goal.id,
        name=goal.name,
        target=_amount(goal.target),
        start_amount=_amount(goal.start),
        starts_on=goal.starts_on,
        due_on=goal.due_on,
        monthly=_optional(goal.monthly),
        paused=goal.paused,
        state=found.state,
        saved=_amount(found.saved),
        missing=_amount(found.missing),
        months=found.months,
        suggested=_optional(found.suggested),
        last_amount=_optional(found.last),
        this_month=MonthOfGoal(
            amount=_amount(month.amount),
            added=_amount(month.added),
            left=_amount(month.left),
        ),
        progress=[
            ProgressItem(id=p.id, amount=_amount(p.amount), made_on=p.made_on)
            for p in reversed(goal.progress)
        ],
    )


def _answer(conn: Connection, owner_id: UUID) -> SavingsGoals:
    found = goals_ahead(conn, owner_id)
    return SavingsGoals(
        as_of=datetime.now(UTC),
        month=month_of(_today()),
        reserved=_amount(reserved(found)),
        goals=[_item(goal) for goal in found],
    )


def _check(goal: Goal) -> None:
    # A date that has passed is fine, since an undo can bring one back.
    if max(goal.starts_on, goal.due_on or goal.starts_on) > _today() + FURTHEST:
        raise HTTPException(409, "Choose a day within 50 years")
    if goal.due_on and goal.due_on < goal.starts_on:
        raise HTTPException(409, "The date is before the first month")
    if goal.saved.amount < 0:
        raise HTTPException(409, "There is not that much to take out")


@router.get("")
def savings_goals(access: Access) -> SavingsGoals:
    """Every goal with what it needs this month. No other figure counts them."""
    return _answer(*access)


@router.put("/{goal_id}", responses=NOT_FOUND | CONFLICT)
def set_savings_goal(goal_id: UUID, body: GoalChoice, access: Access) -> SavingsGoals:
    """Add a goal, or change one. Its progress stays. It never moves money.

    Create an ID for a new one and send the same one again when retrying. Returns all
    of the goals.
    """
    conn, owner_id = access
    lock_ledger(conn, owner_id)
    goals = load_goals(conn, owner_id)
    stored = next((goal for goal in goals if goal.id == goal_id), None)
    if not stored and not body.is_new:
        raise HTTPException(404, "Goal not found")
    goal = Goal(
        id=goal_id,
        name=body.name,
        target=Money(Decimal(body.target), "USD"),
        start=Money(Decimal(body.start_amount), "USD"),
        starts_on=month_of(body.starts_on),
        due_on=body.due_on,
        monthly=Money(Decimal(body.monthly), "USD") if body.monthly else None,
        paused=body.paused,
        progress=stored.progress if stored else (),
    )
    if goal != stored:
        _check(goal)
        if not stored and len(goals) >= MAX_GOALS:
            raise HTTPException(409, "There are too many goals")
        save_goal(conn, owner_id, goal)
    return _answer(conn, owner_id)


@router.delete("/{goal_id}")
def delete_savings_goal(goal_id: UUID, access: Access) -> SavingsGoals:
    """Remove a goal and its progress. One that is gone is fine. Transactions stay."""
    conn, owner_id = access
    lock_ledger(conn, owner_id)
    remove_goal(conn, owner_id, goal_id)
    return _answer(conn, owner_id)


@router.put("/{goal_id}/progress/{progress_id}", responses=NOT_FOUND | CONFLICT)
def set_goal_progress(
    goal_id: UUID, progress_id: UUID, body: ProgressChoice, access: Access
) -> SavingsGoals:
    """Record what was added to a goal or taken out. It is no transaction.

    Create an ID for a new one and send the same one again when retrying.
    """
    conn, owner_id = access
    lock_ledger(conn, owner_id)
    goal = _goal(conn, owner_id, goal_id)
    others = tuple(p for p in goal.progress if p.id != progress_id)
    entry = Progress(progress_id, Money(Decimal(body.amount), "USD"), body.made_on)
    if entry in goal.progress:
        return _answer(conn, owner_id)
    # The owner's day can be the one after.
    if entry.made_on > _today() + timedelta(days=1):
        raise HTTPException(409, "Choose a day up to today")
    if entry.made_on < _today() - FURTHEST:
        raise HTTPException(409, "Choose a day within 50 years")
    if len(others) >= MAX_PROGRESS:
        raise HTTPException(409, "There is too much progress")
    _check(replace(goal, progress=(*others, entry)))
    save_progress(conn, owner_id, goal_id, entry)
    return _answer(conn, owner_id)


@router.delete("/{goal_id}/progress/{progress_id}", responses=CONFLICT)
def delete_goal_progress(
    goal_id: UUID, progress_id: UUID, access: Access
) -> SavingsGoals:
    """Remove one entry. One that is gone is fine."""
    conn, owner_id = access
    lock_ledger(conn, owner_id)
    stored = next((g for g in load_goals(conn, owner_id) if g.id == goal_id), None)
    if stored:
        others = tuple(p for p in stored.progress if p.id != progress_id)
        if len(others) < len(stored.progress):
            _check(replace(stored, progress=others))
            remove_progress(conn, owner_id, goal_id, progress_id)
    return _answer(conn, owner_id)


def _goal(conn: Connection, owner_id: UUID, goal_id: UUID) -> Goal:
    for goal in load_goals(conn, owner_id):
        if goal.id == goal_id:
            return goal
    raise HTTPException(404, "Goal not found")
