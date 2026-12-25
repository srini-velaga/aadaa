"""Refresh one connection's balances, transactions and holdings, and record how it went.

The rules are in docs/adr/0017-balance-snapshots.md.
"""

from uuid import UUID

from financial_core.connections import ConnectionState
from providers.contracts import (
    ConnectionClosed,
    KeysRejected,
    Provider,
    ProviderError,
    ProviderUnavailable,
    ReauthRequired,
    Secret,
    Unsupported,
)
from sqlalchemy import Engine

from database.connection import owner_transaction
from database.refresh import (
    BalanceReading,
    ConnectionHealth,
    load_health,
    record_ended,
    record_failure,
    record_revoked,
    record_success,
    save_balances,
)
from database.sync import ConsentWithdrawn, UnknownAccount

from .holdings import refresh_holdings
from .reports import report
from .sync import sync_connection


def refresh_connection(
    engine: Engine,
    provider: Provider,
    owner_id: UUID,
    connection_id: UUID,
    credential: Secret,
) -> ConnectionHealth:
    """Try once, and return the state that the connection is in afterwards.

    Schedule the next call for its next_attempt_at. When that is None, stop: the
    provider is not asked again until resume_connection is called. Failures of the
    provider are recorded and not raised. Any other error is recorded and raised.
    Nothing is stored once the owner has withdrawn consent.
    """
    with owner_transaction(engine, owner_id) as conn:
        seen = load_health(conn, owner_id, connection_id)
    if seen.state != ConnectionState.ACTIVE:
        return seen
    try:
        _refresh(engine, provider, owner_id, connection_id, credential, seen)
    except Exception as error:
        with owner_transaction(engine, owner_id) as conn:
            if isinstance(error, ReauthRequired):
                state = ConnectionState.REAUTH_REQUIRED
                record_ended(conn, owner_id, connection_id, seen, state)
            elif isinstance(error, ConnectionClosed):
                state = ConnectionState.DISCONNECTED
                record_ended(conn, owner_id, connection_id, seen, state)
            else:
                wait = (
                    error.retry_after
                    if isinstance(error, ProviderUnavailable)
                    else None
                )
                give_up = not isinstance(error, KeysRejected)
                record_failure(conn, owner_id, connection_id, seen, wait, give_up)
        if not isinstance(error, ProviderError | UnknownAccount | ConsentWithdrawn):
            raise
        report(connection_id, error)
    else:
        with owner_transaction(engine, owner_id) as conn:
            record_success(conn, owner_id, connection_id, seen)
    with owner_transaction(engine, owner_id) as conn:
        return load_health(conn, owner_id, connection_id)


def revoke_connection(
    engine: Engine,
    provider: Provider,
    owner_id: UUID,
    connection_id: UUID,
    credential: Secret,
) -> None:
    """Ask the provider once to end access, for an owner who withdrew consent."""
    with owner_transaction(engine, owner_id) as conn:
        seen = load_health(conn, owner_id, connection_id)
    if seen.state != ConnectionState.DISCONNECTING:
        return
    try:
        provider.disconnect(credential)
    except ProviderError as error:
        wait = error.retry_after if isinstance(error, ProviderUnavailable) else None
        # Giving up deletes the token, which works again once our keys are right.
        give_up = not isinstance(error, KeysRejected)
        with owner_transaction(engine, owner_id) as conn:
            record_failure(conn, owner_id, connection_id, seen, wait, give_up)
        report(connection_id, error)
    else:
        with owner_transaction(engine, owner_id) as conn:
            record_revoked(conn, owner_id, connection_id)


def _refresh(
    engine: Engine,
    provider: Provider,
    owner_id: UUID,
    connection_id: UUID,
    credential: Secret,
    seen: ConnectionHealth,
) -> None:
    # Balances come first and commit alone. A sync that fails must not hold them back.
    balances = provider.fetch_balances(credential)
    unlinked: set[str] = set()
    if not isinstance(balances, Unsupported):
        readings = [
            BalanceReading(b.account_id, b.current, b.observed_at, b.credit_limit)
            for b in balances
        ]
        with owner_transaction(engine, owner_id) as conn:
            unlinked = save_balances(conn, owner_id, connection_id, readings)
    sync_connection(engine, provider, owner_id, connection_id, credential)
    refresh_holdings(engine, provider, owner_id, connection_id, credential, seen)
    if unlinked:
        raise UnknownAccount
