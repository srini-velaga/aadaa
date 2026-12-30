"""Download a list of transactions as one file. See ADR 0022."""

import io
import json
from collections.abc import Iterable
from enum import StrEnum
from typing import Any
from uuid import UUID

from fastapi import APIRouter
from financial_core.activity import Activity
from financial_core.privacy import Action
from pydantic import BaseModel, Field

from database.activity import record_activity
from database.ledger import load_ledger
from database.own_categories import own_categories

from .accounts import NOT_FOUND, Access, _accounts
from .auth import Verified
from .export import write_csv
from .privacy import CONFIRMED, require_new_code
from .transactions import (
    Filters,
    Status,
    _found,
    _ledger,
    _other_accounts,
    _watch,
)

router = APIRouter(prefix="/v1", responses={503: {"description": "Unavailable"}})
COLUMNS = (
    "date",
    "account",
    "merchant",
    "amount",
    "currency",
    "category",
    "status",
    "left_out_of_totals",
)


class FileFormat(StrEnum):
    CSV = "csv"
    JSON = "json"


# The filters are in the body, because servers keep a record of addresses.
class NewDownload(Filters):
    confirmation_id: UUID = Field(
        description="From POST /v1/me/confirmations for an export. It works once."
    )
    format: FileFormat


class TransactionFile(BaseModel):
    """The file as text, so that an answer that was cut off cannot be read as one."""

    transactions: int = Field(description="How many the file holds.")
    content: str = Field(description="Save it unchanged, encoded as UTF-8.")


@router.post("/transactions/download", responses=CONFIRMED | NOT_FOUND)
def download(body: NewDownload, access: Access, claims: Verified) -> TransactionFile:
    """Write every transaction that matches the filters into one CSV or JSON file.

    They are the ones that GET /v1/transactions lists on all its pages, in the same
    order. Money in is positive and money out is negative. No copy is kept.
    """
    conn, owner = access
    require_new_code(conn, owner, claims, body.confirmation_id, Action.EXPORT)
    record_activity(conn, owner, Activity.TRANSACTIONS_DOWNLOADED, body.confirmation_id)
    every, decisions = load_ledger(conn, owner)
    ledger = _ledger(conn, owner, every, decisions)
    found = _found(
        body,
        ledger,
        _watch(conn, owner, body),
        _other_accounts(conn, owner, body, ledger),
    )
    reasons = ledger.reasons
    names = {row.id: row.name for row in _accounts(conn, owner)}
    own: dict[UUID | None, str | None] = {
        category.id: category.name for category in own_categories(conn, owner)
    }
    # One at a time, because the ledger of a long history already takes much memory.
    rows = (
        {
            "date": row.posted_on,
            "account": names[row.account_id],
            "merchant": row.merchant,
            "amount": row.amount.amount,
            "currency": row.amount.currency,
            # The owner's own by its name, because its ID says nothing in a file. One
            # removed since the ledger was read has no name, so what it counted as.
            "category": own.get(row.own_category, row.category),
            "status": Status.PENDING if row.pending else Status.POSTED,
            "left_out_of_totals": reasons[row.id].kind if row.id in reasons else None,
        }
        for row in found
    )
    if body.format is FileFormat.CSV:
        content = write_csv(COLUMNS, rows)
    else:
        content = _write_json(rows)
    return TransactionFile(transactions=len(found), content=content)


def _write_json(rows: Iterable[dict[str, Any]]) -> str:
    """One row on each line, which is easy to look through."""
    text = io.StringIO()
    before = "[\n"
    for row in rows:
        plain = row | {"date": row["date"].isoformat(), "amount": f"{row['amount']:f}"}
        text.write(before + json.dumps(plain, ensure_ascii=False))
        before = ",\n"
    text.write("\n]\n" if before == ",\n" else "[]\n")
    return text.getvalue()
