"""Bills whose schedule the owner set, against PostgreSQL. See ADR 0048."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from financial_core.accounts import Money
from financial_core.breakdown import month_shift
from financial_core.ledger import Category
from financial_core.rhythms import Rhythm
from financial_core.schedules import Schedule
from postgres import admin, runtime  # noqa: F401
from postgres_ledger import CARD, CHECKING, CONFIG, add_accounts, everything, record
from postgres_transactions import Call, call, owners  # noqa: F401
from sqlalchemy import Connection, Engine

from database.bill_schedules import forget_payments, load_schedules, save_schedule
from database.connection import owner_transaction
from database.demo import DEMO
from database.ledger import move_transaction, remove_transaction
from database.models import BillPayment, BillSchedule, TransactionRow
from database.seed import SECOND, seed

LIST = "/v1/recurring-payments"
BILLS = "/v1/bill-schedules"
PREVIEW = f"{BILLS}/preview"
NAMES = ("CITY POWER 88123", "CTY PWR E-BILL 5512", "City Power 90044")


def now() -> date:
    return datetime.now(UTC).date()


def day(ago: int) -> date:
    return month_shift(now() - timedelta(days=9), -ago)


def bills(conn: Connection, owner: UUID) -> list[UUID]:
    """$120, $140 and $160, whose days and names change too much to be found."""
    return [
        record(
            conn,
            owner,
            f"bill {ago}",
            amount,
            merchant=name,
            posted_on=day(ago) + timedelta(days=moved),
            provider_category=Category.UTILITIES,
        )
        for ago, amount, moved, name in zip(
            (2, 1, 0), ("-120", "-160", "-140"), (0, 7, 0), NAMES, strict=True
        )
    ]


def body(rows: list[UUID], **changes: Any) -> dict[str, Any]:
    return {
        "payments": [str(row) for row in rows],
        "not_payments": [],
        "rhythm": "monthly",
        "next_on": f"{month_shift(day(0), 1)}",
        "varies": True,
        "amount": None,
        "stopped_on": None,
    } | changes


def test_a_bill_is_previewed_saved_changed_and_removed(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        rows = bills(conn, owners[1])
        record(conn, owners[1], "once", posted_on=now())
    before = everything(admin)
    assert call(1, "GET", LIST)["payments"] == []
    total = call(1, "GET", "/v1/cash-flow")["total"]

    # One is enough to begin with, and the others are offered.
    shown = call(1, "POST", PREVIEW, json={"payments": [str(rows[2])]})
    assert [m["id"] for m in shown["matches"]] == [str(rows[2]), str(rows[0])]
    assert [m["picked"] for m in shown["matches"]] == [True, False]
    # The other one had another price, although only one was picked.
    assert shown["payment"]["varies"] is True
    assert shown["payment"]["expected"] == "130.00"
    assert [row["id"] for row in shown["others"]] == [str(rows[1])]
    picked = [str(row) for row in rows]
    shown = call(1, "POST", PREVIEW, json={"payments": picked})
    payment = shown["payment"]
    assert (payment["rhythm"], payment["varies"]) == ("monthly", True)
    assert (payment["expected"], payment["next_on"]) == (
        "140.00",
        f"{month_shift(day(0), 1)}",
    )
    assert shown["others"] == []
    assert everything(admin) == before

    schedule_id = str(uuid4())
    url = f"{BILLS}/{schedule_id}"
    for _ in range(2):
        answer = call(1, "PUT", url, json=body(rows))
        [payment] = answer["payments"]
        assert payment["id"] == schedule_id
        assert payment["expected"] == "140.00"
        assert payment["schedule"] == {
            "payments": sorted(picked),
            "all_payments": sorted(picked),
            "not_payments": [],
            "due_on": f"{month_shift(day(0), 1)}",
            "amount": None,
            "stopped_on": None,
            "month_day": month_shift(day(0), 1).day,
        }
        assert answer["a_month"] == "140.00"
        assert {u["id"] for u in answer["upcoming"]} == {schedule_id}
        assert {u["amount"] for u in answer["upcoming"]} == {"140.00"}
    after = everything(admin)
    assert len(after.pop("bill_schedules")) == 1
    assert len(after.pop("bill_payments")) == 3
    # No charge and no total changed.
    assert after.items() <= before.items()
    assert call(1, "GET", "/v1/cash-flow")["total"] == total
    assert call(2, "GET", LIST)["payments"] == []
    # It can't be dropped like one that was found.
    call(1, "PUT", f"{LIST}/{schedule_id}", 409, json={"dropped": True})

    fixed = body(rows, varies=False, amount="151.20", not_payments=[])
    [payment] = call(1, "PUT", url, json=fixed)["payments"]
    assert payment["expected"] == "151.20" and payment["varies"] is False
    # Taking it back later restores the day on which it was stopped.
    stopped = body(rows, stopped_on=f"{now() - timedelta(days=1)}")
    for _ in range(2):
        [payment] = call(1, "PUT", url, json=stopped)["payments"]
        assert payment["stopped"] and payment["next_on"] is None
        assert payment["schedule"]["stopped_on"] == stopped["stopped_on"]
        assert len(payment["transactions"]) == 3
        call(1, "DELETE", url)
    for _ in range(2):
        assert call(1, "DELETE", url)["payments"] == []
    assert everything(admin) == before


def test_a_second_bill_of_the_same_price_leaves_the_first_one_alone(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        first, second = (
            [
                record(
                    conn,
                    owners[1],
                    f"{name} {ago}",
                    "-10",
                    merchant="CLOUD BOX",
                    posted_on=day(ago) + timedelta(days=later),
                )
                for ago in agos
            ]
            for name, agos, later in (("one", range(13, -1, -1), 0), ("two", [0], 3))
        )
    # Whichever ID comes first, and also after a change on the same day.
    kept, new = UUID(int=2**127), UUID(int=1)
    due = {"varies": False, "next_on": f"{month_shift(day(0), 1) + timedelta(days=3)}"}
    call(1, "PUT", f"{BILLS}/{kept}", json=body(first[:1], varies=False))
    shown = call(1, "POST", PREVIEW, json={"payments": [str(second[0])]})
    assert [m["id"] for m in shown["matches"]] == [str(second[0])]
    for _ in range(2):
        answer = call(1, "PUT", f"{BILLS}/{new}", json=body(second, **due))
        schedules = {p["id"]: p for p in answer["payments"]}
        # The oldest ones are not in the short list, and still known to belong to it.
        assert len(schedules[str(kept)]["transactions"]) == 12
        assert schedules[str(kept)]["schedule"]["all_payments"] == sorted(
            str(row) for row in first
        )
        assert schedules[str(new)]["schedule"]["all_payments"] == [str(second[0])]


def test_stopping_a_long_bill_gives_none_of_its_payments_away(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    due = now() - timedelta(days=2)
    with admin.begin() as conn:
        old = [
            record(
                conn,
                owners[1],
                f"long {months}",
                "-10",
                merchant="LAKE GYM",
                posted_on=month_shift(due, -months),
            )
            for months in range(14)
        ]
        # Close to the day of the last ones, so that these could be theirs too.
        other = record(
            conn,
            owners[1],
            "short",
            "-10",
            merchant="LAKE GYM",
            posted_on=month_shift(due, -13) + timedelta(days=3),
        )
    first, second = (f"{BILLS}/{uuid4()}" for _ in range(2))
    soon = f"{month_shift(due, 1)}"

    def held(answer: dict[str, Any], url: str) -> set[str]:
        [bill] = [p for p in answer["payments"] if url.endswith(p["id"])]
        return set(bill["schedule"]["all_payments"])

    call(1, "PUT", first, json=body(old[:1], next_on=soon))
    found = call(1, "PUT", second, json=body([other], next_on=soon))
    mine, theirs = held(found, first), held(found, second)
    assert mine == {str(row) for row in old}
    [bill] = [p for p in found["payments"] if first.endswith(p["id"])]
    assert len(bill["transactions"]) < len(old)
    # The website sends all of them, not only those that it lists.
    stop = body(old, next_on=soon, stopped_on=f"{now()}")
    found = call(1, "PUT", first, json=stop)
    assert (held(found, first), held(found, second)) == (mine, theirs)


def test_what_is_refused(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        rows = bills(conn, owners[1])
        theirs = bills(conn, owners[2])
        paid = record(
            conn,
            owners[1],
            "pay",
            "900",
            posted_on=day(1),
            provider_category=Category.INCOME,
        )
        pending = record(conn, owners[1], "now", posted_on=now(), pending=True)
    saved, other = f"{BILLS}/{uuid4()}", f"{BILLS}/{uuid4()}"
    call(1, "PUT", saved, json=body(rows[:1]))
    kept = everything(admin)
    # Another owner's looks the same as one that does not exist.
    for unknown in (theirs[0], uuid4()):
        for draft in (
            {"payments": [str(unknown)]},
            {"payments": [str(rows[1])], "not_payments": [str(unknown)]},
        ):
            call(1, "POST", PREVIEW, 404, json=draft)
            call(1, "PUT", other, 404, json=body(rows[1:]) | draft)
    late = {"next_on": f"{now() + timedelta(days=800)}"}
    for refused in (
        body(rows),
        body([paid]),
        body([pending], next_on=f"{now() + timedelta(days=5)}"),
        body(rows[1:], next_on=f"{day(0)}"),
        body(rows[1:]) | late,
    ):
        call(1, "PUT", other, 409, json=refused)
    # The schedule of another owner is not found, so it is not changed or removed.
    call(2, "DELETE", saved)
    mistakes: tuple[dict[str, Any], ...] = (
        {"payments": []},
        {"rhythm": "daily"},
        {"amount": "0"},
        {"amount": "-5"},
        {"amount": "NaN"},
        {"varies": 1},
        {"next_on": "soon"},
        {"month_day": 32},
        {"stopped_on": f"{now() + timedelta(days=9)}"},
        {"extra": 1},
    )
    for wrong in mistakes:
        call(1, "PUT", other, 422, json=body(rows[1:]) | wrong)
    assert everything(admin) == kept
    # Two owners can use the same ID.
    call(2, "PUT", saved, json=body(theirs))
    assert len(call(1, "GET", LIST)["payments"][0]["schedule"]["payments"]) == 1


def test_two_windows_that_save_at_once_keep_one_bill(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        rows = bills(conn, owners[1])

    def save(schedule_id: UUID) -> bool:
        try:
            call(1, "PUT", f"{BILLS}/{schedule_id}", json=body(rows))
        except AssertionError:
            return False
        return True

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(save, [uuid4(), uuid4()])) == [False, True]
    assert len(call(1, "GET", LIST)["payments"]) == 1


def test_a_new_bill_joins_once_and_the_forecast_counts_it_once(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        rows = bills(conn, owners[1])
        for ago in range(5):
            once = month_shift(day(0), -ago)
            record(conn, owners[1], f"shop {ago}", posted_on=once, merchant=None)
    call(1, "PUT", f"{BILLS}/{uuid4()}", json=body(rows[:2]))
    for _ in range(2):
        # A retried sync sends the same row again.
        with admin.begin() as conn:
            record(
                conn,
                owners[1],
                "bill 0",
                "-140",
                merchant=NAMES[2],
                posted_on=day(0),
                provider_category=Category.UTILITIES,
            )
        [payment] = call(1, "GET", LIST)["payments"]
        assert len(payment["transactions"]) == 3
    # It fits, so it is in no other bill, although the owner never picked it.
    call(1, "POST", PREVIEW, 409, json={"payments": [str(rows[2])]})
    call(1, "PUT", f"{BILLS}/{uuid4()}", 409, json=body(rows[2:]))
    ahead = call(1, "GET", "/v1/looking-ahead")["expected"]
    assert ahead["recurring"] == "140.00"
    assert ahead["other"] == "75.00"
    assert [due["name"] for due in ahead["due"]] == [NAMES[2]]


def test_answers_follow_a_replaced_payment_and_stay_with_their_owner(
    runtime: Engine,  # noqa: F811
) -> None:
    schedule = Schedule(
        id=UUID(int=7),
        rhythm=Rhythm.MONTHLY,
        due_on=date(2026, 4, 1),
        varies=False,
        chosen=frozenset(),
        amount=Money(Decimal("12.5"), "USD"),
    )
    stored = {}
    for owner in (SECOND, DEMO):
        with owner_transaction(runtime, owner) as conn:
            add_accounts(conn, owner)
            one, two = record(conn, owner, "a"), record(conn, owner, "b")
            stored[owner] = replace(
                schedule, chosen=frozenset({one}), refused=frozenset({two})
            )
            save_schedule(conn, owner, stored[owner])
            assert load_schedules(conn, owner) == [stored[owner]]
    with owner_transaction(runtime, DEMO) as conn:
        again = record(conn, DEMO, "again", predecessor_source_id="a")
        [found] = load_schedules(conn, DEMO)
        assert found.chosen == {again}
        moved = record(conn, DEMO, "again", account_id=CARD)
        move_transaction(conn, DEMO, "again", CHECKING, CARD)
        [found] = load_schedules(conn, DEMO)
        assert found.chosen == {moved} and found.refused == stored[DEMO].refused
        assert load_schedules(conn, SECOND) == []
        row = {"schedule_id": schedule.id, "belongs": True}
        for owner, state in ((SECOND, "42501"), (DEMO, "23503")):
            answer = {"owner_id": owner, "transaction_id": uuid4(), **row}
            with pytest.raises(sa.exc.DBAPIError) as error, conn.begin_nested():
                conn.execute(sa.insert(BillPayment).values(**answer))
            assert getattr(error.value.orig, "sqlstate", None) == state
        # Undoing the import of its only payment removes it.
        rows = sa.select(TransactionRow.id).where(TransactionRow.id == moved)
        forget_payments(conn, DEMO, rows)
        assert load_schedules(conn, DEMO) == []
    with owner_transaction(runtime, SECOND) as conn:
        assert load_schedules(conn, SECOND) == [stored[SECOND]]


def test_a_change_keeps_the_day_that_the_owner_set(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        rows = bills(conn, owners[1])
    due = month_shift(now().replace(day=1), 1)
    schedule_id = uuid4()
    draft = {"schedule_id": str(schedule_id), "payments": [str(row) for row in rows]}
    saved = body(rows, next_on=f"{due}", rhythm="quarterly")
    call(1, "PUT", f"{BILLS}/{schedule_id}", json=saved)
    shown = call(1, "POST", PREVIEW, json=draft)["payment"]
    assert shown["rhythm"] == "quarterly"
    assert date.fromisoformat(shown["next_on"]).day == 1
    shown = call(1, "POST", PREVIEW, json=draft | {"rhythm": "monthly"})["payment"]
    assert date.fromisoformat(shown["next_on"]).day == 1


def test_one_that_stopped_by_itself_can_be_brought_back(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        rows = bills(conn, owners[1])
        # The account goes on, but the bill last came four months ago.
        for ago, row_id in zip((6, 5, 4), rows, strict=True):
            conn.execute(
                sa.update(TransactionRow)
                .where(TransactionRow.id == row_id)
                .values(posted_on=day(ago))
            )
        record(conn, owners[1], "shop", posted_on=now(), merchant=None)
    url = f"{BILLS}/{uuid4()}"
    # The others came after the first expected day.
    first = body(rows[:1], next_on=f"{day(5)}")
    [payment] = call(1, "PUT", url, json=first)["payments"]
    assert payment["stopped"] and payment["next_on"] is None
    call(1, "DELETE", url)
    assert len(payment["transactions"]) == 2
    paid = [row["id"] for row in payment["transactions"]]
    listed = body(paid, next_on=payment["schedule"]["due_on"])
    [again] = call(1, "PUT", url, json=listed)["payments"]
    assert again["stopped"] and again["transactions"] == payment["transactions"]


def test_a_payment_that_went_away_does_not_block_a_change(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        rows = bills(conn, owners[1])
    url = f"{BILLS}/{uuid4()}"
    call(1, "PUT", url, json=body(rows))
    with admin.begin() as conn:
        remove_transaction(conn, owners[1], CHECKING, "bill 2")
    [payment] = call(1, "GET", LIST)["payments"]
    assert payment["schedule"]["payments"] == sorted(map(str, rows[1:]))
    call(1, "PUT", url, json=body(rows[1:], varies=False))


def test_a_schedule_that_is_not_listed_gives_its_payment_away(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        rows = bills(conn, owners[1])
    url = f"{BILLS}/{uuid4()}"
    call(1, "PUT", f"{BILLS}/{uuid4()}", json=body(rows[2:]))
    with admin.begin() as conn:
        record(
            conn,
            owners[1],
            "back",
            "140",
            merchant=NAMES[2],
            posted_on=now(),
            provider_category=Category.UTILITIES,
        )
    assert call(1, "GET", LIST)["payments"] == []
    for draft in (rows[:1], rows):
        picked = {"payments": [str(row) for row in draft]}
        call(1, "POST", PREVIEW, json=picked)
    [payment] = call(1, "PUT", url, json=body(rows))["payments"]
    assert len(payment["schedule"]["payments"]) == 3
    assert len(everything(admin)["bill_schedules"]) == 1


def test_the_migration_keeps_schedules(admin: Engine) -> None:  # noqa: F811
    command.upgrade(CONFIG, "head")
    command.check(CONFIG)
    seed(admin)
    with admin.begin() as conn:
        add_accounts(conn, DEMO)
        row = record(conn, DEMO, "a")
        day = date(2026, 4, 1)
        save_schedule(
            conn,
            DEMO,
            Schedule(uuid4(), Rhythm.YEARLY, day, True, frozenset({row})),
        )
    before = everything(admin)
    with pytest.raises(sa.exc.IntegrityError):
        command.downgrade(CONFIG, "0030")
    assert everything(admin) == before
    with admin.begin() as conn:
        conn.execute(sa.delete(BillSchedule))
        assert not conn.execute(sa.select(BillPayment)).all()
    command.downgrade(CONFIG, "0030")
    with admin.connect() as conn:
        tables = sa.inspect(conn).get_table_names()
    assert not {"bill_schedules", "bill_payments"} & set(tables)
    command.upgrade(CONFIG, "head")
