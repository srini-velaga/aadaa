"""Keep the payments and transfers that an owner plans. See ADR 0056."""

from collections.abc import Collection
from uuid import UUID

import sqlalchemy as sa
from financial_core.accounts import Money
from financial_core.activity import Activity
from financial_core.cash_ahead import PlannedPayment
from sqlalchemy import Connection, select
from sqlalchemy.dialects.postgresql import insert

from database.activity import record_activity
from database.models import PlannedPaymentRow as Row


def load_planned(conn: Connection, owner_id: UUID) -> list[PlannedPayment]:
    rows = conn.execute(
        select(Row.__table__).where(Row.owner_id == owner_id).order_by(Row.id)
    )
    return [
        PlannedPayment(
            id=row.id,
            amount=Money(row.amount, "USD"),
            due_on=row.due_on,
            from_account=row.from_account_id,
            to_account=row.to_account_id,
            made_on=row.made_on,
        )
        for row in rows
    ]


def save_planned(conn: Connection, owner_id: UUID, plan: PlannedPayment) -> None:
    """Add one, or put it in the place of the one with its ID.

    Hold the ledger lock, and check first that both accounts are the owner's.
    """
    values = {
        "from_account_id": plan.from_account,
        "to_account_id": plan.to_account,
        "amount": plan.amount.amount,
        "due_on": plan.due_on,
        "made_on": plan.made_on,
    }
    conn.execute(
        insert(Row)
        .values(owner_id=owner_id, id=plan.id, **values)
        .on_conflict_do_update(index_elements=[Row.owner_id, Row.id], set_=values)
    )
    record_activity(conn, owner_id, Activity.PLANNED_PAYMENT_SAVED, plan.id)


def remove_planned(conn: Connection, owner_id: UUID, plan_id: UUID) -> None:
    """Forget one. One that is gone is fine."""
    if _delete(conn, owner_id, {plan_id}):
        record_activity(conn, owner_id, Activity.PLANNED_PAYMENT_REMOVED, plan_id)


def forget_planned(conn: Connection, owner_id: UUID, ids: Collection[UUID]) -> None:
    """Remove those that posted long ago, so that nobody needs them any more."""
    _delete(conn, owner_id, ids)


def _delete(conn: Connection, owner_id: UUID, ids: Collection[UUID]) -> bool:
    deleted = conn.scalars(
        sa.delete(Row)
        .where(Row.owner_id == owner_id, Row.id.in_(ids))
        .returning(Row.id)
    )
    return bool(deleted.all())


def move_planned(
    conn: Connection, owner_id: UUID, account_id: UUID, same_as: UUID
) -> None:
    """Give those of an account that turned out to be another one to that one.

    One between the two moves nothing, and becomes a payment from it.
    """
    start = sa.case(
        (Row.from_account_id == account_id, same_as), else_=Row.from_account_id
    )
    end = sa.case((Row.to_account_id == account_id, same_as), else_=Row.to_account_id)
    conn.execute(
        sa.update(Row)
        .where(
            Row.owner_id == owner_id,
            sa.or_(Row.from_account_id == account_id, Row.to_account_id == account_id),
        )
        .values(from_account_id=start, to_account_id=sa.func.nullif(end, start))
    )
