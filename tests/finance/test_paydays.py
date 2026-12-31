"""Income that comes back. See ADR 0055."""

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from itertools import count
from uuid import UUID

import pytest
from financial_core.accounts import Account, AccountType
from financial_core.cash_flow import TransferDecision, cash_flow
from financial_core.ledger import Category, Transaction
from financial_core.paydays import (
    Calendar,
    ExpectedPay,
    Income,
    Payday,
    PaydayState,
    PayRhythm,
    calendar_on,
    candidates,
    expected_income,
    follow_payday,
    pattern,
)
from test_breakdown import CARD, CHECKING, OWNER, SAVINGS, row, usd
from test_looking_ahead import OWNED

TODAY = date(2026, 12, 29)
WEEKLY, TWO_WEEKS, TWICE, MONTHLY = PayRhythm
ids = count(7001)


def pay(
    day: str,
    amount: str = "1500",
    merchant: str | None = "ACME CORP PAYROLL",
    account: UUID = CHECKING,
    **more: bool,
) -> Transaction:
    return row(day, amount, Category.INCOME, merchant, account, **more)


def income(
    rows: Iterable[Transaction],
    *paydays: Payday,
    today: date = TODAY,
    heard: Mapping[UUID, date] | None = None,
    dismissed: Collection[UUID] = (),
    accounts: Iterable[Account] = OWNED,
    decisions: Iterable[TransferDecision] = (),
) -> Income:
    # The banks were heard today, unless a test says otherwise.
    fresh = {CHECKING: today, SAVINGS: today, CARD: today}
    return expected_income(
        OWNER,
        accounts,
        rows,
        decisions,
        today,
        heard=fresh if heard is None else heard,
        paydays=paydays,
        dismissed=dismissed,
    )


def confirmed(
    chosen: Iterable[Transaction],
    due_on: str,
    rhythm: PayRhythm = TWO_WEEKS,
    *month_days: int,
    varies: bool = False,
    amount: str | None = None,
    refused: Iterable[Transaction] = (),
    paused_on: date | None = None,
    skipped: Iterable[str] = (),
) -> Payday:
    return Payday(
        id=UUID(int=next(ids)),
        calendar=Calendar(rhythm, date.fromisoformat(due_on), month_days),
        varies=varies,
        chosen=frozenset(r.id for r in chosen),
        refused=frozenset(r.id for r in refused),
        amount=usd(amount) if amount else None,
        paused_on=paused_on,
        skipped=frozenset(map(date.fromisoformat, skipped)),
    )


def only(found: Income) -> ExpectedPay:
    assert len(found.paydays) == 1
    return found.paydays[0]


def due(pay: ExpectedPay, end: str) -> list[str]:
    return [f"{day}" for day in pay.due(date.fromisoformat(end))]


def suggested(rows: Iterable[Transaction], today: date = TODAY) -> list[str]:
    """Each as its rhythm and next day."""
    return [
        f"{s.pattern.calendar.rhythm} {s.pattern.calendar.due_on}"
        for s in income(rows, today=today).suggested
    ]


THREE = [pay("2026-11-24"), pay("2026-12-08"), pay("2026-12-22")]


def test_three_paychecks_two_weeks_apart_suggest_one_payday() -> None:
    # The first case of RKI-229.
    transfer = row("2026-12-22", "1500", Category.TRANSFER, "ACME CORP PAYROLL")
    ledger = [*THREE, replace(transfer, account_id=CHECKING)]
    before = cash_flow(OWNER, OWNED, ledger, ()).income
    found = income(ledger)
    (only_one,) = found.suggested
    assert only_one.pattern.calendar == Calendar(TWO_WEEKS, date(2027, 1, 5))
    assert only_one.pattern.expected == usd("1500")
    assert not only_one.pattern.varies
    assert only_one.other is None
    assert [r.id for r in only_one.deposits] == [r.id for r in THREE]
    # Nothing is expected before the owner confirms it.
    assert not found.paydays
    assert cash_flow(OWNER, OWNED, ledger, ()).income == before == usd("4500")


def test_what_is_not_income_makes_no_pattern() -> None:
    days = ("2026-11-24", "2026-12-08", "2026-12-22")
    refunds = [row(d, "1500", Category.SHOPPING, "Shop", CARD) for d in days]
    card_payments = [
        row(d, "1500", Category.CARD_PAYMENT, "Thank you", CARD) for d in days
    ]
    friends = [
        row(d, "1500", Category.RECEIVED_FROM_PEOPLE, "Zelle Ana", CHECKING)
        for d in days
    ]
    interest = [pay(d, "1500", "INTEREST PAID") for d in days]
    small = [pay(d, "99.99") for d in days]
    for rows in (
        refunds,
        card_payments,
        friends,
        interest,
        small,
        [pay(d, pending=True) for d in days],
        [pay(d, left_out=True) for d in days],
    ):
        assert not suggested(rows)
    # One was taken back, so only two are left.
    assert not suggested([*THREE, pay("2026-12-23", "-1500")])


@pytest.mark.parametrize(
    ("days", "expected"),
    [
        # Twice a month is not every two weeks.
        (
            ["2026-11-01", "2026-11-15", "2026-12-01", "2026-12-15"],
            "twice_a_month 2027-01-01",
        ),
        # The 15th and the last day, moved to a Friday where that is a weekend.
        (
            ["2026-10-15", "2026-10-30", "2026-11-13", "2026-11-30", "2026-12-15"],
            "twice_a_month 2026-12-31",
        ),
        (["2026-12-04", "2026-12-11", "2026-12-18", "2026-12-24"], "weekly 2027-01-01"),
        (["2026-09-30", "2026-10-30", "2026-11-30"], "monthly 2026-12-31"),
        (
            ["2026-08-31", "2026-09-30", "2026-10-31", "2026-11-30"],
            "monthly 2026-12-31",
        ),
        # Paid on the 5th, or on the Friday before.
        (["2026-10-05", "2026-11-05", "2026-12-04"], "monthly 2027-01-05"),
        # A holiday moved one of them.
        (
            ["2026-11-10", "2026-11-25", "2026-12-08", "2026-12-22"],
            "every_two_weeks 2027-01-05",
        ),
    ],
)
def test_rhythms(days: list[str], expected: str) -> None:
    assert suggested([pay(day) for day in days]) == [expected]


@pytest.mark.parametrize(
    "days",
    [
        # Two only.
        ["2026-12-08", "2026-12-22"],
        # Irregular.
        ["2026-11-02", "2026-11-19", "2026-11-24", "2026-12-17"],
        # It ended.
        ["2026-09-01", "2026-09-15", "2026-09-29"],
        # Every four weeks, also with a holiday, is not monthly.
        ["2026-10-06", "2026-11-03", "2026-12-01", "2026-12-29"],
        ["2026-10-05", "2026-11-03", "2026-12-01", "2026-12-29"],
        # Almost every day.
        [f"2026-12-{day:02}" for day in range(1, 29, 2)],
    ],
)
def test_unclear_income_is_not_suggested(days: list[str]) -> None:
    assert not suggested([pay(day) for day in days])
    # It can still be set up by hand.
    assert len(income([pay(day) for day in days]).sources) == 1


def test_a_month_of_28_days_does_not_tell_the_rhythm() -> None:
    rows = [pay("2026-02-01"), pay("2026-02-15"), pay("2026-03-01")]
    (found,) = income(rows, today=date(2026, 3, 3)).suggested
    assert {found.pattern.calendar.rhythm, found.other} == {TWO_WEEKS, TWICE}


def test_two_fridays_before_a_payday_are_still_monthly() -> None:
    # The 14th is a Sunday in February and March, so these span one day over 8 weeks.
    rows = [pay("2027-01-14"), pay("2027-02-12"), pay("2027-03-12")]
    assert suggested(rows, date(2027, 3, 20)) == ["monthly 2027-04-14"]


def test_a_bonus_does_not_hide_the_pattern() -> None:
    bonus = pay("2026-12-24", "5000")
    (found,) = income([*THREE, bonus]).suggested
    assert bonus.id not in {r.id for r in found.deposits}
    assert found.pattern.expected == usd("1500")


def test_the_pay_of_a_whole_month() -> None:
    twice = confirmed(THREE, "2027-01-05", TWICE, 5, 20)
    other = pay("2026-12-15", "900", "OTHER WORK")
    monthly = confirmed([other], "2027-01-15", MONTHLY, 15)
    paused = pay("2026-12-16", "700", "THIRD WORK")
    idle = confirmed([paused], "2027-01-16", MONTHLY, 16, paused_on=TODAY)
    found = income([*THREE, other, paused], twice, monthly, idle)
    month = found.due(date(2027, 1, 1), date(2027, 2, 1))
    assert [(day.day, f"{each.expected.amount:.0f}") for day, each in month] == [
        (5, "1500"),
        (15, "900"),
        (20, "1500"),
    ]
    # It can be the month after the next 30 days.
    later = found.due(date(2027, 2, 1), date(2027, 3, 1))
    assert [day.day for day, _ in later] == [5, 15, 20]
    assert not income(THREE).due(date(2027, 1, 1), date(2027, 2, 1))


def test_two_jobs_and_two_accounts_are_each_their_own() -> None:
    other = [
        pay(day, "800", "BETA LLC PAYROLL")
        for day in ("2026-12-11", "2026-12-18", "2026-12-24")
    ]
    split = [replace(r, id=UUID(int=next(ids)), account_id=SAVINGS) for r in THREE]
    found = income([*THREE, *other, *split]).suggested
    assert len(found) == 3
    # One that is confirmed takes nothing from the others.
    payday = confirmed(THREE, "2027-01-05")
    rest = income([*THREE, *other, *split], payday)
    assert len(rest.suggested) == 2
    assert [r.id for r in only(rest).deposits] == [r.id for r in THREE]


def test_pay_that_varies() -> None:
    rows = [
        pay("2026-11-24", "1400"),
        pay("2026-12-08", "1600"),
        pay("2026-12-22", "1500"),
    ]
    (found,) = income(rows).suggested
    assert found.pattern.varies
    assert found.pattern.expected == usd("1500")
    payday = confirmed(rows, "2027-01-05", varies=True)
    assert only(income(rows, payday)).expected == usd("1500")
    assert only(income(rows, replace(payday, varies=False))).expected == usd("1500")
    typed = replace(payday, varies=False, amount=usd("1650"))
    assert only(income(rows, typed)).expected == usd("1650")
    # The next deposit takes the place of what was typed.
    later = pay("2027-01-05", "1625")
    found_later = only(income([*rows, later], typed, today=date(2027, 1, 6)))
    assert found_later.expected == usd("1625")


def test_a_deposit_belongs_to_one_payday_once() -> None:
    payday = confirmed(THREE, "2027-01-05")
    first = only(income(THREE, payday))
    assert first.state == PaydayState.EXPECTED
    assert due(first, "2027-02-01") == ["2027-01-05", "2027-01-19"]
    # It came early, because of a holiday.
    early = pay("2026-12-31")
    found = only(income([*THREE, early], payday, today=date(2026, 12, 31)))
    assert [r.id for r in found.deposits] == [r.id for r in (*THREE, early)]
    assert due(found, "2027-02-01") == ["2027-01-19"]
    # A second one for the same day is ordinary income.
    bonus = pay("2027-01-06", "1400")
    found = only(income([*THREE, early, bonus], payday, today=date(2027, 1, 6)))
    assert due(found, "2027-02-01") == ["2027-01-19"]
    assert len(found.deposits) == 4


def test_late_pay_is_not_counted_on() -> None:
    payday = confirmed(THREE, "2027-01-05")
    today = date(2027, 1, 7)
    late = only(income(THREE, payday, today=today))
    assert late.state == PaydayState.LATE
    assert late.late_on == date(2027, 1, 5)
    assert due(late, "2027-02-01") == ["2027-01-19"]
    # Where the owner is, the day may not be over yet.
    evening = only(income(THREE, payday, today=date(2027, 1, 6)))
    assert evening.state == PaydayState.EXPECTED
    assert evening.late_on == date(2027, 1, 5)
    assert due(evening, "2027-02-01") == ["2027-01-19"]
    # Without news from the bank since, nobody can tell.
    silent = only(income(THREE, payday, today=today, heard={CHECKING: TODAY}))
    assert silent.state == PaydayState.UNKNOWN
    assert due(silent, "2027-02-01") == ["2027-01-19"]
    # It arrives after all, and nothing is late or expected twice.
    paid = only(income([*THREE, pay("2027-01-08")], payday, today=date(2027, 1, 8)))
    assert paid.state == PaydayState.EXPECTED
    assert paid.late_on is None
    assert due(paid, "2027-02-01") == ["2027-01-19"]


def test_one_that_was_missed_stays_late_until_a_deposit_arrives() -> None:
    payday = confirmed(THREE, "2027-01-05")
    # The day it can still arrive is over, and the next payday is not here yet.
    today = date(2027, 1, 18)
    late = only(income(THREE, payday, today=today))
    assert late.state == PaydayState.LATE
    assert late.late_on == date(2027, 1, 5)
    assert due(late, "2027-02-01") == ["2027-01-19"]
    evening = only(income(THREE, payday, today=date(2027, 1, 20)))
    assert (evening.state, evening.late_on) == (late.state, late.late_on)
    # Also once the next one is late.
    second = only(income(THREE, payday, today=date(2027, 1, 24)))
    assert (second.state, second.late_on) == (late.state, late.late_on)
    # While it is paused, no day is waited for.
    paused = only(income(THREE, replace(payday, paused_on=today), today=today))
    assert paused.late_on is None
    # The next one arrives, and nothing is late any more.
    paid = only(income([*THREE, pay("2027-01-19")], payday, today=date(2027, 1, 19)))
    assert paid.state == PaydayState.EXPECTED and paid.late_on is None


def test_the_usual_amount_fits_again_after_a_bonus() -> None:
    bonus = pay("2027-01-05", "5000")
    later = [pay("2027-01-19"), pay("2027-02-02")]
    today = date(2027, 2, 2)
    typed = confirmed(THREE, "2027-01-05", amount="5000")
    found = only(income([*THREE, bonus, *later], typed, today=today))
    assert found.deposits == (*THREE, bonus, *later)
    assert found.expected == usd("1500") and found.state == PaydayState.EXPECTED
    # The bonus can also be the new amount.
    raised = pay("2027-01-19", "5000")
    found = only(income([*THREE, bonus, raised], typed, today=today))
    assert found.deposits == (*THREE, bonus, raised)
    # Once the usual one has come twice, a much higher one is something else.
    more = pay("2027-02-16", "5000")
    rows = [*THREE, bonus, *later, more]
    found = only(income(rows, typed, today=date(2027, 2, 16)))
    assert more not in found.deposits
    # Nothing else changes: without a typed amount, a bonus is no payday.
    plain = confirmed(THREE, "2027-01-05")
    assert bonus not in only(income([*THREE, bonus], plain, today=today)).deposits


@pytest.mark.parametrize(
    "day", ["2026-11-24", "2026-12-21", "2026-12-22", "2026-12-23"]
)
def test_a_bonus_beside_the_pay_hides_no_suggestion(day: str) -> None:
    rows = [pay(f"{date(2026, 10, 13) + timedelta(days=14 * n)}") for n in range(6)]
    found = income([*rows, pay(day, "5000")])
    assert [s.pattern.calendar.due_on for s in found.suggested] == [date(2027, 1, 5)]
    assert found.suggested[0].deposits == tuple(rows)
    assert found.suggested[0].pattern.expected == usd("1500")


def test_a_name_that_says_nothing_is_still_the_same_source() -> None:
    for name in ("ONLINE PAYMENT", "ACH PMT 1234", "DIRECT DEPOSIT"):
        rows = [pay(f"{row.posted_on}", merchant=name) for row in THREE]
        payday = confirmed(rows, "2027-01-05")
        new = pay("2027-01-05", merchant=name)
        other = pay("2027-01-05", "1600")
        found = only(income([*rows, new, other], payday, today=date(2027, 1, 8)))
        assert found.deposits == (*rows, new)


@pytest.mark.parametrize("extra", ["300", "5000"])
def test_two_deposits_on_one_payday_keep_the_usual_amount(extra: str) -> None:
    for first in (0, 1):
        # The one with the higher ID is the last one of the day.
        both = [pay("2026-12-22", ("1500", extra)[(n + first) % 2]) for n in (0, 1)]
        rows = [*THREE[:2], *both]
        new = pay("2027-01-05")
        payday = confirmed(rows, "2027-01-05")
        assert only(income(rows, payday)).expected == usd("1500")
        found = only(income([*rows, new], payday, today=date(2027, 1, 5)))
        assert found.deposits[-1] == new and len(found.deposits) == 5


def test_pay_beside_an_odd_deposit_still_fits_later() -> None:
    odd = pay("2027-01-04", "900")
    days = ("2027-01-05", "2027-01-19", "2027-02-02")
    payday = confirmed([*THREE, odd], "2027-01-19")
    rows = [*THREE, odd, *(pay(day) for day in days)]
    found = only(income(rows, payday, today=date(2027, 2, 3)))
    assert found.deposits == (*THREE, odd, *rows[-2:])
    assert found.state == PaydayState.EXPECTED


@pytest.mark.parametrize("raised", [1, 3])
def test_a_side_deposit_at_the_old_amount_is_not_the_pay(raised: int) -> None:
    days = [date(2026, 9, 1) + timedelta(days=14 * n) for n in range(6)]
    pays = [
        pay(f"{day}", "1800" if n >= 6 - raised else "1000")
        for n, day in enumerate(days)
    ]
    side = [pay(f"{day + timedelta(days=2)}", "1000") for day in days]
    late = days[-1] + timedelta(days=14)
    after = pay(f"{late + timedelta(days=2)}", "1000")
    payday = confirmed(pays, f"{late}")
    rows = [*pays, *side, after]
    found = only(income(rows, payday, today=late + timedelta(days=3)))
    assert found.deposits == tuple(pays) and found.expected == usd("1800")
    assert found.state == PaydayState.LATE and found.late_on == late


def test_two_missed_in_a_row_stop_it() -> None:
    payday = confirmed(THREE, "2027-01-05")
    today = date(2027, 1, 30)
    stopped = only(income(THREE, payday, today=today))
    assert stopped.state == PaydayState.STOPPED
    assert stopped.next_on is None
    assert not due(stopped, "2027-03-01")
    silent = only(income(THREE, payday, today=today, heard={CHECKING: TODAY}))
    assert silent.state == PaydayState.UNKNOWN
    # A new employer is a new suggestion, and the old one is not suggested again.
    new = [
        pay(day, "1800", "GAMMA INC PAYROLL")
        for day in ("2027-01-01", "2027-01-15", "2027-01-29")
    ]
    found = income([*THREE, *new], payday, today=today)
    assert [s.name for s in found.suggested] == ["GAMMA INC PAYROLL"]
    # The old one pays again.
    back = only(income([*THREE, pay("2027-02-02")], payday, today=date(2027, 2, 3)))
    assert back.state == PaydayState.EXPECTED
    assert due(back, "2027-03-01") == ["2027-02-16"]


def test_skip_and_pause() -> None:
    skipped = confirmed(THREE, "2027-01-05", skipped=["2027-01-05"])
    found = only(income(THREE, skipped))
    assert found.next_on == date(2027, 1, 19)
    # A day that was skipped is not late, and not missed.
    later = only(income(THREE, skipped, today=date(2027, 1, 18)))
    assert later.state == PaydayState.EXPECTED
    paused = confirmed(THREE, "2027-01-05", paused_on=TODAY)
    found = only(income(THREE, paused, today=date(2027, 3, 1)))
    assert found.state == PaydayState.PAUSED
    assert found.next_on is None
    assert found.following == date(2027, 3, 2)


def test_a_skipped_day_is_open_until_its_pay_arrives() -> None:
    payday = confirmed(THREE, "2027-01-05", skipped=["2027-01-05"])
    assert only(income(THREE, payday)).open_skips == [date(2027, 1, 5)]
    # It can come early, also when nobody expected it.
    early = [*THREE, pay("2027-01-04")]
    found = only(income(early, payday, today=date(2027, 1, 4)))
    assert found.open_skips == [] and found.next_on == date(2027, 1, 19)
    assert only(income(THREE, payday, today=date(2027, 1, 6))).open_skips == []


def test_the_31st_comes_back_after_a_shorter_month() -> None:
    calendar = Calendar(TWICE, date(2027, 1, 31), (15, 31))
    assert [f"{calendar.day(time)}" for time in range(-2, 5)] == [
        "2026-12-31",
        "2027-01-15",
        "2027-01-31",
        "2027-02-15",
        "2027-02-28",
        "2027-03-15",
        "2027-03-31",
    ]
    assert Calendar(MONTHLY, date(2027, 2, 28), (31,)).day(1) == date(2027, 3, 31)


@pytest.mark.parametrize(
    ("rhythm", "due_on", "month_days"),
    [
        (MONTHLY, "2027-01-05", ()),
        (MONTHLY, "2027-01-05", (6,)),
        (TWICE, "2027-01-05", (5,)),
        (TWICE, "2027-01-05", (5, 9)),
        (TWICE, "2027-01-01", (1, 31)),
        (WEEKLY, "2027-01-05", (5,)),
    ],
)
def test_days_that_do_not_go_together(
    rhythm: PayRhythm, due_on: str, month_days: tuple[int, ...]
) -> None:
    with pytest.raises(ValueError):
        Calendar(rhythm, date.fromisoformat(due_on), month_days)


def test_every_calendar_finds_its_own_days() -> None:
    for calendar in (
        Calendar(WEEKLY, date(2027, 1, 5)),
        Calendar(TWICE, date(2027, 2, 28), (15, 31)),
        Calendar(TWICE, date(2027, 1, 1), (1, 15)),
        Calendar(MONTHLY, date(2027, 1, 31), (31,)),
    ):
        for time in range(-60, 60):
            day = calendar.day(time)
            assert calendar.nearest(day) == time
            assert calendar.after(day) == time
            assert calendar.after(day + timedelta(days=1)) == time + 1


def test_dismissed_income_can_still_be_set_up() -> None:
    found = income(THREE, dismissed=[THREE[0].id])
    assert not found.suggested
    assert len(found.dismissed) == 1
    assert [r.id for r in found.sources] == [THREE[2].id]
    # It stays dismissed as more arrives.
    more = income([*THREE, pay("2027-01-05")], dismissed=[THREE[0].id])
    assert not more.suggested


def test_a_dismissal_stays_when_its_deposit_stops_counting() -> None:
    more = [*THREE, pay("2027-01-05")]
    today = date(2027, 1, 5)
    undone = pay("2027-01-05", "-1500")
    for rows, stands_for in (
        ([*more, undone], more[-1].id),
        ([replace(THREE[0], left_out=True), *more[1:]], THREE[0].id),
    ):
        found = income(rows, today=today, dismissed=[stands_for])
        assert not found.suggested and len(found.dismissed) == 1
        # Taking it back finds the one that it was saved for.
        assert stands_for in found.like(found.dismissed[0].deposits[0].id)
        assert found.like(stands_for) == found.like(THREE[1].id)


def test_pay_that_is_no_part_of_a_payday_is_suggested() -> None:
    # The first one was for a part of the time, so the usual amount never fit.
    first = pay("2026-12-22", "400")
    usual = [pay(day) for day in ("2027-01-05", "2027-01-19", "2027-02-02")]
    payday = confirmed([first], "2027-01-05")
    found = income([first, *usual], payday, today=date(2027, 2, 3))
    assert only(found).state == PaydayState.STOPPED
    [new] = found.suggested
    assert new.deposits == tuple(usual)
    # Those that the owner took out are not suggested.
    without = replace(payday, refused=frozenset(row.id for row in usual))
    assert not income([first, *usual], without, today=date(2027, 2, 3)).suggested
    # One that was picked from another employer hides none of its others.
    days = ("2026-11-20", "2026-12-04", "2026-12-18")
    other = [pay(day, "900", "BETA LLC PAYROLL") for day in days]
    extra = pay("2026-11-10", "900", "BETA LLC PAYROLL")
    payday = confirmed([extra, *THREE], "2027-01-05")
    found = income([*THREE, extra, *other], payday)
    assert [s.deposits for s in found.suggested] == [tuple(other)]


def test_what_the_owner_picks() -> None:
    alone = pattern(THREE[:1], TODAY)
    assert alone.calendar == Calendar(TWO_WEEKS, date(2027, 1, 5))
    monthly = pattern(THREE[2:], TODAY, MONTHLY)
    assert monthly.calendar == Calendar(MONTHLY, date(2027, 1, 22), (22,))
    twice = pattern([pay("2026-12-15")], TODAY, TWICE)
    assert twice.calendar == Calendar(TWICE, date(2026, 12, 31), (15, 31))
    # A deposit that the owner took out does not come back.
    extra = pay("2027-01-04", "1450")
    payday = confirmed(THREE, "2027-01-05", refused=[extra])
    today = date(2027, 1, 5)
    assert len(only(income([*THREE, extra], payday, today=today)).deposits) == 3
    others = candidates(income([*THREE, extra]), CHECKING, {r.id for r in THREE}, TODAY)
    assert not others
    others = candidates(
        income([*THREE, extra], today=today), CHECKING, {r.id for r in THREE}, today
    )
    assert [r.id for r in others] == [extra.id]


@pytest.mark.parametrize("name", ["ACME CORP PAYROLL", "ACME CORP BONUS"])
def test_a_bonus_before_the_next_payday_does_not_take_its_place(name: str) -> None:
    today = date(2027, 1, 2)
    rows = [pay("2026-11-10"), *THREE]
    bonus = pay("2026-12-31", "1000", name)
    # What the next payday would not take anyway doesn't need an answer.
    large = pay("2026-12-31", "9000")
    [found] = income([*rows, bonus, large], today=today).suggested
    assert found.deposits == tuple(rows) and found.left_out == (bonus,)
    saved = confirmed(found.deposits, "2027-01-05", refused=found.left_out)
    kept = only(income([*rows, bonus, large], saved, today=today))
    assert kept.next_on == date(2027, 1, 5) and kept.expected == usd("1500")
    assert income(rows, today=today).suggested[0].left_out == ()


@pytest.mark.parametrize(
    "days, early, following",
    [
        (("2026-09-30", "2026-10-30", "2026-11-30"), "2026-12-23", "2027-01-31"),
        (("2026-11-20", "2026-12-04", "2026-12-18"), "2026-12-28", "2027-01-15"),
    ],
)
def test_pay_before_a_holiday_is_that_of_its_day(
    days: Sequence[str], early: str, following: str
) -> None:
    rows = [*map(pay, days), pay(early)]
    [found] = income(rows).suggested
    assert found.deposits == tuple(rows) and found.left_out == ()
    assert found.pattern.calendar.due_on == date.fromisoformat(following)
    calendar = found.pattern.calendar
    saved = confirmed(rows, following, calendar.rhythm, *calendar.month_days)
    kept = only(income(rows, saved))
    assert kept.next_on == calendar.due_on and kept.state == PaydayState.EXPECTED


def test_early_pay_does_not_tell_the_rhythm() -> None:
    rows = [pay(day) for day in ("2026-09-01", "2026-09-15", "2026-09-30")]
    for more in ([], [pay("2026-10-09")]):
        [found] = income([*rows, *more], today=date(2026, 10, 10)).suggested
        assert (found.pattern.calendar.rhythm, found.other) == (TWO_WEEKS, TWICE)


def test_a_suggestion_whose_day_has_passed_is_late_once_confirmed() -> None:
    today = date(2027, 1, 7)
    [found] = income(THREE, today=today).suggested
    assert found.pattern.calendar.due_on == date(2027, 1, 5)
    saved = only(income(THREE, confirmed(THREE, "2027-01-05"), today=today))
    assert saved.state == PaydayState.LATE and saved.late_on == date(2027, 1, 5)


def test_the_usual_amount_fits_after_a_bonus_that_was_picked() -> None:
    rows = [*THREE[:2], pay("2026-12-22", "5000")]
    # Going on after a pause keeps no typed amount.
    payday = confirmed(rows, "2027-01-05")
    for amount in ("1500", "5000"):
        new = pay("2027-01-05", amount)
        found = only(income([*rows, new], payday, today=date(2027, 1, 8)))
        assert found.deposits == (*rows, new) and found.expected == usd(amount)


def test_the_days_that_are_meant() -> None:
    ends = [pay("2026-11-30"), pay("2026-12-31")]
    feb = date(2027, 2, 28)
    assert calendar_on(MONTHLY, feb, ends).month_days == (31,)
    assert calendar_on(MONTHLY, feb, THREE).month_days == (28,)
    assert calendar_on(TWICE, date(2027, 1, 15), ends).month_days == (15, 31)
    assert calendar_on(TWICE, date(2027, 1, 8), ends).month_days == (8, 23)
    assert calendar_on(WEEKLY, feb, ends).month_days == ()
    # The Friday before the 30th leaves the other day as it is.
    halves = [pay(d) for d in ("2026-11-15", "2026-11-30", "2026-12-15", "2026-12-30")]
    friday = date(2027, 1, 29)
    assert calendar_on(TWICE, friday, halves).month_days == (15, 29)
    # What the owner set before goes ahead of what was seen.
    moved = date(2027, 1, 11)
    assert calendar_on(TWICE, moved, ends, (10, 28)).month_days == (11, 28)
    # The 31st is next to the 1st.
    for day, before, after in (
        (date(2027, 2, 2), (15, 31), (2, 15)),
        (date(2027, 1, 31), (5, 20), (20, 31)),
        (date(2027, 1, 31), (2, 17), (17, 31)),
        (date(2027, 1, 8), (2, 15), (8, 23)),
    ):
        assert calendar_on(TWICE, day, [], before).month_days == after
    april = date(2027, 4, 30)
    assert calendar_on(TWICE, april, THREE, (10, 25)).month_days == (10, 30)
    assert calendar_on(TWICE, april, ends, (10, 25)).month_days == (10, 31)
    for wrong in ((1,), (5, 9)):
        with pytest.raises(ValueError):
            calendar_on(TWICE, moved, ends, wrong)
    assert calendar_on(TWICE, feb, halves, (15, 30)).month_days == (15, 30)
    assert calendar_on(MONTHLY, feb, THREE, (31,)).month_days == (31,)
    assert calendar_on(MONTHLY, moved, THREE, (31,)).month_days == (11,)


def test_most_deposits_tell_whether_the_end_of_a_month_is_meant() -> None:
    february = date(2027, 2, 28)
    for days, expected in (
        (("2026-11-28", "2026-12-28", "2027-01-31"), 28),
        (("2026-11-30", "2026-12-31", "2027-01-29"), 31),
        ((), 28),
    ):
        rows = [pay(day) for day in days]
        assert calendar_on(MONTHLY, february, rows).month_days == (expected,)


def test_a_raise_is_the_new_amount_once_it_repeats() -> None:
    days = ("2026-10-27", "2026-11-10", "2026-11-24", "2026-12-08", "2026-12-22")
    for amounts, varies, expected in (
        (("1500", "1500", "1500", "1650", "1650"), False, "1650"),
        (("1500", "1500", "1500", "1500", "1650"), True, "1500"),
        (("1400", "1500", "1450", "1600", "1550"), True, "1500"),
    ):
        rows = [pay(day, amount) for day, amount in zip(days, amounts, strict=True)]
        [found] = income(rows).suggested
        assert found.pattern.varies == varies
        assert found.pattern.expected == usd(expected)


def test_a_change_keeps_a_day_that_is_late() -> None:
    payday = confirmed(THREE, "2027-01-05")
    late, stopped = date(2027, 1, 8), date(2027, 3, 1)
    assert follow_payday(payday, THREE, late).due_on == date(2027, 1, 5)
    assert follow_payday(payday, THREE, stopped).due_on == date(2027, 3, 2)
    paused = replace(payday, paused_on=TODAY)
    assert follow_payday(paused, THREE, late).due_on == date(2027, 1, 19)


def test_a_change_keeps_the_days_that_the_owner_set() -> None:
    # Each came a day early.
    rows = [pay("2026-12-02"), pay("2026-12-16")]
    payday = confirmed(rows[:1], "2026-12-17")
    assert follow_payday(payday, rows, TODAY).due_on == date(2026, 12, 31)
    # A next day soon after the last deposit is still the next one.
    payday = confirmed(rows, "2026-12-20")
    assert follow_payday(payday, rows, date(2026, 12, 17)).due_on == date(2026, 12, 20)
    found = only(income(rows, payday, today=date(2026, 12, 17)))
    assert found.deposits == tuple(rows)
    assert found.next_on == date(2026, 12, 20)


def test_a_deposit_that_arrives_after_a_late_save_is_the_expected_one() -> None:
    rows = [pay("2026-12-11")]
    payday = confirmed(rows, "2026-12-25", amount="1600")
    # Saved on the 28th, but posted three days before.
    rows.append(pay("2026-12-25", "1650"))
    found = only(income(rows, payday))
    assert found.deposits == tuple(rows)
    assert found.expected == usd("1650") and found.typed is None
    assert found.next_on == date(2027, 1, 8)


def test_a_payday_without_income_is_not_listed() -> None:
    gone = [replace(r, left_out=True) for r in THREE]
    assert not income(gone, confirmed(THREE, "2027-01-05")).paydays


def test_a_closed_account_expects_nothing() -> None:
    closed = datetime(2026, 12, 28, tzinfo=UTC)
    accounts = [
        replace(a, archived_at=closed) if a.id == CHECKING else a for a in OWNED
    ]
    found = income(THREE, confirmed(THREE, "2027-01-05"), accounts=accounts)
    assert only(found).state == PaydayState.STOPPED
    assert not income(THREE, accounts=accounts).suggested


def test_a_payday_goes_on_in_the_account_of_the_bank() -> None:
    typed = UUID(int=150)
    accounts = [
        *OWNED,
        Account(
            OWNER,
            typed,
            AccountType.CHECKING,
            "USD",
            None,
            archived_at=datetime(2026, 12, 23, tzinfo=UTC),
            continued_by=CHECKING,
        ),
    ]
    rows = [replace(r, account_id=typed) for r in THREE]
    payday = confirmed(rows, "2027-01-05")
    found = only(
        income(
            [*rows, pay("2027-01-05")],
            payday,
            today=date(2027, 1, 6),
            accounts=accounts,
        )
    )
    assert found.account_id == CHECKING
    assert found.state == PaydayState.EXPECTED
    # Each deposit keeps the account that it is in.
    assert [r.account_id for r in found.deposits] == [typed, typed, typed, CHECKING]


def test_a_next_day_further_ahead_stays_when_deposits_change() -> None:
    bonus = pay("2026-12-24", "400")
    payday = confirmed(THREE, "2027-02-02")
    assert follow_payday(payday, [*THREE, bonus], TODAY).due_on == date(2027, 2, 2)


def test_someone_else_paid_by_the_same_source_can_be_added() -> None:
    other = pay("2026-12-29", "2100")
    found = income([*THREE, other], confirmed(THREE, "2027-01-05"))
    assert [r.id for r in only(found).deposits] == [r.id for r in THREE]
    assert not found.suggested
    assert [r.id for r in found.sources] == [other.id]


def test_picks_of_two_accounts_leave_the_older_account() -> None:
    old = replace(THREE[0], account_id=SAVINGS)
    found = only(income([old, *THREE[1:]], confirmed(THREE, "2027-01-05")))
    assert found.account_id == CHECKING
    assert found.payday.chosen == {r.id for r in THREE[1:]}
    assert found.state == PaydayState.EXPECTED
