from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy import Connection, select, update

from database.models import AccountRow

from .auth import authorized, sign_out

router = APIRouter(
    prefix="/v1",
    responses={
        401: {"description": "Invalid session"},
        403: {"description": "MFA required"},
        503: {"description": "Service unavailable"},
    },
)
router.add_api_route("/auth/sign-out", sign_out, methods=["POST"], status_code=204)

Access = Annotated[tuple[Connection, UUID], Depends(authorized, scope="function")]


class Account(BaseModel):
    id: UUID
    name: str
    kind: str
    currency: str


class Rename(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
    ]


fields = (AccountRow.id, AccountRow.name, AccountRow.kind, AccountRow.currency)


@router.get("/accounts")
def accounts(access: Access) -> list[Account]:
    conn, owner = access
    query = select(*fields).where(AccountRow.owner_id == owner).order_by(AccountRow.id)
    return [Account.model_validate(row) for row in conn.execute(query).mappings()]


@router.get("/accounts/{account_id}", responses={404: {"description": "Not found"}})
def detail(account_id: UUID, access: Access) -> Account:
    conn, owner = access
    query = select(*fields).where(
        AccountRow.owner_id == owner, AccountRow.id == account_id
    )
    row = conn.execute(query).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "Account not found")
    return Account.model_validate(row)


@router.patch("/accounts/{account_id}", responses={404: {"description": "Not found"}})
def rename(account_id: UUID, body: Rename, access: Access) -> Account:
    conn, owner = access
    query = (
        update(AccountRow)
        .where(
            AccountRow.owner_id == owner,
            AccountRow.id == account_id,
            AccountRow.source == "manual",
        )
        .values(name=body.name)
        .returning(*fields)
    )
    row = conn.execute(query).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "Account not found")
    return Account.model_validate(row)
