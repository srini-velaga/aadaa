"""Append dated balance entries and read the ones that count. See ADR 0005."""

from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from financial_core.accounts import Account, AccountType
from financial_core.estimates import ESTIMATED, PostedTotal
from sqlalchemy import Connection, Row, Select, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import aliased

from database.models import AccountRow, Observation, PossibleCopy, TransactionRow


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


def continued_accounts(owner_id: UUID) -> Select[Any]:
    """Select each typed-in account that the owner said is a bank's, and that one.

    An answer about two accounts of a bank leaves only one of them, so there is no
    account with the ID of the question then. See ADR 0034.
    """
    other = aliased(AccountRow)
    return (
        select(PossibleCopy.same_as.label("old_id"), PossibleCopy.id.label("new_id"))
        .join(
            other,
            sa.and_(
                other.owner_id == PossibleCopy.owner_id, other.id == PossibleCopy.id
            ),
        )
        .where(PossibleCopy.owner_id == owner_id, PossibleCopy.same_as.is_not(None))
    )


def accounts_on(
    conn: Connection, owner_id: UUID, day: date, *, demo: bool = False
) -> list[Account]:
    """Load every account with its balance as of a day, archived ones included.

    The demo has no banks. Its database can be older than their tables, and its login
    has no access to them.
    """
    shown = latest_balances(owner_id, day).subquery()
    query = (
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
    if not demo:
        continued = continued_accounts(owner_id).subquery()
        query = query.add_columns(continued.c.new_id).outerjoin(
            continued, continued.c.old_id == AccountRow.id
        )
    rows = conn.execute(query)
    return [
        Account(
            owner_id,
            row.id,
            AccountType(row.kind),
            row.currency,
            row.amount,
            row.archived_at,
            None if demo else row.new_id,
        )
        for row in rows
    ]


def posted_in_bank_accounts(conn: Connection, owner_id: UUID) -> list[PostedTotal]:
    """Load what a balance from before a bank's first one is worked out from.

    A choice to leave a transaction out counts for spending only, so it is not read.
    Uploaded rows are only in typed-in accounts. See ADR 0038.
    """
    rows = conn.execute(
        select(
            TransactionRow.account_id,
            TransactionRow.posted_on,
            sa.func.sum(TransactionRow.amount).label("amount"),
        )
        .join(
            AccountRow,
            sa.and_(
                AccountRow.owner_id == TransactionRow.owner_id,
                AccountRow.id == TransactionRow.account_id,
            ),
        )
        .where(
            TransactionRow.owner_id == owner_id,
            TransactionRow.current,
            ~TransactionRow.pending,
            TransactionRow.import_id.is_(None),
            AccountRow.source != "manual",
            AccountRow.kind.in_([kind.value for kind in ESTIMATED]),
        )
        .group_by(TransactionRow.account_id, TransactionRow.posted_on)
    )
    return [PostedTotal(row.account_id, row.posted_on, row.amount) for row in rows]
