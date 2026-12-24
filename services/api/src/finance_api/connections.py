"""The signed-in owner's bank connections and how current their balances are."""

from collections import defaultdict
from datetime import UTC, date, datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from financial_core.accounts import AccountType
from financial_core.connections import ConnectionState, is_stale
from financial_core.privacy import Action
from pydantic import BaseModel, Field
from sqlalchemy import Connection, Row

from database.linking import possible_copies
from database.refresh import connections, linked_balances, withdraw_consent

from .accounts import NOT_FOUND, Access
from .auth import Verified
from .privacy import CONFIRMED, ConfirmationId, require_new_code
from .transactions import SIGN_IN

router = APIRouter(prefix="/v1", responses={503: {"description": "Unavailable"}})
ACTIONS: dict[ConnectionState, Literal["reconnect", "retry"]] = {
    ConnectionState.REAUTH_REQUIRED: "reconnect",
    ConnectionState.PAUSED: "retry",
}


class LinkedAccount(BaseModel):
    account_id: UUID
    as_of: date | None = Field(
        description="The day that the last reading closes. Null when there is none."
    )
    source_at: datetime | None = Field(
        description="When the institution says that balance was true."
    )
    stale: bool = Field(
        description=(
            "True when that is longer ago than an account of this type should be. The "
            "balance still counts in every total, so show its age."
        )
    )


class PossibleCopy(BaseModel):
    """An account that the bank lists as new and that the owner may have already."""

    id: UUID
    name: str | None
    mask: str | None = Field(description="The last digits of its number.")
    kind: AccountType
    currency: str
    may_be: list[UUID] = Field(
        description="The accounts it may be. The bank no longer lists these."
    )


class BankConnection(BaseModel):
    id: UUID
    institution_name: str | None
    state: ConnectionState = Field(
        description=(
            "Only an active connection is refreshed. A disconnecting one is no longer "
            "used and waits for the provider to end access. A disconnected one lost "
            "its access for good, so the institution must be linked as new."
        )
    )
    action: Literal["reconnect", "retry"] | None = Field(
        description=(
            "What the owner can do. For both, call resume. If that answers 409, read "
            "the connection again. If its action is reconnect, open Link with a token "
            "from link-token and call resume again."
        )
    )
    last_update_failed: bool = Field(
        description=(
            "True from a failed update until one succeeds. False once the owner has "
            "disconnected the bank."
        )
    )
    last_success_at: datetime | None
    next_attempt_at: datetime | None = Field(
        description="Null when no further update is planned."
    )
    withdrawn_at: datetime | None = Field(
        description="When the owner disconnected the bank."
    )
    revocation: Literal["pending", "confirmed", "unconfirmed"] | None = Field(
        description=(
            "Whether the provider confirmed the end of access after the owner "
            "disconnected the bank. When it is unconfirmed we stopped asking and "
            "deleted our key, so suggest that they also remove access at the bank."
        )
    )
    holdings: Literal["not_shared", "waiting", "updated", "failed", "unsupported"] = (
        Field(
            description=(
                "How the last update of investments went. It never sets last_update_"
                "failed. Not shared: the owner has not agreed yet, so offer it. "
                "Waiting: agreed, and not fetched yet. Failed: at least one account "
                "was not saved, keeps any earlier holdings and is tried again. That "
                "includes an account that had holdings and is no longer listed. "
                "Unsupported: the institution shares none, or it was not approved "
                "there."
            )
        )
    )
    holdings_updated_at: datetime | None = Field(
        description="When every account that shares holdings was last saved."
    )
    accounts: list[LinkedAccount] = Field(description="Without archived accounts.")
    possible_copies: list[PossibleCopy] = Field(
        description=(
            "Accounts that count in no total, because the bank may have given an "
            "account that is already here a new ID. Ask the owner about each one."
        )
    )


def _revocation(
    row: Row[Any],
) -> Literal["pending", "confirmed", "unconfirmed"] | None:
    if row.withdrawn_at is None:
        return None
    if row.revoked_at is not None:
        return "confirmed"
    pending = row.state == ConnectionState.DISCONNECTING
    return "pending" if pending else "unconfirmed"


def _is_stale(row: Row[Any], now: datetime) -> bool:
    return row.source_at is not None and is_stale(
        AccountType(row.kind), row.source_at, now
    )


def stale_balances(conn: Connection, owner: UUID) -> dict[UUID, date]:
    """Each account whose last reading is too old, with the day of that reading."""
    now = datetime.now(UTC)
    rows = conn.execute(linked_balances(owner))
    return {row.account_id: row.as_of for row in rows if _is_stale(row, now)}


@router.get("/connections", responses=SIGN_IN)
def bank_connections(access: Access) -> list[BankConnection]:
    """List bank connections, what to do about broken ones and how old balances are."""
    return load_connections(*access)


def load_connections(conn: Connection, owner: UUID) -> list[BankConnection]:
    now = datetime.now(UTC)
    linked: dict[UUID, list[LinkedAccount]] = defaultdict(list)
    for row in conn.execute(linked_balances(owner)):
        linked[row.connection_id].append(
            LinkedAccount(
                account_id=row.account_id,
                as_of=row.as_of,
                source_at=row.source_at,
                stale=_is_stale(row, now),
            )
        )
    asked: dict[UUID, list[PossibleCopy]] = defaultdict(list)
    for row in possible_copies(conn, owner):
        asked[row.connection_id].append(PossibleCopy.model_validate(dict(row._mapping)))
    return [
        BankConnection(
            id=row.id,
            institution_name=row.institution_name,
            state=(state := ConnectionState(row.state)),
            action=ACTIONS.get(state),
            last_update_failed=row.withdrawn_at is None
            and (row.failures > 0 or state != ConnectionState.ACTIVE),
            last_success_at=row.last_success_at,
            next_attempt_at=row.next_attempt_at,
            withdrawn_at=row.withdrawn_at,
            revocation=_revocation(row),
            holdings=(row.holdings_state or "waiting")
            if row.shares_holdings
            else "not_shared",
            holdings_updated_at=row.holdings_success_at,
            accounts=linked[row.id],
            possible_copies=asked[row.id],
        )
        for row in conn.execute(connections(owner))
    ]


@router.delete(
    "/connections/{connection_id}",
    status_code=202,
    responses=CONFIRMED | NOT_FOUND,
)
def disconnect(
    connection_id: UUID,
    confirmation_id: ConfirmationId,
    access: Access,
    claims: Verified,
) -> BankConnection:
    """Withdraw consent for one bank. It is not used again from this moment.

    Accounts and their history stay, and the accounts can be archived. The background
    worker then ends access at the provider. Repeating this changes nothing.
    """
    conn, owner = access

    def current() -> BankConnection:
        for connection in load_connections(conn, owner):
            if connection.id == connection_id:
                return connection
        raise HTTPException(404, "Connection not found")

    if current().withdrawn_at is None:
        require_new_code(
            conn, owner, claims, confirmation_id, Action.DISCONNECT, connection_id
        )
        withdraw_consent(conn, owner, connection_id)
    return current()
