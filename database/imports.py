"""Keep a CSV file until the owner confirms it, then add or undo it as one batch.

See ADR 0014. Every writer takes the ledger lock first, so that the duplicates
checked before saving cannot change until the save commits.
"""

from collections.abc import Collection, Mapping, Sequence
from typing import Any
from uuid import UUID, uuid4

import sqlalchemy as sa
from financial_core.activity import Activity
from financial_core.imports import ImportRow
from sqlalchemy import Connection, Engine, Row, create_engine, select, text

from database.activity import record_activity
from database.bill_schedules import forget_payments
from database.connection import maintenance_url
from database.ledger import lock_ledger
from database.models import (
    CategoryOverride,
    ImportPreviewRow,
    ImportRecord,
    LeftOutTransaction,
    NotPayday,
    NotRecurring,
    TransactionRow,
    TransferLink,
)
from database.paydays import forget_deposits


def save_preview(
    conn: Connection,
    owner_id: UUID,
    account_id: UUID,
    file_name: str,
    content: bytes,
    mapping: Mapping[str, str],
) -> Row[Any]:
    """Keep a file for 24 hours. It replaces the one waiting for the same account."""
    lock_ledger(conn, owner_id)
    _delete_expired(conn, owner_id)
    conn.execute(
        sa.delete(ImportPreviewRow).where(
            ImportPreviewRow.owner_id == owner_id,
            ImportPreviewRow.account_id == account_id,
        )
    )
    saved = conn.execute(
        sa.insert(ImportPreviewRow)
        .values(
            owner_id=owner_id,
            id=uuid4(),
            account_id=account_id,
            file_name=file_name,
            content=content,
            mapping=dict(mapping),
        )
        .returning(ImportPreviewRow.id, ImportPreviewRow.expires_at)
    ).one()
    record_activity(conn, owner_id, Activity.FILE_UPLOADED, saved.id)
    return saved


def load_preview(conn: Connection, owner_id: UUID, import_id: UUID) -> Row[Any] | None:
    """Load a waiting file. One past its deadline is gone, even if still stored."""
    return conn.execute(
        select(*ImportPreviewRow.__table__.columns).where(
            ImportPreviewRow.owner_id == owner_id,
            ImportPreviewRow.id == import_id,
            ImportPreviewRow.expires_at > sa.func.now(),
        )
    ).one_or_none()


def discard_preview(conn: Connection, owner_id: UUID, import_id: UUID) -> bool:
    """Delete a waiting file that the owner does not want. False if there is none."""
    if not _delete_preview(conn, owner_id, import_id):
        return False
    record_activity(conn, owner_id, Activity.UPLOAD_CANCELLED, import_id)
    return True


def _delete_preview(conn: Connection, owner_id: UUID, import_id: UUID) -> bool:
    deleted = conn.execute(
        sa.delete(ImportPreviewRow).where(
            ImportPreviewRow.owner_id == owner_id, ImportPreviewRow.id == import_id
        )
    )
    return deleted.rowcount == 1


def _delete_expired(conn: Connection, owner_id: UUID) -> None:
    conn.execute(
        sa.delete(ImportPreviewRow).where(
            ImportPreviewRow.owner_id == owner_id,
            ImportPreviewRow.expires_at <= sa.func.now(),
        )
    )


def load_imports(
    conn: Connection, owner_id: UUID, import_id: UUID | None = None
) -> Sequence[Row[Any]]:
    """Load confirmed imports, newest first, undone ones included."""
    added = (
        select(sa.func.count())
        .where(
            TransactionRow.owner_id == ImportRecord.owner_id,
            TransactionRow.import_id == ImportRecord.id,
        )
        .scalar_subquery()
    )
    query = select(*ImportRecord.__table__.columns, added.label("added")).where(
        ImportRecord.owner_id == owner_id
    )
    if import_id is not None:
        query = query.where(ImportRecord.id == import_id)
    return conn.execute(
        query.order_by(ImportRecord.confirmed_at.desc(), ImportRecord.id)
    ).all()


def record_import(
    conn: Connection,
    owner_id: UUID,
    preview: Row[Any],
    rows: Collection[ImportRow],
    skipped_lines: Sequence[int],
) -> None:
    """Add the chosen rows as one batch and delete the raw file."""
    lock_ledger(conn, owner_id)
    conn.execute(
        sa.insert(ImportRecord).values(
            owner_id=owner_id,
            id=preview.id,
            account_id=preview.account_id,
            file_name=preview.file_name,
            skipped_lines=list(skipped_lines),
        )
    )
    conn.execute(
        sa.insert(TransactionRow),
        [
            {
                "owner_id": owner_id,
                "id": uuid4(),
                "account_id": preview.account_id,
                # The batch and line, so a repeat of either can never add a row.
                "source_id": f"{preview.id}/{row.line}",
                "currency": row.amount.currency,
                "amount": row.amount.amount,
                "posted_on": row.posted_on,
                "pending": False,
                "merchant": row.merchant,
                "import_id": preview.id,
            }
            for row in rows
        ],
    )
    _delete_preview(conn, owner_id, preview.id)
    record_activity(conn, owner_id, Activity.IMPORT_CONFIRMED, preview.id)


def undo_import(conn: Connection, owner_id: UUID, import_id: UUID) -> bool:
    """Hide one batch and delete the owner's answers about it. False if unknown.

    The rows never return, so an answer left behind would be reported forever as one
    that cannot be applied. Undoing again keeps the original time.
    """
    lock_ledger(conn, owner_id)
    undone = conn.execute(
        sa.update(ImportRecord)
        .where(
            ImportRecord.owner_id == owner_id,
            ImportRecord.id == import_id,
            ImportRecord.undone_at.is_(None),
        )
        .values(undone_at=sa.func.clock_timestamp())
    )
    if undone.rowcount == 0:
        return bool(load_imports(conn, owner_id, import_id))
    rows = select(TransactionRow.id).where(
        TransactionRow.owner_id == owner_id, TransactionRow.import_id == import_id
    )
    conn.execute(
        sa.delete(CategoryOverride).where(
            CategoryOverride.owner_id == owner_id,
            CategoryOverride.transaction_id.in_(rows),
        )
    )
    for table in (LeftOutTransaction, NotRecurring, NotPayday):
        conn.execute(
            sa.delete(table).where(
                table.owner_id == owner_id, table.transaction_id.in_(rows)
            )
        )
    forget_payments(conn, owner_id, rows)
    forget_deposits(conn, owner_id, rows)
    conn.execute(
        sa.delete(TransferLink).where(
            TransferLink.owner_id == owner_id,
            sa.or_(TransferLink.outflow_id.in_(rows), TransferLink.inflow_id.in_(rows)),
        )
    )
    conn.execute(
        sa.update(TransactionRow)
        .where(
            TransactionRow.owner_id == owner_id, TransactionRow.import_id == import_id
        )
        .values(removed_at=sa.func.now(), current=False)
    )
    record_activity(conn, owner_id, Activity.IMPORT_UNDONE, import_id)
    return True


def expire_files(engine: Engine) -> None:
    """Delete every owner's expired files, as the worker, which cannot see any."""
    with engine.begin() as conn:
        conn.execute(text("SELECT finance_sync.expire_imports()"))


def delete_all_expired(engine: Engine) -> int:
    """Delete every owner's expired files, for owners who did not come back."""
    with engine.begin() as conn:
        if not conn.scalar(
            text(
                "SELECT rolsuper OR rolbypassrls "
                "FROM pg_roles WHERE rolname = current_user"
            )
        ):
            # Row security would hide the files, and none would look expired.
            raise PermissionError("Use an administrator that can see every owner")
        deleted = conn.execute(
            sa.delete(ImportPreviewRow).where(
                ImportPreviewRow.expires_at <= sa.func.now()
            )
        )
        return deleted.rowcount


if __name__ == "__main__":
    print(f"Deleted {delete_all_expired(create_engine(maintenance_url()))} files.")
