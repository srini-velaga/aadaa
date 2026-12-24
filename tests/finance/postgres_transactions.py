"""Transaction endpoints against a fresh PostgreSQL container."""

from collections.abc import Callable, Iterator
from datetime import date
from decimal import Decimal
from secrets import token_hex
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from finance_api import app
from financial_core.ledger import Category
from postgres import add_account, admin, invite_two_owners  # noqa: F401
from postgres_ledger import CARD, CHECKING, DAY, everything, record
from sqlalchemy import Engine

from database.demo import DEMO
from database.history import seed_history, transactions
from database.ledger import remove_transaction
from database.private import private_engine
from database.provision_demo import provision
from database.provision_private import provision_private
from database.seed import SECOND, seed

LIST = "/v1/transactions"
DEMO_LIST = "/v1/demo/transactions"
Call = Callable[..., Any]


@pytest.fixture
def owners(
    admin: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[dict[int, UUID]]:
    command.upgrade(Config("database/alembic.ini"), "head")
    with admin.begin() as conn:
        owners = invite_two_owners(conn)
        for owner in owners.values():
            add_account(conn, owner, CHECKING.int, kind="checking")
            add_account(conn, owner, CARD.int, kind="credit_card")
    monkeypatch.setenv("PRIVATE_DB_PASSWORD", token_hex(16))
    provision_private()
    private_engine.cache_clear()
    yield owners
    private_engine().dispose()
    private_engine.cache_clear()


@pytest.fixture
def call(token: Callable[..., str]) -> Iterator[Call]:
    with TestClient(app) as client:

        def send(
            user: int, method: str, path: str, status: int = 200, **kwargs: Any
        ) -> Any:
            headers = {"Authorization": "Bearer " + token(user)}
            result: httpx.Response = client.request(
                method, path, headers=headers, **kwargs
            )
            assert result.status_code == status, result.text
            assert "no-store" in result.headers["cache-control"]
            return result.json()

        yield send


def pages(
    call: Call, user: int, path: str = LIST, **params: Any
) -> Iterator[list[Any]]:
    while True:
        page = call(user, "GET", path, params=params)
        yield page["items"]
        if page["next_cursor"] is None:
            return
        params["cursor"] = page["next_cursor"]


def ids(call: Call, user: int, **params: Any) -> list[UUID]:
    return [UUID(item["id"]) for page in pages(call, user, **params) for item in page]


def test_same_day_rows_page_without_gaps_or_repeats(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],
    call: Call,
) -> None:
    keys: dict[int, list[tuple[bool, date, UUID]]] = {1: [], 2: []}
    with admin.begin() as conn:
        for user, owner in owners.items():
            for i in range(14):
                day, pending = date(2026, 3, 1 + i // 5), i % 6 == 0
                account = CARD if i % 2 else CHECKING
                row = record(
                    conn,
                    owner,
                    str(i),
                    posted_on=day,
                    pending=pending,
                    account_id=account,
                )
                keys[user].append((pending, day, row))
    for user, saved in keys.items():
        # Pending rows come first, so later pages never add one above the rest.
        expected = [row for _, _, row in sorted(saved, reverse=True)]
        for limit in (1, 2, 3, 13, 14, 15):
            found = list(pages(call, user, limit=limit))
            assert [UUID(r["id"]) for page in found for r in page] == expected
            assert all(len(page) == limit for page in found[:-1]) and found[-1]
        assert ids(call, user, account_id=str(CARD), limit=2) == [
            row for row in expected if row in {r for _, _, r in saved[1::2]}
        ]

    # Rows that arrive or leave while someone scrolls do not shift later pages.
    expected = [row for _, _, row in sorted(keys[1], reverse=True)]
    scrolling = pages(call, 1, limit=4)
    seen = [UUID(r["id"]) for r in next(scrolling)]
    with admin.begin() as conn:
        record(conn, owners[1], "late", posted_on=date(2026, 4, 1))
        [gone] = [str(i) for i in range(14) if keys[1][i][2] == seen[-1]]
        account = CARD if int(gone) % 2 else CHECKING
        remove_transaction(conn, owners[1], account, gone)
    seen += [UUID(r["id"]) for page in scrolling for r in page]
    assert seen == expected

    # A position holds no owner, so another owner only ever sees their own rows.
    cursor = call(1, "GET", LIST, params={"limit": 1})["next_cursor"]
    theirs = {row for _, _, row in keys[2]}
    assert set(ids(call, 2, cursor=cursor)) <= theirs


def test_filters(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],
    call: Call,
) -> None:
    rows: dict[str, UUID] = {}
    wanted: list[tuple[str, dict[str, Any]]] = [
        ("cafe", {"merchant": "Synthetic CAFÉ 100%", "account_id": CARD}),
        ("early", {"posted_on": date(2026, 2, 28)}),
        ("late", {"posted_on": date(2026, 3, 2), "pending": True}),
        ("bare", {"merchant": None, "provider_category": None}),
        ("moved", {}),
    ]
    with admin.begin() as conn:
        for owner in owners.values():
            for name, values in wanted:
                rows[name] = record(conn, owner, name, **values)
    call(2, "PUT", f"{LIST}/{rows['moved']}/category", json={"category": "health"})

    def names(**params: Any) -> set[str]:
        found = ids(call, 2, limit=1, **params)
        assert len(found) == len(set(found))
        return {name for name, row in rows.items() if row in found}

    assert names() == set(rows)
    assert names(account_id=str(CARD)) == {"cafe"}
    # The start date is included and the end date is not.
    assert names(start="2026-03-01") == {"cafe", "bare", "moved", "late"}
    assert names(start="2026-02-28", end="2026-03-01") == {"early"}
    assert names(start="2026-03-01", end="2026-03-01") == set()
    assert names(status="pending") == {"late"}
    assert names(status="posted") == set(rows) - {"late"}
    # The category in effect decides, not the one it replaced.
    assert names(category="health") == {"moved"}
    assert names(category="shopping") == {"cafe", "early", "late"}
    assert names(category="uncategorized") == {"bare"}
    # Search ignores case and takes every character literally.
    assert names(search=" café ") == {"cafe"}
    assert names(search="100%") == {"cafe"}
    assert names(search="%") == {"cafe"}
    assert names(search="_") == set()
    assert names(search="SYNTHETIC") == set(rows) - {"bare"}
    assert names(search=" ") == set(rows)
    assert names(search="shop", status="posted", start="2026-03-01") == {"moved"}

    call(2, "GET", LIST, 404, params={"account_id": str(uuid4())})
    for name, value in (
        ("account_id", "x"),
        ("start", "2026-02-30"),
        ("start", "1700000000"),
        ("end", "2026-03-01T00:00:00"),
        ("status", "removed"),
        ("category", "salary"),
        ("search", "x" * 101),
        ("limit", "0"),
        ("limit", "101"),
        ("cursor", ""),
        ("cursor", "x"),
        ("cursor", "é"),
        ("cursor", "MS8yMDI2LTAzLTAx"),
        # No request can name an owner, and a misspelled filter is not ignored.
        ("owner_id", str(owners[1])),
        ("serach", "cafe"),
    ):
        error = call(2, "GET", LIST, 422, params={name: value})
        assert error["detail"][0]["loc"][:2] == ["query", name], error
    error = call(
        2, "GET", LIST, 422, params={"start": "2026-03-02", "end": "2026-03-01"}
    )
    assert error["detail"][0]["loc"] == ["query", "end"]


def test_a_category_edit_changes_only_the_owners_answer(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],
    call: Call,
) -> None:
    payment = {"provider_category": Category.CARD_PAYMENT}
    with admin.begin() as conn:
        mine, theirs = (
            record(conn, owner, "payment", "-75.10", **payment)
            for owner in owners.values()
        )
        shop = record(conn, owners[1], "shop", "-12.30")

    def url(row: UUID) -> str:
        return f"{LIST}/{row}/category"

    before = everything(admin)
    [original] = [r for r in call(1, "GET", LIST)["items"] if r["id"] == str(mine)]
    assert original == {
        "id": str(mine),
        "account_id": str(CHECKING),
        "merchant": "Synthetic shop",
        "amount": "-75.10",
        "currency": "USD",
        "posted_on": DAY.isoformat(),
        "status": "posted",
        "provider_category": "card_payment",
        "category_override": None,
        # No card row is known, so nothing may claim that purchases are counted.
        "exclusion": {"kind": "card_payment", "counterpart_account_id": None},
    }
    # A spending category makes it count, and saving it again changes nothing.
    for _ in range(2):
        saved = call(1, "PUT", url(mine), json={"category": "housing"})
        assert saved == original | {"category_override": "housing", "exclusion": None}
        assert saved in call(1, "GET", LIST)["items"]
        after = everything(admin)
        assert after.pop("category_overrides") == [(owners[1], mine, "housing")]
        assert after == {k: v for k, v in before.items() if k in after}
    assert call(2, "GET", LIST)["items"][0]["category_override"] is None

    # Another owner's row looks the same as one that does not exist.
    saved_rows = everything(admin)
    for user, row in ((1, theirs), (2, mine), (2, shop), (1, uuid4())):
        for category in ("health", None):
            assert call(user, "PUT", url(row), 404, json={"category": category}) == {
                "detail": "Transaction not found"
            }
    for body in ({}, {"category": "salary"}, {"category": "health", "amount": "1"}):
        call(1, "PUT", url(mine), 422, json=body)
    assert everything(admin) == saved_rows

    for _ in range(2):
        assert call(1, "PUT", url(mine), json={"category": None}) == original
    assert everything(admin) == before

    # An old screen cannot save an answer for a row that was replaced.
    with admin.begin() as conn:
        record(conn, owners[1], "new", predecessor_source_id="payment")
    call(1, "PUT", url(mine), 404, json={"category": "health"})
    assert str(mine) not in {r["id"] for r in call(1, "GET", LIST)["items"]}


def test_leaving_a_transaction_out_and_bringing_it_back(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],
    call: Call,
) -> None:
    with admin.begin() as conn:
        mine, theirs = (record(conn, owner, "a") for owner in owners.values())
        record(conn, owners[1], "b")

    def url(row: UUID) -> str:
        return f"{LIST}/{row}/left-out"

    def spending(user: int) -> str:
        total: str = call(user, "GET", "/v1/cash-flow")["total"]["spending"]
        return total

    before = everything(admin)
    [original] = [r for r in call(1, "GET", LIST)["items"] if r["id"] == str(mine)]
    assert original["exclusion"] is None and spending(1) == "150"
    # It stays in the list, marked, and saving it again changes nothing.
    marked = {"kind": "left_out_by_owner", "counterpart_account_id": None}
    for _ in range(2):
        saved = call(1, "PUT", url(mine), json={"left_out": True})
        assert saved == original | {"exclusion": marked}
        assert saved in call(1, "GET", LIST)["items"]
        assert len(call(1, "GET", LIST)["items"]) == 2 and spending(1) == "75"
        after = everything(admin)
        assert after.pop("left_out_transactions") == [(owners[1], mine)]
        assert after == {k: v for k, v in before.items() if k in after}
    # Choosing a category does not bring it back.
    category = f"{LIST}/{mine}/category"
    assert call(1, "PUT", category, json={"category": "housing"})["exclusion"] == marked
    call(1, "PUT", category, json={"category": None})

    # Another owner's row looks the same as one that does not exist.
    saved_rows = everything(admin)
    for user, row in ((1, theirs), (2, mine), (1, uuid4())):
        for choice in (True, False):
            assert call(user, "PUT", url(row), 404, json={"left_out": choice}) == {
                "detail": "Transaction not found"
            }
    for body in (
        {},
        {"left_out": None},
        {"left_out": "yes"},
        {"left_out": 1},
        {"left_out": True, "amount": "1"},
    ):
        call(1, "PUT", url(mine), 422, json=body)
    assert everything(admin) == saved_rows and spending(2) == "75"

    for _ in range(2):
        assert call(1, "PUT", url(mine), json={"left_out": False}) == original
    assert everything(admin) == before and spending(1) == "150"

    # An old screen cannot save a choice for a row that was replaced.
    with admin.begin() as conn:
        record(conn, owners[1], "new", predecessor_source_id="a")
    call(1, "PUT", url(mine), 404, json={"left_out": True})


def test_matched_transfers_name_the_other_account(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],
    call: Call,
) -> None:
    payment = {"provider_category": Category.CARD_PAYMENT}
    with admin.begin() as conn:
        out = record(conn, owners[1], "out", **payment)
        record(conn, owners[1], "in", "75", account_id=CARD, **payment)
        # The same amount belongs to someone else and must never pair up.
        record(conn, owners[2], "in", "75", account_id=CARD, **payment)

    def others(user: int, **params: str) -> dict[str, str | None]:
        items = call(user, "GET", LIST, params=params)["items"]
        assert {r["exclusion"]["kind"] for r in items} == {"card_payment"}
        return {
            r["account_id"]: r["exclusion"]["counterpart_account_id"] for r in items
        }

    assert others(1) == {str(CHECKING): str(CARD), str(CARD): str(CHECKING)}
    assert others(2) == {str(CARD): None}
    # A filter that hides the other side must not change the explanation.
    assert others(1, account_id=str(CARD)) == {str(CARD): str(CHECKING)}
    call(1, "PUT", f"{LIST}/{out}/category", json={"category": "housing"})
    assert others(1, account_id=str(CARD)) == {str(CARD): None}


def test_private_routes_need_a_full_sign_in(
    owners: dict[int, UUID], token: Callable[..., str]
) -> None:
    with TestClient(app) as client:
        requests: tuple[tuple[str, str, Any], ...] = (
            ("GET", LIST, None),
            ("PUT", f"{LIST}/{uuid4()}/category", {"category": None}),
            ("PUT", f"{LIST}/{uuid4()}/left-out", {"left_out": True}),
        )
        for method, path, body in requests:
            assert client.request(method, path, json=body).status_code == 401
            partial = {"Authorization": "Bearer " + token(1, aal="aal1")}
            result = client.request(method, path, json=body, headers=partial)
            assert result.status_code == 403


def test_demo_reads_only_the_synthetic_owner(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],
    call: Call,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    call(1, "GET", DEMO_LIST, 503)
    seed(admin)
    seed_history(admin)
    monkeypatch.setenv("DEMO_DB_PASSWORD", token_hex(16))
    provision()
    with admin.begin() as conn:
        for owner in (*owners.values(), SECOND):
            if owner == SECOND:
                add_account(conn, owner, CHECKING.int, kind="checking")
            record(conn, owner, "private")
    before = everything(admin)
    # A signed-in owner gets the same synthetic rows as everyone else.
    found = [r for page in pages(call, 1, DEMO_LIST, limit=100) for r in page]
    expected = sorted(
        transactions(), key=lambda r: (r.pending, r.posted_on, r.id), reverse=True
    )
    assert [r["id"] for r in found] == [str(r.id) for r in expected]
    assert [Decimal(r["amount"]) for r in found] == [r.amount.amount for r in expected]
    assert {r["status"] for r in found[:3]} == {"pending"}
    kinds = [r["exclusion"]["kind"] for r in found if r["exclusion"]]
    assert {k: kinds.count(k) for k in set(kinds)} == {
        "pending": 3,
        "card_payment": 24,
        "internal_transfer": 24,
    }
    cafe = call(1, "GET", DEMO_LIST, params={"search": "cafe", "status": "pending"})
    assert len(cafe["items"]) == 1 and cafe["next_cursor"] is None

    for name in ("owner_id", "owner", "issuer", "subject"):
        call(1, "GET", DEMO_LIST, 422, params={name: str(owners[1])})
    call(1, "GET", DEMO_LIST, 404, params={"account_id": str(CHECKING)})
    with TestClient(app) as client:
        headers = {"X-Owner-Id": str(owners[1]), "Cookie": f"owner_id={owners[1]}"}
        page = client.get(DEMO_LIST, headers=headers).json()["items"]
        assert page == found[: len(page)] and page
        # There is no demo route that writes, and the private one needs a session.
        body = {"category": "health"}
        demo_row = f"{DEMO_LIST}/{found[0]['id']}"
        for path in (DEMO_LIST, f"{demo_row}/category", f"{demo_row}/left-out"):
            for method in ("POST", "PUT", "PATCH", "DELETE"):
                result = client.request(method, path, json=body)
                assert result.status_code in (404, 405)
        result = client.put(f"{LIST}/{found[0]['id']}/category", json=body)
        assert result.status_code == 401
    # A real session cannot reach the demo owner's rows through the private route.
    call(1, "PUT", f"{LIST}/{found[0]['id']}/category", 404, json=body)
    call(1, "PUT", f"{LIST}/{found[0]['id']}/left-out", 404, json={"left_out": True})
    assert everything(admin) == before
    with admin.begin() as conn:
        conn.execute(sa.text("REVOKE SELECT ON transactions FROM finance_demo_reader"))
    call(1, "GET", DEMO_LIST, 503)
    assert DEMO not in owners.values()
