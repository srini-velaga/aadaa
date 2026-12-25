"""Download a list of transactions as one file. See ADR 0022."""

import json
from enum import StrEnum
from uuid import UUID

from fastapi import APIRouter
from financial_core.privacy import Action
from pydantic import BaseModel, Field

from database.ledger import load_ledger

from .accounts import NOT_FOUND, Access, _accounts
from .auth import Verified
from .export import write_csv
from .privacy import CONFIRMED, require_new_code
from .transactions import Filters, Status, _found, _reasons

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
    ledger, decisions = load_ledger(conn, owner)
    accounts, reasons = _reasons(conn, owner, ledger, decisions)
    found = _found(body, ledger, accounts)
    names = {row.id: row.name for row in _accounts(conn, owner)}
    rows = [
        {
            "date": row.posted_on,
            "account": names[row.account_id],
            "merchant": row.merchant,
            "amount": row.amount.amount,
            "currency": row.amount.currency,
            "category": row.category,
            "status": Status.PENDING if row.pending else Status.POSTED,
            "left_out_of_totals": reasons[row.id].kind if row.id in reasons else None,
        }
        for row in found
    ]
    if body.format is FileFormat.CSV:
        content = write_csv(COLUMNS, rows)
    else:
        plain = [
            row | {"date": row["date"].isoformat(), "amount": f"{row['amount']:f}"}
            for row in rows
        ]
        # One on each line is easy to look through, and short for a long history.
        lines = (json.dumps(row, ensure_ascii=False) for row in plain)
        content = "[\n" + ",\n".join(lines) + "\n]\n"
    return TransactionFile(transactions=len(rows), content=content)
