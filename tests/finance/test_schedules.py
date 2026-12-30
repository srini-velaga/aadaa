"""Bills whose schedule the owner set. See ADR 0048."""

from collections.abc import Collection, Iterable
from dataclasses import replace
from datetime import UTC, date, datetime
from itertools import count
from uuid import UUID

import pytest
from financial_core.ledger import Category, Transaction
from financial_core.recurring import RecurringPayment, due_payments, recurring_payments
from financial_core.rhythms import Rhythm
from financial_core.schedules import (
    Schedule,
    candidates,
    change_rhythm,
    follow,
    suggestion,
)
from test_breakdown import CARD, CHECKING, OWNER, row, usd
from test_looking_ahead import OWNED, ahead, parts, shops

TODAY = date(2026, 11, 21)
POWER = Category.UTILITIES
ids = count(9001)


def bill(day: str, amount: str, merchant: str | None = "City Power") -> Transaction:
    return row(day, f"-{amount}", POWER, merchant, CHECKING)


def scheduled(
    chosen: Iterable[Transaction],
    due_on: str = "2026-12-12",
    rhythm: Rhythm = Rhythm.MONTHLY,
    *,
    varies: bool = True,
    amount: str | None = None,
    refused: Iterable[Transaction] = (),
    stopped_on: date | None = None,
) -> Schedule:
    return Schedule(
        id=UUID(int=next(ids)),
        rhythm=rhythm,
        due_on=date.fromisoformat(due_on),
        varies=varies,
        chosen=frozenset(r.id for r in chosen),
        refused=frozenset(r.id for r in refused),
        amount=usd(amount) if amount else None,
        stopped_on=stopped_on,
    )


def found(
    rows: Iterable[Transaction],
    *schedules: Schedule,
    today: date = TODAY,
    dropped: Collection[UUID] = (),
) -> list[RecurringPayment]:
    # An ordinary purchase shows that both accounts are up to date.
    fresh = [
        row(f"{today}", "-1", Category.OTHER, None, account)
        for account in (CARD, CHECKING)
    ]
    return recurring_payments(
        OWNER,
        OWNED,
        [*rows, *fresh],
        (),
        today,
        schedules=schedules,
        dropped=dropped,
    )


def days(payment: RecurringPayment) -> list[str]:
    return [f"{paid.posted_on}" for paid in payment.payments]


# The first case of RKI-222.
CHANGING = [
    bill("2026-09-08", "120", "CITY POWER SEP 88123"),
    bill("2026-10-19", "160", "CTY PWR E-BILL 5512"),
    bill("2026-11-12", "140", "City Power November"),
]


def test_a_bill_with_changing_descriptions_gets_one_next_estimate() -> None:
    assert found(CHANGING) == []
    schedule = scheduled(CHANGING)
    (payment,) = found(CHANGING, schedule)
    assert payment.id == schedule.id
    assert payment.varies and payment.expected == usd("140.00")
    assert payment.next_on == date(2026, 12, 12)
    assert days(payment) == ["2026-09-08", "2026-10-19", "2026-11-12"]
    due = due_payments([payment], date(2026, 12, 1), date(2027, 1, 1))
    assert [(f"{day}", p.expected) for day, p in due] == [("2026-12-12", usd("140.00"))]


def test_the_next_one_joins_when_the_descriptions_share_nothing() -> None:
    schedule = scheduled(CHANGING)
    for merchant in ("CITY POWER DEC 90021", "CTY PWR E-BILL 5513"):
        rows = [*CHANGING, bill("2026-12-14", "150", merchant)]
        (payment,) = found(rows, schedule, today=date(2026, 12, 20))
        assert payment.payments == tuple(rows)
    rows = [*CHANGING, bill("2026-12-14", "150", "City Water")]
    (payment,) = found(rows, schedule, today=date(2026, 12, 20))
    assert payment.payments == tuple(CHANGING)


def test_the_estimate_counts_the_bill_exactly_once() -> None:
    paid = row("2026-08-01", "900", Category.INCOME, "Employer", CHECKING)
    rows = [paid, *shops("100", "100", "100"), *CHANGING]
    before = ahead(rows)
    assert parts(before) == ("220.00", "0", "220.00")
    after = ahead(rows, schedules=[scheduled(CHANGING)])
    # The other part is a usual month without the bill.
    assert parts(after) == ("240.00", "140.00", "100.00")


def test_later_payments_join_and_detection_finds_nothing_more() -> None:
    rows = [bill(f"2026-{month:02}-12", "50") for month in range(5, 12)]
    (automatic,) = found(rows)
    assert automatic.schedule is None
    # Three were picked. The others fit, also the older ones.
    (payment,) = found(rows, scheduled(rows[2:5]))
    assert payment.payments == automatic.payments
    assert payment.next_on == automatic.next_on
    # The next one takes the place of the one that was expected.
    rows.append(bill("2026-12-15", "71", "CITY POWER DEC 1"))
    (payment,) = found(rows, scheduled(rows[2:5]), today=date(2026, 12, 20))
    assert payment.payments[-1] == rows[-1]
    assert payment.next_on == date(2027, 1, 12)


def test_other_subscriptions_of_the_payee_stay_apart() -> None:
    ten = [bill(f"2026-{m:02}-05", "10", "Cloudbox") for m in (8, 9, 10, 11)]
    fifteen = [bill(f"2026-{m:02}-08", "15", "Cloudbox") for m in (8, 9, 10, 11)]
    schedule = scheduled(ten[:2], "2026-12-05", varies=False)
    mine, other = sorted(
        found([*ten, *fifteen], schedule), key=lambda p: p.a_year.amount
    )
    assert mine.payments == tuple(ten) and mine.id == schedule.id
    assert other.payments == tuple(fifteen) and other.schedule is None
    # Without the one of this month, the other subscription does not stand for it.
    mine, other = sorted(
        found([*ten[:3], *fifteen], schedule), key=lambda p: p.a_year.amount
    )
    assert mine.payments == tuple(ten[:3])
    assert other.payments == tuple(fifteen)


def test_one_that_does_not_belong_can_be_refused() -> None:
    rows = [bill(f"2026-{m:02}-12", "50") for m in (8, 9, 10, 11)]
    (payment,) = found(rows, scheduled(rows[2:], refused=[rows[1]]))
    assert days(payment) == ["2026-08-12", "2026-10-12", "2026-11-12"]


def test_two_that_fit_give_the_closest_amount() -> None:
    rows = [
        bill("2026-09-12", "100"),
        bill("2026-10-10", "180"),
        bill("2026-10-15", "110"),
        bill("2026-11-12", "120"),
    ]
    (payment,) = found(rows, scheduled([rows[0], rows[3]]))
    assert payment.payments == (rows[0], rows[2], rows[3])


def test_a_payment_belongs_to_one_schedule_only() -> None:
    rows = [bill(f"2026-{m:02}-12", "50") for m in (8, 9, 10, 11)]
    schedules = scheduled(rows[:1]), scheduled(rows[3:])
    payments = found(rows, *schedules)
    held = [paid.id for payment in payments for paid in payment.payments]
    assert sorted(held) == sorted(r.id for r in rows)


@pytest.mark.parametrize(
    ("due_on", "expected"),
    [
        # The 31st is the last day of a shorter month, and then the 31st again.
        ("2027-01-31", ["2027-01-31", "2027-02-28", "2027-03-31", "2027-04-30"]),
        ("2027-02-28", ["2027-02-28", "2027-03-31", "2027-04-30", "2027-05-31"]),
        ("2027-01-30", ["2027-01-30", "2027-02-28", "2027-03-30", "2027-04-30"]),
    ],
)
def test_the_end_of_a_month(due_on: str, expected: list[str]) -> None:
    rows = [bill("2026-10-31", "50"), bill("2026-11-30", "50")]
    (payment,) = found(rows, scheduled(rows, due_on))
    due = payment.due(date(2027, 1, 1), date(2027, 6, 1))
    assert [f"{day}" for day in due][:4] == expected


@pytest.mark.parametrize(
    ("rhythm", "due_on", "then"),
    [
        (Rhythm.WEEKLY, "2026-11-24", "2026-12-01"),
        (Rhythm.EVERY_TWO_WEEKS, "2026-11-24", "2026-12-08"),
        (Rhythm.QUARTERLY, "2027-02-12", "2027-05-12"),
        (Rhythm.TWICE_A_YEAR, "2027-05-12", "2027-11-12"),
        (Rhythm.YEARLY, "2027-11-12", "2028-11-12"),
    ],
)
def test_one_payment_is_enough_at_any_rhythm(
    rhythm: Rhythm, due_on: str, then: str
) -> None:
    rows = [bill("2026-11-12", "600")]
    assert found(rows) == []
    (payment,) = found(rows, scheduled(rows, due_on, rhythm, varies=False))
    due = payment.due(TODAY, date(2030, 1, 1))
    assert [f"{next(due)}", f"{next(due)}"] == [due_on, then]
    assert payment.expected == usd("600") and payment.before is None


def test_a_typed_amount_counts_until_the_next_payment() -> None:
    rows = [bill(f"2026-{m:02}-12", "50") for m in (9, 10, 11)]
    schedule = scheduled(rows, varies=False, amount="55")
    (payment,) = found(rows, schedule)
    assert payment.expected == usd("55")
    rows.append(bill("2026-12-12", "56"))
    (payment,) = found(rows, schedule, today=date(2026, 12, 14))
    assert payment.expected == usd("56")
    # One that varies has the middle of what was paid.
    (payment,) = found(CHANGING[:2], scheduled(CHANGING[:2]))
    assert payment.expected == usd("140.00")


def test_a_late_bill_is_still_expected_and_a_missed_one_goes_on() -> None:
    rows = [bill(f"2026-{m:02}-12", "50") for m in (9, 10, 11)]
    schedule = scheduled(rows)
    (payment,) = found(rows, schedule, today=date(2026, 12, 20))
    assert payment.next_on == date(2026, 12, 12)
    (payment,) = found(rows, schedule, today=date(2026, 12, 30))
    assert payment.next_on == date(2027, 1, 12)
    # After two in a row it is not expected any more.
    (payment,) = found(rows, schedule, today=date(2027, 1, 22))
    assert payment.next_on
    (payment,) = found(rows, schedule, today=date(2027, 1, 24))
    assert payment.stopped and list(payment.due(date.min, date.max)) == []
    # It is expected again when it comes.
    rows.append(bill("2027-02-11", "52"))
    (payment,) = found(rows, schedule, today=date(2027, 2, 13))
    assert payment.next_on == date(2027, 3, 12)


def test_a_closed_account_has_not_missed_what_is_still_to_come() -> None:
    old = [bill(f"2026-{m:02}-12", "50") for m in (9, 10, 11)]
    schedule = scheduled(old)
    closed = [
        replace(a, archived_at=datetime(2026, 11, 20, tzinfo=UTC))
        if a.id == CHECKING
        else a
        for a in OWNED
    ]

    def listed(today: date, *rows: Transaction) -> RecurringPayment:
        (payment,) = recurring_payments(
            OWNER, closed, [*old, *rows], (), today, schedules=[schedule]
        )
        return payment

    assert listed(TODAY).next_on == date(2026, 12, 12)
    # It goes on with another card, or not at all.
    moved = row("2026-12-12", "-50", POWER, "City Power", CARD)
    assert listed(date(2026, 12, 20), moved).next_on == date(2027, 1, 12)
    assert listed(date(2027, 1, 24)).stopped


def test_the_typed_amount_is_recognized_once_it_is_paid() -> None:
    trial = [bill("2026-11-12", "5")]
    schedule = scheduled(trial, varies=False, amount="15")
    later = [bill(day, "15") for day in ("2026-12-12", "2027-01-12")]
    (payment,) = found([*trial, *later], schedule, today=date(2027, 1, 13))
    assert payment.payments == (*trial, *later)
    assert payment.next_on == date(2027, 2, 12)
    # Then the last price counts again, and the same goes when none was typed.
    jump = bill("2027-02-12", "40")
    (payment,) = found([*trial, *later, jump], schedule, today=date(2027, 2, 13))
    assert jump not in payment.payments
    (payment,) = found([*trial, *later], scheduled(trial, varies=False))
    assert payment.payments == tuple(trial)


def test_the_usual_price_fits_again_after_one_that_was_typed() -> None:
    rows = [bill(f"2026-{m:02}-12", "50") for m in (9, 10, 11)]
    schedule = scheduled(rows, varies=False, amount="180")
    rows += [bill("2026-12-12", "180"), bill("2027-01-12", "52")]
    (payment,) = found(rows, schedule, today=date(2027, 1, 14))
    assert len(payment.payments) == 5 and payment.expected == usd("52")
    # It is the same once all of them are picked, such as after a change.
    picked = scheduled(rows[:4], varies=False)
    (payment,) = found(rows, picked, today=date(2027, 1, 14))
    assert len(payment.payments) == 5 and payment.expected == usd("52")
    # The new price can stay as well.
    rows[-1] = bill("2027-01-12", "185")
    (payment,) = found(rows, schedule, today=date(2027, 1, 14))
    assert len(payment.payments) == 5 and payment.expected == usd("185")
    # Without the usual one for a month, the price that was typed still fits.
    trial = [bill("2026-11-12", "5"), bill("2026-12-12", "20")]
    later = [bill("2027-01-12", "5"), bill("2027-02-12", "20")]
    typed = scheduled(trial[:1], varies=False, amount="20")
    (payment,) = found([*trial, *later], typed, today=date(2027, 2, 14))
    assert payment.payments == (*trial, *later)
    # What is like neither of them is something else.
    rows[-1] = bill("2027-01-12", "9")
    (payment,) = found(rows, schedule, today=date(2027, 1, 14))
    assert len(payment.payments) == 4


def test_the_31st_stays_when_it_is_saved_in_a_short_month() -> None:
    picked = [bill("2026-11-28", "50")]
    joined = [bill(day, "50") for day in ("2026-12-31", "2027-01-31")]
    rows, today = [*picked, *joined], date(2027, 2, 10)
    (before,) = found(rows, scheduled(picked, "2026-12-31"), today=today)
    assert before.next_on == date(2027, 2, 28)
    assert before.schedule and before.schedule.month_day == 31
    # Only the picked payment and the next day are sent back.
    again = replace(before.schedule, due_on=before.next_on)
    (after,) = found(rows, again, today=today)
    ends = [date(2027, 2, 28), date(2027, 3, 31), date(2027, 4, 30)]
    for payment in (before, after):
        assert list(payment.due(date.min, date(2027, 5, 1))) == ends


def test_a_next_day_soon_after_the_last_payment_keeps_the_older_ones() -> None:
    rows = [bill(f"2026-{m}-10", "50") for m in (10, 11, 12)]
    today = date(2026, 12, 12)
    schedule = scheduled(rows[2:], "2026-12-20")
    (payment,) = found(rows, schedule, today=today)
    assert payment.payments == tuple(rows)
    assert payment.next_on == date(2026, 12, 20)
    # Starting it again expects the same day, not the one after it.
    assert follow(schedule, rows, today) == (date(2026, 12, 20), 20)
    assert follow(schedule, rows[:2], today) == (date(2026, 12, 20), 20)
    rows.append(bill("2026-12-21", "50"))
    assert follow(schedule, rows, date(2026, 12, 22)) == (date(2027, 1, 20), 20)
    (payment,) = found(rows, schedule, today=date(2026, 12, 22))
    assert payment.payments == tuple(rows)
    assert payment.next_on == date(2027, 1, 20)


def test_most_payments_tell_the_day_behind_a_short_month() -> None:
    for days, expected in (
        # One was late.
        (("2026-11-28", "2026-12-29", "2027-01-28"), 28),
        (("2026-11-30", "2026-12-31", "2027-01-31"), 31),
        (("2026-11-30", "2026-12-30", "2027-01-30"), 30),
        (("2026-12-30",), 30),
    ):
        rows = [bill(day, "50") for day in days]
        (payment,) = found(rows, scheduled(rows, "2027-02-28"), today=date(2027, 2, 1))
        assert payment.schedule and payment.schedule.month_day == expected


def test_a_check_names_nobody() -> None:
    mine = [bill("2026-10-03", "50", "CHECK 1001")]
    other = bill("2026-11-03", "60", "CHECK 1003")
    schedule = scheduled(mine, "2026-11-03", varies=False)
    (payment,) = found([*mine, other], schedule)
    assert payment.payments == tuple(mine)
    # A short name still names someone.
    gas = [bill(f"2026-{m}-03", "50", "BP") for m in (10, 11)]
    (payment,) = found(gas, scheduled(gas[:1], "2026-11-03"))
    assert payment.payments == tuple(gas)


def test_another_rhythm_counts_from_the_last_payment_and_keeps_the_day() -> None:
    paid, today = [bill("2026-12-10", "600")], date(2026, 12, 14)
    schedule = scheduled(paid, "2027-01-12")
    for rhythm, expected in (
        (Rhythm.YEARLY, (date(2027, 12, 12), 12)),
        (Rhythm.QUARTERLY, (date(2027, 3, 12), 12)),
        (Rhythm.WEEKLY, (date(2026, 12, 17), None)),
    ):
        assert change_rhythm(schedule, rhythm, paid, today) == expected
    # The 1st stays, although the payment came a few days before it.
    schedule = scheduled([bill("2026-10-29", "600")], "2026-12-01")
    late = [bill("2026-11-29", "600")]
    assert change_rhythm(schedule, Rhythm.YEARLY, late, today) == (
        date(2027, 12, 1),
        1,
    )


def test_a_payment_that_arrives_after_a_late_save_is_the_expected_one() -> None:
    rows = [bill("2026-12-12", "50")]
    schedule = scheduled(rows, "2027-01-12", varies=False, amount="55")
    today = date(2027, 1, 14)
    # Saved on the 13th, but posted the day before.
    rows.append(bill("2027-01-12", "58"))
    (payment,) = found(rows, schedule, today=today)
    assert payment.payments == tuple(rows) and payment.expected == usd("58")
    assert payment.next_on == date(2027, 2, 12)
    # The same when its description is new and the owner picks it.
    assert follow(schedule, rows, today) == (date(2027, 2, 12), 12)
    # The typed amount is recognized as well.
    trial = [bill("2026-11-14", "5"), bill("2026-12-14", "150")]
    schedule = scheduled(trial[:1], "2026-12-14", varies=False, amount="150")
    (payment,) = found(trial, schedule, today=date(2026, 12, 16))
    assert payment.payments == tuple(trial)


def test_a_late_payment_never_moves_the_day_that_is_kept() -> None:
    picked = [bill("2026-12-30", "50")]
    kept = replace(scheduled(picked, "2027-02-28"), month_day=28)
    (payment,) = found(picked, kept, today=date(2027, 2, 10))
    due = list(payment.due(date.min, date(2027, 5, 1)))
    assert due == [date(2027, 2, 28), date(2027, 3, 28), date(2027, 4, 28)]


def test_the_owners_day_is_followed_after_new_payments() -> None:
    schedule = scheduled([bill("2026-10-12", "50")], "2026-12-01")
    # The one for December came early, and the one for January late.
    paid = [bill("2026-11-28", "50"), bill("2027-01-05", "50")]
    assert follow(schedule, paid[:1], TODAY) == (date(2027, 1, 1), 1)
    assert follow(schedule, paid, TODAY) == (date(2027, 2, 1), 1)
    # After a long break, the next day is not one that has passed.
    later = date(2027, 8, 20)
    assert follow(schedule, paid, later) == (date(2027, 9, 1), 1)
    yearly = replace(schedule, rhythm=Rhythm.YEARLY)
    assert follow(yearly, paid[:1], TODAY) == (date(2027, 12, 1), 1)
    ends = replace(schedule, due_on=date(2027, 2, 28), month_day=31)
    last = [bill("2027-02-27", "50")]
    assert follow(ends, last, date(2027, 3, 1)) == (date(2027, 3, 31), 31)


def test_an_account_without_news_does_not_end_it() -> None:
    rows = [bill(f"2026-{m:02}-12", "50") for m in (5, 6, 7)]
    schedule = scheduled(rows, "2026-08-12")
    (payment,) = recurring_payments(OWNER, OWNED, rows, (), TODAY, schedules=[schedule])
    assert payment.next_on == date(2026, 11, 12)


def test_a_stopped_one_keeps_its_history() -> None:
    rows = [bill(f"2026-{m:02}-12", "50") for m in (9, 10, 11)]
    schedule = scheduled(rows, stopped_on=TODAY)
    (payment,) = found(rows, schedule)
    assert payment.stopped and len(payment.payments) == 3
    # What comes later is not part of it, and is found again when it is regular.
    later = [bill(f"2027-{m:02}-12", "50") for m in (3, 4, 5)]
    again, stopped = sorted(
        found([*rows, *later], schedule, today=date(2027, 5, 20)),
        key=lambda p: p.stopped,
    )
    assert again.payments == tuple(later)
    assert stopped.payments == tuple(rows)


def test_refunds_pending_rows_and_transfers_are_no_payments() -> None:
    rows = [bill(f"2026-{m:02}-12", "50") for m in (9, 10)]
    back = row("2026-10-20", "50", POWER, "City Power", CHECKING)
    pending = row("2026-11-12", "-50", POWER, "City Power", CHECKING, pending=True)
    moved = row("2026-11-12", "-50", Category.TRANSFER, "City Power", CHECKING)
    (payment,) = found([*rows, back, pending, moved], scheduled(rows, "2026-11-12"))
    assert payment.payments == (rows[0],)
    # Nothing is left of one whose only payment does not count.
    left_out = replace(rows[0], left_out=True)
    assert found([left_out], scheduled(rows[:1])) == []
    assert found([], scheduled(rows)) == []


def test_the_owner_drops_one_and_then_sets_its_schedule() -> None:
    rows = [bill(f"2026-{m:02}-12", "50") for m in (8, 9, 10, 11)]
    (payment,) = found(rows, scheduled(rows), dropped=[rows[0].id])
    assert not payment.dropped


def test_what_is_suggested() -> None:
    first = suggestion(CHANGING, TODAY)
    assert (first.rhythm, first.varies) == (Rhythm.MONTHLY, True)
    assert first.due_on == date(2026, 12, 12)
    one = suggestion([bill("2026-10-31", "50")], TODAY)
    assert (one.rhythm, one.due_on, one.varies) == (
        Rhythm.MONTHLY,
        date(2026, 11, 30),
        False,
    )
    ends = [bill(day, "50") for day in ("2026-08-31", "2026-09-30", "2026-10-31")]
    assert suggestion(ends, date(2026, 12, 15)).due_on == date(2026, 12, 31)
    for rhythm in Rhythm:
        pair = [
            bill(f"{rhythm.after(date(2026, 11, 12), -ago)}", "9") for ago in (1, 0)
        ]
        assert suggestion(pair, TODAY).rhythm == rhythm


def test_what_could_belong_to_it() -> None:
    same = bill("2026-08-10", "130", "Cty Power Co")
    other = bill("2026-08-11", "60", "Waterworks")
    shop = row("2026-08-11", "-60", Category.SHOPPING, "Power tools", CHECKING)
    cafe = row("2026-08-11", "-60", Category.DINING, "Cafe", CHECKING)
    refund = row("2026-08-12", "60", POWER, "City Power", CHECKING)
    old = bill("2024-08-10", "130")
    rows = [*CHANGING, same, other, shop, cafe, refund, old]
    listed = candidates(CHANGING[2:], rows, {CHANGING[0].id}, TODAY)
    assert [r.id for r in listed] == [r.id for r in (CHANGING[1], shop, other, same)]
