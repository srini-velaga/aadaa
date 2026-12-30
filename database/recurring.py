"""Remember which recurring payments an owner dropped. See ADR 0044."""

from collections.abc import Collection
from datetime import UTC, date, datetime
from uuid import UUID

import sqlalchemy as sa
from financial_core.activity import Activity
from sqlalchemy import Connection, select
from sqlalchemy.dialects.postgresql import insert

from database.activity import record_activity
from database.models import (
    BankConsent,
    NotRecurring,
    ProviderAccountRow,
    ProviderConnection,
)


def dropped_payments(conn: Connection, owner_id: UUID) -> set[UUID]:
    """The transactions that each stand for a recurring payment that was dropped."""
    query = select(NotRecurring.transaction_id).where(NotRecurring.owner_id == owner_id)
    return set(conn.scalars(query))


def drop_payment(conn: Connection, owner_id: UUID, transaction_id: UUID) -> None:
    """Drop the recurring payment that this transaction belongs to.

    Hold the ledger lock, and check first that it is a current one of the owner.
    """
    changed = conn.scalar(
        insert(NotRecurring)
        .values(owner_id=owner_id, transaction_id=transaction_id)
        .on_conflict_do_nothing()
        .returning(NotRecurring.transaction_id)
    )
    if changed is not None:
        record_activity(conn, owner_id, Activity.NOT_RECURRING_CHOSEN, transaction_id)


def take_payment_back(
    conn: Connection, owner_id: UUID, transaction_ids: Collection[UUID], first: UUID
) -> None:
    """List it again. Give all the choices that dropped it."""
    changed = conn.scalars(
        sa.delete(NotRecurring)
        .where(
            NotRecurring.owner_id == owner_id,
            NotRecurring.transaction_id.in_(transaction_ids),
        )
        .returning(NotRecurring.transaction_id)
    ).all()
    if changed:
        record_activity(conn, owner_id, Activity.NOT_RECURRING_REMOVED, first)


def last_heard(conn: Connection, owner_id: UUID) -> dict[UUID, datetime | None]:
    """When the bank last told all about each account that it reports, if ever."""
    query = select(
        ProviderAccountRow.account_id, ProviderConnection.last_success_at
    ).where(
        ProviderAccountRow.owner_id == owner_id,
        ProviderAccountRow.account_id.is_not(None),
        ProviderAccountRow.retired.is_(False),
        ProviderConnection.owner_id == ProviderAccountRow.owner_id,
        ProviderConnection.id == ProviderAccountRow.connection_id,
    )
    return {row.account_id: row.last_success_at for row in conn.execute(query)}


def heard_until(conn: Connection, owner_id: UUID) -> dict[UUID, date]:
    """The day on which the bank last told about each account that it reports."""
    heard = last_heard(conn, owner_id)
    return {each: at.astimezone(UTC).date() for each, at in heard.items() if at}


def linked_without_answer(conn: Connection, owner_id: UUID) -> dict[UUID, date]:
    """The day on which each account was linked whose bank never told anything."""
    query = (
        select(ProviderAccountRow.account_id, sa.func.min(BankConsent.granted_at))
        .where(
            ProviderAccountRow.owner_id == owner_id,
            ProviderAccountRow.account_id.is_not(None),
            ProviderAccountRow.retired.is_(False),
            ProviderConnection.owner_id == ProviderAccountRow.owner_id,
            ProviderConnection.id == ProviderAccountRow.connection_id,
            ProviderConnection.last_success_at.is_(None),
            BankConsent.owner_id == ProviderConnection.owner_id,
            BankConsent.connection_id == ProviderConnection.id,
        )
        .group_by(ProviderAccountRow.account_id)
    )
    return {
        account_id: granted_at.astimezone(UTC).date()
        for account_id, granted_at in conn.execute(query)
    }
