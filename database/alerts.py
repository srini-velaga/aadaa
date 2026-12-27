"""Remember which alerts an owner has read. See ADR 0043."""

from collections.abc import Collection
from datetime import timedelta
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy import Connection, func, select
from sqlalchemy.dialects.postgresql import insert

from database.models import AlertRead

# Alerts are about the current month or the last week, so an older one is not needed.
KEPT = timedelta(days=62)


def read_alerts(conn: Connection, owner_id: UUID) -> set[str]:
    query = select(AlertRead.alert).where(AlertRead.owner_id == owner_id)
    return set(conn.scalars(query))


def mark_read(
    conn: Connection, owner_id: UUID, alert: str, current: Collection[str]
) -> None:
    """Keep that the owner has read it. Marking it again changes nothing.

    `current` are all the alerts there are now. Others are forgotten after a while.
    """
    conn.execute(
        insert(AlertRead)
        .values(owner_id=owner_id, alert=alert)
        .on_conflict_do_nothing()
    )
    conn.execute(
        sa.delete(AlertRead).where(
            AlertRead.owner_id == owner_id,
            AlertRead.read_at < func.now() - KEPT,
            AlertRead.alert.not_in(current),
        )
    )


def forget_read(conn: Connection, owner_id: UUID) -> None:
    """Show every alert again."""
    conn.execute(sa.delete(AlertRead).where(AlertRead.owner_id == owner_id))
