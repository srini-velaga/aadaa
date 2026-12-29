"""This month's spending beside the usual pace. See ADR 0051."""

from collections.abc import Iterable, Mapping
from dataclasses import replace
from datetime import UTC, date, datetime
from uuid import UUID

import pytest
from financial_core.accounts import Account
from financial_core.breakdown import Interval, breakdown
from financial_core.ledger import Category, Transaction, Unsaved
from financial_core.pace import PaceDay, SpendingPace, spending_pace
from test_breakdown import ACCOUNTS, CARD, CHECKING, OWNER, SAVINGS, row, usd

RENT = Category.HOUSING
NOW = date(2026, 12, 18)
NOW_AT = datetime(2026, 12, 18, 9, tzinfo=UTC)


def pace(
    rows: Iterable[Transaction],
    today: date = NOW,
    *,
    heard: Mapping[UUID, date] | None = None,
    accounts: Iterable[Account] = ACCOUNTS,
) -> SpendingPace:
    known = {CHECKING: today, CARD: today} if heard is None else heard
    return spending_pace(OWNER, accounts, rows, (), today, heard=known)


def month(name: str, by_now: str, rest: str = "0") -> list[Transaction]:
    """Rent on the first, some shopping by the 18th, and the rest at the end."""
    shopping = str(1500 - int(by_now))
    found = [
        row(f"{name}-01", "-1500", RENT, "Landlord", CHECKING),
        row(f"{name}-18", shopping),
    ]
    return found + ([row(f"{name}-28", f"-{rest}")] if rest != "0" else [])


# The card is older than the first of the three months, so nothing of it is missing.
EARLY = row("2026-08-30", "-1")
THREE = [
    *month("2026-09", "2300", "400"),
    *month("2026-10", "2700", "900"),
    *month("2026-11", "2460", "100"),
    EARLY,
]


def now(found: SpendingPace) -> PaceDay:
    assert found.now is not None
    return found.now


def usual(found: SpendingPace, day: int) -> str | None:
    amount = found.days[day - 1].usual
    return None if amount is None else str(amount.amount)


def spent(found: SpendingPace, day: int) -> str | None:
    amount = found.days[day - 1].spent
    return None if amount is None else str(amount.amount)


def test_this_month_is_beside_the_middle_of_the_months_before() -> None:
    found = pace([*THREE, *month("2026-12", "2140")])
    assert (found.month, found.through) == (date(2026, 12, 1), NOW)
    assert (now(found).spent, now(found).usual) == (usd("2140"), usd("2460.00"))
    assert now(found).difference == usd("-320.00")
    # The rent of the first day is part of the pattern.
    assert (usual(found, 1), usual(found, 17)) == ("1500.00", "1500.00")
    # Nothing is said about days to come, but the usual month goes on.
    assert (spent(found, 18), spent(found, 19), spent(found, 31)) == (
        "2140",
        None,
        None,
    )
    assert [m.by_now for m in found.months] == [usd("2460"), usd("2700"), usd("2300")]
    assert [m.total for m in found.months] == [usd("2560"), usd("3600"), usd("2700")]
    assert (usual(found, 27), usual(found, 28)) == ("2460.00", "2700.00")
    assert (found.full_months, found.ready_in) == (3, None)


def test_it_agrees_with_the_breakdown() -> None:
    rows = [*THREE, *month("2026-12", "2140"), row("2026-12-05", "30.25")]
    found = pace(rows)
    whole = breakdown(OWNER, ACCOUNTS, rows, (), Interval.MONTH, NOW)[-1]
    assert now(found).spent == whole.spending == usd("2109.75")


def test_refunds_lower_it_from_their_day_on() -> None:
    rows = [*THREE, *month("2026-12", "2140"), row("2026-12-10", "200")]
    found = pace(rows)
    assert (spent(found, 9), spent(found, 10), spent(found, 18)) == (
        "1500",
        "1300",
        "1940",
    )


def test_refunds_never_make_the_usual_pace_negative() -> None:
    rows = [row(f"2026-{m:02}-02", "50") for m in (9, 10, 11)]
    found = pace([*rows, row("2026-12-02", "-10")])
    assert (now(found).usual, now(found).difference) == (usd("0.00"), usd("10.00"))


def test_nothing_usual_by_now_is_a_known_zero() -> None:
    late = [EARLY, *(row(f"2026-{m:02}-25", "-80") for m in (9, 10, 11))]
    found = pace([*late, row("2026-12-03", "-12")])
    assert (now(found).usual, now(found).difference) == (usd("0.00"), usd("12.00"))
    # And so is a month in which nothing was spent yet.
    found = pace(late)
    assert (now(found).spent, now(found).usual) == (usd("0"), usd("0.00"))


def test_huge_amounts_keep_their_cents() -> None:
    huge = "10000000000000000000000000000"
    found = pace(
        [
            row("2026-12-01", f"-{huge}.10"),
            row("2026-12-01", "-0.20"),
            row("2026-12-02", "-0.03"),
        ]
    )
    assert (spent(found, 1), spent(found, 2)) == (f"{huge}.30", f"{huge}.33")
    # Four full months, so the usual one is halfway between two of them.
    cents = {8: "10", 9: "20", 10: "40", 11: "50", 12: "10"}
    found = pace([row(f"2026-{m:02}-01", f"-{huge}.{c}") for m, c in cents.items()])
    assert (now(found).spent, now(found).usual) == (
        usd(f"{huge}.10"),
        usd(f"{huge}.30"),
    )
    assert now(found).difference == usd("-0.20")


def test_only_the_newest_six_full_months_count() -> None:
    old = [row(f"2026-{m:02}-02", "-9000") for m in range(1, 6)]
    new = [row(f"2026-{m:02}-02", "-100") for m in range(6, 12)]
    found = pace([*old, *new])
    assert (now(found).usual, found.full_months) == (usd("100.00"), 6)
    assert [f"{m.month:%m}" for m in found.months] == [
        "11",
        "10",
        "09",
        "08",
        "07",
        "06",
    ]


def test_an_even_number_of_months_is_halfway_in_whole_cents() -> None:
    rows = [
        row(f"2026-{m:02}-02", amount)
        for m, amount in ((8, "-1"), (9, "-10.01"), (10, "-10.04"), (11, "-99"))
    ]
    assert now(pace(rows)).usual == usd("10.03")


@pytest.mark.parametrize(
    ("today", "expected"),
    [
        # The 27th is the same day in each month.
        (date(2027, 2, 27), "27"),
        # The last day of February is the end of a month, so all of the others counts.
        (date(2027, 2, 28), "31"),
    ],
)
def test_the_last_day_of_a_short_month(today: date, expected: str) -> None:
    rows = [
        row(f"{name}-{day:02}", "-1")
        for name in ("2026-10", "2026-12", "2027-01")
        for day in range(1, 32)
    ]
    assert str(now(pace(rows, today)).usual) == str(usd(expected + ".00"))


def test_a_leap_day_and_a_shorter_month_before() -> None:
    names = ("2027-11", "2027-12", "2028-01")
    rows = [row(f"{name}-{day:02}", "-1") for name in names for day in range(1, 31)]
    found = pace(rows, date(2028, 2, 28))
    assert (len(found.days), now(found).usual) == (29, usd("28.00"))
    assert usual(found, 29) == "30.00"
    # On the 31st, all of a month with 30 days counts.
    days = ("2026-03-30", "2026-04-30", "2026-06-30", "2026-09-30")
    october = pace([row(day, "-5") for day in days], date(2026, 10, 31))
    assert (usual(october, 29), usual(october, 30), usual(october, 31)) == (
        "0.00",
        "5.00",
        "5.00",
    )


def test_there_is_no_usual_pace_before_three_full_months() -> None:
    found = pace([*THREE[3:], *month("2026-12", "2140")])
    assert (now(found).spent, now(found).usual, now(found).difference) == (
        usd("2140"),
        None,
        None,
    )
    assert (found.full_months, found.months) == (2, ())
    assert found.ready_in == date(2027, 1, 1)
    assert {day.usual for day in found.days} == {None}


def test_a_new_account_hides_the_months_that_lack_it() -> None:
    found = pace([*THREE, *month("2026-12", "2140"), row("2026-12-03", "-5")])
    assert now(found).usual == usd("2460.00")
    new = replace(row("2026-12-03", "-5"), account_id=SAVINGS)
    today = {CHECKING: NOW, CARD: NOW, SAVINGS: NOW}
    found = pace([*THREE, *month("2026-12", "2140"), new], heard=today)
    assert (now(found).spent, now(found).usual) == (usd("2145"), None)
    # December will be the first month that has all three.
    assert (found.full_months, found.ready_in) == (0, date(2027, 3, 1))


def test_it_ends_where_an_account_was_last_heard_from() -> None:
    rows = [*THREE, *month("2026-12", "2140")]
    behind = {CHECKING: date(2026, 12, 10), CARD: NOW}
    found = pace(rows, heard=behind)
    assert (found.through, found.held_back_by) == (date(2026, 12, 10), (CHECKING,))
    # What the card had since then would be compared with too much.
    assert (now(found).spent, now(found).usual) == (usd("1500"), usd("1500.00"))
    assert (spent(found, 10), spent(found, 11)) == ("1500", None)


def test_an_account_from_a_file_is_known_until_its_newest_row() -> None:
    rows = [*THREE, *month("2026-12", "2140"), row("2026-12-14", "-1")]
    found = pace(rows[:-2], heard={CARD: NOW})
    assert (found.through, found.held_back_by) == (date(2026, 12, 1), (CHECKING,))
    # Without a row in this month, nothing is known about it.
    found = pace(THREE, heard={CARD: NOW})
    assert (found.through, found.now) == (None, None)
    assert found.held_back_by == (CHECKING,)
    assert {(d.spent, d.usual) for d in found.days} == {(None, None)}


def test_a_card_that_went_quiet_still_holds_it_back() -> None:
    """Its older purchases are in the usual pace, so no news is not less spent."""
    quiet = [row(f"2026-{m:02}-05", "-1500") for m in (6, 7, 8, 9)]
    other = [
        row(f"2026-{m:02}-02", "-100", RENT, "Landlord", CHECKING) for m in range(6, 13)
    ]
    rows = [*quiet, *other]
    found = pace(rows, heard={CHECKING: NOW, CARD: date(2026, 9, 28)})
    assert (found.through, found.held_back_by) == (None, (CARD,))
    # There are enough months, so no date is promised for more.
    assert (found.months, found.full_months, found.ready_in) == ((), 6, None)
    # Each account without news from this month is named, not only the quietest.
    both = {CHECKING: date(2026, 11, 20), CARD: date(2026, 9, 28)}
    assert set(pace(rows, heard=both).held_back_by) == {CARD, CHECKING}
    # The bank still answers, so the card wasn't used.
    found = pace(rows, heard={CHECKING: NOW, CARD: NOW})
    assert (found.through, now(found).usual) == (NOW, usd("1600.00"))


def test_an_old_account_holds_nothing_back_before_there_is_a_usual_pace() -> None:
    rows = [row(f"2026-{m}-02", "-9", RENT, "Landlord", CHECKING) for m in (10, 11, 12)]
    found = pace([*rows, row("2026-10-02", "-5")], heard={CHECKING: NOW})
    assert (found.through, now(found).spent, now(found).usual) == (NOW, usd("9"), None)


def test_a_month_without_its_end_is_not_compared() -> None:
    rows = [*THREE, *month("2026-12", "2140")]
    today = date(2027, 1, 3)
    # Not even on its last day, because that wasn't over yet.
    found = pace(rows, today, heard={CHECKING: today, CARD: date(2026, 12, 31)})
    assert (found.through, found.held_back_by, found.months) == (None, (CARD,), ())
    found = pace(rows, today, heard={CHECKING: today, CARD: date(2027, 1, 1)})
    assert [f"{m.month:%m}" for m in found.months] == ["12", "11", "10", "09"]


def test_an_archived_or_unused_account_holds_nothing_back() -> None:
    rows = [*THREE, *month("2026-12", "2140")]
    closed = [
        replace(a, archived_at=NOW_AT) if a.id == CHECKING else a for a in ACCOUNTS
    ]
    assert pace(rows, heard={CARD: NOW}, accounts=closed).through == NOW
    old = row("2026-06-03", "-5", account=SAVINGS)
    assert pace([old, *rows]).through == NOW


def test_a_late_import_changes_the_day_it_belongs_to() -> None:
    rows = [*THREE, *month("2026-12", "2140")]
    late = row("2026-11-04", "-1000")
    found = pace([*rows, late])
    assert now(found).usual == usd("2700.00")
    assert spent(pace([*rows, row("2026-12-02", "-7")]), 2) == "1507"


@pytest.mark.parametrize(
    ("day", "partial"),
    [
        (date(2026, 12, 4), True),
        (date(2026, 10, 4), True),
        (None, True),
        # No month that is shown has it.
        (date(2026, 7, 4), False),
    ],
)
def test_it_tells_when_a_transaction_could_not_be_saved(
    day: date | None, partial: bool
) -> None:
    rows = [*THREE, *month("2026-12", "2140")]
    heard = {CHECKING: NOW, CARD: NOW}
    gaps = [Unsaved(frozenset({(CARD, day)}))]
    found = spending_pace(OWNER, ACCOUNTS, rows, (), NOW, gaps, heard=heard)
    assert found.partial is partial
    # A transfer can have its other side in the month after.
    edge = Unsaved(frozenset({(CARD, date(2026, 8, 30))}))
    found = spending_pace(OWNER, ACCOUNTS, rows, (), NOW, [edge], heard=heard)
    assert found.partial
    # One without a date can't be from after its account was closed.
    closed = [
        replace(a, archived_at=datetime(2026, 5, 2, tzinfo=UTC))
        if a.id == SAVINGS
        else a
        for a in ACCOUNTS
    ]
    old = Unsaved(frozenset({(SAVINGS, None)}))
    found = spending_pace(OWNER, closed, rows, (), NOW, [old], heard=heard)
    assert not found.partial
    # An older version that is still stored can be wrong too.
    stored = Unsaved(frozenset({(CARD, date(2026, 7, 4))}), frozenset({rows[0].id}))
    found = spending_pace(OWNER, ACCOUNTS, rows, (), NOW, [stored], heard=heard)
    assert found.partial


def test_nothing_was_ever_posted() -> None:
    found = pace([])
    assert (found.through, found.now) == (None, None)
    assert (found.full_months, found.ready_in) == (0, None)


def test_nothing_spent_is_a_known_zero_once_every_account_is_known() -> None:
    pay = [
        row(f"2026-{m:02}-01", "9", Category.INCOME, "Pay", CHECKING)
        for m in range(3, 13)
    ]
    found = pace(pay)
    assert (found.through, now(found).spent, now(found).usual) == (NOW, usd("0"), None)
    # The card was last used before the months behind the usual pace, which is zero.
    old = [*pay, row("2026-03-04", "-5")]
    found = pace(old)
    assert (found.full_months, now(found).spent) == (6, usd("0"))
    assert now(found).usual == usd("0.00")
    # A bank that went quiet is not a zero.
    found = pace(old, heard={CHECKING: NOW, CARD: date(2026, 11, 2)})
    assert (found.through, found.held_back_by) == (None, (CARD,))
    # A closed account and one in another currency are not asked.
    closed = [replace(a, archived_at=NOW_AT) if a.id == CARD else a for a in ACCOUNTS]
    known = {CHECKING: NOW}
    assert pace(old, heard=known, accounts=closed).through == NOW


def test_another_owners_rows_are_refused() -> None:
    theirs = replace(row("2026-12-02", "-5"), owner_id=UUID(int=2))
    with pytest.raises(ValueError, match="owner's accounts"):
        pace([*THREE, theirs])
