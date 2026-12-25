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
from database.refresh import record_expiry
from database.sync import (
    Gap,
    SourcePage,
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
    access = provider.fetch_access(credential)
    if access.status == ConnectionStatus.REAUTH_REQUIRED:
        raise ReauthRequired
    if access.status == ConnectionStatus.DISCONNECTED:
        raise ConnectionClosed
    with owner_transaction(engine, owner_id) as conn:
        record_expiry(conn, owner_id, connection_id, access.expires_at)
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
    pages: list[SourcePage] = []
    cursor = start
    while True:
        page = source.sync_transactions(credential, cursor)
        if isinstance(page, Unsupported):
            return page
        pages.append(
            SourcePage(
                rows=[_to_source(row) for row in (*page.added, *page.modified)],
                gaps=[
                    Gap(row.id, row.account_id, row.posted_on)
                    for row in page.unreadable
                ],
                removed=page.removed,
            )
        )
        if not page.has_more:
            return SyncChanges(page.next_cursor, start is None, pages)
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
        authorized_on=row.authorized_on,
        merchant_source_id=row.merchant_id,
        category_detail=row.category_detail,
        category_confidence=row.category_confidence,
    )


def _category(value: str | None) -> Category | None:
    """A name that the ledger does not know stays uncategorized, never guessed."""
    return Category(value) if value in set(Category) else None
