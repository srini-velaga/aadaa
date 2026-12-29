"""Keep the bills whose schedule an owner set. See ADR 0048."""

from collections import defaultdict
from collections.abc import Collection
from uuid import UUID

import sqlalchemy as sa
from financial_core.accounts import Money
from financial_core.activity import Activity
from financial_core.rhythms import Rhythm
from financial_core.schedules import Schedule
from sqlalchemy import Connection, select

from database.activity import record_activity
from database.models import BillPayment
from database.models import BillSchedule as ScheduleRow


def load_schedules(conn: Connection, owner_id: UUID) -> list[Schedule]:
    # One statement sees one moment, so no schedule is read without its payments.
    query = (
        select(ScheduleRow.__table__, BillPayment.transaction_id, BillPayment.belongs)
        .outerjoin(
            BillPayment,
            sa.and_(
                BillPayment.owner_id == ScheduleRow.owner_id,
                BillPayment.schedule_id == ScheduleRow.id,
            ),
        )
        .where(ScheduleRow.owner_id == owner_id)
        .order_by(ScheduleRow.id)
    )
    rows = {}
    answers: dict[tuple[UUID, bool | None], set[UUID]] = defaultdict(set)
    for row in conn.execute(query):
        rows[row.id] = row
        answers[row.id, row.belongs].add(row.transaction_id)
    return [
        Schedule(
            id=row.id,
            rhythm=Rhythm(row.rhythm),
            due_on=row.due_on,
            varies=row.varies,
            chosen=frozenset(answers[row.id, True]),
            saved_on=row.saved_on,
            refused=frozenset(answers[row.id, False]),
            amount=None if row.amount is None else Money(row.amount, "USD"),
            stopped_on=row.stopped_on,
            month_day=row.month_day,
            turn=row.turn,
        )
        for row in rows.values()
    ]


def save_schedule(conn: Connection, owner_id: UUID, schedule: Schedule) -> None:
    """Add a schedule, or put it in the place of the one with its ID.

    Hold the ledger lock, and check first that its payments are the owner's and belong
    to no other schedule.
    """
    _delete(conn, owner_id, schedule.id)
    conn.execute(
        sa.insert(ScheduleRow).values(
            owner_id=owner_id,
            id=schedule.id,
            rhythm=schedule.rhythm,
            due_on=schedule.due_on,
            varies=schedule.varies,
            amount=schedule.amount.amount if schedule.amount else None,
            saved_on=schedule.saved_on,
            stopped_on=schedule.stopped_on,
            month_day=schedule.month_day,
            turn=schedule.turn,
        )
    )
    conn.execute(
        sa.insert(BillPayment),
        [
            {
                "owner_id": owner_id,
                "schedule_id": schedule.id,
                "transaction_id": row_id,
                "belongs": belongs,
            }
            for belongs, ids in ((True, schedule.chosen), (False, schedule.refused))
            for row_id in ids
        ],
    )
    record_activity(conn, owner_id, Activity.BILL_SCHEDULE_SAVED, schedule.id)


def remove_schedule(conn: Connection, owner_id: UUID, schedule_id: UUID) -> None:
    """Forget a schedule. One that is gone is fine. Hold the ledger lock."""
    if _delete(conn, owner_id, schedule_id):
        record_activity(conn, owner_id, Activity.BILL_SCHEDULE_REMOVED, schedule_id)


def _delete(conn: Connection, owner_id: UUID, *schedule_ids: UUID) -> bool:
    # The database removes the answers about payments.
    deleted = conn.scalars(
        sa.delete(ScheduleRow)
        .where(ScheduleRow.owner_id == owner_id, ScheduleRow.id.in_(schedule_ids))
        .returning(ScheduleRow.id)
    )
    return bool(deleted.all())


def forget_payments(
    conn: Connection, owner_id: UUID, rows: sa.Select[tuple[UUID]]
) -> None:
    """Remove the answers about these transactions, whose import is undone.

    A schedule without any payment left says nothing, so it goes too.
    """
    touched: Collection[UUID] = conn.scalars(
        sa.delete(BillPayment)
        .where(BillPayment.owner_id == owner_id, BillPayment.transaction_id.in_(rows))
        .returning(BillPayment.schedule_id)
    ).all()
    held = conn.scalars(
        select(BillPayment.schedule_id).where(
            BillPayment.owner_id == owner_id, BillPayment.belongs
        )
    )
    for schedule_id in set(touched) - set(held):
        remove_schedule(conn, owner_id, schedule_id)
