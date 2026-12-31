"""Recurring payments against a fresh PostgreSQL container. See ADR 0044."""

from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from fastapi.testclient import TestClient
from finance_api import app
from financial_core.breakdown import month_shift
from financial_core.connections import ConnectionState, closing_day
from financial_core.ledger import Category
from postgres import admin, runtime  # noqa: F401
from postgres_ledger import CARD, CHECKING, CONFIG, add_accounts, everything, record
from postgres_transactions import Call, call, owners  # noqa: F401
from sqlalchemy import Connection, Engine, select

from database.connection import owner_transaction
from database.demo import DEMO
from database.history import seed_history
from database.ledger import move_transaction, remove_transaction
from database.models import (
    NotRecurring,
    ProviderAccountRow,
    ProviderConnection,
    TransactionRow,
)
from database.provision_demo import provision
from database.recurring import (
    drop_payment,
    dropped_payments,
    heard_until,
    take_payment_back,
)
from database.seed import SECOND, seed
from database.sync import add_connection

LIST = "/v1/recurring-payments"


def now() -> date:
    return datetime.now(UTC).date()


def subscribe(
    conn: Connection, owner: UUID, name: str = "Streamly", amount: str = "-15.99"
) -> list[UUID]:
    """Pay three times, the last time three days ago."""
    last = now() - timedelta(days=3)
    return [
        record(
            conn,
            owner,
            f"{name} {ago}",
            amount,
            merchant=name,
            posted_on=month_shift(last, -ago),
            provider_category=Category.ENTERTAINMENT,
        )
        for ago in (2, 1, 0)
    ]


def test_the_list_is_exact_and_private(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        rows = subscribe(conn, owners[1])
        # A purchase that happens once.
        record(conn, owners[1], "once", posted_on=now())
    before = call(1, "GET", "/v1/cash-flow")
    report = call(1, "GET", LIST)
    assert report.pop("as_of")
    last = now() - timedelta(days=3)
    due = month_shift(last, 1)
    until = max(month_shift(now().replace(day=1), 2), now() + timedelta(days=31))
    upcoming = [
        {"id": str(rows[0]), "due_on": f"{day}", "amount": "15.99"}
        for day in (due, month_shift(last, 2))
        if day < until
    ]
    paid = [month_shift(last, -ago) for ago in (0, 1, 2)]
    assert report == {
        "currency": "USD",
        "a_month": "15.99",
        "a_year": "191.88",
        "payments": [
            {
                "id": str(rows[0]),
                "name": "Streamly",
                "category": "entertainment",
                "rhythm": "monthly",
                "amount": "15.99",
                "amount_before": None,
                "varies": False,
                "expected": "15.99",
                "last_on": f"{last}",
                "next_on": f"{due}",
                "stopped": False,
                "dropped": False,
                "a_month": "15.99",
                "a_year": "191.88",
                "transactions": [
                    {
                        "id": str(row),
                        "account_id": str(CHECKING),
                        "posted_on": f"{day}",
                        "merchant": "Streamly",
                        "amount": "-15.99",
                        "currency": "USD",
                    }
                    for row, day in zip(reversed(rows), paid, strict=True)
                ],
                "schedule": None,
            }
        ],
        "upcoming": upcoming,
        "upcoming_from": f"{closing_day(datetime.now(UTC))}",
        "upcoming_until": f"{until}",
    }
    empty = call(2, "GET", LIST)
    assert (empty["payments"], empty["upcoming"], empty["a_month"]) == ([], [], "0")
    # What is expected is in no other total.
    after = call(1, "GET", "/v1/cash-flow")
    assert after["total"] == before["total"]


def test_dropping_one_and_taking_it_back(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        rows = subscribe(conn, owners[1])
        other = subscribe(conn, owners[1], "Gym", "-39")
        theirs = subscribe(conn, owners[2])
        once = record(conn, owners[1], "once", posted_on=now())
    url = f"{LIST}/{rows[0]}"
    before, stored = call(1, "GET", LIST), everything(admin)
    total = call(1, "GET", "/v1/cash-flow")["total"]
    for _ in range(2):
        answer = call(1, "PUT", url, json={"dropped": True})
        found = {p["name"]: p["dropped"] for p in answer["payments"]}
        assert found == {"Gym": False, "Streamly": True}
        assert (answer["a_month"], answer["a_year"]) == ("39.00", "468.00")
        assert {p["id"] for p in answer["upcoming"]} == {str(other[0])}
        after = everything(admin)
        assert after.pop("not_recurring") == [(owners[1], rows[0])]
        assert after == {k: v for k, v in stored.items() if k in after}
    assert call(1, "GET", LIST)["payments"] == answer["payments"]
    assert call(1, "GET", "/v1/cash-flow")["total"] == total
    assert not any(p["dropped"] for p in call(2, "GET", LIST)["payments"])

    # Older history can arrive later. The ID is another one then, and it stays dropped.
    with admin.begin() as conn:
        earlier = record(
            conn,
            owners[1],
            "earlier",
            "-15.99",
            merchant="Streamly",
            posted_on=month_shift(now() - timedelta(days=3), -3),
            provider_category=Category.ENTERTAINMENT,
        )
    answer = call(1, "GET", LIST)
    assert {p["id"]: p["dropped"] for p in answer["payments"]} == {
        str(other[0]): False,
        str(earlier): True,
    }

    # Another owner's looks the same as one that does not exist.
    kept = everything(admin)
    for user, row in ((1, theirs[0]), (2, rows[0]), (1, uuid4()), (1, once)):
        for choice in (True, False):
            call(user, "PUT", f"{LIST}/{row}", 404, json={"dropped": choice})
    for body in ({}, {"dropped": None}, {"dropped": 1}, {"dropped": True, "x": 1}):
        call(1, "PUT", url, 422, json=body)
    assert everything(admin) == kept

    with admin.begin() as conn:
        remove_transaction(conn, owners[1], CHECKING, "earlier")
    for _ in range(2):
        answer = call(1, "PUT", url, json={"dropped": False})
        assert answer["payments"] == before["payments"]
        assert answer["a_month"] == before["a_month"]
    with admin.connect() as conn:
        assert not dropped_payments(conn, owners[1])


def test_a_choice_covers_the_habit_after_a_break(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        rows = [
            record(
                conn,
                owners[1],
                f"week {ago}",
                "-59.94",
                merchant="Meal kit",
                posted_on=now() - timedelta(weeks=ago, days=1),
                provider_category=Category.GROCERIES,
            )
            for ago in (9, 8, 7, 6, 2, 1, 0)
        ]
        # Dropped before the break of three weeks.
        drop_payment(conn, owners[1], rows[0])
    later = f"{LIST}/{rows[4]}"
    answer = call(1, "GET", LIST)
    assert [(p["id"], p["dropped"]) for p in answer["payments"]] == [
        (str(rows[4]), True)
    ]
    assert answer["a_year"] == "0" and not answer["upcoming"]
    # It is dropped already, so nothing more is stored.
    call(1, "PUT", later, json={"dropped": True})
    with admin.connect() as conn:
        assert dropped_payments(conn, owners[1]) == {rows[0]}
    # Leaving out the payment that stands for the choice does not undo it.
    call(1, "PUT", f"/v1/transactions/{rows[0]}/left-out", json={"left_out": True})
    assert call(1, "GET", LIST)["payments"][0]["dropped"]
    call(1, "PUT", f"/v1/transactions/{rows[0]}/left-out", json={"left_out": False})
    # Taking it back works on the part that is listed.
    answer = call(1, "PUT", later, json={"dropped": False})
    assert [p["dropped"] for p in answer["payments"]] == [False]
    with admin.connect() as conn:
        assert not dropped_payments(conn, owners[1])


def test_a_bank_that_was_asked_can_say_that_one_stopped(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        for ago in (4, 3, 2):
            record(
                conn,
                owners[1],
                f"{ago}",
                "-9",
                merchant="Streamly",
                account_id=CARD,
                posted_on=month_shift(now(), -ago) + timedelta(days=5),
                provider_category=Category.ENTERTAINMENT,
            )
    # Nothing newer is in the account, so it can be that nobody uploaded it.
    [payment] = call(1, "GET", LIST)["payments"]
    assert not payment["stopped"] and payment["next_on"]
    with admin.begin() as conn:
        bank = add_connection(conn, owners[1], "plaid", "synthetic item")
        conn.execute(
            sa.update(ProviderConnection)
            .where(ProviderConnection.id == bank)
            .values(last_success_at=datetime.now(UTC), state=ConnectionState.ACTIVE)
        )
        conn.execute(
            sa.insert(ProviderAccountRow).values(
                owner_id=owners[1], connection_id=bank, source_id="c", account_id=CARD
            )
        )
        assert heard_until(conn, owners[1]) == {CARD: now()}
        assert heard_until(conn, owners[2]) == {}
    answer = call(1, "GET", LIST)
    [payment] = answer["payments"]
    assert payment["stopped"] and payment["next_on"] is None
    assert (answer["a_month"], answer["upcoming"]) == ("0", [])


def test_the_choice_follows_a_transaction_that_is_replaced(
    runtime: Engine,  # noqa: F811
) -> None:
    for owner in (SECOND, DEMO):
        with owner_transaction(runtime, owner) as conn:
            add_accounts(conn, owner)
            row = record(conn, owner, "a")
            drop_payment(conn, owner, row)
            assert dropped_payments(conn, owner) == {row}
    link = {"predecessor_source_id": "a"}
    with owner_transaction(runtime, DEMO) as conn:
        again = record(conn, DEMO, "again", **link)
        assert dropped_payments(conn, DEMO) == {again}
        moved = record(conn, DEMO, "again", account_id=CARD)
        move_transaction(conn, DEMO, "again", CHECKING, CARD)
        assert dropped_payments(conn, DEMO) == {moved}
        take_payment_back(conn, DEMO, {again}, again)
        assert dropped_payments(conn, DEMO) == {moved}
        take_payment_back(conn, DEMO, {moved, again}, moved)
        assert dropped_payments(conn, DEMO) == set()
        assert dropped_payments(conn, SECOND) == set()
        # Writing as another owner, or about a row that is not theirs, must fail.
        for owner, state in ((SECOND, "42501"), (DEMO, "23503")):
            choice = {"owner_id": owner, "transaction_id": uuid4()}
            with pytest.raises(sa.exc.DBAPIError) as error, conn.begin_nested():
                conn.execute(sa.insert(NotRecurring).values(**choice))
            assert getattr(error.value.orig, "sqlstate", None) == state
    with owner_transaction(runtime, SECOND) as conn:
        assert len(dropped_payments(conn, SECOND)) == 1


def test_the_migration_keeps_choices(admin: Engine) -> None:  # noqa: F811
    command.upgrade(CONFIG, "head")
    command.check(CONFIG)
    seed(admin)
    with admin.begin() as conn:
        add_accounts(conn, DEMO)
        row = record(conn, DEMO, "a")
        drop_payment(conn, DEMO, row)
    before = everything(admin)
    with pytest.raises(sa.exc.IntegrityError):
        command.downgrade(CONFIG, "0027")
    assert everything(admin) == before
    with admin.begin() as conn:
        # An older worker deletes only the transactions of an owner who leaves.
        conn.execute(sa.delete(TransactionRow).where(TransactionRow.id == row))
        assert not conn.scalars(select(NotRecurring.transaction_id)).all()
    command.downgrade(CONFIG, "0027")
    with admin.connect() as conn:
        assert "not_recurring" not in sa.inspect(conn).get_table_names()
    command.upgrade(CONFIG, "head")


def test_the_demo_lists_its_bills(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed(admin)
    seed_history(admin)
    monkeypatch.setenv("DEMO_DB_PASSWORD", "synthetic-password")
    provision()
    with TestClient(app) as client:
        response = client.get("/v1/demo/recurring-payments")
        assert response.status_code == 200, response.text
        report = response.json()
        assert [
            (p["name"], p["rhythm"], p["expected"], p["varies"], p["next_on"])
            for p in report["payments"]
        ] == [
            ("Cedar Apartments", "monthly", "1450.00", False, "2026-01-03"),
            ("City Power", "monthly", "87.13", True, "2026-01-09"),
            ("Internet", "monthly", "55.00", False, "2026-01-12"),
            ("Phone plan", "monthly", "45.00", False, "2026-01-20"),
            ("Gym", "monthly", "35.00", False, "2026-01-17"),
            ("Streaming", "monthly", "17.99", False, "2026-01-10"),
            ("Music", "monthly", "10.99", False, "2026-01-14"),
        ]
        assert report["a_month"] == "1701.11"
        assert [p["due_on"] for p in report["upcoming"]] == [
            "2026-01-03",
            "2026-01-09",
            "2026-01-10",
            "2026-01-12",
            "2026-01-14",
            "2026-01-17",
            "2026-01-20",
        ]
        url = f"/v1/demo/recurring-payments/{report['payments'][0]['id']}"
        assert client.put(url, json={"dropped": True}).status_code == 404
