"""Keep the savings goals of an owner and their progress. See ADR 0057."""

from collections import defaultdict
from uuid import UUID

import sqlalchemy as sa
from financial_core.accounts import Money
from financial_core.activity import Activity
from financial_core.goals import Goal, Progress
from sqlalchemy import Connection, select
from sqlalchemy.dialects.postgresql import insert

from database.activity import record_activity
from database.models import GoalProgress as Entry
from database.models import SavingsGoal as Row


def load_goals(conn: Connection, owner_id: UUID) -> list[Goal]:
    progress: dict[UUID, list[Progress]] = defaultdict(list)
    for entry in conn.execute(
        select(Entry.__table__)
        .where(Entry.owner_id == owner_id)
        .order_by(Entry.made_on, Entry.id)
    ):
        progress[entry.goal_id].append(
            Progress(entry.id, Money(entry.amount, "USD"), entry.made_on)
        )
    rows = conn.execute(
        select(Row.__table__).where(Row.owner_id == owner_id).order_by(Row.id)
    )
    return [
        Goal(
            id=row.id,
            name=row.name,
            target=Money(row.target, "USD"),
            start=Money(row.start_amount, "USD"),
            starts_on=row.starts_on,
            due_on=row.due_on,
            monthly=None if row.monthly is None else Money(row.monthly, "USD"),
            paused=row.paused,
            progress=tuple(progress[row.id]),
        )
        for row in rows
    ]


def save_goal(conn: Connection, owner_id: UUID, goal: Goal) -> None:
    """Add one, or change the one with its ID. Its progress stays as it is.

    Hold the ledger lock.
    """
    values = {
        "name": goal.name,
        "target": goal.target.amount,
        "start_amount": goal.start.amount,
        "starts_on": goal.starts_on,
        "due_on": goal.due_on,
        "monthly": goal.monthly.amount if goal.monthly else None,
        "paused": goal.paused,
    }
    conn.execute(
        insert(Row)
        .values(owner_id=owner_id, id=goal.id, **values)
        .on_conflict_do_update(index_elements=[Row.owner_id, Row.id], set_=values)
    )
    record_activity(conn, owner_id, Activity.SAVINGS_GOAL_SAVED, goal.id)


def remove_goal(conn: Connection, owner_id: UUID, goal_id: UUID) -> None:
    """Forget one and its progress. One that is gone is fine."""
    gone = conn.scalar(
        sa.delete(Row)
        .where(Row.owner_id == owner_id, Row.id == goal_id)
        .returning(Row.id)
    )
    if gone:
        record_activity(conn, owner_id, Activity.SAVINGS_GOAL_REMOVED, goal_id)


def save_progress(
    conn: Connection, owner_id: UUID, goal_id: UUID, progress: Progress
) -> None:
    """Add one, or put it in the place of the one with its ID."""
    values = {"amount": progress.amount.amount, "made_on": progress.made_on}
    conn.execute(
        insert(Entry)
        .values(owner_id=owner_id, goal_id=goal_id, id=progress.id, **values)
        .on_conflict_do_update(
            index_elements=[Entry.owner_id, Entry.goal_id, Entry.id], set_=values
        )
    )
    record_activity(conn, owner_id, Activity.GOAL_PROGRESS_SAVED, goal_id)


def remove_progress(
    conn: Connection, owner_id: UUID, goal_id: UUID, progress_id: UUID
) -> None:
    gone = conn.scalar(
        sa.delete(Entry)
        .where(
            Entry.owner_id == owner_id,
            Entry.goal_id == goal_id,
            Entry.id == progress_id,
        )
        .returning(Entry.id)
    )
    if gone:
        record_activity(conn, owner_id, Activity.GOAL_PROGRESS_REMOVED, goal_id)
