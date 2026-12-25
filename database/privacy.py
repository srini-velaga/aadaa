"""Confirm sensitive actions with a new code, and record requests to delete an owner.

See ADR 0022.
"""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

import sqlalchemy as sa
from financial_core.activity import Activity
from financial_core.privacy import CONFIRM_WITHIN, Action
from sqlalchemy import Connection, Row, func, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import aliased

from database.activity import record_activity
from database.models import Confirmation, Erasure
from database.refresh import withdraw_consent


def ask_to_confirm(
    conn: Connection,
    owner_id: UUID,
    session_id: UUID,
    action: Action,
    connection_id: UUID | None = None,
) -> Row[Any]:
    """Remember what the owner wants to do, before they enter a new code for it."""
    return conn.execute(
        sa.insert(Confirmation)
        .values(
            owner_id=owner_id,
            id=uuid4(),
            session_id=session_id,
            action=action.value,
            connection_id=connection_id,
        )
        .returning(
            Confirmation.id,
            (Confirmation.created_at + CONFIRM_WITHIN).label("expires_at"),
        )
    ).one()


def has_older_authenticator(conn: Connection) -> bool:
    """Whether the authenticator that this session used last is older than the session.

    Someone who only holds a stolen session could add one of their own to it.
    """
    query = text("SELECT has_older_factor FROM finance_auth.active_session")
    return bool(conn.scalar(query))


def use_confirmation(
    conn: Connection,
    owner_id: UUID,
    session_id: UUID,
    proven_at: datetime,
    confirmation_id: UUID,
    action: Action,
    connection_id: UUID | None = None,
) -> bool:
    """Use up the request and its code. False unless both allow exactly this action.

    proven_at is when the session's last code was accepted. It must be after the
    request, so a code from signing in never counts.
    """
    other = aliased(Confirmation)
    used = conn.execute(
        sa.update(Confirmation)
        .where(
            Confirmation.owner_id == owner_id,
            Confirmation.id == confirmation_id,
            Confirmation.session_id == session_id,
            Confirmation.action == action.value,
            Confirmation.connection_id.is_not_distinct_from(connection_id),
            Confirmation.used_at.is_(None),
            Confirmation.created_at > func.clock_timestamp() - CONFIRM_WITHIN,
            # Supabase reports whole seconds.
            func.date_trunc("second", Confirmation.created_at) <= proven_at,
            ~sa.exists().where(
                other.owner_id == owner_id,
                other.session_id == session_id,
                other.proven_at == proven_at,
            ),
        )
        .values(proven_at=proven_at, used_at=func.clock_timestamp())
    )
    return used.rowcount == 1


def request_erasure(conn: Connection, owner_id: UUID) -> None:
    """Close the owner's access from the next request on, and withdraw every consent.

    The worker deletes the data. See database.erasure.
    """
    asked = conn.scalar(
        insert(Erasure)
        .values(owner_id=owner_id)
        .on_conflict_do_nothing()
        .returning(Erasure.owner_id)
    )
    if asked is not None:
        record_activity(conn, owner_id, Activity.DELETION_REQUESTED)
    withdraw_consent(conn, owner_id)


def is_closing(owner_id: UUID) -> sa.ColumnElement[bool]:
    return sa.exists().where(Erasure.owner_id == owner_id)
