"""Savings goals, against PostgreSQL. See ADR 0057."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from finance_api.goals import MAX_GOALS
from financial_core.accounts import Money
from financial_core.breakdown import month_shift
from financial_core.connections import closing_day
from financial_core.goals import Goal, Progress
from postgres import admin, runtime  # noqa: F401
from postgres_ledger import CONFIG, everything, record
from postgres_transactions import Call, call, owners  # noqa: F401
from sqlalchemy import Engine

from database.connection import owner_transaction
from database.demo import DEMO
from database.goals import (
    load_goals,
    remove_goal,
    remove_progress,
    save_goal,
    save_progress,
)
from database.models import GoalProgress, SavingsGoal
from database.seed import SECOND, seed

GOALS = "/v1/savings-goals"
FUND = UUID(int=81)


def now() -> date:
    return closing_day(datetime.now(UTC))


def body(**changes: Any) -> dict[str, Any]:
    """$3,000 is missing, and six months count."""
    first = now().replace(day=1)
    return {
        "name": "Emergency fund",
        "target": "6000",
        "start_amount": "3000",
        "starts_on": f"{first}",
        "due_on": f"{month_shift(first, 6) - timedelta(days=1)}",
        "monthly": None,
        "paused": False,
        "is_new": True,
    } | changes


def added(amount: str, day: date | None = None) -> dict[str, str]:
    return {"amount": amount, "made_on": f"{day or now()}"}


@pytest.fixture
def figures(call: Call) -> Callable[[], list[Any]]:  # noqa: F811
    """Everything that a goal must leave as it is."""

    def read() -> list[Any]:
        found = [
            call(1, "GET", path)
            for path in (
                "/v1/transactions",
                "/v1/accounts",
                "/v1/cash-flow",
                "/v1/cash-projections",
                f"/v1/overview?start={now().replace(day=1)}",
            )
        ]
        for each in found:
            if isinstance(each, dict):
                each.pop("as_of", None)
        return found

    return read


def test_a_goal_is_added_changed_and_removed(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
    figures: Callable[[], list[Any]],
) -> None:
    with admin.begin() as conn:
        record(conn, owners[1], "shop", "-20", posted_on=now())
    before, shown = everything(admin), figures()
    empty = call(1, "GET", GOALS)
    assert (empty["goals"], empty["reserved"]) == ([], "0")
    url = f"{GOALS}/{FUND}"
    # The same request twice is one goal.
    for _ in range(2):
        found = call(1, "PUT", url, json=body(name="  Emergency   fund "))
    [goal] = found["goals"]
    assert (goal["name"], goal["state"], goal["months"]) == (
        "Emergency fund",
        "active",
        6,
    )
    assert (goal["suggested"], goal["last_amount"]) == ("500.00", "500.00")
    assert found["reserved"] == goal["this_month"]["left"] == "500.00"

    # A contribution counts once, also when it is sent twice.
    entry = f"{url}/progress/{uuid4()}"
    for _ in range(2):
        found = call(1, "PUT", entry, json=added("500"))
    [goal] = found["goals"]
    assert (goal["saved"], goal["missing"], len(goal["progress"])) == (
        "3500",
        "2500",
        1,
    )
    assert (goal["months"], goal["suggested"]) == (5, "500.00")
    assert found["reserved"] == "500.00"
    assert Decimal(goal["this_month"]["left"]) == 0

    # A change keeps the progress, and a pause sets nothing more aside.
    [goal] = call(1, "PUT", url, json=body(target="3500"))["goals"]
    assert (goal["state"], goal["missing"], goal["saved"]) == ("reached", "0", "3500")
    [goal] = call(1, "PUT", url, json=body(paused=True, is_new=False))["goals"]
    assert (goal["state"], len(goal["progress"])) == ("paused", 1)
    [goal] = call(1, "PUT", url, json=body())["goals"]

    # Only what is there can be taken out.
    out = f"{url}/progress/{uuid4()}"
    call(1, "PUT", out, 409, json=added("-3500.01"))
    [goal] = call(1, "PUT", out, json=added("-3500"))["goals"]
    assert (goal["saved"], goal["months"]) == ("0", 6)
    call(1, "DELETE", entry, 409)
    call(1, "DELETE", out)
    for _ in range(2):
        [goal] = call(1, "DELETE", entry)["goals"]
    assert (goal["saved"], goal["progress"]) == ("3000", [])

    assert figures() == shown
    call(1, "PUT", entry, json=added("500"))
    for _ in range(2):
        assert call(1, "DELETE", url)["goals"] == []
    call(1, "PUT", entry, 404, json=added("500"))
    call(1, "DELETE", entry)
    after = everything(admin)
    after.pop("activity_events", None)
    assert after == before


def test_what_is_refused(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    url = f"{GOALS}/{FUND}"
    kept = everything(admin)
    refused: tuple[dict[str, Any], ...] = (
        {"due_on": f"{now().replace(day=1) - timedelta(days=1)}"},
        {"due_on": "2100-01-01"},
        {"starts_on": "2100-01-01", "due_on": None},
        {"starts_on": f"{now() + timedelta(days=300)}"},
    )
    for wrong in refused:
        call(1, "PUT", url, 409, json=body(**wrong))
    mistakes: tuple[dict[str, Any], ...] = (
        {"name": "  "},
        {"name": "x" * 61},
        {"target": "0"},
        {"target": "-5"},
        {"target": "1.001"},
        {"start_amount": "-1"},
        {"monthly": "0"},
        {"due_on": "soon"},
        {"paused": None},
        {"extra": 1},
    )
    for wrong in mistakes:
        call(1, "PUT", url, 422, json=body(**wrong))
    assert everything(admin) == kept
    call(1, "PUT", url, json=body())
    entry = f"{url}/progress/{uuid4()}"
    for amount in ("0", "-0.00", "1.001", "lots"):
        call(1, "PUT", entry, 422, json=added(amount))
    call(1, "PUT", entry, 409, json=added("5", now() + timedelta(days=2)))
    call(1, "PUT", entry, 409, json=added("5", date(26, 12, 29)))
    for n in range(MAX_GOALS - 1):
        call(1, "PUT", f"{GOALS}/{uuid4()}", json=body(name=f"Goal {n}"))
    call(1, "PUT", f"{GOALS}/{uuid4()}", 409, json=body())
    # One that is there can still be changed.
    found = call(1, "PUT", url, json=body(name="Rainy days"))
    assert len(found["goals"]) == MAX_GOALS


def test_a_passed_date_stays_until_it_is_changed(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    past = now() - timedelta(days=40)
    six, three = (Money(Decimal(n), "USD") for n in (6000, 3000))
    with admin.begin() as conn:
        save_goal(
            conn, owners[1], Goal(FUND, "Trip", six, three, past.replace(day=1), past)
        )
    choice = body(
        name="Long trip", starts_on=f"{past.replace(day=1)}", due_on=f"{past}"
    )
    # With a new date it goes on, and an undo brings back the old one.
    url = f"{GOALS}/{FUND}"
    [goal] = call(1, "PUT", url, json=choice | {"due_on": f"{now()}"})["goals"]
    assert goal["state"] != "overdue"
    found = call(1, "PUT", url, json=choice)
    [goal] = found["goals"]
    assert (goal["name"], goal["state"], goal["months"], goal["suggested"]) == (
        "Long trip",
        "overdue",
        0,
        None,
    )
    assert Decimal(found["reserved"]) == 0


def test_two_changes_at_once_both_count(
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    url = f"{GOALS}/{FUND}"
    call(1, "PUT", url, json=body())
    with ThreadPoolExecutor(4) as pool:
        list(
            pool.map(
                lambda n: call(
                    1, "PUT", f"{url}/progress/{UUID(int=n)}", json=added("10")
                ),
                range(1, 5),
            )
        )
    [goal] = call(1, "GET", GOALS)["goals"]
    assert (goal["saved"], len(goal["progress"])) == ("3040", 4)


def test_goals_stay_with_their_owner(
    runtime: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    url = f"{GOALS}/{FUND}"
    entry = f"{url}/progress/{UUID(int=1)}"
    for user, name in ((1, "Mine"), (2, "Theirs")):
        call(user, "PUT", url, json=body(name=name))
        call(user, "PUT", entry, json=added("5"))
    call(2, "DELETE", entry)
    call(2, "DELETE", url)
    [mine] = call(1, "GET", GOALS)["goals"]
    assert (mine["name"], len(mine["progress"])) == ("Mine", 1)
    call(2, "PUT", entry, 404, json=added("5"))

    first = date(2026, 4, 1)
    five = Money(Decimal(5), "USD")
    goal = Goal(FUND, "Trip", five, five, first)
    step = Progress(UUID(int=2), five, first)
    for owner in (SECOND, DEMO):
        with owner_transaction(runtime, owner) as conn:
            save_goal(conn, owner, goal)
            save_progress(conn, owner, FUND, step)
            [found] = load_goals(conn, owner)
            assert (found.progress, found.saved.amount) == ((step,), Decimal(10))
    with owner_transaction(runtime, DEMO) as conn:
        assert load_goals(conn, SECOND) == []
        row = dict(id=uuid4(), name="x", target=5, start_amount=0, starts_on=first) | {
            "paused": False
        }
        for wrong, state in (
            ({"owner_id": SECOND}, "42501"),
            ({"target": 0}, "23514"),
            ({"start_amount": -1}, "23514"),
            ({"monthly": 0}, "23514"),
            ({"starts_on": date(2026, 4, 2)}, "23514"),
        ):
            with pytest.raises(sa.exc.DBAPIError) as error, conn.begin_nested():
                values = {"owner_id": DEMO, **row, **wrong}
                conn.execute(sa.insert(SavingsGoal).values(**values))
            assert getattr(error.value.orig, "sqlstate", None) == state
        part = dict(owner_id=DEMO, goal_id=FUND, id=uuid4(), amount=5, made_on=first)
        for wrong, state in (
            ({"owner_id": SECOND}, "42501"),
            ({"goal_id": uuid4()}, "23503"),
            ({"amount": 0}, "23514"),
        ):
            with pytest.raises(sa.exc.DBAPIError) as error, conn.begin_nested():
                conn.execute(sa.insert(GoalProgress).values(**{**part, **wrong}))
            assert getattr(error.value.orig, "sqlstate", None) == state
        remove_progress(conn, DEMO, FUND, step.id)
        remove_goal(conn, DEMO, FUND)
        assert load_goals(conn, DEMO) == []
    with owner_transaction(runtime, SECOND) as conn:
        assert len(load_goals(conn, SECOND)) == 1


def test_the_migration_keeps_goals(admin: Engine) -> None:  # noqa: F811
    command.upgrade(CONFIG, "head")
    command.check(CONFIG)
    seed(admin)
    five = Money(Decimal(5), "USD")
    with admin.begin() as conn:
        save_goal(conn, DEMO, Goal(FUND, "Trip", five, five, date(2026, 4, 1)))
    before = everything(admin)
    with pytest.raises(sa.exc.IntegrityError):
        command.downgrade(CONFIG, "0033")
    assert everything(admin) == before
    with admin.begin() as conn:
        conn.execute(sa.delete(SavingsGoal))
    command.downgrade(CONFIG, "0033")
    with admin.connect() as conn:
        tables = sa.inspect(conn).get_table_names()
    assert not {"savings_goals", "goal_progress"} & set(tables)
    command.upgrade(CONFIG, "head")


def test_a_removed_goal_does_not_come_back_empty(
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    url = f"{GOALS}/{uuid4()}"
    call(1, "PUT", url, 404, json=body(is_new=False))
    call(1, "PUT", url, json=body())
    call(1, "PUT", f"{url}/progress/{uuid4()}", json=added("200"))
    call(1, "DELETE", url)
    # Another window still shows it.
    call(1, "PUT", url, 404, json=body(paused=True, is_new=False))
    assert call(1, "GET", GOALS)["goals"] == []
