"""Store a provider's balances, and whether its connection works. See ADR 0017."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from financial_core.accounts import Money
from financial_core.activity import Activity
from financial_core.connections import (
    CLOSING_ZONE,
    INVESTMENTS,
    REFRESH_EVERY,
    TROUBLE_AFTER,
    ConnectionState,
    HoldingsState,
    closing_day,
    retry_delay,
)
from sqlalchemy import Connection, Row, Select, func, select
from sqlalchemy.dialects.postgresql import insert

from database.activity import record_activity
from database.balances import record_balance, shown_balances
from database.credentials import forget_credential
from database.ledger import lock_ledger
from database.models import (
    AccountRow,
    BalanceSnapshot,
    BankConsent,
    Observation,
    PossibleCopy,
    ProviderAccountRow,
    ProviderConnection,
)
from database.sync import linked_accounts, require_consent

# The states that a repaired sign-in or the owner can end.
REOPENS = (
    ConnectionState.ACTIVE,
    ConnectionState.PAUSED,
    ConnectionState.REAUTH_REQUIRED,
)
# The event for what the bank said about its access.
ENDED = {
    ConnectionState.REAUTH_REQUIRED: Activity.BANK_NEEDS_SIGN_IN,
    ConnectionState.DISCONNECTED: Activity.BANK_ACCESS_ENDED,
}


@dataclass(frozen=True)
class BalanceReading:
    source_account_id: str
    amount: Money | None  # None when the provider does not know it.
    source_at: datetime  # When the provider says that it was true.
    credit_limit: Money | None = None


@dataclass(frozen=True)
class ConnectionHealth:
    state: ConnectionState
    failures: int
    next_attempt_at: datetime | None  # None unless active or disconnecting.
    last_success_at: datetime | None
    # When the provider confirmed the end of access that the owner asked for.
    revoked_at: datetime | None = None


def save_balances(
    conn: Connection,
    owner_id: UUID,
    connection_id: UUID,
    readings: Collection[BalanceReading],
) -> set[str]:
    """Keep the last reading of each day, and return the accounts not linked yet.

    A repeated reading stores nothing, and neither does one that is older than the
    account's last one. Entries are only ever added, as in ADR 0005. The first reading
    after the owner's answer about a possible copy is always stored, because it may turn
    out to be another account's.
    """
    # Runs for the same connection take turns, so that each sees the one before.
    require_consent(conn, owner_id, connection_id)
    accounts = linked_accounts(conn, owner_id, connection_id)
    now = conn.execute(select(func.clock_timestamp())).scalar_one()
    answered: dict[UUID, datetime] = {}
    for copy in conn.execute(
        select(PossibleCopy.may_be, PossibleCopy.answered_at)
        .where(
            PossibleCopy.owner_id == owner_id,
            PossibleCopy.connection_id == connection_id,
            PossibleCopy.answered_at.is_not(None),
            ~PossibleCopy.closed,
        )
        .order_by(PossibleCopy.answered_at)
    ):
        answered |= dict.fromkeys(copy.may_be, copy.answered_at)
    for reading in readings:
        account = accounts.get(reading.source_account_id)
        if account is None or account.id is None:
            continue
        amount, limit = (
            money.amount if money and money.currency == account.currency else None
            for money in (reading.amount, reading.credit_limit)
        )
        # A clock that runs ahead would otherwise block every later reading.
        source_at = min(reading.source_at, now)
        _save(
            conn,
            owner_id,
            account,
            amount,
            limit,
            source_at,
            answered.get(account.id),
        )
    return {r.source_account_id for r in readings} - accounts.keys()


def _save(
    conn: Connection,
    owner_id: UUID,
    account: Row[Any],
    amount: Decimal | None,
    credit_limit: Decimal | None,
    source_at: datetime,
    answered_at: datetime | None,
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
    if (
        last is not None
        and (last.as_of, last.amount) == (day, amount)
        and (answered_at is None or last.observed_at > answered_at)
    ):
        observed_at = last.observed_at
    else:
        entry = record_balance(
            conn, owner_id, account.id, account.currency, amount, day
        )
        observed_at = entry.observed_at
    pointer = {
        "observed_at": observed_at,
        "source_at": source_at,
        "credit_limit": credit_limit,
    }
    conn.execute(
        insert(BalanceSnapshot)
        .values(owner_id=owner_id, account_id=account.id, as_of=day, **pointer)
        .on_conflict_do_update(
            index_elements=["owner_id", "account_id", "as_of"], set_=pointer
        )
    )


def move_balances(
    conn: Connection,
    owner_id: UUID,
    old_account_id: UUID,
    new_account_id: UUID,
    since: datetime | None = None,
) -> None:
    """Move the readings stored since a time, or all, to the account they belong to.

    Only the last reading of each day moves. The others were corrected and count
    nowhere, so they go.
    """
    entry, snapshot = Observation, BalanceSnapshot
    stored = (
        entry.owner_id == owner_id,
        entry.account_id == old_account_id,
        *(() if since is None else (entry.observed_at >= since,)),
    )
    pointed = (
        snapshot.owner_id == owner_id,
        snapshot.account_id == old_account_id,
        *(() if since is None else (snapshot.observed_at >= since,)),
    )
    found = {
        row.as_of: row
        for row in conn.execute(
            select(snapshot.as_of, snapshot.source_at, snapshot.credit_limit).where(
                *pointed
            )
        )
    }
    readings = conn.execute(
        select(entry.as_of, entry.currency, entry.amount)
        .where(*stored)
        .distinct(entry.as_of)
        .order_by(entry.as_of, entry.observed_at.desc())
    ).all()
    for row in readings:
        moved = record_balance(
            conn, owner_id, new_account_id, row.currency, row.amount, row.as_of
        )
        if day := found.get(row.as_of):
            _point(conn, moved, day.source_at, day.credit_limit)
    conn.execute(sa.delete(snapshot).where(*pointed))
    conn.execute(sa.delete(entry).where(*stored))
    if since is None:
        return
    # A day can also have an earlier reading, which counts again. Nothing stores its
    # source's time or its credit limit any more. The start of the day blocks no reading
    # that is newer.
    for row in conn.execute(
        shown_balances(owner_id).where(
            entry.account_id == old_account_id, entry.as_of.in_(found)
        )
    ).all():
        start = datetime.combine(row.as_of, time(), CLOSING_ZONE)
        _point(conn, row, start)


def _point(
    conn: Connection,
    entry: Row[Any],
    source_at: datetime,
    credit_limit: Decimal | None = None,
) -> None:
    """Make an entry the reading of its day."""
    pointer = {
        "observed_at": entry.observed_at,
        "source_at": source_at,
        "credit_limit": credit_limit,
    }
    conn.execute(
        insert(BalanceSnapshot)
        .values(
            owner_id=entry.owner_id,
            account_id=entry.account_id,
            as_of=entry.as_of,
            **pointer,
        )
        .on_conflict_do_update(
            index_elements=["owner_id", "account_id", "as_of"], set_=pointer
        )
    )


def linked_balances(owner_id: UUID, *, archived: bool = False) -> Select[Any]:
    """Select each linked account with its last reading, if there is one.

    Archived accounts are left out unless asked for, because no total counts them.
    """
    last = (
        select(
            BalanceSnapshot.account_id,
            BalanceSnapshot.as_of,
            BalanceSnapshot.source_at,
            BalanceSnapshot.observed_at,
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
            last.c.observed_at,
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
            ProviderAccountRow.owner_id == owner_id,
            ~ProviderAccountRow.retired,
            sa.true() if archived else AccountRow.archived_at.is_(None),
        )
        .order_by(ProviderAccountRow.account_id)
    )


def last_readings(conn: Connection, owner_id: UUID) -> dict[UUID, tuple[date, date]]:
    """The day of the last reading of each linked account that has one.

    With it comes the newest such day of the accounts of the same connection.
    """
    rows = [
        row
        for row in conn.execute(linked_balances(owner_id, archived=True))
        if row.as_of
    ]
    newest: dict[UUID, date] = {}
    for row in rows:
        so_far = newest.get(row.connection_id, row.as_of)
        newest[row.connection_id] = max(so_far, row.as_of)
    return {row.account_id: (row.as_of, newest[row.connection_id]) for row in rows}


def connections(owner_id: UUID) -> Select[Any]:
    return (
        select(
            ProviderConnection.id,
            ProviderConnection.institution_name,
            ProviderConnection.state,
            ProviderConnection.failures,
            ProviderConnection.next_attempt_at,
            ProviderConnection.last_success_at,
            ProviderConnection.withdrawn_at,
            ProviderConnection.revoked_at,
            ProviderConnection.holdings_state,
            ProviderConnection.holdings_success_at,
            agreed_to_holdings().label("shares_holdings"),
        )
        .where(ProviderConnection.owner_id == owner_id)
        .order_by(ProviderConnection.id)
    )


def owns_connection(conn: Connection, owner_id: UUID, connection_id: UUID) -> bool:
    found = select(ProviderConnection.id).where(*_this(owner_id, connection_id))
    return conn.scalar(found) is not None


def is_disconnected(conn: Connection, owner_id: UUID, account_id: UUID) -> bool:
    """Whether the account came from a connection that will never update it again."""
    found = select(ProviderConnection.id).where(
        ProviderAccountRow.owner_id == owner_id,
        ProviderAccountRow.account_id == account_id,
        ProviderConnection.owner_id == ProviderAccountRow.owner_id,
        ProviderConnection.id == ProviderAccountRow.connection_id,
        ProviderConnection.state.in_(
            (ConnectionState.DISCONNECTING, ConnectionState.DISCONNECTED)
        ),
    )
    return conn.scalar(found) is not None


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
        row.revoked_at,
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
    """Plan the next refresh. It comes sooner while only the holdings are missing."""
    failures = holdings_failures(conn, owner_id, connection_id)
    wait = REFRESH_EVERY
    if failures:
        wait = min(retry_delay(failures) or wait, wait)
    _record(
        conn,
        owner_id,
        connection_id,
        seen,
        failures=0,
        next_attempt_at=func.clock_timestamp() + wait,
        last_success_at=func.clock_timestamp(),
    )


def record_failure(
    conn: Connection,
    owner_id: UUID,
    connection_id: UUID,
    seen: ConnectionHealth,
    retry_after: timedelta | None = None,
    give_up: bool = True,
) -> None:
    """Plan the next attempt, or stop after the last one.

    An active connection is paused then. One that is disconnecting ends without the
    provider's confirmation, revoked_at stays empty and the token is deleted.

    An extra attempt before the planned one changes nothing. Otherwise, repeated
    webhooks in a short outage could use up every retry.

    Pass give_up=False if our own keys were the reason. Such failures are counted only
    until they need attention, so that the provider still gets five days of retries.
    """
    now = conn.execute(select(func.clock_timestamp())).scalar_one()
    if seen.failures and seen.next_attempt_at and seen.next_attempt_at > now:
        return
    failures = seen.failures + 1
    if not give_up:
        failures = min(failures, TROUBLE_AFTER)
    delay = retry_delay(failures, retry_after)
    plan: dict[str, Any]
    if delay is None:
        ended = (
            ConnectionState.DISCONNECTED
            if seen.state == ConnectionState.DISCONNECTING
            else ConnectionState.PAUSED
        )
        plan = {"state": ended.value, "next_attempt_at": None}
    else:
        plan = {"next_attempt_at": func.clock_timestamp() + delay}
    recorded = _record(conn, owner_id, connection_id, seen, failures=failures, **plan)
    if not recorded or delay is not None:
        return
    gave_up = ended == ConnectionState.DISCONNECTED
    action = Activity.BANK_END_UNCONFIRMED if gave_up else Activity.BANK_PAUSED
    record_activity(conn, owner_id, action, connection_id)
    if gave_up:
        forget_credential(conn, owner_id, connection_id)


def record_ended(
    conn: Connection,
    owner_id: UUID,
    connection_id: UUID,
    seen: ConnectionHealth,
    state: ConnectionState,
) -> None:
    """Stop trying, because access has ended."""
    recorded = _record(
        conn,
        owner_id,
        connection_id,
        seen,
        state=state.value,
        next_attempt_at=None,
    )
    if recorded:
        record_activity(conn, owner_id, ENDED[state], connection_id)


def record_expiry(
    conn: Connection, owner_id: UUID, connection_id: UUID, expires_at: datetime | None
) -> None:
    """Note when the owner's permission at the institution runs out. None if never."""
    require_consent(conn, owner_id, connection_id)
    conn.execute(
        sa.update(ProviderConnection)
        .where(
            *_this(owner_id, connection_id),
            ProviderConnection.access_expires_at.is_distinct_from(expires_at),
        )
        .values(access_expires_at=expires_at)
    )


def agreed_to_holdings() -> sa.ColumnElement[bool]:
    """Whether the owner of a ProviderConnection row shares its investments with us."""
    agreed = select(BankConsent.connection_id).where(
        BankConsent.owner_id == ProviderConnection.owner_id,
        BankConsent.connection_id == ProviderConnection.id,
        BankConsent.withdrawn_at.is_(None),
        BankConsent.scopes.contains([INVESTMENTS]),
    )
    return agreed.exists()


def shares_holdings(conn: Connection, owner_id: UUID, connection_id: UUID) -> bool:
    query = select(agreed_to_holdings()).where(*_this(owner_id, connection_id))
    return bool(conn.scalar(query))


def await_holdings(conn: Connection, owner_id: UUID, connection_id: UUID) -> None:
    """Forget the last answer, because the owner has just agreed again."""
    conn.execute(
        sa.update(ProviderConnection)
        .where(*_this(owner_id, connection_id))
        .values(holdings_state=None, holdings_failures=0)
    )


def holdings_failures(conn: Connection, owner_id: UUID, connection_id: UUID) -> int:
    query = select(ProviderConnection.holdings_failures)
    return conn.scalar(query.where(*_this(owner_id, connection_id))) or 0


def record_holdings_state(
    conn: Connection,
    owner_id: UUID,
    connection_id: UUID,
    seen: ConnectionHealth,
    state: HoldingsState,
) -> None:
    """Record it apart from the connection's own state, which stays as it is.

    As in record_failure, an extra attempt before the planned one uses up no retry.
    """
    values: dict[str, Any] = {"holdings_state": state.value, "holdings_failures": 0}
    if state == HoldingsState.FAILED:
        failures = ProviderConnection.holdings_failures
        early = ProviderConnection.next_attempt_at > func.clock_timestamp()
        values["holdings_failures"] = sa.case(
            (sa.and_(failures > 0, early), failures), else_=failures + 1
        )
    elif state == HoldingsState.UPDATED:
        values["holdings_success_at"] = func.clock_timestamp()
    _record(conn, owner_id, connection_id, seen, **values)


def withdraw_consent(
    conn: Connection, owner_id: UUID, connection_id: UUID | None = None
) -> bool:
    """Stop using a connection, or all of them, and make its revocation due now.

    Withdrawing again changes nothing and returns False. Any planned refresh becomes
    the revocation.
    """
    # Linking and syncing take their locks in this order too: ledger, connection,
    # consent. A link that is just being stored is therefore found below, and a later
    # one finds its consent withdrawn.
    lock_ledger(conn, owner_id)
    this = () if connection_id is None else (ProviderConnection.id == connection_id,)
    withdrawn = conn.execute(
        sa.update(ProviderConnection)
        .where(
            ProviderConnection.owner_id == owner_id,
            ProviderConnection.withdrawn_at.is_(None),
            *this,
        )
        .values(
            state=ConnectionState.DISCONNECTING.value,
            failures=0,
            next_attempt_at=func.clock_timestamp(),
            withdrawn_at=func.clock_timestamp(),
        )
    )
    of = () if connection_id is None else (BankConsent.connection_id == connection_id,)
    conn.execute(
        sa.update(BankConsent)
        .where(
            BankConsent.owner_id == owner_id, BankConsent.withdrawn_at.is_(None), *of
        )
        .values(withdrawn_at=func.clock_timestamp())
    )
    return bool(withdrawn.rowcount)


def record_revoked(conn: Connection, owner_id: UUID, connection_id: UUID) -> None:
    """Record that the provider confirmed the end of access, and delete the token."""
    revoked = conn.execute(
        sa.update(ProviderConnection)
        .where(
            *_this(owner_id, connection_id),
            ProviderConnection.state == ConnectionState.DISCONNECTING,
        )
        .values(
            state=ConnectionState.DISCONNECTED.value,
            failures=0,
            next_attempt_at=None,
            revoked_at=func.clock_timestamp(),
        )
    )
    if revoked.rowcount:
        record_activity(conn, owner_id, Activity.BANK_ACCESS_ENDED, connection_id)
        forget_credential(conn, owner_id, connection_id)


def resume_connection(conn: Connection, owner_id: UUID, connection_id: UUID) -> bool:
    """Make a connection due now, after a repaired sign-in or when the owner asks.

    False if there is no such connection or its access ended for good. It is logged
    only if updates had stopped, because the bank's page and the bank's own message
    both report the same repair.
    """
    state = conn.scalar(
        select(ProviderConnection.state)
        .where(*_this(owner_id, connection_id))
        .with_for_update(key_share=True)
    )
    if state not in REOPENS:
        return False
    conn.execute(
        sa.update(ProviderConnection)
        .where(*_this(owner_id, connection_id))
        .values(
            state=ConnectionState.ACTIVE.value,
            failures=0,
            next_attempt_at=func.clock_timestamp(),
        )
    )
    if state != ConnectionState.ACTIVE:
        record_activity(conn, owner_id, Activity.BANK_RESUMED, connection_id)
    return True


def ask_for_sign_in(conn: Connection, owner_id: UUID, connection_id: UUID) -> None:
    """Note that a paused connection cannot go on without a new sign-in.

    An active one is left to its next refresh, because the owner may just have repaired
    it in another tab.
    """
    noted = conn.execute(
        sa.update(ProviderConnection)
        .where(
            *_this(owner_id, connection_id),
            ProviderConnection.state == ConnectionState.PAUSED,
        )
        .values(state=ConnectionState.REAUTH_REQUIRED.value)
    )
    if noted.rowcount:
        record_activity(conn, owner_id, Activity.BANK_NEEDS_SIGN_IN, connection_id)


def end_connection(conn: Connection, owner_id: UUID, connection_id: UUID) -> None:
    """Stop for good, because the provider says that the access was revoked.

    A connection whose owner withdrew consent keeps its own way to end.
    """
    ended = conn.execute(
        sa.update(ProviderConnection)
        .where(
            *_this(owner_id, connection_id),
            ProviderConnection.withdrawn_at.is_(None),
            ProviderConnection.state != ConnectionState.DISCONNECTED,
        )
        .values(state=ConnectionState.DISCONNECTED.value, next_attempt_at=None)
    )
    if ended.rowcount:
        record_activity(conn, owner_id, Activity.BANK_ACCESS_ENDED, connection_id)


def _record(
    conn: Connection,
    owner_id: UUID,
    connection_id: UUID,
    seen: ConnectionHealth,
    **values: Any,
) -> bool:
    """False if the connection has changed since then."""
    recorded = conn.execute(
        sa.update(ProviderConnection)
        .where(
            *_this(owner_id, connection_id),
            # Every change to a scheduled connection plans a new attempt.
            ProviderConnection.next_attempt_at == seen.next_attempt_at,
        )
        .values(**values)
    )
    return bool(recorded.rowcount)


def _this(owner_id: UUID, connection_id: UUID) -> tuple[sa.ColumnElement[bool], ...]:
    return (
        ProviderConnection.owner_id == owner_id,
        ProviderConnection.id == connection_id,
    )
