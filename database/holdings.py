"""Store complete holdings snapshots and read the latest. See ADRs 0008 and 0010."""

from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
from financial_core.accounts import AccountType, Money
from financial_core.investments import (
    HoldingsSnapshot,
    Position,
    Security,
    apply_snapshot,
)
from sqlalchemy import Connection, select
from sqlalchemy.dialects.postgresql import insert

from database.ledger import lock_ledger
from database.models import AccountRow, HoldingRow, HoldingSnapshotRow, SecurityRow


def record_holdings(conn: Connection, snapshot: HoldingsSnapshot) -> None:
    """Add a complete snapshot. An incomplete or repeated one changes nothing.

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
        )
    )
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
                }
                for position in snapshot.positions
            ],
        )


def load_holdings(
    conn: Connection, owner_id: UUID, account_id: UUID, as_of: datetime | None = None
) -> HoldingsSnapshot | None:
    """Load the latest holdings, or those of one instant. None means unknown."""
    mine = (
        HoldingSnapshotRow.owner_id == owner_id,
        HoldingSnapshotRow.account_id == account_id,
    )
    instant = (
        select(sa.func.max(HoldingSnapshotRow.as_of)).where(*mine).scalar_subquery()
        if as_of is None
        else as_of
    )
    rows = conn.execute(
        select(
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
        .where(*mine, HoldingSnapshotRow.as_of == instant)
        .order_by(SecurityRow.name, SecurityRow.id)
    ).all()
    if not rows:
        return None
    head = rows[0]
    return HoldingsSnapshot(
        owner_id=owner_id,
        account_id=account_id,
        as_of=head.as_of,
        currency=head.currency,
        positions=tuple(
            Position(
                Security(row.security_id, row.name, row.symbol),
                row.quantity,
                None if row.price is None else Money(row.price, row.price_currency),
            )
            for row in rows
            # An account that holds nothing still has its one snapshot row.
            if row.security_id is not None
        ),
        cash=None if head.cash is None else Money(head.cash, head.currency),
        complete=True,
    )
