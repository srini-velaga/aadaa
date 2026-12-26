"""Export or delete everything that belongs to the owner. See ADR 0022."""

from datetime import datetime
from typing import Annotated, Any, Self
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Response
from financial_core.activity import Activity
from financial_core.privacy import Action
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import Connection

from database.activity import record_activity
from database.export import load_export
from database.privacy import (
    ask_to_confirm,
    has_older_authenticator,
    request_erasure,
    use_confirmation,
)
from database.refresh import owns_connection

from .accounts import NOT_FOUND, Access
from .auth import Claims, Verified
from .export import write_zip
from .storage import check_confirmations
from .transactions import SIGN_IN

router = APIRouter(prefix="/v1/me", responses={503: {"description": "Unavailable"}})
CONFIRMED: dict[int | str, dict[str, Any]] = SIGN_IN | {
    403: {"description": "MFA required, or a new code is needed for this action"}
}
ConfirmationId = Annotated[
    UUID,
    Query(description="From POST /v1/me/confirmations. It works once."),
]


class NewConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Action
    connection_id: UUID | None = Field(
        default=None, description="Required to disconnect a bank, and only then."
    )

    @model_validator(mode="after")
    def _names_a_connection(self) -> Self:
        if (self.action == Action.DISCONNECT) != (self.connection_id is not None):
            raise ValueError("Name a connection to disconnect it, and only then")
        return self


class ActionConfirmation(BaseModel):
    id: UUID
    expires_at: datetime = Field(
        description="Enter the code and call the action before this time."
    )


class ConfirmedExport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmation_id: UUID


ADDED_SINCE = "This authenticator was added after signing in. Sign in again first"


def require_new_code(
    conn: Connection,
    owner: UUID,
    claims: Claims,
    confirmation_id: UUID,
    action: Action,
    connection_id: UUID | None = None,
) -> None:
    if claims.code_at is not None and not has_older_authenticator(conn):
        raise HTTPException(403, ADDED_SINCE)
    if claims.code_at is None or not use_confirmation(
        conn,
        owner,
        claims.session,
        claims.code_at,
        confirmation_id,
        action,
        connection_id,
    ):
        raise HTTPException(403, "Enter a new authenticator code for this action")


@router.post("/confirmations", status_code=201, responses=CONFIRMED | NOT_FOUND)
def confirmation(
    body: NewConfirmation, access: Access, claims: Verified
) -> ActionConfirmation:
    """Start an export, a disconnect or a deletion.

    Then ask for a new authenticator code, verify it with Supabase, and call the action
    with the new access token. A code that was entered before this request does not
    count, and each code allows one action. An authenticator that was added in this
    session counts only after signing in again. For a passkey this is refused here,
    because the device would make one before the action fails.
    """
    conn, owner = access
    is_new = claims.code_at is not None and not has_older_authenticator(conn)
    if body.action == Action.ADD_PASSKEY and is_new:
        raise HTTPException(403, ADDED_SINCE)
    if body.connection_id and not owns_connection(conn, owner, body.connection_id):
        raise HTTPException(404, "Connection not found")
    row = ask_to_confirm(conn, owner, claims.session, body.action, body.connection_id)
    check_confirmations(conn, owner)
    return ActionConfirmation(id=row.id, expires_at=row.expires_at)


@router.post(
    "/export",
    response_class=Response,
    responses=CONFIRMED
    | {
        200: {
            "description": "A ZIP file with one CSV file for each kind of record",
            "content": {
                "application/zip": {"schema": {"type": "string", "format": "binary"}}
            },
        }
    },
)
def export(body: ConfirmedExport, access: Access, claims: Verified) -> Response:
    """Download everything stored about the owner. No copy is kept."""
    conn, owner = access
    require_new_code(conn, owner, claims, body.confirmation_id, Action.EXPORT)
    record_activity(conn, owner, Activity.DATA_DOWNLOADED, body.confirmation_id)
    return Response(
        write_zip(load_export(conn, owner)),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="aadaa-export.zip"'},
    )


@router.delete("", status_code=202, response_class=Response, responses=CONFIRMED)
def delete(confirmation_id: ConfirmationId, access: Access, claims: Verified) -> None:
    """Delete the owner and all their data. This cannot be undone.

    Every later request gets 401. The data is gone within minutes, once the background
    worker has run. A bank connection can stay for up to about a week, until the bank
    has confirmed the end of access.
    """
    conn, owner = access
    require_new_code(conn, owner, claims, confirmation_id, Action.DELETE)
    request_erasure(conn, owner)
