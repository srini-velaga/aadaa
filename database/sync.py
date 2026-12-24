"""Store provider connections, and each sync together with its cursor. See ADR 0016."""

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID, uuid4

import sqlalchemy as sa
from financial_core.accounts import Money
from financial_core.ledger import Category
from sqlalchemy import Connection, Row, select
from sqlalchemy.dialects.postgresql import insert

from database.ledger import lock_ledger, record_transaction, remove_transaction
from database.models import (
    AccountRow,
    ProviderAccountRow,
    ProviderConnection,
    TransactionRow,
    UnreadableRow,
)


@dataclass(frozen=True)
class SourceTransaction:
    source_id: str
    source_account_id: str
    amount: Money
    posted_on: date  # The provider's provisional date while pending.
    pending: bool
    merchant: str | None
    category: Category | None
    predecessor_source_id: str | None


@dataclass(frozen=True)
class Gap:
    """A transaction that exists at the provider and cannot be stored."""

    source_id: str
    source_account_id: str
    # None when it is pending or its date is unknown.
    posted_on: date | None


@dataclass(frozen=True)
class SyncChanges:
    """The net result of every page of one sync.

    An ID can be both a row and a gap, or both removed and a gap, when it became
    unreadable in the same sync. It is never both a row and removed.
    """

    cursor: str
    # True when the sync started from no cursor, so it holds everything there is.
    full: bool
    rows: Collection[SourceTransaction]
    gaps: Collection[Gap]
    removed: Collection[str]


class UnknownAccount(Exception):
    """The provider reports an account that link_account has not been called for."""

    def __str__(self) -> str:
        return "A provider account is not linked yet."


def add_connection(
    conn: Connection, owner_id: UUID, provider: str, source_id: str
) -> UUID:
    """Return our ID for the provider's connection, which stays the same on repeats."""
    lock_ledger(conn, owner_id)
    found = conn.scalar(
        select(ProviderConnection.id).where(
            ProviderConnection.owner_id == owner_id,
            ProviderConnection.provider == provider,
            ProviderConnection.source_id == source_id,
        )
    )
    if found is not None:
        return found
    connection_id = uuid4()
    conn.execute(
        sa.insert(ProviderConnection).values(
            owner_id=owner_id, id=connection_id, provider=provider, source_id=source_id
        )
    )
    return connection_id


def link_account(
    conn: Connection,
    owner_id: UUID,
    connection_id: UUID,
    source_id: str,
    account_id: UUID | None,
) -> None:
    """Say which account holds a provider account's rows.

    None means that the ledger cannot hold it, so its rows are kept as gaps. Giving
    it an account later clears the cursor, and the next sync fetches them again.
    """
    lock_ledger(conn, owner_id)
    this_link = (
        ProviderAccountRow.owner_id == owner_id,
        ProviderAccountRow.connection_id == connection_id,
        ProviderAccountRow.source_id == source_id,
    )
    known = conn.execute(
        select(ProviderAccountRow.account_id).where(*this_link)
    ).one_or_none()
    if known is None:
        conn.execute(
            sa.insert(ProviderAccountRow).values(
                owner_id=owner_id,
                connection_id=connection_id,
                source_id=source_id,
                account_id=account_id,
            )
        )
    elif known.account_id == account_id:
        return
    elif known.account_id is not None:
        raise ValueError("The provider account is already linked")
    else:
        conn.execute(
            sa.update(ProviderAccountRow)
            .where(*this_link)
            .values(account_id=account_id)
        )
        conn.execute(
            sa.update(ProviderConnection)
            .where(
                ProviderConnection.owner_id == owner_id,
                ProviderConnection.id == connection_id,
            )
            .values(cursor=None)
        )


def load_cursor(conn: Connection, owner_id: UUID, connection_id: UUID) -> str | None:
    """Return where the next sync starts. Fails if the owner has no such connection."""
    return conn.execute(
        select(ProviderConnection.cursor).where(
            ProviderConnection.owner_id == owner_id,
            ProviderConnection.id == connection_id,
        )
    ).scalar_one()


def save_sync(
    conn: Connection,
    owner_id: UUID,
    connection_id: UUID,
    start: str | None,
    changes: SyncChanges,
) -> bool:
    """Apply one sync and move the cursor in the caller's transaction.

    False, with nothing written, if the cursor is no longer the one that this sync
    started from. Its changes may be older than what is stored, so drop them.
    """
    lock_ledger(conn, owner_id)
    moved = conn.execute(
        sa.update(ProviderConnection)
        .where(
            ProviderConnection.owner_id == owner_id,
            ProviderConnection.id == connection_id,
            ProviderConnection.cursor.is_not_distinct_from(start),
        )
        .values(cursor=changes.cursor)
    )
    if moved.rowcount == 0:
        return False

    accounts = _accounts(conn, owner_id, connection_id)
    reported = {row.source_account_id for row in changes.rows}
    reported |= {gap.source_account_id for gap in changes.gaps}
    if not reported <= accounts.keys():
        raise UnknownAccount
    rows: list[SourceTransaction] = []
    gaps = {gap.source_id: gap for gap in changes.gaps}
    for row in changes.rows:
        if accounts[row.source_account_id].currency == row.amount.currency:
            rows.append(row)
        else:
            posted_on = None if row.pending else row.posted_on
            gaps[row.source_id] = Gap(row.source_id, row.source_account_id, posted_on)

    stored = _stored_rows(conn, owner_id, connection_id)
    saved_gaps = _saved_gaps(conn, owner_id, connection_id)
    withdrawn = set(changes.removed)
    closed = withdrawn | {row.source_id for row in rows}
    if changes.full:
        missing_rows, missing_gaps = _missing(stored, saved_gaps, rows, gaps)
        withdrawn |= missing_rows
        closed |= missing_gaps

    targets = {row.source_id: accounts[row.source_account_id].id for row in rows}
    for row in rows:
        record_transaction(
            conn,
            owner_id=owner_id,
            account_id=targets[row.source_id],
            source_id=row.source_id,
            currency=row.amount.currency,
            amount=row.amount.amount,
            posted_on=row.posted_on,
            pending=row.pending,
            merchant=row.merchant,
            provider_category=row.category,
            predecessor_source_id=row.predecessor_source_id,
        )
    # Removals come last, so that answers have already moved to a replacement.
    for old in stored:
        moved_away = targets.get(old.source_id, old.account_id) != old.account_id
        if old.source_id in withdrawn or moved_away:
            remove_transaction(conn, owner_id, old.account_id, old.source_id)
    _save_gaps(
        conn,
        owner_id,
        connection_id,
        closed=[g.source_id for g in saved_gaps if g.source_id in closed],
        gaps=gaps.values(),
    )
    return True


def _missing(
    stored: Sequence[Row[Any]],
    saved_gaps: Sequence[Row[Any]],
    rows: Iterable[SourceTransaction],
    gaps: Mapping[str, Gap],
) -> tuple[set[str], set[str]]:
    """Find the stored IDs that a full history no longer has. See ADR 0006."""
    returned = set(gaps)
    posted: list[tuple[str, date]] = [
        (gap.source_account_id, gap.posted_on)
        for gap in gaps.values()
        if gap.posted_on is not None
    ]
    for row in rows:
        returned.add(row.source_id)
        if not row.pending:
            posted.append((row.source_account_id, row.posted_on))
    oldest: dict[str, date] = {}
    for account, day in posted:
        oldest[account] = min(day, oldest.get(account, day))

    def is_missing(item: Row[Any], posted_on: date | None) -> bool:
        # The provider may offer less history than is stored.
        predates = posted_on is not None and posted_on < oldest.get(
            item.source_account_id, date.max
        )
        return item.source_id not in returned and not predates

    lost = {r.source_id for r in stored if is_missing(r, _posted_on(r))}
    kept = {r.source_id for r in stored} - lost
    return lost, {
        g.source_id
        for g in saved_gaps
        if g.source_id not in kept and is_missing(g, g.posted_on)
    }


def _posted_on(row: Row[Any]) -> date | None:
    return None if row.pending else row.posted_on


def _accounts(
    conn: Connection, owner_id: UUID, connection_id: UUID
) -> dict[str, Row[Any]]:
    """Load each provider account with our ID and currency, or None for both."""
    found = conn.execute(
        select(ProviderAccountRow.source_id, AccountRow.id, AccountRow.currency)
        .outerjoin(
            AccountRow,
            sa.and_(
                AccountRow.owner_id == ProviderAccountRow.owner_id,
                AccountRow.id == ProviderAccountRow.account_id,
            ),
        )
        .where(
            ProviderAccountRow.owner_id == owner_id,
            ProviderAccountRow.connection_id == connection_id,
        )
    )
    return {row.source_id: row for row in found}


def _stored_rows(
    conn: Connection, owner_id: UUID, connection_id: UUID
) -> Sequence[Row[Any]]:
    """Load the connection's rows that the provider has not withdrawn."""
    return conn.execute(
        select(
            TransactionRow.source_id,
            TransactionRow.account_id,
            TransactionRow.posted_on,
            TransactionRow.pending,
            ProviderAccountRow.source_id.label("source_account_id"),
        )
        .join(
            ProviderAccountRow,
            sa.and_(
                ProviderAccountRow.owner_id == TransactionRow.owner_id,
                ProviderAccountRow.account_id == TransactionRow.account_id,
            ),
        )
        .where(
            TransactionRow.owner_id == owner_id,
            ProviderAccountRow.connection_id == connection_id,
            TransactionRow.removed_at.is_(None),
            # A file that was imported into the account is not the provider's.
            TransactionRow.import_id.is_(None),
        )
        .order_by(TransactionRow.id)
    ).all()


def _saved_gaps(
    conn: Connection, owner_id: UUID, connection_id: UUID
) -> Sequence[Row[Any]]:
    return conn.execute(
        select(
            UnreadableRow.source_id,
            UnreadableRow.source_account_id,
            UnreadableRow.posted_on,
        ).where(
            UnreadableRow.owner_id == owner_id,
            UnreadableRow.connection_id == connection_id,
        )
    ).all()


def _save_gaps(
    conn: Connection,
    owner_id: UUID,
    connection_id: UUID,
    *,
    closed: Collection[str],
    gaps: Iterable[Gap],
) -> None:
    if closed:
        conn.execute(
            sa.delete(UnreadableRow).where(
                UnreadableRow.owner_id == owner_id,
                UnreadableRow.connection_id == connection_id,
                UnreadableRow.source_id.in_(closed),
            )
        )
    for gap in gaps:
        facts = {
            "source_account_id": gap.source_account_id,
            "posted_on": gap.posted_on,
        }
        conn.execute(
            insert(UnreadableRow)
            .values(
                owner_id=owner_id,
                connection_id=connection_id,
                source_id=gap.source_id,
                **facts,
            )
            .on_conflict_do_update(
                index_elements=["owner_id", "connection_id", "source_id"], set_=facts
            )
        )
