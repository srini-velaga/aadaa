"""Paydays that the owner confirmed, against PostgreSQL. See ADR 0055."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from finance_api.accounts import today
from financial_core.accounts import Money
from financial_core.breakdown import month_shift
from financial_core.ledger import Category
from financial_core.paydays import Calendar, Payday, PayRhythm
from postgres import add_account, admin, runtime  # noqa: F401
from postgres_ledger import CARD, CHECKING, CONFIG, add_accounts, everything, record
from postgres_transactions import Call, call, owners  # noqa: F401
from sqlalchemy import Connection, Engine

from database.connection import owner_transaction
from database.demo import DEMO
from database.ledger import move_transaction, remove_transaction
from database.models import NotPayday, PaydayDeposit, PaydayRow, TransactionRow
from database.paydays import (
    dismiss_deposit,
    dismissed_deposits,
    forget_deposits,
    load_paydays,
    save_payday,
)
from database.seed import SECOND, seed

PAYDAYS = "/v1/paydays"
PREVIEW = f"{PAYDAYS}/preview"
SUGGESTIONS = "/v1/payday-suggestions"
NAME = "ACME CORP PAYROLL"


def now() -> date:
    return datetime.now(UTC).date()


def soon(days: int) -> str:
    return f"{now() + timedelta(days=days)}"


def paychecks(
    conn: Connection, owner: UUID, name: str = NAME, last: int = 7, times: int = 3
) -> list[UUID]:
    """14 days apart. The next one is in a week, unless the last one was not."""
    return [
        record(
            conn,
            owner,
            f"{name} {ago}",
            "1500",
            merchant=name,
            posted_on=now() - timedelta(days=ago),
            provider_category=Category.INCOME,
        )
        for ago in (last + 14 * n for n in reversed(range(times)))
    ]


def body(rows: list[UUID], **changes: Any) -> dict[str, Any]:
    return {
        "deposits": [str(row) for row in rows],
        "not_deposits": [],
        "rhythm": "every_two_weeks",
        "next_on": soon(7),
        "month_days": [],
        "varies": False,
        "amount": None,
        "paused_on": None,
        "skipped": [],
    } | changes


def test_a_payday_is_suggested_confirmed_changed_and_removed(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        rows = paychecks(conn, owners[1])
        record(
            conn,
            owners[1],
            "moved",
            "1500",
            merchant=NAME,
            posted_on=now() - timedelta(days=7),
            provider_category=Category.TRANSFER,
        )
    before = everything(admin)
    total = call(1, "GET", "/v1/cash-flow")["total"]
    found = call(1, "GET", PAYDAYS)
    assert found["paydays"] == [] and found["sources"] == []
    # A suggestion is no expected pay.
    assert found["next_month"]["amount"] == "0" and not found["next_month"]["days"]
    [suggestion] = found["suggestions"]
    assert [row["id"] for row in suggestion["deposits"]] == [
        str(row) for row in reversed(rows)
    ]
    assert (suggestion["rhythm"], suggestion["next_on"], suggestion["expected"]) == (
        "every_two_weeks",
        soon(7),
        "1500.00",
    )

    shown = call(1, "POST", PREVIEW, json={"deposits": [str(rows[2])]})
    assert [match["picked"] for match in shown["matches"]] == [True, False, False]
    assert shown["others"] == []
    assert shown["payday"]["next_on"] == soon(7)
    assert everything(admin) == before

    payday_id = str(uuid4())
    url = f"{PAYDAYS}/{payday_id}"
    for _ in range(2):
        answer = call(1, "PUT", url, json=body(rows))
        assert answer["suggestions"] == [] and answer["sources"] == []
        [payday] = answer["paydays"]
        assert payday["id"] == payday_id
        assert payday["account_id"] == str(CHECKING)
        assert payday["state"] == "expected"
        assert (payday["next_on"], payday["expected"]) == (soon(7), "1500.00")
        assert payday["picked"] == sorted(map(str, rows))
    month = answer["next_month"]
    assert month["month"] == f"{month_shift(now(), 1).replace(day=1)}"
    expected = [soon(7 + 14 * n) for n in range(5)]
    assert month["days"] == [day for day in expected if day[:7] == month["month"][:7]]
    assert Decimal(month["amount"]) == 1500 * len(month["days"])
    assert not month["about"]
    after = everything(admin)
    assert len(after.pop("paydays")) == 1
    assert len(after.pop("payday_deposits")) == 3
    # No deposit and no total changed.
    assert after.items() <= before.items()
    assert call(1, "GET", "/v1/cash-flow")["total"] == total
    assert call(2, "GET", PAYDAYS)["paydays"] == []

    skipped = body(rows, skipped=[soon(7)])
    [payday] = call(1, "PUT", url, json=skipped)["paydays"]
    assert payday["next_on"] == soon(21) and payday["skipped"] == [soon(7)]
    # Another look at its deposits does not bring the skipped day back.
    draft = {"payday_id": payday_id, "deposits": body(rows)["deposits"]}
    shown = call(1, "POST", PREVIEW, json=draft)["payday"]
    assert shown["next_on"] == shown["due_on"] == soon(21)
    # The owner can still choose it.
    shown = call(1, "POST", PREVIEW, json=draft | {"next_on": soon(7)})["payday"]
    assert shown["next_on"] == soon(7)
    [payday] = call(1, "PUT", url, json=body(rows, amount="1650"))["paydays"]
    assert payday["expected"] == payday["amount"] == "1650.00"
    paused = body(rows, paused_on=soon(0))
    [payday] = call(1, "PUT", url, json=paused)["paydays"]
    assert payday["state"] == "paused" and payday["next_on"] is None
    assert payday["following"] == soon(7)
    for _ in range(2):
        answer = call(1, "DELETE", url)
        assert answer["paydays"] == [] and len(answer["suggestions"]) == 1
    assert everything(admin) == before


def test_a_confirmed_suggestion_expects_what_it_said(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    # A weekend payday may be paid on the Friday, and the bonus is close to that one.
    ahead = next(n for n in (2, 3, 4) if (now() + timedelta(days=n)).weekday() < 5)
    with admin.begin() as conn:
        # With three and the bonus, it could also be twice a month around February.
        rows = paychecks(conn, owners[1], last=14 - ahead, times=4)
        bonus = record(
            conn,
            owners[1],
            "bonus",
            "1000",
            merchant=NAME,
            posted_on=now() - timedelta(days=5 - ahead),
            provider_category=Category.INCOME,
        )
    [suggestion] = call(1, "GET", PAYDAYS)["suggestions"]
    assert suggestion["rhythm"] == "every_two_weeks"
    assert suggestion["next_on"] == soon(ahead)
    assert suggestion["not_deposits"] == [str(bonus)]
    choice = body(rows, next_on=soon(ahead), not_deposits=suggestion["not_deposits"])
    [payday] = call(1, "PUT", f"{PAYDAYS}/{uuid4()}", json=choice)["paydays"]
    assert (payday["next_on"], payday["expected"]) == (soon(ahead), "1500.00")


def test_twice_a_month_names_both_days(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        rows = paychecks(conn, owners[1])
    draft = {"deposits": [str(row) for row in rows], "rhythm": "twice_a_month"}
    shown = call(1, "POST", PREVIEW, json=draft)["payday"]
    assert shown["rhythm"] == "twice_a_month" and len(shown["month_days"]) == 2
    saved = body(
        rows,
        rhythm=shown["rhythm"],
        next_on=shown["next_on"],
        month_days=shown["month_days"],
    )
    [payday] = call(1, "PUT", f"{PAYDAYS}/{uuid4()}", json=saved)["paydays"]
    assert payday["month_days"] == shown["month_days"]
    # A day that is on neither of them, and too few days.
    other = date.fromisoformat(shown["next_on"]) + timedelta(days=1)
    wrongs: tuple[dict[str, Any], ...] = (
        {"next_on": f"{other}"},
        {"month_days": [1]},
        {"month_days": []},
    )
    for wrong in wrongs:
        call(1, "PUT", f"{PAYDAYS}/{payday['id']}", 422, json=saved | wrong)
    # The owner only says the day, and the days of the month follow from it.
    changed = draft | {"next_on": f"{other}", "payday_id": payday["id"]}
    shown = call(1, "POST", PREVIEW, json=changed)["payday"]
    assert shown["next_on"] == f"{other}"


def test_a_suggestion_is_dismissed_and_taken_back(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        rows = paychecks(conn, owners[1])
        theirs = paychecks(conn, owners[2])
        shop = record(conn, owners[1], "shop", posted_on=now())
    before = everything(admin)
    for row in (rows[2], rows[0]):
        found = call(1, "PUT", f"{SUGGESTIONS}/{row}", json={"dismissed": True})
        assert found["suggestions"] == []
        # It can still be set up.
        assert [source["id"] for source in found["sources"]] == [str(rows[2])]
        assert everything(admin)["not_paydays"] == [(owners[1], rows[2])]
    assert len(call(2, "GET", PAYDAYS)["suggestions"]) == 1
    for _ in range(2):
        found = call(1, "PUT", f"{SUGGESTIONS}/{rows[1]}", json={"dismissed": False})
        assert len(found["suggestions"]) == 1
    for unknown in (theirs[0], shop, uuid4()):
        call(1, "PUT", f"{SUGGESTIONS}/{unknown}", 404, json={"dismissed": True})
    call(1, "PUT", f"{SUGGESTIONS}/{rows[0]}", 422, json={"dismissed": 1})
    assert everything(admin) == before


def test_two_jobs_of_one_source_stay_apart(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        rows = paychecks(conn, owners[1])
        other = record(
            conn,
            owners[1],
            "other job",
            "1500",
            merchant=NAME,
            posted_on=now() - timedelta(days=4),
            provider_category=Category.INCOME,
        )
    # Whichever ID comes first.
    kept, new = UUID(int=2**127), UUID(int=1)
    url = f"{PAYDAYS}/{kept}"
    answer = call(1, "PUT", url, json=body(rows[:1], next_on=soon(-21)))
    # It can be set up too.
    assert [source["id"] for source in answer["sources"]] == [str(other)]
    shown = call(1, "POST", PREVIEW, json={"deposits": [str(other)]})
    assert [match["id"] for match in shown["matches"]] == [str(other)]
    answer = call(1, "PUT", f"{PAYDAYS}/{new}", json=body([other], next_on=soon(10)))
    held = {p["id"]: {row["id"] for row in p["deposits"]} for p in answer["paydays"]}
    assert held == {str(kept): set(map(str, rows)), str(new): {str(other)}}


def test_deposits_that_count_for_no_payday_can_make_another(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    # Two accounts were one when the payday was saved, and are not any more.
    old = UUID(int=790)
    with admin.begin() as conn:
        add_account(conn, owners[1], old.int, kind="checking")
        rows = paychecks(conn, owners[1])
        earlier = [
            record(
                conn,
                owners[1],
                f"old {ago}",
                "1500",
                account_id=old,
                merchant=NAME,
                posted_on=now() - timedelta(days=ago),
                provider_category=Category.INCOME,
            )
            for ago in (36, 22, 8)
        ]
        calendar = Calendar(PayRhythm.EVERY_TWO_WEEKS, now() + timedelta(days=7))
        both = Payday(uuid4(), calendar, False, frozenset(rows + earlier))
        save_payday(conn, owners[1], both)
    found = call(1, "GET", PAYDAYS)
    [suggestion] = found["suggestions"]
    assert suggestion["account_id"] == str(old)
    choice = body([UUID(row["id"]) for row in suggestion["deposits"]], next_on=soon(6))
    url = f"{PAYDAYS}/{uuid4()}"
    for _ in range(2):
        saved = call(1, "PUT", url, json=choice)
        assert {p["account_id"] for p in saved["paydays"]} == {
            str(CHECKING),
            str(old),
        }
    assert call(1, "GET", PAYDAYS)["paydays"] == saved["paydays"]


def test_skipping_keeps_a_deposit_that_only_the_typed_amount_fits(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        rows = paychecks(conn, owners[1])
    url = f"{PAYDAYS}/{uuid4()}"
    # The last one was $5,000, more than twice the others.
    with admin.begin() as conn:
        conn.execute(
            sa.update(TransactionRow)
            .where(TransactionRow.id == rows[2])
            .values(amount=5000)
        )
        calendar = Calendar(PayRhythm.EVERY_TWO_WEEKS, now() - timedelta(days=7))
        typed = Payday(
            UUID(url.rsplit("/", 1)[1]),
            calendar,
            False,
            frozenset(rows[:2]),
            amount=Money(Decimal(5000), "USD"),
        )
        save_payday(conn, owners[1], typed)
    [payday] = call(1, "GET", PAYDAYS)["paydays"]
    assert (payday["state"], payday["expected"]) == ("expected", "5000.00")
    assert (payday["amount"], payday["typed_amount"]) == (None, "5000")
    choice = body(
        [UUID(row) for row in payday["picked"]],
        next_on=payday["due_on"],
        amount=payday["typed_amount"],
        skipped=[payday["next_on"]],
    )
    [skipped] = call(1, "PUT", url, json=choice)["paydays"]
    assert (skipped["state"], skipped["expected"]) == ("expected", "5000.00")
    assert skipped["next_on"] == soon(21)


def test_monthly_pay_can_be_changed_after_two_skipped_days(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        rows = paychecks(conn, owners[1])
    first = now() + timedelta(days=25)
    days = [month_shift(first.replace(day=1), n).replace(day=5) for n in range(1, 4)]
    choice = body(rows, rhythm="monthly", next_on=str(days[0]), month_days=[5]) | {
        "skipped": [str(day) for day in days[:2]]
    }
    url = f"{PAYDAYS}/{uuid4()}"
    [payday] = call(1, "PUT", url, json=choice)["paydays"]
    assert payday["following"] == str(days[2])
    draft = {
        "payday_id": payday["id"],
        "deposits": payday["picked"],
        "rhythm": "monthly",
        "next_on": payday["following"],
        "month_days": [5],
    }
    shown = call(1, "POST", PREVIEW, json=draft)
    assert shown["payday"]["due_on"] == str(days[2])
    call(1, "PUT", url, 409, json=choice | {"next_on": soon(400)})


def test_skipping_moves_no_deposit_to_another_payday(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        first, second, third = paychecks(conn, owners[1])
        # Two jobs of one source, three days apart. The last deposit is of the first.
        for n, (row, day) in enumerate(((first, 7), (second, 4))):
            calendar = Calendar(PayRhythm.EVERY_TWO_WEEKS, now() - timedelta(days=day))
            chosen = frozenset({row})
            pay = Payday(UUID(int=n + 1), calendar, False, chosen, turn=n + 1)
            save_payday(conn, owners[1], pay)

    def state() -> dict[str, Any]:
        [one] = (p for p in call(1, "GET", PAYDAYS)["paydays"] if p["id"] == str(job))
        found: dict[str, Any] = one
        return found

    job = UUID(int=1)
    before = state()
    assert before["deposits"][0]["id"] == str(third)
    choice = {key: before[key] for key in body([]) if key in before} | {
        "deposits": before["picked"],
        "next_on": before["due_on"],
        "amount": before["typed_amount"],
    }
    for change in ({"skipped": [before["next_on"]]}, {"paused_on": f"{now()}"}, {}):
        call(1, "PUT", f"{PAYDAYS}/{job}", json=choice | change)
        assert state()["deposits"] == before["deposits"]
    assert state() == before


def test_a_skipped_day_goes_with_its_schedule(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        rows = paychecks(conn, owners[1])
    url = f"{PAYDAYS}/{uuid4()}"
    call(1, "PUT", url, json=body(rows, skipped=[soon(7)]))
    moved = body(rows, next_on=soon(6), skipped=[soon(7), soon(20)])
    [payday] = call(1, "PUT", url, json=moved)["paydays"]
    assert (payday["next_on"], payday["skipped"]) == (soon(6), [soon(20)])
    # Neither do days that no payday can be, nor those before the newest deposit.
    odd = ["0001-01-01", soon(-22), soon(-8), soon(20), "9999-12-31"]
    [payday] = call(1, "PUT", url, json=moved | {"skipped": odd})["paydays"]
    assert payday["skipped"] == [soon(20)]
    # The newest one can also be a deposit that joined by itself.
    fewer = body(rows[:1], next_on=soon(-21), skipped=[soon(-7), soon(7)])
    [payday] = call(1, "PUT", url, json=fewer)["paydays"]
    assert len(payday["deposits"]) == 3 and payday["skipped"] == [soon(7)]


@pytest.mark.parametrize("rhythm", ["weekly", "twice_a_month", "monthly"])
def test_a_next_day_that_nothing_can_be_expected_on(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
    rhythm: str,
) -> None:
    with admin.begin() as conn:
        rows = paychecks(conn, owners[1])
    draft = {"deposits": body(rows)["deposits"], "rhythm": rhythm}
    for day in ("0001-01-01", "9999-12-31", soon(-7), soon(400)):
        call(1, "POST", PREVIEW, 409, json=draft | {"next_on": day})


def test_a_payday_names_every_deposit_that_it_took(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        rows = paychecks(conn, owners[1])
    first, second = (f"{PAYDAYS}/{uuid4()}" for _ in range(2))
    old = body(rows[:2], next_on=soon(200), not_deposits=[str(rows[2])])
    call(1, "PUT", first, json=old)
    call(1, "PUT", second, json=body(rows[2:]))
    # The other one takes what fits it.
    [left] = call(1, "DELETE", first)["paydays"]
    assert len(left["deposits"]) == 3
    assert left["all_deposits"] == sorted(map(str, rows))
    # So the website leaves those out when it brings the first one back.
    call(1, "PUT", first, 409, json=old)


def test_another_look_at_a_late_payday_keeps_it_late(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        rows = paychecks(conn, owners[1])[:2]
        record(conn, owners[1], "shop", posted_on=now())
        due = Calendar(PayRhythm.EVERY_TWO_WEEKS, now() - timedelta(days=7))
        save_payday(conn, owners[1], Payday(uuid4(), due, False, frozenset(rows)))
        remove_transaction(conn, owners[1], CHECKING, f"{NAME} 7")
    [payday] = call(1, "GET", PAYDAYS)["paydays"]
    assert (payday["state"], payday["late_on"]) == ("late", soon(-7))
    draft = {"payday_id": payday["id"], "deposits": payday["picked"]}
    shown = call(1, "POST", PREVIEW, json=draft)["payday"]
    assert (shown["due_on"], shown["late_on"]) == (soon(-7), soon(-7))


def test_it_can_be_paused_after_the_bank_moved_a_deposit(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        rows = paychecks(conn, owners[1])
    url = f"{PAYDAYS}/{uuid4()}"
    # The day that is already tomorrow somewhere is the last one whose deposits count.
    last = today()
    choice = body(rows, next_on=f"{last}")
    call(1, "PUT", url, json=choice)
    with admin.begin() as conn:
        conn.execute(
            sa.update(TransactionRow)
            .where(TransactionRow.id == rows[2])
            .values(posted_on=last)
        )
    [payday] = call(1, "PUT", url, json=choice | {"paused_on": soon(0)})["paydays"]
    assert payday["state"] == "paused"
    # Another day still has to be after it.
    call(1, "PUT", url, 409, json=choice | {"next_on": f"{last - timedelta(days=1)}"})


def test_what_is_refused(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        rows = paychecks(conn, owners[1])
        theirs = paychecks(conn, owners[2])
        bought = record(conn, owners[1], "shop", posted_on=now())
        elsewhere = record(
            conn,
            owners[1],
            "card",
            "1500",
            account_id=CARD,
            posted_on=now() - timedelta(days=7),
            provider_category=Category.INCOME,
        )
    saved, other = f"{PAYDAYS}/{uuid4()}", f"{PAYDAYS}/{uuid4()}"
    call(1, "PUT", saved, json=body(rows[:1]))
    kept = everything(admin)
    for unknown in (theirs[0], uuid4()):
        for draft in (
            {"deposits": [str(unknown)]},
            {"deposits": [str(elsewhere)], "not_deposits": [str(unknown)]},
        ):
            call(1, "POST", PREVIEW, 404, json=draft)
            call(1, "PUT", other, 404, json=body(rows[1:]) | draft)
    for refused in (
        # Another payday has one of them, or it fits there.
        body(rows),
        body(rows[2:]),
        body([bought]),
        body([elsewhere], next_on=soon(-7)),
        body([elsewhere], next_on=soon(400)),
    ):
        call(1, "PUT", other, 409, json=refused)
    call(1, "PUT", saved, 409, json=body([rows[0], elsewhere]))
    call(2, "DELETE", saved)
    mistakes: tuple[dict[str, Any], ...] = (
        {"deposits": []},
        {"rhythm": "quarterly"},
        {"amount": "0"},
        {"amount": "-5"},
        {"varies": 1},
        {"next_on": "soon"},
        {"month_days": [32]},
        {"month_days": [5]},
        {"paused_on": soon(9)},
        {"skipped": ["never"]},
        {"extra": 1},
    )
    for wrong in mistakes:
        call(1, "PUT", other, 422, json=body([elsewhere]) | wrong)
    assert everything(admin) == kept
    # Two owners can use the same ID.
    call(2, "PUT", saved, json=body(theirs))
    assert len(call(1, "GET", PAYDAYS)["paydays"][0]["picked"]) == 1


def test_two_windows_that_save_at_once_keep_one_payday(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        rows = paychecks(conn, owners[1])

    def save(payday_id: UUID) -> bool:
        try:
            call(1, "PUT", f"{PAYDAYS}/{payday_id}", json=body(rows))
        except AssertionError:
            return False
        return True

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(save, [uuid4(), uuid4()])) == [False, True]
    assert len(call(1, "GET", PAYDAYS)["paydays"]) == 1


def test_a_deposit_that_arrives_joins_once(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        rows = paychecks(conn, owners[1])
    url = f"{PAYDAYS}/{uuid4()}"
    # The last one was still to come when this was saved.
    call(1, "PUT", url, json=body(rows[:2], next_on=soon(-7), amount="1600"))
    for _ in range(2):
        # A retried sync sends the same row again.
        with admin.begin() as conn:
            paychecks(conn, owners[1])
        [payday] = call(1, "GET", PAYDAYS)["paydays"]
        assert len(payday["deposits"]) == 3
        assert payday["next_on"] == soon(7)
    # A change of nothing else keeps what the owner typed and what was found.
    again = body(rows[:2], next_on=payday["due_on"], skipped=[soon(7)])
    [payday] = call(1, "PUT", url, json=again | {"amount": payday["amount"]})["paydays"]
    assert payday["next_on"] == soon(21) and len(payday["deposits"]) == 3
    with admin.begin() as conn:
        remove_transaction(conn, owners[1], CHECKING, f"{NAME} 35")
    [payday] = call(1, "GET", PAYDAYS)["paydays"]
    assert payday["picked"] == [str(rows[1])]


def test_answers_follow_a_replaced_deposit_and_stay_with_their_owner(
    runtime: Engine,  # noqa: F811
) -> None:
    payday = Payday(
        id=UUID(int=7),
        calendar=Calendar(PayRhythm.TWICE_A_MONTH, date(2026, 4, 1), (1, 15)),
        varies=False,
        chosen=frozenset(),
        amount=Money(Decimal("12.5"), "USD"),
        skipped=frozenset({date(2026, 4, 15)}),
    )
    stored = {}
    for owner in (SECOND, DEMO):
        with owner_transaction(runtime, owner) as conn:
            add_accounts(conn, owner)
            one, two = record(conn, owner, "a"), record(conn, owner, "b")
            stored[owner] = replace(
                payday, chosen=frozenset({one}), refused=frozenset({two})
            )
            save_payday(conn, owner, stored[owner])
            dismiss_deposit(conn, owner, one)
            assert load_paydays(conn, owner) == [stored[owner]]
    with owner_transaction(runtime, DEMO) as conn:
        again = record(conn, DEMO, "again", predecessor_source_id="a")
        [found] = load_paydays(conn, DEMO)
        assert found.chosen == {again} == dismissed_deposits(conn, DEMO)
        moved = record(conn, DEMO, "again", account_id=CARD)
        move_transaction(conn, DEMO, "again", CHECKING, CARD)
        [found] = load_paydays(conn, DEMO)
        assert found.chosen == {moved} == dismissed_deposits(conn, DEMO)
        assert found.refused == stored[DEMO].refused
        assert load_paydays(conn, SECOND) == []
        row = {"payday_id": payday.id, "belongs": True}
        for owner, state in ((SECOND, "42501"), (DEMO, "23503")):
            answer = {"owner_id": owner, "transaction_id": uuid4(), **row}
            with pytest.raises(sa.exc.DBAPIError) as error, conn.begin_nested():
                conn.execute(sa.insert(PaydayDeposit).values(**answer))
            assert getattr(error.value.orig, "sqlstate", None) == state
        # Undoing the import of its only deposit removes it.
        rows = sa.select(TransactionRow.id).where(TransactionRow.id == moved)
        forget_deposits(conn, DEMO, rows)
        assert load_paydays(conn, DEMO) == []
    with owner_transaction(runtime, SECOND) as conn:
        assert load_paydays(conn, SECOND) == [stored[SECOND]]


def test_the_migration_keeps_paydays(admin: Engine) -> None:  # noqa: F811
    command.upgrade(CONFIG, "head")
    command.check(CONFIG)
    seed(admin)
    day = date(2026, 4, 1)
    calendar = Calendar(PayRhythm.WEEKLY, day)
    with admin.begin() as conn:
        add_accounts(conn, DEMO)
        row = record(conn, DEMO, "a")
        payday = Payday(uuid4(), calendar, True, frozenset({row}))
        save_payday(conn, DEMO, payday)
    for table in (PaydayRow, NotPayday):
        before = everything(admin)
        with pytest.raises(sa.exc.IntegrityError):
            command.downgrade(CONFIG, "0031")
        assert everything(admin) == before
        with admin.begin() as conn:
            conn.execute(sa.delete(table))
            if table is PaydayRow:
                assert not conn.execute(sa.select(PaydayDeposit)).all()
                dismiss_deposit(conn, DEMO, row)
    command.downgrade(CONFIG, "0031")
    with admin.connect() as conn:
        tables = sa.inspect(conn).get_table_names()
    assert not {"paydays", "payday_deposits", "not_paydays"} & set(tables)
    command.upgrade(CONFIG, "head")
