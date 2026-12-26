"""Append dated balance entries and read the ones that count. See ADR 0005."""

from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from financial_core.accounts import Account, AccountType
from sqlalchemy import Connection, Row, Select, select
from sqlalchemy.dialects.postgresql import insert

from database.models import AccountRow, Observation


class RequestConflict(ValueError):
    """The request ID already belongs to a different entry."""


def record_balance(
    conn: Connection,
    owner_id: UUID,
    account_id: UUID,
    currency: str,
    amount: Decimal | None,
    as_of: date,
    note: str | None = None,
    request_id: UUID | None = None,
) -> Row[Any]:
    """Add an entry, or return the entry a retried request already stored."""
    values = {
        "account_id": account_id,
        "currency": currency,
        "amount": amount,
        "as_of": as_of,
        "note": note,
    }
    columns = Observation.__table__.columns
    add = (
        insert(Observation)
        .values(owner_id=owner_id, request_id=request_id, **values)
        # Name no index. Overlapping retries can hit either unique constraint.
        .on_conflict_do_nothing()
        .returning(*columns)
    )
    stored = select(*columns).where(
        Observation.owner_id == owner_id, Observation.request_id == request_id
    )
    while True:
        row = conn.execute(add).one_or_none()
        if row is not None:
            return row
        if request_id is not None:
            row = conn.execute(stored).one_or_none()
            if row is not None:
                break
        # A different entry has the same time. Read the clock again.
    if any(row._mapping[key] != value for key, value in values.items()):
        raise RequestConflict("Request ID was used for a different entry")
    return row


def shown_balances(owner_id: UUID) -> Select[Any]:
    """Select the latest entry for each account and date."""
    return (
        select(*Observation.__table__.columns)
        .where(Observation.owner_id == owner_id)
        .distinct(Observation.account_id, Observation.as_of)
        .order_by(
            Observation.account_id,
            Observation.as_of.desc(),
            Observation.observed_at.desc(),
        )
    )


def latest_balances(owner_id: UUID, day: date) -> Select[Any]:
    """Select the entry that counts for each account on a day."""
    return (
        select(*Observation.__table__.columns)
        .where(Observation.owner_id == owner_id, Observation.as_of <= day)
        .distinct(Observation.account_id)
        .order_by(
            Observation.account_id,
            Observation.as_of.desc(),
            Observation.observed_at.desc(),
        )
    )


def accounts_on(conn: Connection, owner_id: UUID, day: date) -> list[Account]:
    """Load every account with its balance as of a day, archived ones included."""
    shown = latest_balances(owner_id, day).subquery()
    rows = conn.execute(
        select(
            AccountRow.id,
            AccountRow.kind,
            AccountRow.currency,
            shown.c.amount,
            AccountRow.archived_at,
        )
        .outerjoin(shown, shown.c.account_id == AccountRow.id)
        .where(AccountRow.owner_id == owner_id)
        .order_by(AccountRow.id)
    )
    return [
        Account(
            owner_id,
            row.id,
            AccountType(row.kind),
            row.currency,
            row.amount,
            row.archived_at,
        )
        for row in rows
    ]
