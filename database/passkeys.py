"""Passkeys that an owner allowed, and the sessions they opened. See ADR 0036."""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from financial_core.activity import Activity
from sqlalchemy import Connection, Row, select, text
from sqlalchemy.dialects.postgresql import insert

from database.activity import record_activity
from database.models import Passkey, PasskeySession


def allow_passkey(conn: Connection, owner_id: UUID, passkey_id: UUID) -> bool:
    """False if Supabase has no such passkey for the person who is signed in."""
    exists = text("SELECT EXISTS (SELECT FROM finance_auth.passkeys WHERE id = :id)")
    if not conn.scalar(exists, {"id": passkey_id}):
        return False
    added = conn.scalar(
        insert(Passkey)
        .values(owner_id=owner_id, id=passkey_id)
        .on_conflict_do_nothing()
        .returning(Passkey.id)
    )
    if added is not None:
        record_activity(conn, owner_id, Activity.PASSKEY_ADDED, passkey_id)
    return True


def allowed_passkeys(conn: Connection, owner_id: UUID) -> Sequence[Row[Any]]:
    return conn.execute(
        select(Passkey.id, Passkey.added_at)
        .where(Passkey.owner_id == owner_id)
        .order_by(Passkey.added_at, Passkey.id)
    ).all()


def refuse_passkey(conn: Connection, owner_id: UUID, passkey_id: UUID) -> bool:
    """It opens nothing from now on, and what it opened ends. False if it is unknown."""
    removed = conn.scalar(
        sa.delete(Passkey)
        .where(Passkey.owner_id == owner_id, Passkey.id == passkey_id)
        .returning(Passkey.id)
    )
    if removed is not None:
        record_activity(conn, owner_id, Activity.PASSKEY_REMOVED, passkey_id)
    return removed is not None


def public_key(
    conn: Connection, owner_id: UUID, credential_id: bytes
) -> tuple[UUID, bytes] | None:
    """The passkey with this credential, only if its owner allowed it."""
    keys = sa.table(
        "passkeys",
        sa.column("id", sa.Uuid()),
        sa.column("credential_id", sa.LargeBinary()),
        sa.column("public_key", sa.LargeBinary()),
        schema="finance_auth",
    )
    row = conn.execute(
        select(keys.c.id, keys.c.public_key)
        .join(Passkey, Passkey.id == keys.c.id)
        .where(Passkey.owner_id == owner_id, keys.c.credential_id == credential_id)
    ).one_or_none()
    return None if row is None else (row.id, row.public_key)


def open_session(
    conn: Connection, owner_id: UUID, session_id: UUID, passkey_id: UUID, proof: bytes
) -> bool:
    """Accept the session. False if the proof was used for another one."""
    conn.execute(
        insert(PasskeySession)
        .values(
            owner_id=owner_id,
            session_id=session_id,
            passkey_id=passkey_id,
            proof=proof,
        )
        .on_conflict_do_nothing()
    )
    # Also true when the first answer was lost and the same request came again.
    return bool(
        conn.scalar(
            select(is_open(owner_id, session_id, sa.literal(proof, sa.LargeBinary())))
        )
    )


def is_open(
    owner_id: UUID, session_id: UUID, proof: sa.ColumnElement[bytes] | None = None
) -> sa.ColumnElement[bool]:
    found = sa.exists().where(
        PasskeySession.owner_id == owner_id, PasskeySession.session_id == session_id
    )
    return found if proof is None else found.where(PasskeySession.proof == proof)
