from dataclasses import replace
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from financial_core.accounts import Money
from financial_core.goals import (
    Goal,
    GoalAhead,
    GoalState,
    Progress,
    goal_ahead,
    in_order,
    reserved,
)

JAN = date(2026, 1, 1)
TODAY = date(2026, 1, 10)
JUNE = date(2026, 6, 30)
NONE = Decimal(0)


def usd(amount: str) -> Money:
    return Money(Decimal(amount), "USD")


def goal(*progress: tuple[str, date], **changes: object) -> Goal:
    """$3,000 of $6,000, from January to June."""
    values: dict[str, object] = {
        "id": uuid4(),
        "name": "Emergency fund",
        "target": usd("6000"),
        "start": usd("3000"),
        "starts_on": JAN,
        "due_on": JUNE,
        "progress": tuple(Progress(uuid4(), usd(a), day) for a, day in progress),
        **changes,
    }
    return Goal(**values)  # type: ignore[arg-type]


def amounts(found: GoalAhead) -> tuple[str, str, str]:
    """This month's amount, what was added of it, and what is left of it."""
    month = found.this_month
    return (
        f"{month.amount.amount}",
        f"{month.added.amount}",
        f"{month.left.amount}",
    )


def test_what_is_missing_is_spread_over_the_months() -> None:
    found = goal_ahead(goal(), TODAY)
    assert found.state == GoalState.ACTIVE
    assert (found.saved, found.missing) == (usd("3000"), usd("3000"))
    assert (found.months, found.suggested, found.last) == (6, usd("500"), usd("500"))
    assert found.this_month.amount == found.this_month.left == usd("500")


@pytest.mark.parametrize(
    "target", ["1000", "0.05", "0.01", "100.01", "999999999999.99"]
)
@pytest.mark.parametrize("months", [1, 3, 7, 12])
def test_the_last_month_takes_only_the_rest(target: str, months: int) -> None:
    due = date(2026, months, 15)
    plan = goal(target=usd(target), start=usd("0"), due_on=due)
    found = goal_ahead(plan, TODAY)
    assert found.suggested and found.last
    assert found.last.amount <= found.suggested.amount
    # Someone who follows it month by month ends exactly there, in time.
    for month in range(1, months + 1):
        day = date(2026, month, 5)
        left = goal_ahead(plan, day).this_month.left
        assert left.amount >= 0
        if left.amount:
            plan = replace(
                plan, progress=(*plan.progress, Progress(uuid4(), left, day))
            )
    assert plan.saved == usd(target)


def test_what_was_added_counts_once() -> None:
    before = goal_ahead(goal(), TODAY)
    some = goal_ahead(goal(("200", TODAY)), TODAY)
    # All of the month stays the same, and only the rest of it shrinks.
    assert some.this_month.amount == before.this_month.amount
    assert amounts(some) == ("500.00", "200", "300.00")
    whole = goal_ahead(goal(("200", TODAY), ("300", TODAY)), TODAY)
    assert amounts(whole) == ("500.00", "500", "0.00")
    # This month does not count any more.
    assert (whole.months, whole.suggested) == (5, usd("500"))
    # More than the plan is what was really set aside.
    more = goal_ahead(goal(("1000", TODAY)), TODAY)
    assert (more.this_month.amount, more.this_month.left.amount) == (
        usd("1000"),
        NONE,
    )
    assert (more.months, more.suggested) == (5, usd("400"))
    # The next month starts from there.
    assert goal_ahead(goal(("1000", TODAY)), date(2026, 2, 1)).suggested == usd("400")


def test_taking_out_makes_more_missing() -> None:
    found = goal_ahead(goal(("-300", TODAY)), TODAY)
    assert (found.missing, found.months) == (usd("3300"), 6)
    assert found.suggested == found.this_month.left == usd("550")
    # Together with something added, only the difference counts.
    both = goal_ahead(goal(("500", TODAY), ("-100", TODAY)), TODAY)
    assert amounts(both) == ("500.00", "400", "100.00")


def test_which_months_count() -> None:
    later = goal(starts_on=date(2026, 2, 1))
    found = goal_ahead(later, TODAY)
    assert (found.months, found.suggested) == (5, usd("600"))
    assert found.this_month.amount.amount == 0
    # A month without progress is gone, and the others take its part.
    assert goal_ahead(goal(), date(2026, 4, 30)).suggested == usd("1000")
    assert goal_ahead(goal(), JUNE).suggested == usd("3000")
    year = goal(due_on=date(2027, 1, 1))
    assert goal_ahead(year, date(2026, 12, 31)).months == 2


def test_the_owners_own_amount_replaces_the_suggestion() -> None:
    found = goal_ahead(goal(monthly=usd("200")), TODAY)
    assert (found.suggested, found.this_month.amount) == (usd("500"), usd("200"))
    # Never more than what is missing, and also without a date.
    alone = goal(monthly=usd("5000"), due_on=None)
    found = goal_ahead(alone, TODAY)
    assert (found.months, found.suggested, found.last) == (None, None, None)
    assert found.this_month.amount == usd("3000")


def test_without_a_date_or_an_own_amount_nothing_is_set_aside() -> None:
    found = goal_ahead(goal(due_on=None), TODAY)
    assert found.state == GoalState.ACTIVE
    assert (found.months, found.this_month.amount.amount) == (None, NONE)


def test_a_date_that_has_passed() -> None:
    plan = goal(due_on=date(2026, 1, 20))
    assert goal_ahead(plan, date(2026, 1, 20)).state == GoalState.ACTIVE
    # What was planned for the month stays until its end, so nothing jumps.
    found = goal_ahead(plan, date(2026, 1, 21))
    assert (found.state, found.this_month.amount) == (GoalState.OVERDUE, usd("3000"))
    found = goal_ahead(plan, date(2026, 2, 1))
    assert (found.state, found.months, found.suggested) == (GoalState.OVERDUE, 0, None)
    assert found.this_month.amount.amount == 0
    # The owner's own amount goes on.
    own = goal_ahead(replace(plan, monthly=usd("200")), date(2026, 2, 1))
    assert own.this_month.amount == usd("200")


def test_a_goal_at_or_above_its_target_needs_nothing() -> None:
    for start in ("6000", "7000"):
        for monthly in (None, usd("50")):
            found = goal_ahead(goal(start=usd(start), monthly=monthly), TODAY)
            assert found.state == GoalState.REACHED
            assert found.missing.amount == 0 and found.suggested is None
            assert found.this_month.amount.amount == 0
    # One that was reached this month was still set aside this month.
    found = goal_ahead(goal(("3500", TODAY)), TODAY)
    assert found.state == GoalState.REACHED
    assert (found.this_month.amount, found.this_month.left.amount) == (
        usd("3500"),
        NONE,
    )
    # A passed date or a pause does not matter then.
    assert goal_ahead(goal(start=usd("6000"), paused=True), date(2027, 1, 1)).state == (
        GoalState.REACHED
    )


def test_a_paused_goal_sets_nothing_aside() -> None:
    found = goal_ahead(goal(paused=True, monthly=usd("200")), TODAY)
    assert (found.state, found.this_month.amount.amount) == (
        GoalState.PAUSED,
        NONE,
    )
    # What was already added this month was.
    found = goal_ahead(goal(("200", TODAY), paused=True), TODAY)
    assert (found.this_month.amount, found.this_month.left.amount) == (
        usd("200"),
        NONE,
    )


def test_several_goals_add_up() -> None:
    goals = [
        goal(id=UUID(int=1), name="B", due_on=None),
        goal(id=UUID(int=2), paused=True),
        goal(id=UUID(int=3), start=usd("6000")),
        goal(("100", TODAY), id=UUID(int=4), monthly=usd("200")),
        goal(id=UUID(int=5), due_on=date(2026, 1, 5)),
        goal(id=UUID(int=6)),
        goal(id=UUID(int=7), name="A", due_on=None),
    ]
    found = [goal_ahead(each, TODAY) for each in goals]
    assert reserved(found) == usd("3700.00")
    assert reserved([]).amount == 0
    assert [each.goal.id.int for each in in_order(found)] == [5, 4, 6, 7, 1, 2, 3]
