"""Limit what one person can store by hand. See ADR 0014.

Every page reads the whole ledger, and everyone shares one database and one instance.
The limits are far above what a household has. Banks are never cut off by them.

Call these after storing, in the same transaction, so that a refusal undoes it. Requests
that overlap can pass a limit by a few, except an import, which holds the ledger lock.
"""

from uuid import UUID

from fastapi.exceptions import RequestValidationError
from sqlalchemy import Connection, Select, func, select, text

from database.models import (
    AccountRow,
    AddedCardRate,
    Confirmation,
    ImportPreviewRow,
    Observation,
    OwnCategory,
    TransactionRow,
    WatchRow,
)

UPLOADED_TRANSACTIONS = 50_000
WAITING_FILES = 10
ACCOUNTS = 200
BALANCES = 20_000
CATEGORIES = 100
CARD_RATES = 200
WATCHES = 50
CONFIRMATIONS_AN_HOUR = 30


def _refuse(message: str) -> None:
    error = {"type": "limit_reached", "loc": ("body",), "msg": message}
    raise RequestValidationError([error])


def _count(conn: Connection, query: Select[tuple[int]]) -> int:
    return conn.scalars(query).one()


def check_uploaded(conn: Connection, owner: UUID, adding: int) -> None:
    """Refuse more uploaded rows than there is room for. Call this one before saving."""
    # An undone import keeps its rows, so they count.
    stored = select(func.count()).where(
        TransactionRow.owner_id == owner, TransactionRow.import_id.is_not(None)
    )
    if _count(conn, stored) + adding > UPLOADED_TRANSACTIONS:
        _refuse(
            f"All uploads together can hold {UPLOADED_TRANSACTIONS:,} transactions, "
            "undone uploads included, and this file would pass that"
        )


def check_files(conn: Connection, owner: UUID) -> None:
    waiting = select(func.count()).where(ImportPreviewRow.owner_id == owner)
    if _count(conn, waiting) > WAITING_FILES:
        _refuse(
            f"{WAITING_FILES} files are waiting to be added already. Each is deleted "
            "a day after its upload, so try again tomorrow"
        )


def check_accounts(conn: Connection, owner: UUID) -> None:
    added = select(func.count()).where(
        AccountRow.owner_id == owner, AccountRow.source == "manual"
    )
    if _count(conn, added) > ACCOUNTS:
        _refuse(f"You can add {ACCOUNTS} accounts by hand, archived ones included")


def check_balances(conn: Connection, owner: UUID) -> None:
    # Those from a bank have no request ID.
    entered = select(func.count()).where(
        Observation.owner_id == owner, Observation.request_id.is_not(None)
    )
    if _count(conn, entered) > BALANCES:
        _refuse(f"You can enter {BALANCES:,} balances, corrections included")


def check_categories(conn: Connection, owner: UUID) -> None:
    added = select(func.count()).where(OwnCategory.owner_id == owner)
    if _count(conn, added) > CATEGORIES:
        _refuse(f"You can add {CATEGORIES} categories")


def check_card_rates(conn: Connection, owner: UUID) -> None:
    added = select(func.count()).where(AddedCardRate.owner_id == owner)
    if _count(conn, added) > CARD_RATES:
        _refuse(f"You can add {CARD_RATES} rates to your cards")


def check_watches(conn: Connection, owner: UUID) -> None:
    added = select(func.count()).where(WatchRow.owner_id == owner)
    if _count(conn, added) > WATCHES:
        _refuse(f"You can watch {WATCHES} things")


def check_confirmations(conn: Connection, owner: UUID) -> None:
    recent = select(func.count()).where(
        Confirmation.owner_id == owner,
        Confirmation.created_at > func.now() - text("interval '1 hour'"),
    )
    if _count(conn, recent) > CONFIRMATIONS_AN_HOUR:
        _refuse("Too many of these requests. Try again in an hour")
