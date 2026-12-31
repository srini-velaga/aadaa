"""Store complete holdings snapshots and read the latest.

See ADRs 0008 and 0010, and 0025 for those that come from a provider.
"""

from collections import defaultdict
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid5

import sqlalchemy as sa
from financial_core.accounts import AccountType, Money
from financial_core.connections import HoldingsState
from financial_core.investments import (
    HoldingsSnapshot,
    Position,
    Security,
    apply_snapshot,
)
from sqlalchemy import Connection, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import aliased

from database.ledger import lock_ledger
from database.models import (
    AccountRow,
    HoldingRow,
    HoldingSnapshotRow,
    ProviderConnection,
    SecurityRow,
)
from database.sync import linked_accounts, require_consent


@dataclass(frozen=True)
class SourceHolding:
    """One security in a provider's account. None means that it was not reported."""

    source_id: str
    name: str
    symbol: str | None
    is_cash: bool
    quantity: Decimal | None
    price: Money | None  # For a single unit.
    # Stored for later. See ADR 0028.
    type: str | None = None
    sector: str | None = None
    cost_basis: Money | None = None


@dataclass(frozen=True)
class HoldingsReading:
    """What a provider says that one account held. No time means that it did not say."""

    source_account_id: str
    as_of: datetime | None = None
    holdings: Collection[SourceHolding] = ()
    complete: bool = False
    margin_loan: Money | None = None


def investment_accounts(
    conn: Connection, owner_id: UUID, connection_id: UUID
) -> set[str]:
    """Return the provider's IDs of the accounts that can have holdings."""
    linked = linked_accounts(conn, owner_id, connection_id)
    return {id for id, row in linked.items() if row.kind == AccountType.INVESTMENT}


def save_reading(
    conn: Connection, owner_id: UUID, connection_id: UUID, reading: HoldingsReading
) -> HoldingsState:
    """Save a provider's complete list. Anything less keeps the earlier holdings."""
    lock_ledger(conn, owner_id)
    require_consent(conn, owner_id, connection_id)
    account = linked_accounts(conn, owner_id, connection_id).get(
        reading.source_account_id
    )
    if account is None:
        return HoldingsState.FAILED  # Resuming the connection links it.
    if account.kind != AccountType.INVESTMENT:
        return HoldingsState.UNSUPPORTED  # It has no account here, or no holdings.
    if reading.as_of is None:
        # An account does not lose its holdings without a word.
        known = load_holdings(conn, owner_id, account.id)
        keeps = known and (known.positions or (known.cash and known.cash.amount))
        return HoldingsState.FAILED if keeps else HoldingsState.UNSUPPORTED
    if not reading.complete or any(h.quantity is None for h in reading.holdings):
        return HoldingsState.FAILED
    provider = conn.execute(
        select(ProviderConnection.provider).where(
            ProviderConnection.owner_id == owner_id,
            ProviderConnection.id == connection_id,
        )
    ).scalar_one()
    now = conn.execute(select(sa.func.clock_timestamp())).scalar_one()
    positions, cash = [], None
    sources: dict[UUID, SourceHolding] = {}
    for held in reading.holdings:
        price, quantity = held.price, held.quantity or Decimal(0)
        # The same for every connection of this owner, and for no other owner.
        security_id = uuid5(owner_id, f"{provider}/{held.source_id}")
        position = None
        if quantity:
            security = Security(security_id, held.name, held.symbol)
            position = Position(security, quantity, price)
        if held.is_cash and price is not None and price.currency == account.currency:
            value = position.value if position else None
            value = value or Money(Decimal(0), price.currency)
            cash = value if cash is None else cash + value
        elif position:
            positions.append(position)
            sources[security_id] = held
    snapshot = HoldingsSnapshot(
        owner_id=owner_id,
        account_id=account.id,
        # A clock that runs ahead would otherwise hide every later snapshot.
        as_of=min(reading.as_of, now),
        currency=account.currency,
        positions=tuple(positions),
        cash=cash,
        complete=True,
    )
    loan = reading.margin_loan
    if loan is not None and loan.currency != account.currency:
        loan = None
    record_holdings(conn, snapshot, sources, loan)
    return HoldingsState.UPDATED


def record_holdings(
    conn: Connection,
    snapshot: HoldingsSnapshot,
    sources: Mapping[UUID, SourceHolding] | None = None,
    margin_loan: Money | None = None,
) -> None:
    """Add a complete snapshot. An incomplete or repeated one changes nothing.

    Pass what the provider said of each security to store its details as well. They
    are not compared, so an instant that was stored without them stays without.

    Raises ValueError if the instant is already stored with other contents.
    Commit it together with its sync checkpoint.
    """
    if not snapshot.complete:
        return
    owner_id, account_id = snapshot.owner_id, snapshot.account_id
    lock_ledger(conn, owner_id)
    kind = conn.scalar(
        select(AccountRow.kind).where(
            AccountRow.owner_id == owner_id, AccountRow.id == account_id
        )
    )
    if kind != AccountType.INVESTMENT:
        raise ValueError("Expected an investment account")
    stored = load_holdings(conn, owner_id, account_id, snapshot.as_of)
    if stored is not None:
        apply_snapshot(stored, snapshot)  # Raises if the contents differ.
        return
    # The owner's accounts share these labels, so compare dates across all of them.
    labeled = {
        row.security_id: row.as_of
        for row in conn.execute(
            select(HoldingRow.security_id, sa.func.max(HoldingRow.as_of).label("as_of"))
            .where(
                HoldingRow.owner_id == owner_id,
                HoldingRow.security_id.in_([p.security.id for p in snapshot.positions]),
            )
            .group_by(HoldingRow.security_id)
        )
    }
    for position in snapshot.positions:
        security = position.security
        labels = {"name": security.name, "symbol": security.symbol}
        if sources is not None:
            source = sources[security.id]
            labels |= {"type": source.type, "sector": source.sector}
        add = insert(SecurityRow).values(owner_id=owner_id, id=security.id, **labels)
        # A late snapshot must not bring an old name back.
        if security.id not in labeled or labeled[security.id] < snapshot.as_of:
            add = add.on_conflict_do_update(
                index_elements=["owner_id", "id"], set_=labels
            )
        else:
            add = add.on_conflict_do_nothing()
        conn.execute(add)
    key = {"owner_id": owner_id, "account_id": account_id, "as_of": snapshot.as_of}
    conn.execute(
        insert(HoldingSnapshotRow).values(
            **key,
            currency=snapshot.currency,
            cash=snapshot.cash.amount if snapshot.cash else None,
            **({"margin_loan": margin_loan.amount} if margin_loan else {}),
        )
    )
    # Left out without sources, so that a demo database can stay at an older revision.
    costs = {
        id: {
            "cost_basis": source.cost_basis.amount if source.cost_basis else None,
            "cost_currency": source.cost_basis.currency if source.cost_basis else None,
        }
        for id, source in (sources or {}).items()
    }
    if snapshot.positions:
        conn.execute(
            insert(HoldingRow),
            [
                {
                    **key,
                    "security_id": position.security.id,
                    "quantity": position.quantity,
                    "price": position.price.amount if position.price else None,
                    "price_currency": (
                        position.price.currency if position.price else None
                    ),
                    **costs.get(position.security.id, {}),
                }
                for position in snapshot.positions
            ],
        )


def move_holdings(
    conn: Connection,
    owner_id: UUID,
    old_account_id: UUID,
    new_account_id: UUID,
    after: datetime | None = None,
) -> None:
    """Move the snapshots after an instant, or all, to the account they belong to."""
    head, held = HoldingSnapshotRow, HoldingRow

    def moving(table: type[HoldingSnapshotRow | HoldingRow]) -> tuple[Any, ...]:
        later = () if after is None else (table.as_of > after,)
        return table.owner_id == owner_id, table.account_id == old_account_id, *later

    copied = conn.scalars(
        insert(head)
        .from_select(
            ["owner_id", "account_id", "as_of", "currency", "cash", "margin_loan"],
            select(
                head.owner_id,
                sa.literal(new_account_id),
                head.as_of,
                head.currency,
                head.cash,
                head.margin_loan,
            ).where(*moving(head)),
        )
        # A snapshot of the same instant is already there, and never changes.
        .on_conflict_do_nothing()
        .returning(head.as_of)
    ).all()
    facts = (
        held.as_of,
        held.security_id,
        held.quantity,
        held.price,
        held.price_currency,
        held.cost_basis,
        held.cost_currency,
    )
    conn.execute(
        insert(held).from_select(
            ["owner_id", "account_id", *(column.key for column in facts)],
            select(held.owner_id, sa.literal(new_account_id), *facts).where(
                *moving(held), held.as_of.in_(copied)
            ),
        )
    )
    for table in (held, head):
        conn.execute(sa.delete(table).where(*moving(table)))


def load_holdings(
    conn: Connection, owner_id: UUID, account_id: UUID, as_of: datetime | None = None
) -> HoldingsSnapshot | None:
    """Load the latest holdings, or those of one instant. None means unknown."""
    found = load_all_holdings(conn, owner_id, [account_id], as_of)
    return found.get(account_id)


def load_all_holdings(
    conn: Connection,
    owner_id: UUID,
    account_ids: Collection[UUID],
    as_of: datetime | None = None,
) -> dict[UUID, HoldingsSnapshot]:
    """Load the same for several accounts. One that is not in it is unknown.

    It is one statement, because holdings can move to another account in between and
    would then be in both.
    """
    newest = aliased(HoldingSnapshotRow)
    instant = (
        select(sa.func.max(newest.as_of))
        .where(
            newest.owner_id == owner_id,
            newest.account_id == HoldingSnapshotRow.account_id,
        )
        .scalar_subquery()
        if as_of is None
        else as_of
    )
    rows = conn.execute(
        select(
            HoldingSnapshotRow.account_id,
            HoldingSnapshotRow.as_of,
            HoldingSnapshotRow.currency,
            HoldingSnapshotRow.cash,
            HoldingRow.security_id,
            HoldingRow.quantity,
            HoldingRow.price,
            HoldingRow.price_currency,
            SecurityRow.name,
            SecurityRow.symbol,
        )
        .outerjoin(
            HoldingRow,
            sa.and_(
                HoldingRow.owner_id == HoldingSnapshotRow.owner_id,
                HoldingRow.account_id == HoldingSnapshotRow.account_id,
                HoldingRow.as_of == HoldingSnapshotRow.as_of,
            ),
        )
        .outerjoin(
            SecurityRow,
            sa.and_(
                SecurityRow.owner_id == HoldingRow.owner_id,
                SecurityRow.id == HoldingRow.security_id,
            ),
        )
        .where(
            HoldingSnapshotRow.owner_id == owner_id,
            HoldingSnapshotRow.account_id.in_(account_ids),
            HoldingSnapshotRow.as_of == instant,
        )
        .order_by(SecurityRow.name, SecurityRow.id)
    )
    by_account = defaultdict(list)
    for row in rows:
        by_account[row.account_id].append(row)
    return {
        account_id: HoldingsSnapshot(
            owner_id=owner_id,
            account_id=account_id,
            as_of=held[0].as_of,
            currency=held[0].currency,
            positions=tuple(
                Position(
                    Security(row.security_id, row.name, row.symbol),
                    row.quantity,
                    None if row.price is None else Money(row.price, row.price_currency),
                )
                for row in held
                # An account that holds nothing still has its one snapshot row.
                if row.security_id is not None
            ),
            cash=None
            if held[0].cash is None
            else Money(held[0].cash, held[0].currency),
            complete=True,
        )
        for account_id, held in by_account.items()
    }
