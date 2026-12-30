"""What is left of a month after its bills and goals. See ADR 0058."""

from collections.abc import Iterable, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from financial_core.accounts import Account
from financial_core.cash_flow import TransferDecision, TransferPair, cash_flow
from financial_core.goals import Goal, Progress, goal_ahead
from financial_core.ledger import Category, Transaction, Unsaved
from financial_core.monthly_plan import (
    Bank,
    Checked,
    Missing,
    MonthlyPlan,
    as_if_spent,
    month_after,
    monthly_plan,
    waiting_payments,
)
from financial_core.paydays import Payday, PayRhythm
from financial_core.recurring import RecurringPayment, recurring_payments
from financial_core.rhythms import Rhythm
from financial_core.schedules import Schedule
from test_breakdown import CARD, CHECKING, OWNER, SAVINGS, row, usd
from test_looking_ahead import OWNED
from test_paydays import TWICE, confirmed, income, pay

TODAY = date(2027, 1, 10)
CHECKED = Checked(TODAY)


def goal(monthly: str = "700", *added: tuple[str, str], paused: bool = False) -> Goal:
    return Goal(
        id=uuid4(),
        name="Emergency fund",
        target=usd("9000"),
        start=usd("0"),
        starts_on=date(2026, 11, 1),
        monthly=usd(monthly),
        paused=paused,
        progress=tuple(
            Progress(uuid4(), usd(amount), date.fromisoformat(day))
            for amount, day in added
        ),
    )


def plan(
    rows: Iterable[Transaction],
    *paydays: Payday,
    goals: Iterable[Goal] = (),
    today: date = TODAY,
    checked: Checked | None = CHECKED,
    banks: Sequence[Bank] | None = None,
    decisions: Iterable[TransferDecision] = (),
    gaps: Iterable[Unsaved] = (),
    dropped: Iterable[UUID] = (),
    heard: dict[UUID, date] | None = None,
    schedules: Iterable[Schedule] = (),
    accounts: Iterable[Account] = OWNED,
) -> MonthlyPlan:
    rows, decisions, accounts = list(rows), list(decisions), list(accounts)
    fresh = heard or dict.fromkeys((CHECKING, SAVINGS, CARD), today)
    start = today.replace(day=1)
    flow = cash_flow(
        OWNER, accounts, rows, decisions, start=start, end=month_after(today)
    )
    earned = income(
        rows,
        *paydays,
        today=today,
        heard=fresh,
        accounts=accounts,
        decisions=decisions,
    )

    def bills(rows: list[Transaction]) -> list[RecurringPayment]:
        return recurring_payments(
            OWNER,
            accounts,
            rows,
            decisions,
            today,
            heard=fresh,
            dropped=set(dropped),
            schedules=list(schedules),
        )

    waiting = waiting_payments(flow, rows, earned, today)
    return monthly_plan(
        flow,
        rows,
        earned,
        bills(as_if_spent(rows, waiting)),
        [goal_ahead(each, today) for each in goals],
        [Bank(uuid4(), "First Bank", today)] if banks is None else banks,
        today,
        checked=checked,
        gaps=gaps,
    )


# $3,000 on the 1st and the 15th.
EARLIER = [
    pay(day, "3000") for day in ("2026-11-01", "2026-11-15", "2026-12-01", "2026-12-15")
]
FIRST, SECOND = pay("2027-01-01", "3000"), pay("2027-01-15", "3000")
PAID = [*EARLIER, FIRST]


def bill(amount: str, day: int, name: str, months: Iterable[int]) -> list[Transaction]:
    return [
        row(
            f"{2027 if month == 1 else 2026}-{month:02}-{day:02}",
            amount,
            Category.HOUSING,
            name,
        )
        for month in months
    ]


RENT = bill("-1700", 20, "Oak Homes", (10, 11, 12))
PHONE = bill("-100", 25, "Tall Tower Mobile", (10, 11, 12))
PHONE_PAID = row("2027-01-24", "-100", Category.HOUSING, "Tall Tower Mobile")
SPENT = [row("2027-01-04", "-1100"), row("2027-01-08", "-400", merchant="Cafe Uno")]
MONTH = [*PAID, *RENT, *PHONE, *SPENT]


def twice() -> Payday:
    return confirmed(EARLIER, "2027-01-01", TWICE, 1, 15)


def lines(found: MonthlyPlan) -> tuple[str, ...]:
    """Income that came, that is expected, spent, bills, savings and what is left."""
    each = (found.earned, found.expected, found.spent, found.due, found.reserved)
    return tuple(f"{amount.amount:.0f}" for amount in each) + (
        "none" if found.remaining is None else f"{found.remaining.amount:.0f}",
    )


def test_what_is_left_of_january() -> None:
    # The first case of RKI-233.
    found = plan(MONTH, twice(), goals=[goal()])
    assert (found.start, found.until) == (date(2027, 1, 1), date(2027, 1, 31))
    assert found.income == usd("6000")
    assert lines(found) == ("3000", "3000", "1500", "1800", "700", "2000")
    assert not found.missing
    # Each line has what it adds up.
    assert [r.id for r in found.earned_rows] == [FIRST.id]
    assert [(day.day, p.name) for day, p in found.pay] == [(15, "ACME CORP PAYROLL")]
    assert {r.id for r in found.spent_rows} == {r.id for r in SPENT}
    assert [(day.day, b.name) for day, b in found.bills] == [
        (20, "Oak Homes"),
        (25, "Tall Tower Mobile"),
    ]
    assert [g.goal.name for g in found.goals] == ["Emergency fund"]


def test_a_bill_that_posts_moves_to_spent() -> None:
    late = date(2027, 1, 24)
    rows = [*MONTH, SECOND, *bill("-1700", 20, "Oak Homes", [1])]
    before = plan(rows, twice(), goals=[goal()], today=late)
    after = plan([*rows, PHONE_PAID], twice(), goals=[goal()], today=late)
    assert lines(before) == ("6000", "0", "3200", "100", "700", "2000")
    assert lines(after) == ("6000", "0", "3300", "0", "700", "2000")


def test_a_bill_with_a_new_price_changes_what_is_left() -> None:
    late = date(2027, 1, 24)
    rows = [*MONTH, SECOND, *bill("-1700", 20, "Oak Homes", [1])]
    dearer = replace(PHONE_PAID, amount=usd("-130"))
    found = plan([*rows, dearer], twice(), goals=[goal()], today=late)
    assert lines(found) == ("6000", "0", "3330", "0", "700", "1970")


def test_expected_pay_that_arrives_leaves_the_total() -> None:
    for day in ("2027-01-14", "2027-01-15"):
        # It can come a day early.
        came = replace(SECOND, posted_on=date.fromisoformat(day))
        found = plan([*MONTH, came], twice(), goals=[goal()], today=date(2027, 1, 15))
        assert lines(found) == ("6000", "0", "1500", "1800", "700", "2000")


def test_pending_pay_and_pending_charges_count_when_they_post() -> None:
    moved = row("2027-01-14", "-900", Category.CARD_PAYMENT, "Card", CHECKING)
    waiting = [replace(each, pending=True) for each in (SECOND, PHONE_PAID, moved)]
    found = plan([*MONTH, *waiting], twice(), today=date(2027, 1, 15))
    assert lines(found)[:4] == ("3000", "3000", "1500", "1800")
    assert [r.id for r in found.pending] == [PHONE_PAID.id]


def test_late_pay_does_not_count_until_it_posts() -> None:
    found = plan(MONTH, twice(), today=date(2027, 1, 17))
    assert lines(found)[:2] == ("3000", "0")
    assert [day for day, _ in found.late_pay] == [date(2027, 1, 15)]
    # It is only late, so there still is an amount.
    assert found.remaining == usd("-300")


def test_skipped_and_paused_pay_does_not_count() -> None:
    payday = twice()
    skipped = replace(payday, skipped=frozenset({date(2027, 1, 15)}))
    paused = replace(payday, paused_on=TODAY)
    for each in (skipped, paused):
        found = plan(MONTH, each)
        assert lines(found) == ("3000", "0", "1500", "1800", "0", "-300")
        assert not found.missing


def test_a_bonus_counts_once_it_posted() -> None:
    bonus = pay("2027-01-07", "500", "Bonus")
    found = plan([*MONTH, bonus], twice(), goals=[goal()])
    assert found.income == usd("6500")
    assert found.remaining == usd("2500")


def test_refunds_card_payments_and_transfers() -> None:
    refund = row("2027-01-09", "40")
    settled = [
        row("2027-01-05", "-900", Category.CARD_PAYMENT, "Card", CHECKING),
        row("2027-01-05", "900", Category.CARD_PAYMENT, "Card", CARD),
    ]
    moved = [
        row("2027-01-06", "-700", Category.TRANSFER, "To savings", CHECKING),
        row("2027-01-06", "700", Category.TRANSFER, "From checking", SAVINGS),
    ]
    pairs = [
        TransferDecision(TransferPair(out.id, into.id), True)
        for out, into in (settled, moved)
    ]
    # What was moved to savings was also added to the goal.
    found = plan(
        [*MONTH, refund, *settled, *moved],
        twice(),
        goals=[goal("700", ("700", "2027-01-06"))],
        decisions=pairs,
    )
    assert lines(found) == ("3000", "3000", "1460", "1800", "700", "2040")


def test_a_goal_keeps_its_amount_when_something_is_added() -> None:
    for added in ([], [("300", "2027-01-05")], [("700", "2027-01-05")]):
        assert plan(MONTH, twice(), goals=[goal("700", *added)]).reserved == usd("700")
    # What was added last month belongs to last month, and paused ones need nothing.
    other = goal("700", ("700", "2026-12-05"))
    assert plan(MONTH, goals=[other, goal(paused=True)]).reserved == usd("700")
    assert plan(MONTH, goals=[other, goal(paused=True)]).goals[0].goal == other
    assert len(plan(MONTH, goals=[other, goal(paused=True)]).goals) == 1


def test_a_new_month_starts_from_nothing() -> None:
    for today in (date(2027, 1, 31), date(2027, 2, 1)):
        found = plan([*MONTH, SECOND], twice(), goals=[goal()], today=today)
        assert found.start == today.replace(day=1)
    # Nothing of January is carried over.
    assert found.earned == found.spent == usd("0")
    assert [day for day, _ in found.pay] == [date(2027, 2, 1), date(2027, 2, 15)]
    assert found.until == date(2027, 2, 28)


def test_december_ends_before_the_new_year() -> None:
    found = plan(MONTH, twice(), today=date(2026, 12, 31))
    assert (found.start, found.until) == (date(2026, 12, 1), date(2026, 12, 31))
    assert not found.pay


def test_a_late_bill_is_still_due() -> None:
    found = plan(MONTH, twice(), today=date(2027, 1, 22))
    assert [(day.day, b.name) for day, b in found.bills] == [
        (20, "Oak Homes"),
        (25, "Tall Tower Mobile"),
    ]


def test_a_dropped_bill_is_not_due() -> None:
    found = plan(MONTH, twice(), dropped=[PHONE[0].id])
    assert found.due == usd("1700")


def test_off_until_the_owner_turns_it_on() -> None:
    found = plan(MONTH, twice(), goals=[goal()], checked=None)
    assert found.remaining is None
    # What there is to look over.
    assert lines(found) == ("3000", "3000", "1500", "1800", "700", "none")


def test_no_amount_without_pay_unless_none_is_expected() -> None:
    found = plan(MONTH)
    assert found.missing == (Missing.PAYDAY,)
    assert lines(found) == ("3000", "0", "1500", "1800", "0", "none")
    none = plan([*RENT, *SPENT], checked=Checked(TODAY, no_income=True))
    assert not none.missing
    assert lines(none) == ("0", "0", "1500", "1700", "0", "-3200")


def test_no_amount_when_pay_stopped() -> None:
    today = date(2027, 2, 20)
    found = plan(MONTH, twice(), today=today)
    assert found.missing == (Missing.PAY_STOPPED,)
    assert [p.name for p in found.stopped] == ["ACME CORP PAYROLL"]
    assert found.remaining is None
    # Saying that no income is expected is no answer to that.
    checked = Checked(TODAY, no_income=True)
    assert plan(MONTH, twice(), today=today, checked=checked).remaining is None


@pytest.mark.parametrize(
    ("days", "silent"), [(0, False), (2, False), (3, True), (None, True)]
)
def test_no_amount_when_a_bank_is_silent(days: int | None, silent: bool) -> None:
    last = None if days is None else TODAY - timedelta(days=days)
    good, other = Bank(uuid4(), "One", TODAY), Bank(uuid4(), "Two", last)
    found = plan(MONTH, twice(), banks=[good, other])
    assert found.silent == ((other,) if silent else ())
    assert found.missing == ((Missing.BANK_NEWS,) if silent else ())
    assert (found.remaining is None) == silent


def test_accounts_without_a_bank_are_fine() -> None:
    assert plan(MONTH, twice(), banks=[]).remaining is not None


def test_over_plan() -> None:
    more = row("2027-01-09", "-2150", merchant="Air North")
    found = plan([*MONTH, more], twice(), goals=[goal()])
    assert found.remaining == usd("-150")


def test_says_what_it_does_not_know() -> None:
    unknown = row("2027-01-09", "80", None, "Someone")
    gap = Unsaved(frozenset({(CHECKING, date(2027, 1, 3))}))
    earlier = Unsaved(frozenset({(CHECKING, date(2026, 12, 3))}))
    undated = Unsaved(frozenset({(CHECKING, None)}))
    assert plan([*MONTH, unknown], twice()).to_review == 1
    assert plan(MONTH, twice(), gaps=[gap]).incomplete
    assert plan(MONTH, twice(), gaps=[undated]).incomplete
    assert not plan(MONTH, twice(), gaps=[earlier]).incomplete
    found = plan(MONTH)
    assert [p.name for p in found.unconfirmed] == ["ACME CORP PAYROLL"]


def test_every_month_ends_before_the_next() -> None:
    assert month_after(date(2026, 12, 31)) == date(2027, 1, 1)
    assert month_after(date(2028, 2, 29)) == date(2028, 3, 1)


def test_pay_of_yesterday_is_named_too() -> None:
    for day in (16, 17):
        found = plan(MONTH, twice(), today=date(2027, 1, day))
        assert not found.pay
        assert [day for day, _ in found.late_pay] == [date(2027, 1, 15)]


def test_what_does_not_count_any_more_is_named() -> None:
    late = bill("-1700", 5, "Oak Homes", (10, 11, 12))
    for day, due, given_up in ((15, ["1700"], []), (16, [], ["Oak Homes"])):
        found = plan([*PAID, *late], twice(), today=date(2027, 1, day))
        assert [f"{b.expected.amount:.0f}" for _, b in found.bills] == due
        assert [b.name for _, b in found.given_up] == given_up
    # The next month names what it misses, and the one after has no news of it.
    found = plan([*PAID, *late], twice(), today=date(2027, 2, 2))
    assert [day for day, _ in found.given_up] == [date(2027, 2, 5)]
    assert not plan([*PAID, *late], twice(), today=date(2027, 3, 2)).given_up
    paused = replace(twice(), paused_on=date(2027, 1, 2))
    found = plan(MONTH, paused)
    assert len(found.paused_pay) == 1 and not found.pay


def test_each_time_that_a_bill_did_not_come_is_named_in_its_month() -> None:
    old = bill("-1700", 5, "Oak Homes", (10, 11, 12))
    schedule = Schedule(
        UUID(int=1),
        Rhythm.MONTHLY,
        date(2027, 1, 5),
        False,
        frozenset(row.id for row in old),
    )
    for today, due, given_up in (
        (date(2027, 1, 16), [], [date(2027, 1, 5)]),
        (date(2027, 2, 15), [date(2027, 2, 5)], []),
        (date(2027, 2, 16), [], [date(2027, 2, 5)]),
        # It has stopped, which the next month still names.
        (date(2027, 3, 6), [], [date(2027, 3, 5)]),
        (date(2027, 4, 6), [], []),
    ):
        found = plan(old, today=today, schedules=[schedule])
        assert [day for day, _ in found.bills] == due
        assert [day for day, _ in found.given_up] == given_up


@pytest.mark.parametrize("day", [10, 20])
def test_a_bill_that_posted_as_no_spending_is_not_due(day: int) -> None:
    old = bill("-1700", 5, "Oak Homes", (10, 11, 12))
    paid = row("2027-01-05", "-1700", Category.TRANSFER, "Oak Homes")
    found = plan([*old, paid], today=date(2027, 1, day))
    assert not found.bills and not found.given_up


def test_a_bill_stays_due_while_its_payment_waits_for_an_answer() -> None:
    old = bill("-1700", 5, "Oak Homes", (10, 11, 12))
    paid = row("2027-01-05", "-1700", None, "Oak Homes")
    back = row("2027-01-07", "1700", None, "Deposit", SAVINGS)
    for day in (10, 16, 31):
        found = plan([*old, paid, back], today=date(2027, 1, day))
        assert found.to_review and found.spent == usd("0")
        assert [b.name for _, b in found.bills] == ["Oak Homes"]
        assert not found.given_up
    # Once it is no transfer, it is spent and not due.
    decision = TransferDecision(TransferPair(paid.id, back.id), accepted=False)
    found = plan([*old, paid, back], decisions=[decision])
    assert found.spent == usd("1700") and not found.bills


def test_a_bill_of_a_closed_account_is_named_at_once() -> None:
    closed = datetime(2027, 1, 5, tzinfo=UTC)
    accounts = [
        replace(a, archived_at=closed) if a.id == RENT[0].account_id else a
        for a in OWNED
    ]
    for day in (6, 31):
        found = plan(RENT, accounts=accounts, today=date(2027, 1, day))
        assert not found.bills
        assert [(day, b.name) for day, b in found.given_up] == [
            (date(2027, 1, 20), "Oak Homes")
        ]
        assert found.given_up[0][1].closed
    found = plan(RENT, accounts=accounts, today=date(2027, 3, 1))
    assert not found.given_up


def test_a_payment_of_last_month_is_not_taken_off_again() -> None:
    old = bill("-1700", 1, "Oak Homes", (10, 11, 12))
    paid = row("2026-12-30", "-1700", None, "Oak Homes")
    back = row("2027-01-02", "1700", None, "Deposit", SAVINGS)
    for day in (3, 12):
        found = plan([*old, paid, back], today=date(2027, 1, day))
        assert not found.bills and not found.given_up


def test_a_late_bill_stays_due_while_its_payment_is_pending() -> None:
    old = bill("-1700", 5, "Oak Homes", (10, 11, 12))
    charge = row("2027-01-15", "-1700", None, "Oak Homes", pending=True)
    found = plan([*old, charge], today=date(2027, 1, 16))
    assert [b.name for _, b in found.bills] == ["Oak Homes"]
    # It is in the plan already, so it is not also named as left out.
    assert not found.pending and not found.given_up
    unclear = row("2027-01-15", "-1700", None, "Oak Homes")
    back = row("2027-01-15", "1700", None, "Transfer", SAVINGS)
    found = plan([*old, unclear, back], today=date(2027, 1, 16))
    assert [b.name for _, b in found.bills] == ["Oak Homes"]
    # Only the deposit is.
    assert found.to_review == 1


def lesson(day: str, category: Category | None = Category.OTHER) -> Transaction:
    return row(day, "-50", category, "Oak Piano School", CHECKING)


LESSONS = [lesson(f"2026-12-{day:02}") for day in (7, 14, 21, 28)]


def test_each_day_of_a_weekly_bill_that_stopped_is_named() -> None:
    found = plan(LESSONS, today=date(2027, 1, 20))
    assert not found.bills
    assert [day.day for day, _ in found.given_up] == [4, 11, 18, 25]


@pytest.mark.parametrize("scheduled", [False, True])
@pytest.mark.parametrize("review", [False, True])
@pytest.mark.parametrize(
    ("posted", "waiting"),
    [
        ((), (4,)),
        ((), (10,)),
        ((), (11,)),
        ((), (11, 18)),
        ((11,), (4,)),
        ((4,), (11,)),
    ],
)
def test_nothing_changes_when_a_payment_posts_or_is_answered(
    posted: tuple[int, ...], waiting: tuple[int, ...], review: bool, scheduled: bool
) -> None:
    here = [*LESSONS, *(lesson(f"2027-01-{day:02}") for day in posted)]
    later = [
        lesson(f"2027-01-{day:02}", None if review else Category.OTHER)
        for day in waiting
    ]
    backs = [
        row(f"2027-01-{day + 1:02}", "50", None, "Deposit", SAVINGS)
        for day in (waiting if review else ())
    ]
    schedules = [
        Schedule(
            UUID(int=1),
            Rhythm.WEEKLY,
            date(2027, 1, 4),
            False,
            frozenset(each.id for each in LESSONS),
        )
    ]
    answers = [
        TransferDecision(TransferPair(each.id, back.id), accepted=False)
        for each in later
        for back in backs
    ]
    for day in range(max(*waiting, *posted, 1) + 1, 32):
        today = date(2027, 1, day)

        def on(
            rows: Iterable[Transaction],
            decisions: Iterable[TransferDecision] = (),
            today: date = today,
        ) -> MonthlyPlan:
            return plan(
                [*here, *rows, *backs],
                today=today,
                decisions=decisions,
                schedules=schedules if scheduled else (),
            )

        before = on(later if review else [replace(r, pending=True) for r in later])
        after = on(later, answers)
        assert before.spent.amount < after.spent.amount
        assert before.spent + before.due == after.spent + after.due, today
        assert [d for d, _ in before.given_up] == [d for d, _ in after.given_up]


@pytest.mark.parametrize("linked", [False, True])
def test_a_pending_payment_to_a_card_that_counts_is_pending_spending(
    linked: bool,
) -> None:
    def paid(day: str, pending: bool = False) -> Transaction:
        return replace(
            row(
                day,
                "-200",
                Category.CARD_PAYMENT,
                "Store Card",
                CHECKING,
                pending=pending,
            ),
            card="store card",
            card_counts=True,
        )

    old = [paid("2026-11-05"), paid("2026-12-05")]
    charge = paid("2027-01-05", pending=True)
    # A payment that arrived on a linked card shows that this is the one.
    arrived = [row("2026-12-05", "200", Category.CARD_PAYMENT, "Payment", CARD)]
    schedule = Schedule(
        UUID(int=1),
        Rhythm.MONTHLY,
        date(2027, 1, 5),
        False,
        frozenset(each.id for each in old),
    )
    rows = [*old, charge, *(arrived if linked else ())]
    found = plan(rows, today=date(2027, 1, 16), schedules=[schedule])
    assert [day.day for day, _ in found.bills] == ([] if linked else [5])
    # Without the bill it is only named.
    assert not found.pending
    other = [old[1], charge, *(arrived if linked else ())]
    found = plan(other, today=date(2027, 1, 16))
    assert found.pending == (() if linked else (charge,))


def test_each_payday_that_passed_is_named() -> None:
    old = [pay(f"2026-12-{day}", "500") for day in (11, 18, 25)] + [
        pay("2027-01-01", "500")
    ]
    weekly = confirmed(old, "2027-01-08", PayRhythm.WEEKLY)
    found = plan(old, weekly, today=date(2027, 1, 16))
    assert [day.day for day, _ in found.late_pay] == [8, 15]
    assert [day.day for day, _ in found.pay] == [22, 29]


@pytest.mark.parametrize("day", [12, 13, 15, 16])
def test_a_bill_that_came_very_late_is_only_spent(day: int) -> None:
    old = bill("-1700", 5, "Oak Homes", (10, 11, 12))
    paid = row("2027-01-12", "-1700", Category.HOUSING, "Oak Homes")
    found = plan([*old, paid], today=date(2027, 1, day))
    assert found.spent == usd("1700")
    assert not found.bills and not found.given_up


def test_a_bill_that_came_very_late_last_month_is_not_due_again() -> None:
    old = bill("-1700", 24, "Oak Homes", (9, 10, 11))
    paid = row("2026-12-30", "-1700", Category.HOUSING, "Oak Homes")
    # A refund from someone else is not of this one.
    back = row("2026-12-31", "1700", merchant="Air North")
    # Only this month's is left, and named once the bill seems to have stopped.
    for day in (2, 5):
        found = plan([*old, paid, back], today=date(2027, 1, day))
        due, given_up = found.bills, found.given_up
        assert [each for each, _ in (*due, *given_up)] == [date(2027, 1, 24)]
        assert len(due) == (1 if day == 2 else 0)


@pytest.mark.parametrize(
    ("posted", "amount", "category"),
    [
        ("2027-01-11", "-1700", Category.HOUSING),
        ("2027-01-16", "-1700", Category.HOUSING),
        ("2027-01-12", "-1750", Category.HOUSING),
        ("2027-01-05", "-1700", Category.TRANSFER),
    ],
)
def test_the_next_bill_is_named_after_one_that_was_not_found(
    posted: str, amount: str, category: Category
) -> None:
    old = bill("-1700", 5, "Oak Homes", (10, 11, 12))
    paid = row(posted, amount, category, "Oak Homes")
    found = plan([*old, paid], today=date(2027, 2, 2))
    assert not found.bills
    assert [day for day, _ in found.given_up] == [date(2027, 2, 5)]


def test_a_payment_that_came_back_leaves_the_bill_due() -> None:
    old = bill("-1700", 5, "Oak Homes", (10, 11, 12))
    paid = row("2027-01-07", "-1700", Category.HOUSING, "Oak Homes")
    back = row("2027-01-08", "1700", Category.HOUSING, "Oak Homes")
    found = plan([*old, paid, back], today=date(2027, 1, 9))
    assert found.spent == usd("0") and found.due == usd("1700")


@pytest.mark.parametrize(("bought", "day"), [(12, 21), (12, 25), (27, 28)])
def test_another_purchase_there_leaves_the_bill_due(bought: int, day: int) -> None:
    old = bill("-100", 20, "Tall Tower Mobile", (10, 11, 12))
    cable = row(f"2027-01-{bought}", "-90", Category.SHOPPING, "Tall Tower Mobile")
    found = plan([*old, cable], today=date(2027, 1, day))
    assert found.spent == usd("90") and found.due == usd("100")


def test_a_side_charge_is_not_the_late_bill() -> None:
    power = [
        row(f"2026-{month}-05", amount, Category.UTILITIES, "City Power")
        for month, amount in ((10, "-100"), (11, "-112"), (12, "-95"))
    ]
    power.append(row("2026-12-07", "-60", Category.UTILITIES, "City Power"))
    for posted in (7, 12):
        side = row(f"2027-01-{posted:02}", "-60", Category.UTILITIES, "City Power")
        found = plan([*power, side], today=date(2027, 1, 13))
        assert found.spent == usd("60")
        assert [day.day for day, _ in found.bills] == [5]


def test_a_charge_that_never_posts_is_forgotten() -> None:
    old = bill("-1700", 5, "Oak Homes", (9, 10, 11))
    stuck = row("2026-12-05", "-1700", Category.HOUSING, "Oak Homes", pending=True)
    found = plan([*old, stuck], today=date(2027, 1, 4))
    assert [day.day for day, _ in found.bills] == [5, 5] and not found.given_up
    found = plan([*old, stuck], today=date(2027, 1, 5))
    assert not found.bills and [day.day for day, _ in found.given_up] == [5]
    # The same goes for one that is no bill.
    other = row("2026-12-05", "-80", Category.SHOPPING, "Cedar Shoes", pending=True)
    for today, pending in ((date(2027, 1, 4), 1), (date(2027, 1, 5), 0)):
        assert len(plan([other], today=today).pending) == pending
    assert not plan([*old, stuck], today=date(2027, 2, 10)).bills


def test_a_charge_that_never_posts_pays_no_bill() -> None:
    old = bill("-1700", 1, "Oak Homes", (10, 11, 12))
    stuck = row("2026-12-28", "-1700", Category.HOUSING, "Oak Homes", pending=True)
    assert plan([*old, stuck], today=date(2027, 1, 27)).due == usd("1700")
    found = plan([*old, stuck], today=date(2027, 1, 28))
    assert not found.bills
    assert [day for day, _ in found.given_up] == [date(2027, 1, 1)]


@pytest.mark.parametrize("months", [(12,), (10, 11, 12)])
def test_a_bill_whose_first_payments_wait_stays_due(months: tuple[int, ...]) -> None:
    old = bill("-1700", 12, "Oak Homes", months)
    old[-1] = replace(old[-1], provider_category=None)
    back = row("2026-12-13", "1700", None, "Deposit", SAVINGS)
    schedule = Schedule(
        UUID(int=1), Rhythm.MONTHLY, date(2027, 1, 12), False, frozenset({old[-1].id})
    )
    schedules = [schedule] if len(months) == 1 else []
    found = plan([*old, back], today=date(2027, 1, 10), schedules=schedules)
    assert [day for day, _ in found.bills] == [date(2027, 1, 12)]
    assert [each.name for each in found.covered] == ["Oak Homes"]


def test_transfers_that_wait_are_no_bill() -> None:
    saved = [row(f"2026-{m}-12", "-300", None, "Oak Bank") for m in (10, 11, 12)]
    backs = [row(f"2026-{m}-13", "300", None, "Deposit", SAVINGS) for m in (10, 11, 12)]
    found = plan([*saved, *backs], today=date(2027, 1, 10))
    assert not found.bills and not found.covered
