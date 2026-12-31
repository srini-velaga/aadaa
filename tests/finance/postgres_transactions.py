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
from incomplete_sample import PENDING, add_pending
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
    assert names(search=" café ") == names(search="cafe") == {"cafe"}
    assert names(search="100%") == {"cafe"}
    assert names(search="%") == {"cafe"}
    assert names(search="_") == set()
    assert names(search="SYNTHETIC") == set(rows) - {"bare"}
    assert names(search=" ") == set(rows)
    assert names(search="shop", status="posted", start="2026-03-01") == {"moved"}

    # The website shows underscores as spaces, so both ways of typing it find the row.
    with admin.begin() as conn:
        rows["raw"] = record(conn, owner, "raw", merchant="CROSS_ACCOUNT  TRANSFER")
    for text in ("cross account", "Cross Account Transfer", "cross_account", "t_t"):
        assert names(search=text) == {"raw"}
    assert names(search="_") == {"raw"}
    assert names(search="crossaccount") == set()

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


def test_totals_cover_every_match_and_not_only_the_page(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],
    call: Call,
) -> None:
    dining: dict[str, Any] = {
        "provider_category": Category.DINING,
        "merchant": "Synthetic Corner Cafe",
    }
    moved: dict[str, Any] = {
        "provider_category": Category.TRANSFER,
        "merchant": "Synthetic savings",
    }
    with admin.begin() as conn:
        for i in range(62):
            day = date(2026, 1 + i % 6, 1 + i % 28)
            record(conn, owners[1], f"cafe-{i}", "-5", posted_on=day, **dining)
        record(conn, owners[1], "refund", "10", posted_on=date(2026, 7, 1), **dining)
        shop = record(conn, owners[1], "shop", "-75.10")
        record(conn, owners[1], "waits", "-8", pending=True)
        record(conn, owners[1], "pay", "2000", provider_category=Category.INCOME)
        record(conn, owners[1], "out", "-300", **moved)
        record(conn, owners[1], "in", "300", account_id=CARD, **moved)
        # Someone else's equal rows must not count here.
        record(conn, owners[2], "theirs", "-5", **dining)

    def totals(user: int = 1, **params: Any) -> dict[str, Any]:
        """The same on every page, whatever its size."""
        found = []
        params = {"limit": 50, **params}
        while True:
            page = call(user, "GET", LIST, params=params)
            found.append(page["totals"])
            if page["next_cursor"] is None:
                break
            params["cursor"] = page["next_cursor"]
        assert all(one == found[0] for one in found)
        excluded = {e["kind"]: e["count"] for e in found[0].pop("excluded")}
        result: dict[str, Any] = found[0] | {"excluded": excluded}
        return result

    cafe = {
        "matches": 63,
        "counted": 63,
        "moves": 0,
        "may_be_transfers": 0,
        "currency": "USD",
        "income": "0",
        "spending": "300",
        "net": "-300",
        "excluded": {},
    }
    assert totals(search="corner") == cafe
    assert totals(search="corner", limit=10) == cafe
    assert totals(category="dining") == cafe
    theirs = cafe | {"matches": 1, "counted": 1, "spending": "5", "net": "-5"}
    assert totals(2) == theirs

    everything_counted = totals()
    assert everything_counted == cafe | {
        "matches": 68,
        "counted": 65,
        "moves": 1,
        "income": "2000",
        "spending": "375.10",
        "net": "1624.90",
        "excluded": {"card_payment": 2, "pending": 1},
    }
    # Both sides of a move are matches of their own, and one alone is no move.
    alone = totals(search="savings", account_id=str(CARD))
    assert (alone["matches"], alone["moves"]) == (1, 0)
    # The page calls a move after the account on its other side, so that finds it too.
    [other] = [a for a in call(1, "GET", "/v1/accounts") if a["id"] == str(CARD)]
    toward = totals(search=other["name"], account_id=str(CHECKING))
    assert toward["matches"] == 1
    assert totals(2, search=other["name"])["matches"] == 0
    [own] = [a for a in call(1, "GET", "/v1/accounts") if a["id"] == str(CHECKING)]
    for text, account, matches in (
        (f"To {other['name']}", CHECKING, 1),
        (f"From {own['name']}", CARD, 1),
        (f"{own['name']} to {other['name']}", CHECKING, 1),
        (f"{own['name']} to {other['name']}", CARD, 1),
        (f"From {other['name']}", CHECKING, 0),
        (f"{other['name']} to {own['name']}", CHECKING, 0),
    ):
        found = totals(search=text, account_id=str(account))
        assert found["matches"] == matches, (text, account)
    # What does not count is no zero, and neither is a list without a match.
    nothing = {"counted": 0, "income": None, "spending": None, "net": None}
    assert totals(status="pending") == cafe | nothing | {
        "matches": 1,
        "excluded": {"pending": 1},
    }
    assert totals(search="nowhere") == cafe | nothing | {"matches": 0}

    # A correction is in the next read of the same filters.
    call(1, "PUT", f"{LIST}/{shop}/category", json={"category": "dining"})
    assert totals(category="dining")["spending"] == "375.10"
    call(1, "PUT", f"{LIST}/{shop}/left-out", json={"left_out": True})
    left_out = totals(category="dining")
    assert left_out["spending"] == "300"
    assert left_out["excluded"] == {"left_out_by_owner": 1}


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
        "rule_category": None,
        "rule_keyword": None,
        "automatic_category": None,
        # No card row is known, so nothing may claim that purchases are counted.
        "exclusion": {"kind": "card_payment", "counterpart_account_id": None},
        "transfers": [],
        "unlinked_card": {
            "payments": 1,
            "counted": False,
            "linked": False,
            "latest": True,
        },
    }
    # A spending category makes it count, and saving it again changes nothing.
    for _ in range(2):
        saved = call(1, "PUT", url(mine), json={"category": "housing"})
        assert saved.pop("others") == []
        assert saved == original | {
            "category_override": "housing",
            "exclusion": None,
            "unlinked_card": None,
        }
        assert saved in call(1, "GET", LIST)["items"]
        after = everything(admin)
        assert after.pop("category_overrides") == [(owners[1], mine, "housing", None)]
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
        restored = call(1, "PUT", url(mine), json={"category": None})
        assert restored == original | {"others": []}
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
    # The answer to an edit has the other side too, as the list now shows it.
    for category, counterpart in (("housing", None), (None, str(CHECKING))):
        url = f"{LIST}/{out}/category"
        [other] = call(1, "PUT", url, json={"category": category})["others"]
        assert other in call(1, "GET", LIST)["items"]
        assert others(1, account_id=str(CARD)) == {str(CARD): counterpart}


def test_answering_a_transfer_and_taking_the_answer_back(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],
    call: Call,
) -> None:
    with admin.begin() as conn:
        out, theirs = (
            record(conn, owner, "out", "-40", provider_category=Category.TRANSFER)
            for owner in owners.values()
        )
        into, their_into = (
            record(
                conn,
                owner,
                "in",
                "40",
                account_id=CARD,
                provider_category=Category.INCOME,
            )
            for owner in owners.values()
        )
        shop = record(conn, owners[1], "shop", "-12.30")

    def listed_as() -> list[tuple[str, bool | None]]:
        report = call(1, "GET", "/v1/cash-flow")
        return [
            (state, pair["accepted"])
            for state, name in (
                ("matched", "matched_transfers"),
                ("review", "transfers_to_review"),
                ("separate", "separate_transfers"),
            )
            for pair in report[name]
        ]

    def income(user: int = 1) -> str:
        total: str = call(user, "GET", "/v1/cash-flow")["total"]["income"]
        return total

    def answer(accepted: bool | None, status: int = 200, **pair: UUID) -> Any:
        pair = {"out": out, "into": into} | pair
        url = f"/v1/transfers/{pair['out']}/{pair['into']}"
        return call(1, "PUT", url, status, json={"accepted": accepted})

    before = everything(admin)
    listed = call(1, "GET", LIST)["items"]
    [original] = [r for r in listed if r["id"] == str(out)]
    assert original["transfers"] == [
        {
            "outflow_id": str(out),
            "inflow_id": str(into),
            "other": {
                "id": str(into),
                "account_id": str(CARD),
                "posted_on": DAY.isoformat(),
                "merchant": "Synthetic shop",
                "amount": "40",
                "currency": "USD",
            },
            "state": "review",
            "accepted": None,
        }
    ]
    assert income() == "40" and listed_as() == [("review", None)]

    # Each answer moves the money at once, and giving it again changes nothing.
    for accepted, state, total in (
        (True, "matched", "0"),
        (False, "separate", "40"),
        (True, "matched", "0"),
    ):
        for _ in range(2):
            saved = answer(accepted)
            assert saved["state"] == state and income() == total
            assert listed_as() == [(state, accepted)]
            # Everything that the answer can change, and nothing else.
            assert {r["id"] for r in saved["transactions"]} == {str(out), str(into)}
            listed = call(1, "GET", LIST)["items"]
            for row in saved["transactions"]:
                assert row in listed
                assert [(t["state"], t["accepted"]) for t in row["transfers"]] == [
                    (state, accepted)
                ]
            after = everything(admin)
            assert after.pop("transfer_links") == [(owners[1], out, into, accepted)]
            assert after == {k: v for k, v in before.items() if k in after}
    assert income(2) == "40"

    # Another owner's transaction looks the same as one that does not exist.
    saved_rows = everything(admin)
    for wrong in (
        {"out": theirs, "into": their_into},
        {"into": their_into},
        {"out": uuid4()},
        {"into": out},
    ):
        for choice in (True, False, None):
            assert answer(choice, 404, **wrong) == {"detail": "Transaction not found"}
    # These two were never a transfer, and neither are they the other way around.
    for wrong in ({"out": shop}, {"out": into, "into": out}):
        for choice in (True, False):
            answer(choice, 409, **wrong)
    url = f"/v1/transfers/{out}/{into}"
    for body in ({}, {"accepted": "yes"}, {"accepted": 1}, {"accepted": True, "a": 1}):
        call(1, "PUT", url, 422, json=body)
    assert everything(admin) == saved_rows

    for _ in range(2):
        assert answer(None)["state"] == "review"
    assert everything(admin) == before and income() == "40"

    # An old screen cannot answer for a transaction that was replaced.
    with admin.begin() as conn:
        record(conn, owners[1], "new", predecessor_source_id="out")
    answer(True, 404)


def test_an_automatic_match_can_be_rejected(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],
    call: Call,
) -> None:
    payment = {"provider_category": Category.CARD_PAYMENT}
    with admin.begin() as conn:
        out = record(conn, owners[1], "out", **payment)
        into = record(conn, owners[1], "in", "75", account_id=CARD, **payment)
    url = f"/v1/transfers/{out}/{into}"

    def shown() -> list[tuple[Any, ...]]:
        return [
            (t["state"], t["accepted"], r["exclusion"]["counterpart_account_id"])
            for r in call(1, "GET", LIST)["items"]
            for t in r["transfers"]
        ]

    assert sorted(shown()) == [
        ("matched", None, str(CHECKING)),
        ("matched", None, str(CARD)),
    ]
    assert call(1, "PUT", url, json={"accepted": False})["state"] == "separate"
    # It stays in the list, so that the owner can find the answer and take it back.
    assert shown() == [("separate", False, None)] * 2
    assert call(1, "PUT", url, json={"accepted": None})["state"] == "matched"
    assert len(shown()) == 2 and {t[0] for t in shown()} == {"matched"}


def test_two_answers_for_one_transaction_go_back_to_review(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],
    call: Call,
) -> None:
    moved = {"provider_category": Category.TRANSFER}
    third = UUID(int=703)
    with admin.begin() as conn:
        add_account(conn, owners[1], third.int, kind="savings")
        out = record(conn, owners[1], "out", "-40", **moved)
        first = record(conn, owners[1], "in", "40", account_id=CARD, **moved)
        second = record(conn, owners[1], "in", "40", account_id=third, **moved)

    def answer(into: UUID, accepted: bool | None) -> Any:
        url = f"/v1/transfers/{out}/{into}"
        return call(1, "PUT", url, json={"accepted": accepted})

    def review() -> dict[str, bool | None]:
        pairs = call(1, "GET", "/v1/cash-flow")["transfers_to_review"]
        return {pair["inflow"]["id"]: pair["accepted"] for pair in pairs}

    assert review() == {str(first): None, str(second): None}
    saved = answer(first, True)
    # The other pair is gone now, which its transaction must say as well.
    assert saved["state"] == "matched" and review() == {}
    changed = {r["id"]: len(r["transfers"]) for r in saved["transactions"]}
    assert changed == {str(out): 1, str(first): 1, str(second): 0}
    report = call(1, "GET", "/v1/cash-flow")
    assert [pair["accepted"] for pair in report["matched_transfers"]] == [True]

    assert answer(second, True)["state"] == "review"
    assert review() == {str(first): True, str(second): True}
    # Taking either one back settles it.
    assert answer(first, None)["state"] == "separate" and review() == {}
    [row] = [r for r in call(1, "GET", LIST)["items"] if r["id"] == str(out)]
    assert [t["other"]["id"] for t in row["transfers"]] == [str(second)]


def test_an_answer_that_no_longer_fits_can_be_taken_back(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],
    call: Call,
) -> None:
    moved = {"provider_category": Category.TRANSFER}
    with admin.begin() as conn:
        out = record(conn, owners[1], "out", "-40", **moved)
        into = record(conn, owners[1], "in", "40", account_id=CARD, **moved)
    url = f"/v1/transfers/{out}/{into}"
    call(1, "PUT", url, json={"accepted": True})
    with admin.begin() as conn:
        # The bank corrected one side.
        record(conn, owners[1], "in", "41", account_id=CARD, **moved)
    for row in call(1, "GET", LIST)["items"]:
        assert [(t["state"], t["accepted"]) for t in row["transfers"]] == [
            ("separate", True)
        ]
    saved = everything(admin)
    call(1, "PUT", url, 409, json={"accepted": False})
    assert everything(admin) == saved
    answer = call(1, "PUT", url, json={"accepted": None})
    assert answer["state"] == "separate"
    assert {r["id"]: r["transfers"] for r in answer["transactions"]} == {
        str(out): [],
        str(into): [],
    }


def test_private_routes_need_a_full_sign_in(
    owners: dict[int, UUID], token: Callable[..., str]
) -> None:
    with TestClient(app) as client:
        requests: tuple[tuple[str, str, Any], ...] = (
            ("GET", LIST, None),
            ("PUT", f"{LIST}/{uuid4()}/category", {"category": None}),
            ("PUT", f"{LIST}/{uuid4()}/left-out", {"left_out": True}),
            ("PUT", f"/v1/transfers/{uuid4()}/{uuid4()}", {"accepted": True}),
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
    add_pending(admin)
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
        [*transactions(), *PENDING],
        key=lambda r: (r.pending, r.posted_on, r.id),
        reverse=True,
    )
    assert [r["id"] for r in found] == [str(r.id) for r in expected]
    assert [Decimal(r["amount"]) for r in found] == [r.amount.amount for r in expected]
    assert {r["status"] for r in found[:3]} == {"pending"}
    kinds = [r["exclusion"]["kind"] for r in found if r["exclusion"]]
    assert {k: kinds.count(k) for k in set(kinds)} == {
        "pending": 3,
        "card_payment": 24,
        "internal_transfer": 78,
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
        # The demo shows its transfers, and has nothing to answer them with.
        [transfer, *_] = [t for r in found for t in r["transfers"]]
        ids = f"{transfer['outflow_id']}/{transfer['inflow_id']}"
        for path in (f"/v1/demo/transfers/{ids}", f"/v1/transfers/{ids}"):
            result = client.put(path, json={"accepted": False})
            assert result.status_code in (401, 404)
    # A real session cannot reach the demo owner's rows through the private route.
    call(1, "PUT", f"/v1/transfers/{ids}", 404, json={"accepted": False})
    call(1, "PUT", f"{LIST}/{found[0]['id']}/category", 404, json=body)
    call(1, "PUT", f"{LIST}/{found[0]['id']}/left-out", 404, json={"left_out": True})
    assert everything(admin) == before
    with admin.begin() as conn:
        conn.execute(sa.text("REVOKE SELECT ON transactions FROM finance_demo_reader"))
    call(1, "GET", DEMO_LIST, 503)
    assert DEMO not in owners.values()
