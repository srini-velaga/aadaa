"""The monthly plan, against PostgreSQL. See ADR 0058."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from financial_core.breakdown import month_shift
from financial_core.connections import closing_day
from financial_core.ledger import Category
from financial_core.monthly_plan import Checked
from postgres import add_account, admin, runtime  # noqa: F401
from postgres_ledger import CARD, CHECKING, CONFIG, everything, record
from postgres_refresh import link
from postgres_transactions import Call, call, owners  # noqa: F401
from sqlalchemy import Connection, Engine

from database.balances import record_balance
from database.connection import owner_transaction
from database.demo import DEMO
from database.models import AccountRow, MonthlyPlanRow, ProviderConnection
from database.monthly_plan import banks_in_use, load_plan, remove_plan, save_plan
from database.seed import SECOND, seed

PLAN = "/v1/monthly-plan"
ON = {"no_income": False}


def now() -> date:
    return closing_day(datetime.now(UTC))


def fill(conn: Connection, owner: UUID) -> list[UUID]:
    """Every day of these is one of this month, whatever today is.

    $3,000 came today and $20 was spent, and a rent of $100 was due yesterday.
    """
    today = now()
    for ago in (1, 2, 3):
        record(
            conn,
            owner,
            f"rent {ago}",
            "-100",
            account_id=CARD,
            merchant="Oak Homes",
            # So it was due yesterday, whatever month it is.
            posted_on=month_shift(today - timedelta(days=1), -ago),
            provider_category=Category.HOUSING,
        )
    record(conn, owner, "shop", "-20", posted_on=today)
    return [
        record(
            conn,
            owner,
            f"pay {ago}",
            "3000",
            merchant="ACME CORP PAYROLL",
            posted_on=today - timedelta(days=ago),
            provider_category=Category.INCOME,
        )
        for ago in (28, 14, 0)
    ]


def confirm(call: Call, rows: list[UUID]) -> None:  # noqa: F811
    body = {
        "deposits": [str(row) for row in rows],
        "not_deposits": [],
        "rhythm": "every_two_weeks",
        "next_on": f"{now() + timedelta(days=14)}",
        "month_days": [],
        "varies": False,
        "amount": None,
        "paused_on": None,
        "skipped": [],
    }
    call(1, "PUT", f"/v1/paydays/{uuid4()}", json=body)


def sums(found: dict[str, Any]) -> Decimal:
    income, *less = (
        Decimal(found[line]["amount"])
        for line in ("income", "spent", "bills_due", "savings")
    )
    return income - sum(less)


def test_the_plan_is_turned_on_and_off(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        rows = fill(conn, owners[1])
    confirm(call, rows)
    first = now().replace(day=1)
    goal = {
        "name": "Emergency fund",
        "target": "6000",
        "start_amount": "0",
        "starts_on": f"{first}",
        "due_on": None,
        "monthly": "700",
        "paused": False,
        "is_new": True,
    }
    call(1, "PUT", f"/v1/savings-goals/{uuid4()}", json=goal)
    before = everything(admin)
    month = f"{first:%Y-%m}"
    flow = call(1, "GET", f"/v1/cash-flow?start={month}")["total"]

    off = call(1, "GET", PLAN)
    assert (off["checked_on"], off["remaining"], off["missing"]) == (None, None, [])
    assert off["covers"] == {
        "paydays": ["ACME CORP PAYROLL"],
        "bills": ["Oak Homes"],
        "goals": ["Emergency fund"],
        "paused_goals": [],
        "idle_goals": [],
    }
    for _ in range(2):
        on = call(1, "PUT", PLAN, json=ON)
    assert on["checked_on"] == f"{now()}"
    assert (on["month"], on["until"]) == (
        f"{first}",
        f"{month_shift(first, 1) - timedelta(days=1)}",
    )
    assert Decimal(on["remaining"]) == sums(on)
    # The same figures as in the cash flow, with the rows behind them.
    assert Decimal(on["spent"]["amount"]) == Decimal(flow["spending"])
    assert Decimal(on["income"]["posted"]) == Decimal(flow["income"])
    assert on["spent"]["transactions"][0]["merchant"] == "Synthetic shop"
    assert str(rows[-1]) in {row["id"] for row in on["income"]["transactions"]}
    assert Decimal(on["income"]["expected"]) == sum(
        Decimal(pay["amount"]) for pay in on["income"]["paydays"]
    )
    assert {bill["name"] for bill in on["bills_due"]["bills"]} == {"Oak Homes"}
    assert on["bills_due"]["bills"][0]["late"]
    assert Decimal(on["savings"]["amount"]) == 700
    assert on["shortfalls"] == []

    # The bill posts, and the rest stays.
    with admin.begin() as conn:
        record(
            conn,
            owners[1],
            "rent",
            "-100",
            account_id=CARD,
            merchant="Oak Homes",
            posted_on=now(),
            provider_category=Category.HOUSING,
        )
    paid = call(1, "GET", PLAN)
    assert Decimal(paid["remaining"]) == Decimal(on["remaining"])
    assert Decimal(paid["spent"]["amount"]) == Decimal(on["spent"]["amount"]) + 100

    # Another person has nothing of it.
    other = call(2, "GET", PLAN)
    assert other["checked_on"] is None and other["covers"]["bills"] == []
    call(2, "DELETE", PLAN)
    assert call(1, "GET", PLAN)["checked_on"]

    for _ in range(2):
        gone = call(1, "DELETE", PLAN)
    assert (gone["checked_on"], gone["remaining"]) == (None, None)
    assert gone["covers"] == off["covers"]
    after = everything(admin)
    after["transactions"] = before["transactions"]
    assert after == before


def test_no_amount_while_something_is_missing(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        fill(conn, owners[1])
    found = call(1, "PUT", PLAN, json=ON)
    assert (found["missing"], found["remaining"]) == (["payday"], None)
    assert found["unconfirmed_pay"] == ["ACME CORP PAYROLL"]
    assert Decimal(found["spent"]["amount"]) >= 20
    found = call(1, "PUT", PLAN, json={"no_income": True})
    assert found["missing"] == [] and found["no_income"]
    assert Decimal(found["remaining"]) == sums(found)

    # A bank that never sent anything, then one that is silent, then one that is fine.
    account = uuid4()
    with admin.begin() as conn:
        add_account(conn, owners[1], account.int, kind="checking", source="mock")
    bank = link(admin, owners[1], account, None)

    def news(**values: Any) -> dict[str, Any]:
        with admin.begin() as conn:
            conn.execute(
                sa.update(ProviderConnection)
                .where(ProviderConnection.id == bank)
                .values(**values)
            )
        found: dict[str, Any] = call(1, "GET", PLAN)
        return found

    found = call(1, "GET", PLAN)
    assert (found["missing"], found["remaining"]) == (["bank_news"], None)
    assert [(b["id"], b["heard_on"]) for b in found["silent_banks"]] == [
        (str(bank), None)
    ]
    # It is still the evening before in New York.
    old = (datetime.now(UTC) - timedelta(days=4)).replace(hour=1)
    found = news(last_success_at=old)
    evening = f"{old.date() - timedelta(days=1)}"
    assert [b["heard_on"] for b in found["silent_banks"]] == [evening]
    assert news(last_success_at=datetime.now(UTC))["remaining"] is not None
    # One whose account is closed is not in use any more.
    news(last_success_at=old)
    with admin.begin() as conn:
        assert len(banks_in_use(conn, owners[1])) == 1
        conn.execute(
            sa.update(AccountRow)
            .where(AccountRow.id == account)
            .values(archived_at=datetime.now(UTC))
        )
        assert banks_in_use(conn, owners[1]) == []


def test_a_disconnected_bank_is_not_in_use(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    bank = link(admin, owners[1], CHECKING, None)
    with admin.begin() as conn:
        assert [each.id for each in banks_in_use(conn, owners[1])] == [bank]
        conn.execute(
            sa.update(ProviderConnection).values(
                withdrawn_at=datetime.now(UTC),
                state="disconnecting",
            )
        )
        assert banks_in_use(conn, owners[1]) == []


def test_an_account_below_zero_is_named_beside_a_positive_plan(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        rows = fill(conn, owners[1])
        record_balance(conn, owners[1], CHECKING, "USD", Decimal(50), now())
    confirm(call, rows)
    plan = {
        "from_account_id": str(CHECKING),
        "to_account_id": str(CARD),
        "amount": "400",
        "due_on": f"{now() + timedelta(days=3)}",
    }
    call(1, "PUT", f"/v1/planned-payments/{uuid4()}", json=plan)
    found = call(1, "PUT", PLAN, json=ON)
    assert Decimal(found["remaining"]) > 0
    assert found["shortfalls"] == [
        {
            "account_id": str(CHECKING),
            "below_zero_on": plan["due_on"],
            "recovers_on": f"{now() + timedelta(days=14)}",
            "below_again_on": None,
        }
    ]


def test_what_is_not_taken_off_is_named(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    today = now()
    with admin.begin() as conn:
        rows = fill(conn, owners[1])
        euros = uuid4()
        add_account(conn, owners[1], euros.int, kind="savings", currency="EUR")
        record(
            conn,
            owners[1],
            "hotel",
            "-900",
            account_id=euros,
            currency="EUR",
            posted_on=today,
        )
    confirm(call, rows)
    goal = {
        "name": "Trip",
        "target": "3000",
        "start_amount": "0",
        "starts_on": f"{today.replace(day=1)}",
        "due_on": None,
        "monthly": None,
        "paused": False,
        "is_new": True,
    }
    call(1, "PUT", f"/v1/savings-goals/{uuid4()}", json=goal)
    before = call(1, "PUT", PLAN, json=ON)
    assert before["covers"]["goals"] == []
    assert before["covers"]["idle_goals"] == ["Trip"]
    assert (before["other_currency"], before["planned"]) == (1, [])
    # The month can end today. One for the next month and a transfer are not in it.
    later = month_shift(today.replace(day=1), 1)
    for due_on, to in ((today, None), (later, None), (today, str(CARD))):
        plan = {
            "from_account_id": str(CHECKING),
            "to_account_id": to,
            "amount": "1200",
            "due_on": f"{due_on}",
        }
        call(1, "PUT", f"/v1/planned-payments/{uuid4()}", json=plan)
    found = call(1, "GET", PLAN)
    assert [(each["due_on"], each["amount"]) for each in found["planned"]] == [
        (f"{today}", "1200")
    ]
    assert found["remaining"] == before["remaining"]


def test_what_is_refused(owners: dict[int, UUID], call: Call) -> None:  # noqa: F811
    for wrong in ({}, {"no_income": None}, ON | {"checked_on": "2026-01-01"}):
        call(1, "PUT", PLAN, 422, json=wrong)
    assert call(1, "GET", PLAN)["checked_on"] is None


def test_plans_stay_with_their_owner(runtime: Engine) -> None:  # noqa: F811
    day = date(2026, 4, 3)
    with owner_transaction(runtime, SECOND) as conn:
        save_plan(conn, SECOND, Checked(day, no_income=True))
    with owner_transaction(runtime, DEMO) as conn:
        assert load_plan(conn, SECOND) is None
        save_plan(conn, DEMO, Checked(day))
        save_plan(conn, DEMO, Checked(day + timedelta(days=1)))
        assert load_plan(conn, DEMO) == Checked(day + timedelta(days=1))
        with pytest.raises(sa.exc.DBAPIError) as error, conn.begin_nested():
            conn.execute(
                sa.insert(MonthlyPlanRow).values(
                    owner_id=SECOND, checked_on=day, no_income=False
                )
            )
        assert getattr(error.value.orig, "sqlstate", None) == "42501"
        remove_plan(conn, DEMO)
        remove_plan(conn, SECOND)
        assert load_plan(conn, DEMO) is None
    with owner_transaction(runtime, SECOND) as conn:
        assert load_plan(conn, SECOND) == Checked(day, no_income=True)


def test_the_migration_keeps_plans(admin: Engine) -> None:  # noqa: F811
    command.upgrade(CONFIG, "head")
    command.check(CONFIG)
    seed(admin)
    with admin.begin() as conn:
        save_plan(conn, DEMO, Checked(date(2026, 4, 1)))
    before = everything(admin)
    with pytest.raises(sa.exc.IntegrityError):
        command.downgrade(CONFIG, "0034")
    assert everything(admin) == before
    with admin.begin() as conn:
        conn.execute(sa.delete(MonthlyPlanRow))
    command.downgrade(CONFIG, "0034")
    with admin.connect() as conn:
        assert "monthly_plans" not in sa.inspect(conn).get_table_names()
    command.upgrade(CONFIG, "head")
