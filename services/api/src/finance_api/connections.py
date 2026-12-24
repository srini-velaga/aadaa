"""The signed-in owner's bank connections and how current their balances are."""

from collections import defaultdict
from datetime import UTC, date, datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter
from financial_core.accounts import AccountType
from financial_core.connections import ConnectionState, is_stale
from pydantic import BaseModel, Field
from sqlalchemy import Connection, Row

from database.refresh import connections, linked_balances

from .accounts import Access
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


class BankConnection(BaseModel):
    id: UUID
    institution_name: str | None
    state: ConnectionState = Field(
        description=(
            "Only an active connection is refreshed. A disconnected one lost its "
            "access for good, so the institution must be linked as new."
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
        description="True from a failed update until one succeeds."
    )
    last_success_at: datetime | None
    next_attempt_at: datetime | None = Field(
        description="Null when no further update is planned."
    )
    accounts: list[LinkedAccount] = Field(description="Without archived accounts.")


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
    return [
        BankConnection(
            id=row.id,
            institution_name=row.institution_name,
            state=(state := ConnectionState(row.state)),
            action=ACTIONS.get(state),
            last_update_failed=row.failures > 0 or state != ConnectionState.ACTIVE,
            last_success_at=row.last_success_at,
            next_attempt_at=row.next_attempt_at,
            accounts=linked[row.id],
        )
        for row in conn.execute(connections(owner))
    ]
