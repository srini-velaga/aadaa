"""Preview, confirm and undo a CSV import into one manual account. See ADR 0014."""

from base64 import b64decode
from collections.abc import Collection
from dataclasses import asdict, dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, HTTPException
from financial_core.imports import Duplicate, find_duplicates
from providers.csv_import import (
    MAX_BYTES,
    MAX_ROWS,
    DateFormat,
    InvalidFile,
    Mapping,
    ParsedFile,
    PositiveAmounts,
    parse_csv,
)
from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    WithJsonSchema,
)
from sqlalchemy import Connection, Row

from database.imports import (
    discard_preview,
    load_imports,
    load_preview,
    record_import,
    save_preview,
    undo_import,
)
from database.ledger import load_ledger, lock_ledger

from .accounts import (
    NOT_FOUND,
    Access,
    _invalid,
    _manual,
    _storable,
    _text,
    today,
)
from .storage import check_files, check_uploaded

router = APIRouter(
    prefix="/v1/imports",
    responses={
        401: {"description": "Invalid session"},
        403: {"description": "MFA required"},
        503: {"description": "Service unavailable"},
    },
)
CONFLICT: dict[int | str, dict[str, Any]] = {
    409: {"description": "Not possible for this account or import as it is now"}
}


def _decoded(value: object) -> bytes:
    try:
        if isinstance(value, str):
            return b64decode(value, validate=True)
    except ValueError:
        pass
    raise ValueError("Send the file's bytes encoded as Base64")


FileName = Annotated[str, _text(255), AfterValidator(_storable)]
Column = Annotated[
    str,
    _text(200),
    AfterValidator(_storable),
    Field(description="A name from the file's first row, as written there."),
]
Content = Annotated[
    bytes,
    BeforeValidator(_decoded),
    Field(max_length=MAX_BYTES),
    WithJsonSchema(
        {
            "type": "string",
            "contentEncoding": "base64",
            "description": (
                f"The original file, Base64 encoded. UTF-8 text of at most {MAX_BYTES} "
                f"bytes and {MAX_ROWS} rows, separated by commas."
            ),
        }
    ),
]
Lines = Annotated[list[int], Field(max_length=MAX_ROWS)]


class NewImport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account_id: UUID = Field(description="A manual account that is not archived.")
    file_name: FileName
    content: Content
    date_column: Column
    date_format: DateFormat
    amount_column: Column | None = Field(
        None,
        description=(
            "The one column with all amounts. Leave it and positive_amounts out for a "
            "file that has a column each for money out and money in."
        ),
    )
    positive_amounts: PositiveAmounts | None = Field(
        None,
        description=(
            "What an amount without a minus sign means in amount_column, which needs "
            "it. Ask the owner, because many card files list purchases as positive "
            "numbers."
        ),
    )
    money_out_column: Column | None = Field(
        None, description="Often called Debit. Needs money_in_column too."
    )
    money_in_column: Column | None = Field(
        None, description="Often called Credit. Needs money_out_column too."
    )
    merchant_column: Column


class PossibleDuplicate(BaseModel):
    """The row repeats either a saved transaction or an earlier line of the file."""

    transaction_id: UUID | None = Field(
        description="The saved transaction with the same date and amount."
    )
    line: int | None = Field(
        description="The earlier line of this file with the same values."
    )
    merchant: str | None


class PreviewRow(BaseModel):
    line: int = Field(description="The first line of the row. Use it for choices.")
    last_line: int = Field(
        description=(
            "Later than line when a quoted value spans lines. A stray quote can hide "
            "whole rows this way, so show the owner which lines this row took in."
        )
    )
    posted_on: date
    amount: str = Field(
        description=(
            "Exact decimal string. Money in is positive and money out is negative in "
            "every account, including debts."
        )
    )
    merchant: str | None
    possible_duplicate: PossibleDuplicate | None
    needs_choice: bool = Field(
        description=(
            "Whether the owner must keep or skip this line, because it may be a "
            "duplicate or spans several lines."
        )
    )


class RejectedLines(BaseModel):
    line: int = Field(description="The first line of the row. Use it to skip the row.")
    last_line: int = Field(description="Differs when a quoted value spans lines.")
    reasons: list[str]


class ImportPreview(BaseModel):
    id: UUID
    account_id: UUID
    file_name: str
    currency: str
    expires_at: datetime = Field(
        description="When the uploaded file is deleted if nobody confirms it."
    )
    money_in: str = Field(description="Total of the usable rows that add money.")
    money_out: str = Field(description="Total of the others, as a negative number.")
    rows: list[PreviewRow]
    rejected: list[RejectedLines]


class Choices(BaseModel):
    model_config = ConfigDict(extra="forbid")
    skip_lines: Lines = Field(
        [], description="Lines to leave out. Every rejected line must be listed."
    )
    keep_lines: Lines = Field(
        [], description="Lines that need a choice and are right, so add them."
    )


class Import(BaseModel):
    id: UUID
    account_id: UUID
    file_name: str
    added: int = Field(description="Transactions the import added, even if undone.")
    skipped_lines: list[int]
    confirmed_at: datetime
    undone_at: datetime | None


@dataclass(frozen=True)
class _Checked:
    currency: str
    file: ParsedFile
    duplicates: dict[int, Duplicate]

    @property
    def need_choice(self) -> set[int]:
        joined = {row.line for row in self.file.rows if row.last_line != row.line}
        return joined | self.duplicates.keys()


def _check(
    conn: Connection, owner: UUID, account_id: UUID, content: bytes, mapping: Mapping
) -> _Checked:
    """Read the file against the account and ledger as they are now."""
    account = _manual(conn, owner, account_id)
    if account.archived_at is not None:
        raise HTTPException(409, "Archived accounts cannot take imports")
    try:
        parsed = parse_csv(content, mapping, account.currency, today())
    except InvalidFile as error:
        raise _invalid("body", error.field, str(error)) from None
    ledger, _ = load_ledger(conn, owner)
    stored = [row for row in ledger if row.account_id == account_id]
    return _Checked(account.currency, parsed, find_duplicates(parsed.rows, stored))


def _total(amounts: Collection[Decimal]) -> str:
    return format(sum(amounts, Decimal(0)), "f")


def _import(row: Row[Any]) -> Import:
    return Import.model_validate(row._mapping)


@router.get("")
def imports(access: Access) -> list[Import]:
    """List confirmed imports, newest first, including undone ones."""
    return [_import(row) for row in load_imports(*access)]


@router.post("/preview", status_code=201, responses=NOT_FOUND | CONFLICT)
def preview(body: NewImport, access: Access) -> ImportPreview:
    """Check a file and show what it would add. No transaction is saved.

    The file is kept until it is confirmed, cancelled or replaced by another preview
    for the same account, and for 24 hours at most.
    """
    conn, owner = access
    # Take the locks in the same order as confirming does.
    lock_ledger(conn, owner)
    mapping = Mapping(
        date_column=body.date_column,
        date_format=body.date_format,
        amount_column=body.amount_column,
        positive_amounts=body.positive_amounts,
        money_out_column=body.money_out_column,
        money_in_column=body.money_in_column,
        merchant_column=body.merchant_column,
    )
    found = _check(conn, owner, body.account_id, body.content, mapping)
    # The owner may still skip the possible duplicates.
    check_uploaded(conn, owner, len(found.file.rows) - len(found.duplicates))
    stored = {name: value for name, value in asdict(mapping).items() if value}
    saved = save_preview(
        conn, owner, body.account_id, body.file_name, body.content, stored
    )
    check_files(conn, owner)
    amounts = [row.amount.amount for row in found.file.rows]
    need_choice = found.need_choice
    rows = []
    for row in found.file.rows:
        repeat = found.duplicates.get(row.line)
        rows.append(
            PreviewRow(
                line=row.line,
                last_line=row.last_line,
                posted_on=row.posted_on,
                amount=format(row.amount.amount, "f"),
                merchant=row.merchant,
                possible_duplicate=PossibleDuplicate(**asdict(repeat))
                if repeat
                else None,
                needs_choice=row.line in need_choice,
            )
        )
    return ImportPreview(
        id=saved.id,
        account_id=body.account_id,
        file_name=body.file_name,
        currency=found.currency,
        expires_at=saved.expires_at,
        money_in=_total([amount for amount in amounts if amount > 0]),
        money_out=_total([amount for amount in amounts if amount < 0]),
        rows=rows,
        rejected=[RejectedLines(**asdict(row)) for row in found.file.rejected],
    )


@router.post("/{import_id}/confirm", responses=NOT_FOUND | CONFLICT)
def confirm(import_id: UUID, body: Choices, access: Access) -> Import:
    """Add the previewed rows, all or none, and delete the uploaded file.

    Confirming again returns the same import and adds nothing. A 409 can mean that a
    row still needs a choice, for example because another import added it meanwhile.
    Preview the file again then.
    """
    conn, owner = access
    # Wait for other changes to the ledger, so that the checks below stay true.
    lock_ledger(conn, owner)
    skipped, kept = set(body.skip_lines), set(body.keep_lines)
    for done in load_imports(conn, owner, import_id):
        if done.undone_at is not None:
            raise HTTPException(409, "This import was undone. Preview the file again")
        if set(done.skipped_lines) != skipped:
            raise HTTPException(409, "This import was confirmed with other choices")
        return _import(done)

    waiting = load_preview(conn, owner, import_id)
    if waiting is None:
        raise HTTPException(404, "Import not found. Preview the file again")
    # The file was read with these values before, so they are known to be valid.
    stored = dict(waiting.mapping)
    sign = stored.pop("positive_amounts", None)
    mapping = Mapping(
        date_format=DateFormat(stored.pop("date_format")),
        positive_amounts=PositiveAmounts(sign) if sign else None,
        **stored,
    )
    found = _check(conn, owner, waiting.account_id, waiting.content, mapping)
    rejected = {row.line for row in found.file.rejected}
    lines = rejected | {row.line for row in found.file.rows}
    for field, chosen in (("skip_lines", skipped), ("keep_lines", kept)):
        if not chosen <= lines:
            raise _invalid("body", field, "No row of the file starts on this line")
    if skipped & kept:
        raise _invalid("body", "keep_lines", "A line cannot be both kept and skipped")
    if not rejected <= skipped:
        raise HTTPException(409, "Skip every rejected line, or correct the file")
    if not found.need_choice <= skipped | kept:
        raise HTTPException(409, "Keep or skip every row that needs a choice")
    rows = [row for row in found.file.rows if row.line not in skipped]
    if not rows:
        raise _invalid("body", "skip_lines", "At least one row must be added")
    check_uploaded(conn, owner, len(rows))
    record_import(conn, owner, waiting, rows, sorted(skipped))
    (saved,) = load_imports(conn, owner, import_id)
    return _import(saved)


@router.delete("/{import_id}", status_code=204, responses=NOT_FOUND)
def undo(import_id: UUID, access: Access) -> None:
    """Undo a confirmed import, or cancel a preview and delete its file.

    Undoing hides the transactions of this import only, and removes the owner's
    categories and transfer answers for them. Undoing again changes nothing.
    """
    conn, owner = access
    lock_ledger(conn, owner)
    if not discard_preview(conn, owner, import_id) and not undo_import(
        conn, owner, import_id
    ):
        raise HTTPException(404, "Import not found")
