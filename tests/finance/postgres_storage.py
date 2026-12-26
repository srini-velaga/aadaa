"""Limits on what one person can store by hand. Every value is made up."""

from collections.abc import Callable
from typing import Any
from uuid import uuid4

import pytest
import sqlalchemy as sa
from finance_api import storage
from postgres import admin  # noqa: F401
from postgres_imports import (  # noqa: F401
    CAFE,
    IMPORTS,
    PAY,
    PREVIEW,
    SHOP,
    confirm_url,
    file,
    send,
)
from postgres_ledger import CHECKING, record
from postgres_transactions import owners  # noqa: F401
from sqlalchemy import Engine

from database.models import (
    AccountRow,
    Base,
    Confirmation,
    ImportPreviewRow,
    Observation,
    TransactionRow,
)

pytestmark = pytest.mark.usefixtures("owners")
Send = Callable[..., Any]
NO_CHOICES: dict[str, list[int]] = {"skip_lines": [], "keep_lines": []}


@pytest.fixture
def count(admin: Engine) -> Callable[[type[Base]], int]:  # noqa: F811
    def stored(model: type[Base]) -> int:
        with admin.connect() as conn:
            table = sa.select(sa.func.count()).select_from(model)
            return conn.scalars(table).one()

    return stored


def refused(answer: Any) -> str:
    [error] = answer["detail"]
    assert (error["type"], error["loc"]) == ("limit_reached", ["body"])
    return str(error["msg"])


def new_account(**changes: object) -> dict[str, object]:
    return {
        "request_id": str(uuid4()),
        "name": "Synthetic",
        "kind": "cash",
        "currency": "USD",
        "opening_balance": None,
    } | changes


def test_uploads_have_a_limit_and_banks_do_not(
    admin: Engine,  # noqa: F811
    send: Send,  # noqa: F811
    owners: dict[int, Any],  # noqa: F811
    count: Callable[[type[Base]], int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(storage, "UPLOADED_TRANSACTIONS", 3)
    # Rows that did not come from a file count nothing.
    with admin.begin() as conn:
        for i in range(5):
            record(conn, owners[1], f"bank-{i}", "-1")
    before = count(TransactionRow)
    first = send(1, "POST", PREVIEW, 201, file(SHOP, CAFE))
    done = send(1, "POST", confirm_url(first), 200, NO_CHOICES)
    assert done["added"] == 2
    message = refused(
        send(1, "POST", PREVIEW, 422, file(PAY, PAY.replace("03/02", "03/05")))
    )
    assert "3 transactions" in message
    assert count(ImportPreviewRow) == 0
    # Someone else has their own limit.
    send(2, "POST", PREVIEW, 201, file(SHOP, CAFE, account_id=str(CHECKING)))
    # What is there already does not have to be added, but it can be.
    again = send(1, "POST", PREVIEW, 201, file(SHOP, CAFE, PAY))
    lines = [row["line"] for row in again["rows"]]
    keep = NO_CHOICES | {"keep_lines": lines}
    refused(send(1, "POST", confirm_url(again), 422, keep))
    assert count(TransactionRow) == before + 2
    skip = {"skip_lines": lines[:2], "keep_lines": []}
    send(1, "POST", confirm_url(again), 200, skip)
    # Undoing keeps the rows, so it makes no room.
    send(1, "DELETE", f"{IMPORTS}/{first['id']}", 204)
    refused(send(1, "POST", PREVIEW, 422, file(SHOP)))


def test_waiting_files_have_a_limit(
    send: Send,  # noqa: F811
    count: Callable[[type[Base]], int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(storage, "WAITING_FILES", 1)
    other = send(1, "POST", "/v1/accounts", 201, new_account())["id"]
    send(1, "POST", PREVIEW, 201, file(SHOP))
    # Another file for the same account takes the place of the first.
    kept = send(1, "POST", PREVIEW, 201, file(CAFE))
    refused(send(1, "POST", PREVIEW, 422, file(SHOP, account_id=other)))
    assert count(ImportPreviewRow) == 1
    send(1, "DELETE", f"{IMPORTS}/{kept['id']}", 204)
    send(1, "POST", PREVIEW, 201, file(SHOP, account_id=other))


def test_accounts_and_balances_have_limits(
    send: Send,  # noqa: F811
    count: Callable[[type[Base]], int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    opening = {"opening_balance": {"amount": "1", "as_of": "2026-03-01"}}
    body = new_account(**opening)
    account = send(1, "POST", "/v1/accounts", 201, body)
    accounts, balances = count(AccountRow), count(Observation)
    monkeypatch.setattr(storage, "ACCOUNTS", 0)
    assert "by hand" in refused(send(1, "POST", "/v1/accounts", 422, new_account()))
    # A repeat of an earlier request still gets its answer.
    assert send(1, "POST", "/v1/accounts", 201, body)["id"] == account["id"]
    monkeypatch.setattr(storage, "ACCOUNTS", 200)

    monkeypatch.setattr(storage, "BALANCES", 2)
    url = f"/v1/accounts/{account['id']}/balances"
    entry = {"amount": "2", "currency": "USD", "as_of": "2026-03-02"}
    second = entry | {"request_id": str(uuid4())}
    send(1, "POST", url, 201, second)
    refused(send(1, "POST", url, 422, entry | {"request_id": str(uuid4())}))
    refused(send(1, "POST", "/v1/accounts", 422, new_account(**opening)))
    send(1, "POST", url, 201, second)
    assert (count(AccountRow), count(Observation)) == (accounts, balances + 1)


def test_requests_for_a_code_have_a_limit(
    admin: Engine,  # noqa: F811
    send: Send,  # noqa: F811
    count: Callable[[type[Base]], int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(storage, "CONFIRMATIONS_AN_HOUR", 1)
    ask = (1, "POST", "/v1/me/confirmations")
    send(*ask, 201, {"action": "export"})
    refused(send(*ask, 422, {"action": "export"}))
    assert count(Confirmation) == 1
    with admin.begin() as conn:
        earlier = Confirmation.created_at - sa.text("interval '1 hour'")
        conn.execute(sa.update(Confirmation).values(created_at=earlier))
    send(*ask, 201, {"action": "export"})
