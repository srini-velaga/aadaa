"""Fetch a connection's holdings, apart from its balances and transactions.

The rules are in docs/adr/0025-brokerage-holdings.md.
"""

import logging
from uuid import UUID

from financial_core.connections import TROUBLE_AFTER, HoldingsState
from providers.contracts import (
    PositionSource,
    ProviderUnavailable,
    Secret,
    SecurityType,
    Unsupported,
)
from sqlalchemy import Engine

from database.connection import owner_transaction
from database.holdings import (
    HoldingsReading,
    SourceHolding,
    investment_accounts,
    save_reading,
)
from database.refresh import (
    ConnectionHealth,
    holdings_failures,
    record_holdings_state,
    shares_holdings,
)
from database.sync import ConsentWithdrawn

from .reports import report

logger = logging.getLogger(__name__)


def refresh_holdings(
    engine: Engine,
    provider: PositionSource,
    owner_id: UUID,
    connection_id: UUID,
    credential: Secret,
    seen: ConnectionHealth,
) -> None:
    """Try once and record how it went, if the owner agreed to share investments.

    A failure is not raised, because it must not count against the connection. Enough
    of those would pause the balances and transactions too.
    """
    with owner_transaction(engine, owner_id) as conn:
        if not shares_holdings(conn, owner_id, connection_id):
            return
    state = HoldingsState.FAILED
    unavailable = False
    try:
        readings = _fetch(provider, credential)
    except Exception as error:
        report(connection_id, error, " has no new holdings")
        unavailable = isinstance(error, ProviderUnavailable)
    else:
        # Nobody may notice otherwise that an account dropped out of the answer.
        with owner_transaction(engine, owner_id) as conn:
            missing = investment_accounts(conn, owner_id, connection_id)
        missing -= {reading.source_account_id for reading in readings}
        readings += map(HoldingsReading, sorted(missing))
        found = {
            _save(engine, owner_id, connection_id, reading) for reading in readings
        }
        for state in (HoldingsState.FAILED, HoldingsState.UPDATED):
            if state in found:
                break
        else:
            state = HoldingsState.UNSUPPORTED
    with owner_transaction(engine, owner_id) as conn:
        record_holdings_state(conn, owner_id, connection_id, seen, state)
        failures = holdings_failures(conn, owner_id, connection_id)
    if unavailable and failures >= TROUBLE_AFTER:
        logger.error(
            "The holdings of connection %s failed %s times in a row",
            connection_id,
            failures,
        )


def _save(
    engine: Engine, owner_id: UUID, connection_id: UUID, reading: HoldingsReading
) -> HoldingsState:
    """Save one account by itself, so that it cannot hold back the others."""
    try:
        with owner_transaction(engine, owner_id) as conn:
            return save_reading(conn, owner_id, connection_id, reading)
    except ConsentWithdrawn:
        raise
    except Exception as error:
        report(connection_id, error, " has no new holdings")
        return HoldingsState.FAILED


def _fetch(provider: PositionSource, credential: Secret) -> list[HoldingsReading]:
    report = provider.fetch_positions(credential)
    if isinstance(report, Unsupported):
        return []
    return [
        *(
            HoldingsReading(
                snapshot.account_id,
                snapshot.as_of,
                [
                    SourceHolding(
                        source_id=position.security.id,
                        name=position.security.name,
                        symbol=position.security.ticker,
                        is_cash=position.security.kind == SecurityType.CASH,
                        quantity=position.quantity,
                        price=position.price,
                        type=position.security.type,
                        sector=position.security.sector,
                        cost_basis=position.cost_basis,
                    )
                    for position in snapshot.positions
                ],
                snapshot.complete,
                snapshot.margin_loan,
            )
            for snapshot in report.snapshots
        ),
        *(HoldingsReading(account_id) for account_id in report.unsupported),
    ]
