"""Keep whether an owner turned the monthly plan on. See ADR 0058."""

from uuid import UUID

import sqlalchemy as sa
from financial_core.activity import Activity
from financial_core.connections import closing_day
from financial_core.monthly_plan import Bank, Checked
from sqlalchemy import Connection, select
from sqlalchemy.dialects.postgresql import insert

from database.activity import record_activity
from database.models import (
    AccountRow,
    MonthlyPlanRow,
    ProviderAccountRow,
    ProviderConnection,
)


def load_plan(conn: Connection, owner_id: UUID) -> Checked | None:
    """None while it is off."""
    row = conn.execute(
        select(MonthlyPlanRow.checked_on, MonthlyPlanRow.no_income).where(
            MonthlyPlanRow.owner_id == owner_id
        )
    ).one_or_none()
    return Checked(row.checked_on, row.no_income) if row else None


def save_plan(conn: Connection, owner_id: UUID, checked: Checked) -> None:
    """Turn it on, or note that it was checked again. Hold the ledger lock."""
    if load_plan(conn, owner_id) == checked:
        return
    values = {"checked_on": checked.on, "no_income": checked.no_income}
    conn.execute(
        insert(MonthlyPlanRow)
        .values(owner_id=owner_id, **values)
        .on_conflict_do_update(index_elements=[MonthlyPlanRow.owner_id], set_=values)
    )
    record_activity(conn, owner_id, Activity.MONTHLY_PLAN_CHECKED)


def remove_plan(conn: Connection, owner_id: UUID) -> None:
    """Turn it off. One that is off is fine."""
    gone = conn.scalar(
        sa.delete(MonthlyPlanRow)
        .where(MonthlyPlanRow.owner_id == owner_id)
        .returning(MonthlyPlanRow.owner_id)
    )
    if gone:
        record_activity(conn, owner_id, Activity.MONTHLY_PLAN_REMOVED)


def banks_in_use(conn: Connection, owner_id: UUID) -> list[Bank]:
    """Each sign-in with an open account, unless the owner disconnected it."""
    rows = conn.execute(
        select(
            ProviderConnection.id,
            ProviderConnection.institution_name,
            ProviderConnection.last_success_at,
        )
        .where(
            ProviderConnection.owner_id == owner_id,
            ProviderConnection.withdrawn_at.is_(None),
            sa.exists().where(
                ProviderAccountRow.owner_id == ProviderConnection.owner_id,
                ProviderAccountRow.connection_id == ProviderConnection.id,
                ProviderAccountRow.retired.is_(False),
                AccountRow.owner_id == ProviderAccountRow.owner_id,
                AccountRow.id == ProviderAccountRow.account_id,
                AccountRow.archived_at.is_(None),
            ),
        )
        .order_by(ProviderConnection.id)
    )
    return [
        Bank(
            row.id,
            row.institution_name,
            row.last_success_at and closing_day(row.last_success_at),
        )
        for row in rows
    ]
