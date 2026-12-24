"""Store a provider's balances, and whether its connection works. See ADR 0017."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from financial_core.accounts import Money
from financial_core.connections import (
    REFRESH_EVERY,
    ConnectionState,
    closing_day,
    retry_delay,
)
from sqlalchemy import Connection, Row, Select, func, select
from sqlalchemy.dialects.postgresql import insert

from database.balances import record_balance
from database.models import (
    AccountRow,
    BalanceSnapshot,
    Observation,
    ProviderAccountRow,
    ProviderConnection,
)
from database.sync import linked_accounts


@dataclass(frozen=True)
class BalanceReading:
    source_account_id: str
    amount: Money | None  # None when the provider does not know it.
    source_at: datetime  # When the provider says that it was true.


@dataclass(frozen=True)
class ConnectionHealth:
    state: ConnectionState
    failures: int
    next_attempt_at: datetime | None  # None unless active.
    last_success_at: datetime | None


def save_balances(
    conn: Connection,
    owner_id: UUID,
    connection_id: UUID,
    readings: Collection[BalanceReading],
) -> set[str]:
    """Keep the last reading of each day, and return the accounts not linked yet.

    A repeated reading stores nothing, and neither does one that is older than the
    account's last one. Entries are only ever added, as in ADR 0005.
    """
    # Runs for the same connection take turns, so that each sees the one before.
    conn.execute(
        select(ProviderConnection.id)
        .where(*_this(owner_id, connection_id))
        .with_for_update(key_share=True)
    ).scalar_one()
    accounts = linked_accounts(conn, owner_id, connection_id)
    now = conn.execute(select(func.clock_timestamp())).scalar_one()
    for reading in readings:
        account = accounts.get(reading.source_account_id)
        if account is None or account.id is None:
            continue
        amount = None
        if reading.amount and reading.amount.currency == account.currency:
            amount = reading.amount.amount
        # A clock that runs ahead would otherwise block every later reading.
        source_at = min(reading.source_at, now)
        _save(conn, owner_id, account, amount, source_at)
    return {r.source_account_id for r in readings} - accounts.keys()


def _save(
    conn: Connection,
    owner_id: UUID,
    account: Row[Any],
    amount: Decimal | None,
    source_at: datetime,
) -> None:
    day = closing_day(source_at)
    last = conn.execute(
        select(
            BalanceSnapshot.as_of,
            BalanceSnapshot.observed_at,
            BalanceSnapshot.source_at,
            Observation.amount,
        )
        .join(
            Observation,
            sa.and_(
                Observation.owner_id == BalanceSnapshot.owner_id,
                Observation.account_id == BalanceSnapshot.account_id,
                Observation.observed_at == BalanceSnapshot.observed_at,
            ),
        )
        .where(
            BalanceSnapshot.owner_id == owner_id,
            BalanceSnapshot.account_id == account.id,
        )
        .order_by(BalanceSnapshot.as_of.desc())
        .limit(1)
    ).one_or_none()
    if last is not None and source_at < last.source_at:
        return
    if last is not None and (last.as_of, last.amount) == (day, amount):
        observed_at = last.observed_at
    else:
        entry = record_balance(
            conn, owner_id, account.id, account.currency, amount, day
        )
        observed_at = entry.observed_at
    pointer = {"observed_at": observed_at, "source_at": source_at}
    conn.execute(
        insert(BalanceSnapshot)
        .values(owner_id=owner_id, account_id=account.id, as_of=day, **pointer)
        .on_conflict_do_update(
            index_elements=["owner_id", "account_id", "as_of"], set_=pointer
        )
    )


def linked_balances(owner_id: UUID) -> Select[Any]:
    """Select each linked account with its last reading, if there is one.

    Archived accounts are left out, because no total counts them.
    """
    last = (
        select(
            BalanceSnapshot.account_id, BalanceSnapshot.as_of, BalanceSnapshot.source_at
        )
        .where(BalanceSnapshot.owner_id == owner_id)
        .distinct(BalanceSnapshot.account_id)
        .order_by(BalanceSnapshot.account_id, BalanceSnapshot.as_of.desc())
        .subquery()
    )
    return (
        select(
            ProviderAccountRow.connection_id,
            ProviderAccountRow.account_id,
            AccountRow.kind,
            last.c.as_of,
            last.c.source_at,
        )
        .join(
            AccountRow,
            sa.and_(
                AccountRow.owner_id == ProviderAccountRow.owner_id,
                AccountRow.id == ProviderAccountRow.account_id,
            ),
        )
        .outerjoin(last, last.c.account_id == ProviderAccountRow.account_id)
        .where(
            ProviderAccountRow.owner_id == owner_id, AccountRow.archived_at.is_(None)
        )
        .order_by(ProviderAccountRow.account_id)
    )


def connections(owner_id: UUID) -> Select[Any]:
    return (
        select(
            ProviderConnection.id,
            ProviderConnection.institution_name,
            ProviderConnection.state,
            ProviderConnection.failures,
            ProviderConnection.next_attempt_at,
            ProviderConnection.last_success_at,
        )
        .where(ProviderConnection.owner_id == owner_id)
        .order_by(ProviderConnection.id)
    )


def load_health(
    conn: Connection, owner_id: UUID, connection_id: UUID
) -> ConnectionHealth:
    """Fails if the owner has no such connection."""
    row = conn.execute(
        connections(owner_id).where(ProviderConnection.id == connection_id)
    ).one()
    return ConnectionHealth(
        ConnectionState(row.state),
        row.failures,
        row.next_attempt_at,
        row.last_success_at,
    )


def due_connections(conn: Connection, owner_id: UUID) -> Sequence[UUID]:
    """The owner's connections to refresh now, the longest overdue first."""
    return conn.scalars(
        select(ProviderConnection.id)
        .where(
            ProviderConnection.owner_id == owner_id,
            ProviderConnection.next_attempt_at <= func.clock_timestamp(),
        )
        .order_by(ProviderConnection.next_attempt_at)
    ).all()


# Each record function takes the health that was loaded before the attempt. It does
# nothing if another run or a repair has changed the connection since then.


def record_success(
    conn: Connection, owner_id: UUID, connection_id: UUID, seen: ConnectionHealth
) -> None:
    _record(
        conn,
        owner_id,
        connection_id,
        seen,
        failures=0,
        next_attempt_at=func.clock_timestamp() + REFRESH_EVERY,
        last_success_at=func.clock_timestamp(),
    )


def record_failure(
    conn: Connection,
    owner_id: UUID,
    connection_id: UUID,
    seen: ConnectionHealth,
    retry_after: timedelta | None = None,
) -> None:
    """Plan the next attempt, or pause the connection after the last one.

    An extra attempt before the planned one changes nothing. Otherwise, repeated
    webhooks in a short outage could use up every retry.
    """
    now = conn.execute(select(func.clock_timestamp())).scalar_one()
    if seen.failures and seen.next_attempt_at and seen.next_attempt_at > now:
        return
    failures = seen.failures + 1
    delay = retry_delay(failures, retry_after)
    plan: dict[str, Any]
    if delay is None:
        plan = {"state": ConnectionState.PAUSED.value, "next_attempt_at": None}
    else:
        plan = {"next_attempt_at": func.clock_timestamp() + delay}
    _record(conn, owner_id, connection_id, seen, failures=failures, **plan)


def record_ended(
    conn: Connection,
    owner_id: UUID,
    connection_id: UUID,
    seen: ConnectionHealth,
    state: ConnectionState,
) -> None:
    """Stop trying, because access has ended."""
    _record(
        conn,
        owner_id,
        connection_id,
        seen,
        state=state.value,
        next_attempt_at=None,
    )


def resume_connection(conn: Connection, owner_id: UUID, connection_id: UUID) -> bool:
    """Make a connection due now, after a repaired sign-in or when the owner asks.

    False if there is no such connection or its access was revoked for good.
    """
    resumed = conn.execute(
        sa.update(ProviderConnection)
        .where(
            *_this(owner_id, connection_id),
            ProviderConnection.state != ConnectionState.DISCONNECTED,
        )
        .values(
            state=ConnectionState.ACTIVE.value,
            failures=0,
            next_attempt_at=func.clock_timestamp(),
        )
    )
    return bool(resumed.rowcount)


def ask_for_sign_in(conn: Connection, owner_id: UUID, connection_id: UUID) -> None:
    """Note that a paused connection cannot go on without a new sign-in.

    An active one is left to its next refresh, because the owner may just have repaired
    it in another tab.
    """
    conn.execute(
        sa.update(ProviderConnection)
        .where(
            *_this(owner_id, connection_id),
            ProviderConnection.state == ConnectionState.PAUSED,
        )
        .values(state=ConnectionState.REAUTH_REQUIRED.value)
    )


def end_connection(conn: Connection, owner_id: UUID, connection_id: UUID) -> None:
    """Stop for good, because the provider says that the access was revoked."""
    conn.execute(
        sa.update(ProviderConnection)
        .where(*_this(owner_id, connection_id))
        .values(state=ConnectionState.DISCONNECTED.value, next_attempt_at=None)
    )


def _record(
    conn: Connection,
    owner_id: UUID,
    connection_id: UUID,
    seen: ConnectionHealth,
    **values: Any,
) -> None:
    conn.execute(
        sa.update(ProviderConnection)
        .where(
            *_this(owner_id, connection_id),
            # Every change to an active connection plans a new attempt.
            ProviderConnection.next_attempt_at == seen.next_attempt_at,
        )
        .values(**values)
    )


def _this(owner_id: UUID, connection_id: UUID) -> tuple[sa.ColumnElement[bool], ...]:
    return (
        ProviderConnection.owner_id == owner_id,
        ProviderConnection.id == connection_id,
    )
