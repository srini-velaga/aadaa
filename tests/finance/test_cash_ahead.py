"""The next 30 days of cash in one account. See ADR 0056."""

from collections.abc import Iterable, Mapping
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from itertools import count
from typing import Any
from uuid import UUID

import pytest
from financial_core.accounts import Account, AccountType
from financial_core.cash_ahead import (
    AccountAhead,
    CashAhead,
    EventKind,
    PlannedPayment,
    PlanState,
    Reading,
    Withheld,
    cash_ahead,
)
from financial_core.ledger import Category, Transaction, Unsaved
from financial_core.paydays import Payday, PayRhythm
from financial_core.recurring import recurring_payments
from financial_core.rhythms import Rhythm
from financial_core.schedules import Schedule
from test_breakdown import CARD, CHECKING, OWNER, SAVINGS, row, usd
from test_paydays import TODAY, confirmed, income, pay

ids = count(9001)


def owned(**balances: str | None) -> list[Account]:
    kinds = {
        "checking": (CHECKING, AccountType.CHECKING),
        "savings": (SAVINGS, AccountType.SAVINGS),
        "card": (CARD, AccountType.CREDIT_CARD),
    }
    held: dict[str, str | None] = {"checking": "3200", "savings": "10000", "card": "0"}
    return [
        Account(OWNER, *kinds[name], "USD", None if amount is None else Decimal(amount))
        for name, amount in (held | balances).items()
    ]


def plan(
    amount: str,
    due_on: str,
    to: UUID | None = CARD,
    *,
    start: UUID = CHECKING,
    made_on: date = TODAY,
) -> PlannedPayment:
    day = date.fromisoformat(due_on)
    return PlannedPayment(UUID(int=next(ids)), usd(amount), day, start, to, made_on)


def rent(
    amount: str = "-2200", account: UUID = CHECKING, day: int = 1
) -> list[Transaction]:
    return [
        row(f"2026-{month}-{day:02}", amount, Category.HOUSING, "Oak Homes", account)
        for month in (10, 11, 12)
    ]


def ahead(
    rows: Iterable[Transaction] = (),
    *paydays: Payday,
    planned: Iterable[PlannedPayment] = (),
    accounts: list[Account] | None = None,
    readings: Mapping[UUID, Reading] | None = None,
    read_on: date | None = None,
    today: date = TODAY,
    schedules: Iterable[Schedule] = (),
    gaps: Iterable[Unsaved] = (),
) -> CashAhead:
    rows, accounts = list(rows), accounts or owned()
    fresh = {CHECKING: today, SAVINGS: today, CARD: today}
    bills = recurring_payments(
        OWNER, accounts, rows, (), today, heard=fresh, schedules=list(schedules)
    )
    return cash_ahead(
        accounts,
        rows,
        bills,
        income(rows, *paydays, today=today, accounts=accounts),
        planned,
        readings
        or {a.id: Reading(a.contribution, read_on or today, True) for a in accounts},
        today,
        gaps=gaps,
    )


def of(found: CashAhead, account_id: UUID = CHECKING) -> AccountAhead:
    (account,) = (a for a in found.accounts if a.account_id == account_id)
    return account


def changes(account: AccountAhead) -> list[str]:
    """Each day whose balance differs from the day before."""
    found, before = [], account.today
    for closing in account.closings:
        if closing.balance != before:
            found.append(f"{closing.day:%b %-d} {closing.balance.amount}")
            before = closing.balance
    return found


THREE = [pay(f"2026-{day}", "3500") for day in ("11-24", "12-08", "12-22")]


def test_rent_a_card_payment_and_pay_in_one_account() -> None:
    # The first case of RKI-230. The savings don't help the checking account.
    found = ahead(
        [*THREE, *rent()],
        confirmed(THREE, "2027-01-05"),
        planned=[plan("1400", "2027-01-03")],
    )
    checking = of(found)
    assert checking.today == usd("3200")
    assert changes(checking)[:3] == ["Jan 1 1000", "Jan 3 -400", "Jan 5 3100.00"]
    assert [(e.kind, e.day.day, e.amount) for e in checking.events[:3]] == [
        (EventKind.BILL, 1, usd("-2200")),
        (EventKind.PLANNED, 3, usd("-1400")),
        (EventKind.PAY, 5, usd("3500")),
    ]
    first, lowest = checking.below_zero, checking.lowest
    assert first and lowest and checking.recovers
    assert first.day == lowest.day == date(2027, 1, 3)
    assert lowest.balance == usd("-400")
    assert checking.recovers.day == date(2027, 1, 5)
    assert checking.below_again is None
    later = [plan("1400", "2027-01-03"), plan("3150", "2027-01-08")]
    checking = of(
        ahead([*THREE, *rent()], confirmed(THREE, "2027-01-05"), planned=later)
    )
    assert checking.below_again and checking.below_again.day == date(2027, 1, 8)
    # Today and the 30 days after it.
    assert len(checking.closings) == 31
    assert checking.closings[0].day == TODAY
    assert checking.closings[-1].day == found.until == date(2027, 1, 28)
    assert not of(found, SAVINGS).events and not of(found, SAVINGS).below_zero


def test_a_card_has_no_projection_and_its_bills_stay_with_it() -> None:
    found = ahead(rent(account=CARD), accounts=owned(card="900"))
    assert {a.account_id for a in found.accounts} == {CHECKING, SAVINGS}
    # Nobody guesses a payment from what a card owes.
    assert not of(found).events


def test_what_posted_after_the_balance_is_added() -> None:
    paid = [
        row("2026-12-28", "-50", account=CHECKING),
        row("2026-12-29", "-30", account=CHECKING),
        # Left out of spending, and still gone.
        row("2026-12-29", "-5", account=CHECKING, left_out=True),
        row("2026-12-29", "-7", account=SAVINGS),
    ]
    read_on = date(2026, 12, 28)
    checking = of(ahead(paid, read_on=read_on))
    assert checking.balance == usd("3200")
    assert checking.today == usd("3165")
    assert [r.id for r in checking.since] == [paid[1].id, paid[2].id]


def test_pending_money_out_counts_today_and_money_in_waits() -> None:
    out = row("2026-12-28", "-40", account=CHECKING, pending=True)
    into = row("2026-12-28", "90", Category.INCOME, account=CHECKING, pending=True)
    checking = of(ahead([out, into]))
    assert checking.today == usd("3200")
    assert changes(checking) == ["Dec 29 3160"]
    assert checking.pending_in == (into,)
    # The same bank message again changes nothing, and the posted row takes its place.
    assert of(ahead([into, out])) == checking
    posted = replace(out, pending=False, posted_on=TODAY)
    read_on = date(2026, 12, 28)
    checking = of(ahead([posted], read_on=read_on))
    assert checking.today == usd("3160") and not checking.events


@pytest.mark.parametrize("account", [CHECKING, CARD])
def test_a_pending_bill_counts_once(account: UUID) -> None:
    held = row(
        "2026-12-29", "-2300", Category.HOUSING, "Oak Homes", account, pending=True
    )
    found = of(ahead([*rent(), held]))
    # The next month is still due, after these 30 days.
    if account == CHECKING:
        assert changes(found) == ["Dec 29 900"]
        assert [e.kind for e in found.events] == [EventKind.PENDING]
    else:
        assert not found.events
    # Another charge of the same landlord is something else.
    fee = replace(held, amount=usd("-60"), account_id=CHECKING)
    assert changes(of(ahead([*rent(), fee]))) == ["Dec 29 3140", "Jan 1 940"]


def test_a_late_bill_counts_today_and_late_pay_does_not() -> None:
    today = date(2027, 1, 7)
    found = ahead([*THREE, *rent()], confirmed(THREE, "2027-01-05"), today=today)
    checking = of(found)
    bill = checking.events[0]
    assert (bill.kind, bill.day, bill.due_on.day) == (EventKind.BILL, today, 1)
    assert bill.late
    assert [e.day.day for e in checking.events if e.kind == EventKind.PAY] == [19, 2]
    assert [p.late_on for p in checking.late_pay] == [date(2027, 1, 5)]
    # The day after, it is not called late yet, but it is not counted either.
    after = date(2027, 1, 6)
    checking = of(ahead(THREE, confirmed(THREE, "2027-01-05"), today=after))
    assert [e.day.day for e in checking.events if e.kind == EventKind.PAY] == [19, 2]
    assert [p.late_on for p in checking.late_pay] == [date(2027, 1, 5)]


def test_pay_that_nobody_confirmed_is_named_and_not_counted() -> None:
    checking = of(ahead(THREE))
    assert not checking.events
    assert [p.name for p in checking.unconfirmed] == ["ACME CORP PAYROLL"]
    assert not of(ahead(THREE), SAVINGS).unconfirmed


def test_a_transfer_counts_in_both_accounts() -> None:
    move = plan("500", "2027-01-02", SAVINGS)
    found = ahead(planned=[move])
    assert changes(of(found)) == ["Jan 2 2700"]
    assert changes(of(found, SAVINGS)) == ["Jan 2 10500"]
    (event,) = of(found).events
    assert event.id == move.id and event.other_account == SAVINGS
    assert found.planned == ((move, PlanState.UPCOMING),)


def test_a_planned_payment_that_posts_is_done_once() -> None:
    first, second = plan("500", "2027-01-02"), plan("500", "2027-01-04")
    today = date(2027, 1, 3)
    left = row("2027-01-03", "-500", Category.CARD_PAYMENT, account=CHECKING)
    found = ahead([left], planned=[first, second], today=today)
    # One transaction is one of them, the one with the closest day.
    assert found.done == {first.id}
    assert found.planned == ((second, PlanState.UPCOMING),)
    assert changes(of(found)) == ["Jan 4 2700"]
    # Pending, it is in the account's events as that.
    found = ahead([replace(left, pending=True)], planned=[first], today=today)
    assert found.planned == ((first, PlanState.PENDING),)
    assert [e.kind for e in of(found).events] == [EventKind.PENDING]


@pytest.mark.parametrize(
    ("amount", "day", "account"),
    [
        ("-500.01", "2027-01-02", CHECKING),
        ("500", "2027-01-02", CHECKING),
        ("-500", "2027-01-08", CHECKING),
        ("-500", "2027-01-02", SAVINGS),
        # Before it was planned.
        ("-500", "2026-12-28", CHECKING),
    ],
)
def test_another_payment_is_not_the_planned_one(
    amount: str, day: str, account: UUID
) -> None:
    other = row(day, amount, Category.CARD_PAYMENT, account=account)
    found = ahead([other], planned=[plan("500", "2027-01-02")])
    assert not found.done


def test_one_side_of_a_transfer_can_arrive_first() -> None:
    move = plan("500", "2027-01-02", SAVINGS)
    left = row("2027-01-02", "-500", Category.TRANSFER, account=CHECKING)
    found = ahead([left], planned=[move], today=date(2027, 1, 3))
    # It stays in the list, so that the owner can still remove it.
    assert found.planned == ((move, PlanState.LEFT),)
    assert not of(found).events
    assert [e.day.day for e in of(found, SAVINGS).events] == [3]
    # On its way in, it still counts as planned, and once.
    into = row("2027-01-03", "500", account=SAVINGS, pending=True)
    found = ahead([left, into], planned=[move], today=date(2027, 1, 3))
    assert changes(of(found, SAVINGS)) == ["Jan 3 10500"]


def test_a_planned_payment_that_never_comes_is_asked_about() -> None:
    late = plan("500", "2027-01-02")
    found = ahead(planned=[late], today=date(2027, 1, 7))
    assert found.planned == ((late, PlanState.LATE),)
    assert changes(of(found)) == ["Jan 7 2700"]
    found = ahead(planned=[late], today=date(2027, 1, 8))
    assert found.planned == ((late, PlanState.MISSED),)
    assert not of(found).events


@pytest.mark.parametrize(
    ("as_of", "how", "amount", "reason"),
    [
        ("2026-12-27", {"linked": True}, "5", None),
        ("2026-12-26", {"linked": True}, "5", Withheld.OLD_BALANCE),
        ("2026-12-29", {"linked": True, "stale": True}, "5", Withheld.OLD_BALANCE),
        ("2026-12-22", {"linked": False}, "5", None),
        ("2026-12-21", {"linked": False}, "5", Withheld.OLD_BALANCE),
        ("2026-12-29", {"linked": True}, None, Withheld.UNKNOWN_BALANCE),
        ("2026-12-29", {"linked": True}, "0", None),
    ],
)
def test_only_a_known_and_recent_balance_can_start_it(
    as_of: str, how: dict[str, bool], amount: str | None, reason: Withheld | None
) -> None:
    held = usd(amount) if amount else None
    reading = Reading(held, date.fromisoformat(as_of), **how)
    checking = of(ahead(rent(), readings={CHECKING: reading}))
    assert checking.withheld == reason
    assert (checking.balance, checking.as_of) == (held, reading.as_of)
    if reason:
        assert not checking.closings
        # The rent is still due, whatever is in the account.
        assert [f"{event.day}" for event in checking.events] == ["2027-01-01"]
        assert checking.today is None and checking.lowest is None


def test_accounts_without_a_projection() -> None:
    euros = Account(OWNER, SAVINGS, AccountType.SAVINGS, "EUR", Decimal(5))
    closed = replace(owned()[0], archived_at=datetime(2026, 12, 1, tzinfo=UTC))
    move = plan("5", "2027-01-02", SAVINGS)
    found = ahead(accounts=[closed, euros], planned=[move])
    (savings,) = found.accounts
    assert savings.withheld == Withheld.CURRENCY
    # Nothing leaves a closed account.
    assert found.planned == ((move, PlanState.MISSED),)
    # So nothing arrives from it either.
    closed = replace(owned()[1], archived_at=closed.archived_at)
    move = plan("5", "2027-01-02", CHECKING, start=SAVINGS)
    found = ahead(accounts=[owned()[0], closed], planned=[move])
    assert found.planned == ((move, PlanState.MISSED),)
    assert not of(found).events


def closed(typed: UUID) -> Account:
    """A typed-in account that goes on as the bank's."""
    return Account(
        OWNER,
        typed,
        AccountType.CHECKING,
        "USD",
        None,
        archived_at=datetime(2026, 12, 23, tzinfo=UTC),
        continued_by=CHECKING,
    )


def test_a_typed_in_account_that_goes_on_as_the_banks() -> None:
    typed = UUID(int=150)
    old = closed(typed)
    move = plan("5", "2027-01-02", SAVINGS, start=typed)
    rows = [replace(r, account_id=typed) for r in rent()]
    found = ahead(rows, accounts=[*owned(), old], planned=[move])
    assert changes(of(found)) == ["Jan 1 1000", "Jan 2 995"]
    # It is shown with the account that is open, so that it can be changed.
    [(shown, _)] = found.planned
    assert shown == replace(move, from_account=CHECKING)


def test_it_says_when_transactions_may_be_missing() -> None:
    day_before = TODAY - timedelta(days=1)
    assert not of(ahead()).incomplete
    newer = Reading(usd("5"), TODAY, linked=True, ahead=True)
    assert of(ahead(readings={CHECKING: newer})).incomplete
    for place, missing in (
        ((CHECKING, None), True),
        ((CHECKING, day_before), False),
        ((SAVINGS, None), False),
    ):
        gaps = [Unsaved(frozenset({place}))]
        assert of(ahead(gaps=gaps)).incomplete == missing
    # The rent of the 1st can be in the balance of the 3rd, or not.
    today, paid = date(2027, 1, 3), date(2027, 1, 2)
    gap = Unsaved(frozenset({(CHECKING, paid)}))
    for linked, gaps, missing in (
        (True, [], False),
        (True, [gap], True),
        (False, [], True),
    ):
        read = {CHECKING: Reading(usd("900"), today, linked)}
        found = of(ahead(rent(), readings=read, today=today, gaps=gaps))
        assert found.events[0].late and found.incomplete == missing
        read = {CHECKING: Reading(usd("900"), date(2026, 12, 31), linked)}
        assert not of(ahead(rent(), readings=read, today=date(2026, 12, 31))).incomplete


def test_an_account_that_starts_below_zero() -> None:
    checking = of(ahead(accounts=owned(checking="-20")))
    assert checking.below_zero and checking.below_zero.day == TODAY
    assert checking.recovers is None


def test_weekly_bills_and_pay_cross_the_month() -> None:
    gym = [row(f"2026-12-{day}", "-10", None, "Gym", CHECKING) for day in (14, 21, 28)]
    schedule = Schedule(
        UUID(int=1),
        Rhythm.WEEKLY,
        date(2027, 1, 4),
        False,
        frozenset(r.id for r in gym),
    )
    payday = confirmed(THREE, "2027-01-15", PayRhythm.TWICE_A_MONTH, 15, 31)
    found = of(ahead([*gym, *THREE], payday, schedules=[schedule]))
    assert [e.day.day for e in found.events] == [4, 11, 15, 18, 25]


def test_what_never_arrives_stops_counting_there_too() -> None:
    left = row("2026-12-29", "-500", Category.TRANSFER, "Move", CHECKING)
    move = plan("500", "2026-12-29", SAVINGS, made_on=date(2026, 12, 20))
    for day, still in ((date(2027, 1, 3), True), (date(2027, 1, 4), False)):
        found = ahead([left], planned=[move], today=day)
        assert found.done == (set() if still else {move.id})
        assert bool(of(found, SAVINGS).events) == still


def test_a_planned_bill_that_is_pending_counts_once() -> None:
    charge = replace(rent(day=1)[0], id=UUID(int=99_001), pending=True)
    charge = replace(charge, posted_on=date(2026, 12, 30))
    move = plan("2200", "2027-01-01", None, made_on=date(2026, 12, 29))
    found = ahead([*rent(), charge], planned=[move], today=date(2026, 12, 31))
    assert [e.kind for e in of(found).events] == [EventKind.PENDING]


def test_a_transfer_between_two_that_became_one_only_leaves() -> None:
    typed = UUID(int=150)
    move = plan("500", "2027-01-02", CHECKING, start=typed)
    found = ahead(accounts=[*owned(), closed(typed)], planned=[move])
    assert [e.amount for e in of(found).events] == [usd("-500")]


def test_a_pending_bill_can_have_the_amount_that_was_typed() -> None:
    old = rent()
    schedule = Schedule(
        UUID(int=1),
        Rhythm.MONTHLY,
        date(2027, 1, 1),
        False,
        frozenset(r.id for r in old),
        amount=usd("7000"),
    )
    held = row(
        "2026-12-29", "-7000", Category.HOUSING, "Oak Homes", CHECKING, pending=True
    )
    found = of(ahead([*old, held], schedules=[schedule]))
    assert [e.kind for e in found.events] == [EventKind.PENDING]


def test_a_balance_typed_after_the_transfer_has_it_already() -> None:
    left = row("2026-12-29", "-500", Category.TRANSFER, "Move", CHECKING)
    move = plan("500", "2026-12-29", SAVINGS, made_on=date(2026, 12, 20))
    today = date(2026, 12, 30)
    for day, counts in ((28, True), (29, False), (30, False)):
        read = Reading(usd("1"), date(2026, 12, day), False)
        found = ahead([left], planned=[move], today=today, readings={SAVINGS: read})
        assert bool(of(found, SAVINGS).events) == counts


def test_a_planned_payment_stays_done_when_its_account_goes_on() -> None:
    typed = UUID(int=150)
    paid = row("2026-12-28", "-500", None, "Card", typed)
    move = plan("500", "2026-12-28", start=typed, made_on=date(2026, 12, 20))
    found = ahead([paid], accounts=[*owned(), closed(typed)], planned=[move])
    assert found.done == {move.id}


@pytest.mark.parametrize(
    ("rhythm", "due", "charged"),
    [(Rhythm.WEEKLY, 25, 29), (Rhythm.EVERY_TWO_WEEKS, 22, 29)],
)
def test_a_pending_charge_is_the_late_bill_and_not_the_next(
    rhythm: Rhythm, due: int, charged: int
) -> None:
    step = timedelta(days=7 if rhythm == Rhythm.WEEKLY else 14)
    first = date(2026, 12, due)
    gym = [row(f"{first - step * n}", "-10", None, "Gym", CHECKING) for n in (3, 2, 1)]
    schedule = Schedule(UUID(int=1), rhythm, first, False, frozenset(r.id for r in gym))
    held = row(f"2026-12-{charged}", "-10", None, "Gym", CHECKING, pending=True)
    for rows, late in (([], True), ([held], False)):
        found = of(ahead([*gym, *rows], schedules=[schedule]))
        bills = [e for e in found.events if e.kind == EventKind.BILL]
        assert any(e.late for e in bills) == late
        assert any(e.due_on == first + step for e in bills)


def test_as_many_planned_payments_as_possible_arrive() -> None:
    first, second = plan("500", "2027-01-01"), plan("500", "2027-01-06")
    left = [
        row(f"2027-01-{day}", "-500", None, "Card", CHECKING) for day in ("04", "10")
    ]
    found = ahead(left, planned=[first, second], today=date(2027, 1, 11))
    # The one of the 4th is closer to the second, which can be the other one too.
    assert found.done == {first.id, second.id}


@pytest.mark.parametrize(
    "changes", [{"left_out": True}, {"provider_category": Category.TRANSFER}]
)
def test_a_bill_that_is_no_spending_is_paid_too(changes: dict[str, Any]) -> None:
    paid = row("2027-01-01", "-2200", Category.HOUSING, "Oak Homes", CHECKING)
    found = ahead([*rent(), replace(paid, **changes)], today=date(2027, 1, 3))
    assert not [e for e in of(found).events if e.due_on == paid.posted_on]


@pytest.mark.parametrize(
    ("typed_on", "today", "state"),
    [
        (31, date(2027, 1, 3), PlanState.LATE),
        (31, date(2027, 1, 8), None),
        (2, date(2027, 1, 3), None),
    ],
)
def test_what_arrived_has_left_a_typed_in_account(
    typed_on: int, today: date, state: PlanState | None
) -> None:
    move = plan("500", "2027-01-02", CHECKING, start=SAVINGS)
    into = row("2027-01-02", "500", Category.TRANSFER, "Move", CHECKING)
    day = date(2026, 12, 31) if typed_on == 31 else date(2027, 1, typed_on)
    readings = {SAVINGS: Reading(usd("9500"), day, linked=False)}
    found = ahead([into], planned=[move], today=today, readings=readings)
    # Nobody asks about it, since it did happen.
    assert found.planned == (((move, state),) if state else ())
    if typed_on != 31:
        assert not of(found, SAVINGS).events


def test_a_payment_that_the_owner_refused_is_not_the_bill() -> None:
    old = rent()
    other = replace(
        row("2026-12-24", "-1500", Category.HOUSING, "Oak Homes", CHECKING),
        left_out=True,
    )
    schedule = Schedule(
        UUID(int=1),
        Rhythm.MONTHLY,
        date(2027, 1, 1),
        False,
        frozenset(r.id for r in old),
        refused=frozenset({other.id}),
    )
    found = of(ahead([*old, other], schedules=[schedule]))
    assert [e.kind for e in found.events] == [EventKind.BILL]


def test_nothing_waits_for_a_closed_account_that_the_other_one_has() -> None:
    old = replace(owned()[1], archived_at=datetime(2026, 12, 30, tzinfo=UTC))
    accounts = [*(a for a in owned() if a.id != SAVINGS), old]
    move = plan("500", "2027-01-02", CHECKING, start=SAVINGS)
    into = row("2027-01-01", "500", Category.TRANSFER, "Move", CHECKING)
    today = date(2027, 1, 1)
    assert ahead([into], accounts=accounts, planned=[move], today=today).done


def test_a_bill_that_came_very_late_is_not_expected_again() -> None:
    today = date(2027, 1, 8)
    assert changes(of(ahead(rent(), today=today)))[0] == "Jan 8 1000"
    paid = row("2027-01-07", "-2200", Category.HOUSING, "Oak Homes", CHECKING)
    checking = of(ahead([*rent(), paid], today=today))
    assert not [event for event in checking.events if event.day.month == 1]
