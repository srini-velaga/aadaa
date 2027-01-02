"""Manual accounts and their dated balances, always scoped to the signed-in owner."""

import re
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.exceptions import RequestValidationError
from financial_core.account_matching import UNNAMED
from financial_core.accounts import CURRENCIES, AccountType
from financial_core.activity import Activity
from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
)
from sqlalchemy import Connection, Row, exists, func, select, update
from sqlalchemy.dialects.postgresql import insert

from database.activity import record_activity
from database.balances import (
    RequestConflict,
    continued_accounts,
    latest_balances,
    record_balance,
    shown_balances,
)
from database.models import AccountRow, Observation, ProviderAccountRow
from database.refresh import is_disconnected
from database.sync import unsaved_transactions

from .auth import authorized, sign_out
from .demo import DemoAccess
from .storage import check_accounts, check_balances

router = APIRouter(
    prefix="/v1",
    responses={
        401: {"description": "Invalid session"},
        403: {"description": "MFA required"},
        503: {"description": "Service unavailable"},
    },
)
demo_router = APIRouter(
    prefix="/v1/demo", responses={503: {"description": "Unavailable"}}
)
router.add_api_route("/auth/sign-out", sign_out, methods=["POST"], status_code=204)

Access = Annotated[tuple[Connection, UUID], Depends(authorized, scope="function")]


def _iso_day(value: object) -> object:
    # Pydantic would also accept timestamps and numbers and pick a day from them.
    if isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        return value
    raise ValueError("Use a calendar date written as YYYY-MM-DD")


def today() -> date:
    # UTC+14 is the furthest ahead any local calendar can be.
    return (datetime.now(UTC) + timedelta(hours=14)).date()


def _not_future(value: date) -> date:
    if value > today():
        raise ValueError("A balance date cannot be in the future")
    return value


def _supported(value: str) -> str:
    if value not in CURRENCIES:
        raise ValueError("Unsupported ISO 4217 code")
    return value


def _storable(value: str) -> str:
    if "\0" in value:
        raise ValueError("Text cannot contain null characters")
    return value


def _text(max_length: int) -> Any:
    return StringConstraints(strip_whitespace=True, min_length=1, max_length=max_length)


Name = Annotated[str, _text(100), AfterValidator(_storable)]
Institution = Annotated[str, _text(80), AfterValidator(_storable)]
Note = Annotated[str, _text(240), AfterValidator(_storable)]
Day = Annotated[date, BeforeValidator(_iso_day)]
BalanceDay = Annotated[
    Day,
    AfterValidator(_not_future),
    Field(description="Calendar date the balance applies to. Not in the future."),
]
Currency = Annotated[
    str,
    AfterValidator(_supported),
    Field(json_schema_extra={"enum": sorted(CURRENCIES)}),
]
Amount = Annotated[
    str,
    StringConstraints(pattern=r"^-?[0-9]+(\.[0-9]+)?$", max_length=40),
    Field(
        description=(
            "Exact decimal string. For an asset, positive is money held and negative "
            "is an overdraft. For a debt, positive is money owed and negative is a "
            "credit in the owner's favor, which raises net worth. The sign is stored "
            "as sent."
        )
    ),
]
RequestId = Annotated[
    UUID,
    Field(
        description=(
            "Create one for each new save and send the same one when retrying it. "
            "A retry returns the original. Different details return 409."
        )
    ),
]


class Balance(BaseModel):
    amount: str | None = Field(description="Null means unknown, never zero.")
    currency: str
    as_of: date = Field(description="Calendar date the balance applies to.")
    observed_at: datetime = Field(description="When this entry was saved.")
    note: str | None


class AccountDetails(BaseModel):
    id: UUID
    name: str
    kind: AccountType
    currency: str
    source: str = Field(description='Only "manual" accounts can be edited.')
    institution_name: str | None
    archived_at: datetime | None
    balance: Balance | None = Field(
        description=(
            "The entry that counts today, as in the overview. Null when the account "
            "has none. A null amount inside it is unknown too."
        )
    )


class DemoAccount(AccountDetails):
    pass


class Account(AccountDetails):
    original_name: str | None = None
    nickname: str | None = None
    mask: str | None = Field(
        description=(
            "The last digits of its number, at most four characters. Null for an "
            "account that is not from a bank, or whose bank does not tell."
        )
    )
    unsaved_transactions: int = Field(
        description=(
            "How many of its bank transactions could not be saved. Above zero, its "
            "transactions and every total of them are partial."
        )
    )
    continued_by: UUID | None = Field(
        description=(
            "For an account that was typed in, the bank's account that it turned out "
            "to be. It is archived then, but net worth counts it until the day of the "
            "first known balance there."
        )
    )


class Nickname(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nickname: Annotated[
        str,
        StringConstraints(strip_whitespace=True, max_length=100),
        AfterValidator(_storable),
    ]


class Rename(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Name


class OpeningBalance(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount: Amount
    as_of: BalanceDay
    note: Note | None = None


class NewAccount(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: RequestId
    name: Name
    kind: AccountType
    currency: Currency
    institution_name: Institution | None = None
    opening_balance: OpeningBalance | None = None


class NewBalance(OpeningBalance):
    request_id: RequestId
    currency: Currency


demo_fields = (
    AccountRow.id,
    AccountRow.name,
    AccountRow.kind,
    AccountRow.currency,
    AccountRow.source,
    AccountRow.institution_name,
    AccountRow.archived_at,
)
fields = (*demo_fields, AccountRow.nickname)
NOT_FOUND: dict[int | str, dict[str, Any]] = {404: {"description": "Not found"}}
CONFLICT: dict[int | str, dict[str, Any]] = {
    409: {"description": "Not editable, or request ID already used"}
}


def _account(
    conn: Connection, owner: UUID, account_id: UUID, lock: bool = False
) -> Row[Any]:
    query = select(*fields).where(
        AccountRow.owner_id == owner, AccountRow.id == account_id
    )
    if lock:
        query = query.with_for_update(key_share=True)
    row = conn.execute(query).one_or_none()
    if row is None:
        raise HTTPException(404, "Account not found")
    return row


def _manual(conn: Connection, owner: UUID, account_id: UUID) -> Row[Any]:
    """Load an editable account and lock it, so archiving cannot overlap an edit."""
    row = _account(conn, owner, account_id, lock=True)
    if row.source != "manual":
        raise HTTPException(409, "Only manual accounts can be edited")
    return row


def _archivable(conn: Connection, owner: UUID, account_id: UUID) -> Row[Any]:
    """Lock an account that no bank keeps up to date, so that it can be archived."""
    row = _account(conn, owner, account_id, lock=True)
    if row.source != "manual" and not is_disconnected(conn, owner, account_id):
        raise HTTPException(409, "Disconnect the bank before archiving its account")
    return row


def _saved(conn: Connection, owner: UUID, account_id: UUID, request_id: UUID) -> bool:
    """Whether this account already has the entry a request would add."""
    found = exists().where(
        Observation.owner_id == owner,
        Observation.account_id == account_id,
        Observation.request_id == request_id,
    )
    return bool(conn.scalar(select(found)))


def _invalid(place: str, field: str, message: str) -> Exception:
    error = {"type": "value_error", "loc": (place, field), "msg": message}
    return RequestValidationError([error])


def _save(
    conn: Connection,
    owner: UUID,
    account: Row[Any],
    request_id: UUID,
    body: OpeningBalance,
) -> Row[Any]:
    try:
        return record_balance(
            conn,
            owner,
            account.id,
            account.currency,
            Decimal(body.amount),
            body.as_of,
            body.note,
            request_id,
        )
    except RequestConflict as error:
        raise HTTPException(409, str(error)) from None


def _balance(row: Row[Any]) -> Balance:
    return Balance(
        amount=format(row.amount, "f") if row.amount is not None else None,
        currency=row.currency,
        as_of=row.as_of,
        observed_at=row.observed_at,
        note=row.note,
    )


def _accounts(
    conn: Connection, owner: UUID, *, demo: bool = False
) -> Sequence[Row[Any]]:
    query = (
        select(*(demo_fields if demo else fields))
        .where(AccountRow.owner_id == owner)
        .order_by(AccountRow.id)
    )
    return conn.execute(query).all()


def _balances(conn: Connection, owner: UUID) -> dict[UUID, Balance]:
    rows = conn.execute(latest_balances(owner, today()))
    return {row.account_id: _balance(row) for row in rows}


def _labels(
    conn: Connection, owner: UUID, rows: Sequence[Row[Any]], *, demo: bool = False
) -> dict[UUID, tuple[str, str, str | None]]:
    """Display name, current source name and mask. Never use these for matching."""
    if demo:
        return {row.id: (row.name, row.name, None) for row in rows}
    links = conn.execute(
        select(
            ProviderAccountRow.account_id,
            ProviderAccountRow.name,
            ProviderAccountRow.mask,
        ).where(
            ProviderAccountRow.owner_id == owner,
            ProviderAccountRow.account_id.is_not(None),
            ~ProviderAccountRow.retired,
        )
    )
    banks = {link.account_id: link for link in links}
    labels = {}
    for row in rows:
        bank = banks.get(row.id)
        original = (bank.name or "").strip() if bank else ""
        if not original or original == UNNAMED:
            original = row.name
        labels[row.id] = (
            row.nickname or original,
            original,
            bank.mask if bank else None,
        )
    return labels


def _names(conn: Connection, owner: UUID, *, demo: bool = False) -> dict[UUID, str]:
    labels = _labels(conn, owner, _accounts(conn, owner, demo=demo), demo=demo)
    return {key: label[0] for key, label in labels.items()}


def _shown(conn: Connection, owner: UUID, *rows: Row[Any]) -> list[Account]:
    unsaved = Counter(
        account_id
        for gap in unsaved_transactions(conn, owner).values()
        for account_id in {account_id for account_id, _ in gap.places}
    )
    labels = _labels(conn, owner, rows)
    continued = {r.old_id: r.new_id for r in conn.execute(continued_accounts(owner))}
    balances = _balances(conn, owner)
    return [
        Account(
            **{**row._mapping, "name": labels[row.id][0]},
            original_name=labels[row.id][1],
            balance=balances.get(row.id),
            mask=labels[row.id][2],
            unsaved_transactions=unsaved[row.id],
            continued_by=continued.get(row.id),
        )
        for row in rows
    ]


@router.get("/accounts")
def accounts(access: Access) -> list[Account]:
    """List every account, including archived ones."""
    return _shown(*access, *_accounts(*access))


@demo_router.get("/accounts")
def demo_accounts(access: DemoAccess) -> list[DemoAccount]:
    """List the synthetic owner's accounts and balances. No sign-in, read only."""
    conn, owner = access
    balances = _balances(conn, owner)
    return [
        DemoAccount(**account._mapping, balance=balances.get(account.id))
        for account in _accounts(conn, owner, demo=True)
    ]


@router.post("/accounts", status_code=201, responses=CONFLICT)
def create(body: NewAccount, access: Access) -> Account:
    """Create a manual account. The request ID becomes the account ID.

    Retrying after the account was renamed returns 409 and creates nothing.
    """
    conn, owner = access
    values = {
        "name": body.name,
        "kind": body.kind.value,
        "currency": body.currency,
        "institution_name": body.institution_name,
        "source": "manual",
    }
    row = conn.execute(
        insert(AccountRow)
        .values(owner_id=owner, id=body.request_id, **values)
        # Name no index. Overlapping retries can hit either unique constraint.
        .on_conflict_do_nothing()
        .returning(*fields)
    ).one_or_none()
    added = row is not None
    if row is None:
        row = _account(conn, owner, body.request_id)
        opened = _saved(conn, owner, row.id, body.request_id)
        if opened != (body.opening_balance is not None) or any(
            row._mapping[key] != value for key, value in values.items()
        ):
            raise HTTPException(409, "Request ID was used for a different account")
    else:
        check_accounts(conn, owner)
        record_activity(conn, owner, Activity.ACCOUNT_ADDED, row.id)
    if body.opening_balance is not None:
        _save(conn, owner, row, body.request_id, body.opening_balance)
        if added:
            check_balances(conn, owner)
    return _shown(conn, owner, row)[0]


@router.get("/accounts/{account_id}", responses=NOT_FOUND)
def detail(account_id: UUID, access: Access) -> Account:
    conn, owner = access
    return _shown(conn, owner, _account(conn, owner, account_id))[0]


@router.put("/accounts/{account_id}/nickname", responses=NOT_FOUND)
def set_nickname(account_id: UUID, body: Nickname, access: Access) -> Account:
    """Set a display label, or clear it with an empty string."""
    conn, owner = access
    account = _account(conn, owner, account_id, lock=True)
    nickname = body.nickname or None
    if account.nickname != nickname:
        account = conn.execute(
            update(AccountRow)
            .where(AccountRow.owner_id == owner, AccountRow.id == account_id)
            .values(nickname=nickname)
            .returning(*fields)
        ).one()
        record_activity(conn, owner, Activity.ACCOUNT_RENAMED, account_id)
    return _shown(conn, owner, account)[0]


@router.patch("/accounts/{account_id}", responses=NOT_FOUND | CONFLICT)
def rename(account_id: UUID, body: Rename, access: Access) -> Account:
    conn, owner = access
    account = _manual(conn, owner, account_id)
    if account.archived_at is not None:
        raise HTTPException(409, "Archived accounts cannot be renamed")
    if account.name != body.name:
        record_activity(conn, owner, Activity.ACCOUNT_RENAMED, account_id)
    query = (
        update(AccountRow)
        .where(AccountRow.owner_id == owner, AccountRow.id == account_id)
        .values(name=body.name)
        .returning(*fields)
    )
    return _shown(conn, owner, conn.execute(query).one())[0]


@router.post("/accounts/{account_id}/archive", responses=NOT_FOUND | CONFLICT)
def archive(account_id: UUID, access: Access) -> Account:
    """Remove an account from current totals and keep its history.

    An account from a bank can be archived once that bank is disconnected. Archiving
    again keeps the original time.
    """
    conn, owner = access
    if _archivable(conn, owner, account_id).archived_at is None:
        record_activity(conn, owner, Activity.ACCOUNT_ARCHIVED, account_id)
    # now() is when the request began, which can precede a balance it waited for.
    archived_at = func.coalesce(AccountRow.archived_at, func.clock_timestamp())
    query = (
        update(AccountRow)
        .where(AccountRow.owner_id == owner, AccountRow.id == account_id)
        .values(archived_at=archived_at)
        .returning(*fields)
    )
    return _shown(conn, owner, conn.execute(query).one())[0]


@router.post("/accounts/{account_id}/restore", responses=NOT_FOUND | CONFLICT)
def restore(account_id: UUID, access: Access) -> Account:
    """Bring an archived account back into current totals.

    It counts again on every day since its first balance, as if it was never archived.
    Restoring an account that is not archived changes nothing.
    """
    conn, owner = access
    row = _account(conn, owner, account_id, lock=True)
    [shown] = _shown(conn, owner, row)
    if shown.archived_at is None:
        return shown
    if shown.continued_by is not None:
        raise HTTPException(409, "Change the answer about its bank account instead")
    record_activity(conn, owner, Activity.ACCOUNT_RESTORED, account_id)
    query = (
        update(AccountRow)
        .where(AccountRow.owner_id == owner, AccountRow.id == account_id)
        .values(archived_at=None)
        .returning(*fields)
    )
    return _shown(conn, owner, conn.execute(query).one())[0]


@router.post(
    "/accounts/{account_id}/balances",
    status_code=201,
    responses=NOT_FOUND | CONFLICT,
)
def add_balance(account_id: UUID, body: NewBalance, access: Access) -> Balance:
    """Add a dated balance. An entry for the same date corrects the earlier one."""
    conn, owner = access
    account = _manual(conn, owner, account_id)
    if body.currency != account.currency:
        raise _invalid("body", "currency", f"This account uses {account.currency}")
    # A retry of an entry saved before archiving still returns that entry.
    repeated = _saved(conn, owner, account_id, body.request_id)
    if account.archived_at is not None and not repeated:
        raise HTTPException(409, "Archived accounts cannot take new balances")
    entry = _save(conn, owner, account, body.request_id, body)
    if not repeated:
        check_balances(conn, owner)
        record_activity(conn, owner, Activity.BALANCE_ADDED, body.request_id)
    return _balance(entry)


@router.get("/accounts/{account_id}/balances", responses=NOT_FOUND)
def history(
    account_id: UUID,
    access: Access,
    start: Annotated[Day | None, Query(description="First date to include.")] = None,
    end: Annotated[
        Day | None, Query(description="First date to leave out, after the range.")
    ] = None,
) -> list[Balance]:
    """Read the balance that counts for each date, newest date first."""
    conn, owner = access
    _account(conn, owner, account_id)
    if start is not None and end is not None and end < start:
        raise _invalid("query", "end", "The end date cannot be before the start date")
    query = shown_balances(owner).where(Observation.account_id == account_id)
    if start is not None:
        query = query.where(Observation.as_of >= start)
    if end is not None:
        query = query.where(Observation.as_of < end)
    return [_balance(row) for row in conn.execute(query)]
