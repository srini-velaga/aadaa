"""The next 30 days of cash, against PostgreSQL. See ADR 0056."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from financial_core.accounts import Money
from financial_core.cash_ahead import PlannedPayment
from financial_core.connections import ConnectionState, closing_day
from financial_core.ledger import Category
from postgres import add_account, admin, runtime  # noqa: F401
from postgres_ledger import CARD, CHECKING, CONFIG, add_accounts, everything, record
from postgres_transactions import Call, call, owners  # noqa: F401
from sqlalchemy import Connection, Engine

from database.balances import record_balance
from database.connection import owner_transaction
from database.demo import DEMO
from database.models import (
    AccountRow,
    PlannedPaymentRow,
    PossibleCopy,
    ProviderAccountRow,
    ProviderConnection,
)
from database.planned_payments import (
    load_planned,
    move_planned,
    remove_planned,
    save_planned,
)
from database.seed import SECOND, seed
from database.sync import add_connection

PROJECTIONS = "/v1/cash-projections"
PLANNED = "/v1/planned-payments"


def now() -> date:
    return closing_day(datetime.now(UTC))


def soon(days: int) -> str:
    return f"{now() + timedelta(days=days)}"


def month_ago(months: int) -> date:
    return now() + timedelta(days=5) - timedelta(days=round(30.44 * months))


def fill(conn: Connection, owner: UUID) -> None:
    """$3,200 in checking, with a rent of $2,200 that is due in about five days."""
    record_balance(conn, owner, CHECKING, "USD", Decimal(3200), now())
    for months in (3, 2, 1):
        record(
            conn,
            owner,
            f"rent {months}",
            "-2200",
            merchant="Oak Homes",
            posted_on=month_ago(months),
            provider_category=Category.HOUSING,
        )


def body(**changes: Any) -> dict[str, Any]:
    return {
        "from_account_id": str(CHECKING),
        "to_account_id": str(CARD),
        "amount": "1400",
        "due_on": soon(12),
    } | changes


def test_a_card_payment_is_planned_changed_and_removed(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        fill(conn, owners[1])
        record(conn, owners[1], "shop", "-20", posted_on=now(), pending=True)
    before = everything(admin)
    worth = call(1, "GET", "/v1/overview")["net_worth"]
    spent = call(1, "GET", "/v1/cash-flow")["total"]
    [found] = call(1, "GET", PROJECTIONS)["accounts"]
    assert found["account_id"] == str(CHECKING) and found["withheld"] is None
    assert found["balance"] == found["today"] == "3200"
    assert [m["kind"] for m in found["movements"]] == ["pending", "bill"]
    assert found["below_zero_on"] is None and len(found["days"]) == 31
    assert Decimal(found["lowest"]["balance"]) == 980

    plan_id = str(uuid4())
    url = f"{PLANNED}/{plan_id}"
    for _ in range(2):
        answer = call(1, "PUT", url, json=body())
        [found] = answer["accounts"]
        assert Decimal(found["lowest"]["balance"]) == -420
        assert found["below_zero_on"] == soon(12) and found["recovers_on"] is None
        [plan] = answer["planned"]
        made = {"made_on": soon(0)}
        assert plan == body() | made | {
            "id": plan_id,
            "state": "upcoming",
            "moved": False,
        }
    after = everything(admin)
    assert len(after.pop("planned_payments")) == 1
    # Neither a balance nor a transaction changed.
    assert after.items() <= before.items()
    assert call(1, "GET", "/v1/overview")["net_worth"] == worth
    assert call(1, "GET", "/v1/cash-flow")["total"] == spent
    assert call(2, "GET", PROJECTIONS)["planned"] == []

    smaller = call(1, "PUT", url, json=body(amount="300.50", to_account_id=None))
    assert Decimal(smaller["accounts"][0]["lowest"]["balance"]) == Decimal("679.50")
    # It arrives, and the same bank message comes twice.
    with admin.begin() as conn:
        for _ in range(2):
            record(conn, owners[1], "paid", "-300.50", posted_on=now())
    paid = body(amount="300.50", due_on=soon(1), to_account_id=None)
    call(1, "PUT", url, json=paid)
    answer = call(1, "GET", PROJECTIONS)
    assert answer["planned"] == []
    assert "planned" not in {m["kind"] for m in answer["accounts"][0]["movements"]}
    for _ in range(2):
        assert call(1, "DELETE", url)["planned"] == []
    assert everything(admin)["planned_payments"] == []


def test_a_removed_plan_comes_back_with_what_arrived_since(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    savings = UUID(int=790)
    yesterday = now() - timedelta(days=1)
    with admin.begin() as conn:
        add_account(conn, owners[1], savings.int, kind="savings")
        record_balance(conn, owners[1], savings, "USD", Decimal(500), now())
        record(conn, owners[1], "in", "500", account_id=savings, posted_on=yesterday)
    move = body(amount="500", to_account_id=str(savings), due_on=soon(0))
    for made_on, counts in ((None, True), (soon(-3), False), (soon(1), True)):
        url = f"{PLANNED}/{uuid4()}"
        answer = call(1, "PUT", url, json=move | {"made_on": made_on})
        [plan] = answer["planned"]
        assert plan["made_on"] == (soon(-3) if made_on == soon(-3) else soon(0))
        [there] = [a for a in answer["accounts"] if a["account_id"] == str(savings)]
        assert bool(there["movements"]) == counts
        call(1, "DELETE", url)
    # It is still yesterday where the owner is, and so it is for the bank.
    answer = call(1, "PUT", url, json=move | {"due_on": soon(-1)})
    [there] = [a for a in answer["accounts"] if a["account_id"] == str(savings)]
    assert there["movements"] == []


def test_a_change_is_not_a_payment_from_before_it(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        record_balance(conn, owners[1], CHECKING, "USD", Decimal(500), now())
        yesterday = now() - timedelta(days=1)
        record(conn, owners[1], "out", "-100", account_id=CHECKING, posted_on=yesterday)
    url = f"{PLANNED}/{uuid4()}"
    old = body(amount="50", due_on=soon(1)) | {"made_on": soon(-9)}

    def made_on(plan: dict[str, Any]) -> list[str]:
        return [p["made_on"] for p in call(1, "PUT", url, json=plan)["planned"]]

    assert made_on(old) == [soon(-9)]
    # Only the day is another one, so it is the same payment.
    assert made_on(body(amount="50", due_on=soon(2))) == [soon(-9)]
    # The one of yesterday had this amount before anybody planned it.
    changed = body(amount="100", due_on=soon(2))
    assert made_on(changed) == made_on(changed) == [soon(0)]
    assert made_on(old) == [soon(-9)]


def test_a_second_one_like_that_of_today(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        record_balance(conn, owners[1], CHECKING, "USD", Decimal(500), now())
        record(conn, owners[1], "out", "-50", account_id=CHECKING, posted_on=now())
    url = f"{PLANNED}/{uuid4()}"
    for _ in range(2):
        [plan] = call(1, "PUT", url, json=body(amount="50", due_on=soon(1)))["planned"]
        assert (plan["state"], plan["made_on"]) == ("upcoming", soon(1))
    call(1, "DELETE", url)
    # Brought back, it is still another one.
    again = body(amount="50", due_on=soon(1)) | {"made_on": plan["made_on"]}
    assert call(1, "PUT", url, json=again)["planned"] == [plan]
    # What arrived today is not what arrives tomorrow either.
    savings = UUID(int=790)
    with admin.begin() as conn:
        add_account(conn, owners[1], savings.int, kind="savings")
        record_balance(conn, owners[1], savings, "USD", Decimal(500), now())
        record(conn, owners[1], "in", "70", account_id=savings, posted_on=now())
    move = body(amount="70", due_on=soon(1), to_account_id=str(savings))
    answer = call(1, "PUT", f"{PLANNED}/{uuid4()}", json=move)
    [there] = [a for a in answer["accounts"] if a["account_id"] == str(savings)]
    assert [m["amount"] for m in there["movements"]] == ["70"]
    # One for today is the one that is there.
    assert not call(1, "PUT", url, json=body(amount="50", due_on=soon(0)))["planned"][
        1:
    ]


def test_the_day_of_a_plan_can_change_after_its_account_went_on(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    typed = UUID(int=791)
    url = f"{PLANNED}/{uuid4()}"
    with admin.begin() as conn:
        add_account(conn, owners[1], typed.int, kind="checking")
    old = body(from_account_id=str(typed), due_on=soon(3)) | {"made_on": soon(-9)}
    call(1, "PUT", url, json=old)
    with admin.begin() as conn:
        connection = add_connection(conn, owners[1], "plaid", "synthetic item")
        ids = {"owner_id": owners[1], "connection_id": connection, "source_id": "c"}
        conn.execute(
            sa.insert(ProviderAccountRow).values(ids | {"account_id": CHECKING})
        )
        conn.execute(
            sa.insert(PossibleCopy).values(
                **ids,
                id=CHECKING,
                kind="checking",
                currency="USD",
                may_be=[typed],
                answered_at=datetime.now(UTC),
                same_as=typed,
            )
        )
        conn.execute(
            sa.update(AccountRow)
            .where(AccountRow.owner_id == owners[1], AccountRow.id == typed)
            .values(archived_at=datetime.now(UTC))
        )
    [plan] = call(1, "PUT", url, json=body(due_on=soon(4)))["planned"]
    assert plan["made_on"] == soon(-9)


def test_one_that_has_left_can_only_be_removed(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    savings = UUID(int=790)
    with admin.begin() as conn:
        add_account(conn, owners[1], savings.int, kind="savings")
        for each in (savings, CHECKING):
            read = now() - timedelta(days=1)
            record_balance(conn, owners[1], each, "USD", Decimal(500), read)
    url = f"{PLANNED}/{uuid4()}"
    move = body(amount="50", due_on=soon(0), to_account_id=str(savings))
    call(1, "PUT", url, json=move)
    with admin.begin() as conn:
        record(conn, owners[1], "out", "-50", account_id=CHECKING, posted_on=now())
    # The same one can be sent again, but on another day it would leave twice.
    [plan] = call(1, "PUT", url, json=move)["planned"]
    assert plan["state"] == "left"
    call(1, "PUT", url, 409, json=move | {"due_on": soon(8)})
    # Nor when it is done, which an older page does not know.
    with admin.begin() as conn:
        record(conn, owners[1], "in", "50", account_id=savings, posted_on=now())
    assert call(1, "PUT", url, json=move)["planned"] == []
    call(1, "PUT", url, 409, json=move | {"due_on": soon(8)})
    assert call(1, "DELETE", url)["planned"] == []


def test_one_that_has_arrived_can_only_be_removed(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    savings = UUID(int=790)
    with admin.begin() as conn:
        add_account(conn, owners[1], savings.int, kind="savings")
        for each in (savings, CHECKING):
            read = now() - timedelta(days=1)
            record_balance(conn, owners[1], each, "USD", Decimal(500), read)
    url = f"{PLANNED}/{uuid4()}"
    move = body(amount="50", due_on=soon(0), to_account_id=str(savings))
    [plan] = call(1, "PUT", url, json=move)["planned"]
    assert not plan["moved"]
    with admin.begin() as conn:
        record(conn, owners[1], "in", "50", account_id=savings, posted_on=now())
    [plan] = call(1, "GET", PROJECTIONS)["planned"]
    assert (plan["state"], plan["moved"]) == ("upcoming", True)
    # Savings has it, so on another day it would arrive twice.
    call(1, "PUT", url, 409, json=move | {"due_on": soon(20)})
    assert call(1, "DELETE", url)["planned"] == []


def test_another_place_to_go_makes_it_another_transfer(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    savings = UUID(int=790)
    yesterday = now() - timedelta(days=1)
    with admin.begin() as conn:
        add_account(conn, owners[1], savings.int, kind="savings")
        record_balance(conn, owners[1], savings, "USD", Decimal(500), now())
        record(conn, owners[1], "in", "50", account_id=savings, posted_on=yesterday)
    url = f"{PLANNED}/{uuid4()}"
    old = body(amount="50", due_on=soon(2)) | {"made_on": soon(-9)}
    call(1, "PUT", url, json=old)
    move = body(amount="50", due_on=soon(2), to_account_id=str(savings))
    [there] = [
        a
        for a in call(1, "PUT", url, json=move)["accounts"]
        if a["account_id"] == str(savings)
    ]
    assert [m["amount"] for m in there["movements"]] == ["50"]


def test_it_says_when_only_the_balance_is_new(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    here = ProviderConnection.owner_id == owners[1]
    with admin.begin() as conn:
        connection = add_connection(conn, owners[1], "plaid", "synthetic item")
        conn.execute(
            sa.insert(ProviderAccountRow).values(
                owner_id=owners[1],
                connection_id=connection,
                source_id="checking",
                account_id=CHECKING,
            )
        )
        record_balance(conn, owners[1], CHECKING, "USD", Decimal(5), now())
    [found] = call(1, "GET", PROJECTIONS)["accounts"]
    assert found["incomplete"]  # The first transactions are still to come.
    # They came after the balance, and then before it.
    for ahead in (False, True):
        success = datetime.now(UTC) - timedelta(hours=1 if ahead else 0)
        with admin.begin() as conn:
            conn.execute(
                sa.update(ProviderConnection)
                .where(here)
                .values(last_success_at=success, state=ConnectionState.ACTIVE)
            )
        [found] = call(1, "GET", PROJECTIONS)["accounts"]
        assert found["incomplete"] == ahead


def test_an_old_or_unknown_balance_has_no_projection(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    def shown() -> tuple[str | None, str | None]:
        [found] = call(1, "GET", PROJECTIONS)["accounts"]
        assert (found["today"] is None) == bool(found["withheld"])
        assert bool(found["days"]) != bool(found["withheld"])
        return found["withheld"], found["balance_on"]

    assert shown() == ("unknown_balance", None)
    week = now() - timedelta(days=7)
    with admin.begin() as conn:
        record_balance(
            conn, owners[1], CHECKING, "USD", Decimal(5), week - timedelta(1)
        )
    assert shown() == ("old_balance", f"{week - timedelta(1)}")
    with admin.begin() as conn:
        record_balance(conn, owners[1], CHECKING, "USD", Decimal(5), week)
    assert shown() == (None, f"{week}")
    # A bank should have said something newer by now.
    with admin.begin() as conn:
        conn.execute(
            sa.update(AccountRow)
            .where(AccountRow.owner_id == owners[1], AccountRow.id == CHECKING)
            .values(source="plaid")
        )
    assert shown() == ("old_balance", f"{week}")


def test_what_is_refused(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    euros, closed = UUID(int=790), UUID(int=791)
    with admin.begin() as conn:
        add_account(conn, owners[1], euros.int, kind="savings", currency="EUR")
        add_account(conn, owners[1], closed.int, kind="savings")
        add_account(conn, owners[2], 792, kind="savings")
        conn.execute(
            sa.update(AccountRow)
            .where(AccountRow.id == closed)
            .values(archived_at=sa.func.now())
        )
    kept = everything(admin)
    url = f"{PLANNED}/{uuid4()}"
    for unknown in (str(UUID(int=792)), str(uuid4())):
        for side in ("from_account_id", "to_account_id"):
            call(1, "PUT", url, 404, json=body(**{side: unknown}))
    refused: tuple[dict[str, Any], ...] = (
        {"to_account_id": str(CHECKING)},
        {"to_account_id": str(euros)},
        {"to_account_id": str(closed)},
        {"from_account_id": str(closed)},
        {"from_account_id": str(CARD), "to_account_id": None},
        {"due_on": soon(-2)},
        {"due_on": soon(400)},
    )
    for wrong in refused:
        call(1, "PUT", url, 409, json=body(**wrong))
    mistakes: tuple[dict[str, Any], ...] = (
        {"amount": "0"},
        {"amount": "-5"},
        {"amount": "1.001"},
        {"due_on": "soon"},
        {"from_account_id": None},
        {"extra": 1},
    )
    for wrong in mistakes:
        call(1, "PUT", url, 422, json=body(**wrong))
    assert everything(admin) == kept
    # Two owners can use the same ID, and neither sees or removes the other's.
    for user in (1, 2):
        assert len(call(user, "PUT", url, json=body())["planned"]) == 1
    call(2, "DELETE", url)
    assert len(call(1, "GET", PROJECTIONS)["planned"]) == 1


def test_one_that_posted_long_ago_is_forgotten(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    then = now() - timedelta(days=31)
    done, missed = (
        PlannedPayment(uuid4(), Money(Decimal(n), "USD"), then, CHECKING, None, then)
        for n in (5, 6)
    )
    # Without the first of these, its transaction would be taken for the second.
    paid = replace(done, id=uuid4(), amount=Money(Decimal(7), "USD"))
    never = replace(paid, id=uuid4(), due_on=then + timedelta(days=3))
    with admin.begin() as conn:
        record(conn, owners[1], "paid", "-5", posted_on=then)
        record(conn, owners[1], "other", "-7", posted_on=then)
        for plan in (done, missed, paid, never):
            save_planned(conn, owners[1], plan)
    states = {str(missed.id): "missed", str(never.id): "missed"}
    for _ in range(2):
        shown = call(1, "GET", PROJECTIONS)["planned"]
        assert states.items() <= {p["id"]: p["state"] for p in shown}.items()
        call(1, "PUT", f"{PLANNED}/{uuid4()}", json=body())
    with admin.connect() as conn:
        held = {plan.id for plan in load_planned(conn, owners[1])}
    assert {missed.id, paid.id, never.id} <= held and done.id not in held


def test_plans_stay_with_their_owner_and_follow_an_account(
    runtime: Engine,  # noqa: F811
) -> None:
    day = date(2026, 4, 1)
    five = Money(Decimal(5), "USD")
    plan = PlannedPayment(UUID(int=7), five, day, CHECKING, CARD, day)
    for owner in (SECOND, DEMO):
        with owner_transaction(runtime, owner) as conn:
            add_accounts(conn, owner)
            save_planned(conn, owner, plan)
            assert load_planned(conn, owner) == [plan]
    with owner_transaction(runtime, DEMO) as conn:
        assert load_planned(conn, SECOND) == []
        row = dict(
            id=uuid4(), from_account_id=CHECKING, amount=5, due_on=day, made_on=day
        )
        for wrong, state in (
            ({"owner_id": SECOND}, "42501"),
            ({"from_account_id": uuid4()}, "23503"),
            ({"to_account_id": uuid4()}, "23503"),
            ({"to_account_id": CHECKING}, "23514"),
            ({"amount": 0}, "23514"),
        ):
            with pytest.raises(sa.exc.DBAPIError) as error, conn.begin_nested():
                values = {"owner_id": DEMO, **row, **wrong}
                conn.execute(sa.insert(PlannedPaymentRow).values(**values))
            assert getattr(error.value.orig, "sqlstate", None) == state
        add_account(conn, DEMO, 790, kind="savings")
        move_planned(conn, DEMO, CARD, UUID(int=790))
        [moved] = load_planned(conn, DEMO)
        assert (moved.from_account, moved.to_account) == (CHECKING, UUID(int=790))
        move_planned(conn, DEMO, UUID(int=790), CHECKING)
        [moved] = load_planned(conn, DEMO)
        assert (moved.from_account, moved.to_account) == (CHECKING, None)
        remove_planned(conn, DEMO, plan.id)
        assert load_planned(conn, DEMO) == []
    with owner_transaction(runtime, SECOND) as conn:
        assert load_planned(conn, SECOND) == [plan]


def test_the_migration_keeps_plans(admin: Engine) -> None:  # noqa: F811
    command.upgrade(CONFIG, "head")
    command.check(CONFIG)
    seed(admin)
    day = date(2026, 4, 1)
    five = Money(Decimal(5), "USD")
    with admin.begin() as conn:
        add_accounts(conn, DEMO)
        save_planned(
            conn, DEMO, PlannedPayment(uuid4(), five, day, CHECKING, None, day)
        )
    before = everything(admin)
    with pytest.raises(sa.exc.IntegrityError):
        command.downgrade(CONFIG, "0032")
    assert everything(admin) == before
    with admin.begin() as conn:
        conn.execute(sa.delete(PlannedPaymentRow))
    command.downgrade(CONFIG, "0032")
    with admin.connect() as conn:
        assert "planned_payments" not in sa.inspect(conn).get_table_names()
    command.upgrade(CONFIG, "head")
