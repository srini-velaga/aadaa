"""Fetch a connection's new transactions and commit them with its cursor.

The rules are in docs/adr/0006-provider-contracts.md and 0016-transaction-sync.md.
"""

from uuid import UUID

from financial_core.ledger import Category
from providers.contracts import (
    ConnectionClosed,
    ConnectionStatus,
    CursorRejected,
    Provider,
    ProviderError,
    ProviderTransaction,
    ReauthRequired,
    Secret,
    SyncRestartRequired,
    TransactionSource,
    Unsupported,
)
from sqlalchemy import Engine

from database.connection import owner_transaction
from database.sync import (
    Gap,
    SourceTransaction,
    SyncChanges,
    load_cursor,
    save_sync,
)

ATTEMPTS = 3


def sync_connection(
    engine: Engine,
    provider: Provider,
    owner_id: UUID,
    connection_id: UUID,
    credential: Secret,
) -> Unsupported | None:
    """Bring the ledger up to date. A failure leaves it as it was, so just retry.

    No database transaction is open while the provider is called. Two syncs of one
    connection can therefore overlap, but only one of them can save its changes. The
    other starts again from the newer cursor.
    """
    # A provider may keep answering from a saved cursor after a sign-in expires.
    status = provider.connection_status(credential)
    if status == ConnectionStatus.REAUTH_REQUIRED:
        raise ReauthRequired
    if status == ConnectionStatus.DISCONNECTED:
        raise ConnectionClosed
    for _ in range(ATTEMPTS):
        with owner_transaction(engine, owner_id) as conn:
            start = load_cursor(conn, owner_id, connection_id)
        try:
            changes = _fetch(provider, credential, start)
        except SyncRestartRequired:
            continue
        if isinstance(changes, Unsupported):
            return changes
        with owner_transaction(engine, owner_id) as conn:
            if save_sync(conn, owner_id, connection_id, start, changes):
                return None
    raise SyncRestartRequired


def _fetch(
    source: TransactionSource, credential: Secret, start: str | None
) -> SyncChanges | Unsupported:
    try:
        return _fetch_pages(source, credential, start)
    except CursorRejected:
        if start is None:
            raise
    return _fetch_pages(source, credential, None)


def _fetch_pages(
    source: TransactionSource, credential: Secret, start: str | None
) -> SyncChanges | Unsupported:
    """Combine every page into its net result, with nothing stored yet."""
    rows: dict[str, SourceTransaction] = {}
    gaps: dict[str, Gap] = {}
    removed: set[str] = set()
    cursor = start
    while True:
        page = source.sync_transactions(credential, cursor)
        if isinstance(page, Unsupported):
            return page
        for skipped in page.unreadable:
            gaps[skipped.id] = Gap(skipped.id, skipped.account_id, skipped.posted_on)
        for row in (*page.added, *page.modified):
            rows[row.id] = _to_source(row)
            gaps.pop(row.id, None)
            removed.discard(row.id)
        for id in page.removed:
            rows.pop(id, None)
            gaps.pop(id, None)
            removed.add(id)
        if not page.has_more:
            return SyncChanges(
                cursor=page.next_cursor,
                full=start is None,
                rows=rows.values(),
                gaps=gaps.values(),
                removed=removed,
            )
        if page.next_cursor == cursor:
            # The same page would come back forever.
            raise ProviderError
        cursor = page.next_cursor


def _to_source(row: ProviderTransaction) -> SourceTransaction:
    posted_on = row.posted_on or row.authorized_on
    assert posted_on is not None  # The contract requires one of them.
    return SourceTransaction(
        source_id=row.id,
        source_account_id=row.account_id,
        amount=row.amount,
        posted_on=posted_on,
        pending=row.pending,
        merchant=row.merchant or row.description or None,
        category=_category(row.category),
        predecessor_source_id=row.pending_id,
    )


def _category(value: str | None) -> Category | None:
    """A name that the ledger does not know stays uncategorized, never guessed."""
    return Category(value) if value in set(Category) else None
