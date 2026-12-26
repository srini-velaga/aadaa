"""Keep one log of what each person changes. See ADR 0031."""

import argparse
from collections.abc import Sequence
from typing import Any
from uuid import UUID, uuid4, uuid5

import sqlalchemy as sa
from financial_core.activity import Activity
from sqlalchemy import Connection, Row, create_engine, select, text
from sqlalchemy.dialects.postgresql import insert

from database.connection import maintenance_url
from database.models import ActivityEvent


def record_activity(
    conn: Connection,
    owner_id: UUID,
    action: Activity,
    record_id: UUID | None = None,
    *,
    once_for: UUID | None = None,
) -> None:
    """Add an event in the transaction of the change, so that both are stored or none.

    Call it only if something changed. The time and who wrote it come from the database.
    Give once_for if requests that overlap could each believe that they were the first.
    It is not stored, and nobody can read it from the event's ID.
    """
    event_id = uuid4() if once_for is None else _once(once_for, action)
    conn.execute(
        insert(ActivityEvent)
        .values(
            owner_id=owner_id, id=event_id, action=action.value, record_id=record_id
        )
        .on_conflict_do_nothing()
    )


def _once(once_for: UUID, action: Activity) -> UUID:
    return uuid5(once_for, action.value)


def is_recorded(
    owner_id: UUID, action: Activity, once_for: UUID
) -> sa.ColumnElement[bool]:
    return sa.exists().where(
        ActivityEvent.owner_id == owner_id, ActivityEvent.id == _once(once_for, action)
    )


def expire_events(engine: sa.Engine) -> None:
    """Delete every owner's events after a year, as the worker, which cannot see any."""
    with engine.begin() as conn:
        conn.execute(text("SELECT finance_sync.expire_activity()"))


def events_of(conn: Connection, owner_id: UUID) -> Sequence[Row[Any]]:
    """One owner's events in the order in which they happened."""
    return conn.execute(
        select(*ActivityEvent.__table__.columns)
        .where(ActivityEvent.owner_id == owner_id)
        .order_by(ActivityEvent.happened_at, ActivityEvent.id)
    ).all()


def main(args: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Print one person's activity log.")
    parser.add_argument("owner", type=UUID, help="The random ID of the person")
    given = parser.parse_args(args)
    with create_engine(maintenance_url()).connect() as conn:
        able = (
            "SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user"
        )
        if not conn.scalar(text(able)):
            # Row security would hide the events, and it would look as if none exist.
            raise PermissionError("Use an administrator that can see every owner")
        events = events_of(conn, given.owner)
    for event in events:
        when = event.happened_at.isoformat(" ", "seconds")
        print(when, event.written_by, event.action, event.record_id or "")
    if not events:
        print("No events of this person.")


if __name__ == "__main__":
    main()
