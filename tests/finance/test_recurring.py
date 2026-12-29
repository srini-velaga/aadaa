"""Payments that come back every week, month or year. See ADR 0044."""

from collections.abc import Collection, Iterable, Mapping
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from time import perf_counter
from uuid import UUID

import pytest
from financial_core.ledger import Category, Transaction
from financial_core.recurring import (
    RecurringPayment,
    due_payments,
    recurring_payments,
)
from financial_core.rhythms import Rhythm
from test_breakdown import ACCOUNTS, CARD, CHECKING, OWNER, SAVINGS, row

NOW = date(2026, 11, 21)
FUN = Category.ENTERTAINMENT


def found(
    rows: Iterable[Transaction],
    today: date = NOW,
    *,
    heard: Mapping[UUID, date] | None = None,
    dropped: Collection[UUID] = (),
) -> list[RecurringPayment]:
    # An ordinary purchase shows that both accounts are up to date.
    fresh = [
        row(f"{today}", "-1", Category.OTHER, None, account)
        for account in (CARD, CHECKING)
    ]
    return recurring_payments(
        OWNER, ACCOUNTS, [*rows, *fresh], (), today, heard=heard or {}, dropped=dropped
    )


def names(rows: Iterable[Transaction], today: date = NOW) -> list[str | None]:
    return [payment.name for payment in found(rows, today)]


def pays(
    *days: str,
    amount: str = "15.99",
    merchant: str = "Streamly",
    category: Category | None = FUN,
    account: UUID = CARD,
) -> list[Transaction]:
    return [row(day, f"-{amount}", category, merchant, account) for day in days]


def priced(
    months: Iterable[int], *amounts: str, merchant: str = "Streamly", day: int = 10
) -> list[Transaction]:
    return [
        row(f"2026-{month:02}-{day:02}", f"-{amount}", FUN, merchant)
        for month, amount in zip(months, amounts, strict=True)
    ]


def test_three_equal_payments_a_month_apart_are_recurring() -> None:
    rows = pays("2026-09-10", "2026-10-10", "2026-11-10")
    (payment,) = found(rows)
    assert payment.id == rows[0].id
    assert (payment.name, payment.category) == ("Streamly", FUN)
    assert payment.rhythm == Rhythm.MONTHLY
    assert [p.id for p in payment.payments] == [r.id for r in rows]
    assert str(payment.amount.amount) == "15.99"
    assert (payment.before, payment.varies) == (None, False)
    assert payment.next_on == date(2026, 12, 10)
    assert not payment.stopped and not payment.dropped
    assert str(payment.a_month.amount) == "15.99"
    assert str(payment.a_year.amount) == "191.88"
    assert found(rows[1:]) == []


@pytest.mark.parametrize(
    ("days", "rhythm", "next_on", "a_month", "a_year"),
    [
        (
            ("2026-11-03", "2026-11-10", "2026-11-17"),
            Rhythm.WEEKLY,
            date(2026, 11, 24),
            "43.33",
            "520.00",
        ),
        (
            ("2026-10-23", "2026-11-06", "2026-11-20"),
            Rhythm.EVERY_TWO_WEEKS,
            date(2026, 12, 4),
            "21.67",
            "260.00",
        ),
        (
            ("2026-04-15", "2026-07-15", "2026-10-15"),
            Rhythm.QUARTERLY,
            date(2027, 1, 15),
            "3.33",
            "40.00",
        ),
        (
            ("2025-10-02", "2026-04-02", "2026-10-02"),
            Rhythm.TWICE_A_YEAR,
            date(2027, 4, 2),
            "1.67",
            "20.00",
        ),
        (
            ("2025-01-14", "2026-01-14"),
            Rhythm.YEARLY,
            date(2027, 1, 14),
            "0.83",
            "10.00",
        ),
    ],
)
def test_other_rhythms(
    days: tuple[str, ...], rhythm: Rhythm, next_on: date, a_month: str, a_year: str
) -> None:
    (payment,) = found(pays(*days, amount="10.00"))
    assert (payment.rhythm, payment.next_on) == (rhythm, next_on)
    assert str(payment.a_month.amount) == a_month
    assert str(payment.a_year.amount) == a_year


def test_one_yearly_payment_is_not_enough() -> None:
    assert found(pays("2026-01-14")) == []
    # Neither are two that are half a year or a quarter apart.
    assert found(pays("2026-01-14", "2026-07-14")) == []
    assert found(pays("2026-04-14", "2026-07-14")) == []


def test_irregular_dates_are_allowed_for() -> None:
    # Weekends and holidays move it, and short months end earlier.
    rows = pays("2026-07-31", "2026-09-02", "2026-09-30", "2026-11-02")
    (payment,) = found(rows)
    assert payment.next_on == date(2026, 11, 30)
    # A single late one does not move the next.
    rows = pays("2026-08-01", "2026-09-01", "2026-10-01", "2026-11-04")
    assert found(rows)[0].next_on == date(2026, 12, 1)
    assert found(pays("2026-08-01", "2026-09-13", "2026-10-06", "2026-11-19")) == []


@pytest.mark.parametrize(
    ("days", "rhythm"),
    [
        (("2026-11-04", "2026-11-13", "2026-11-20"), Rhythm.WEEKLY),
        (("2026-10-20", "2026-11-06", "2026-11-20"), Rhythm.EVERY_TWO_WEEKS),
        (("2026-08-05", "2026-09-10", "2026-10-10"), Rhythm.MONTHLY),
        (("2026-04-05", "2026-07-15", "2026-10-15"), Rhythm.QUARTERLY),
        (("2025-10-05", "2026-04-15", "2026-10-15"), Rhythm.TWICE_A_YEAR),
        (("2025-10-05", "2026-10-15"), Rhythm.YEARLY),
    ],
)
def test_how_far_a_payment_can_be_from_its_day(
    days: tuple[str, ...], rhythm: Rhythm
) -> None:
    (payment,) = found(pays(*days))
    assert payment.rhythm == rhythm
    # A day further away is too far.
    first = date.fromisoformat(days[0]) - timedelta(days=1)
    assert found(pays(f"{first}", *days[1:])) == []


def test_one_missed_payment_is_allowed_for() -> None:
    rows = pays("2026-05-10", "2026-06-10", "2026-07-10", "2026-09-10", "2026-10-10")
    (payment,) = found([*rows, *pays("2026-11-10")])
    assert len(payment.payments) == 6
    # Every second month is no monthly payment.
    assert found(pays("2026-05-10", "2026-07-10", "2026-09-10", "2026-11-10")) == []


def test_skipping_now_and_then_does_not_end_it() -> None:
    # April and September are missing. It was paid yesterday, so it has not stopped.
    days = [f"2026-{month:02}-03" for month in (1, 2, 3, 5, 6, 7, 8, 10)]
    (payment,) = found(pays(*days), date(2026, 10, 4))
    assert len(payment.payments) == 8 and payment.next_on == date(2026, 11, 3)
    # Nor is it two quarterly ones.
    days = [f"2026-{month:02}-10" for month in (2, 3, 4, 6, 7, 9, 10)]
    (payment,) = found(pays(*days), date(2026, 10, 16))
    assert payment.rhythm == Rhythm.MONTHLY and len(payment.payments) == 7
    # From July, it is every second month.
    days = [f"2026-{month:02}-10" for month in (1, 2, 3, 4, 5, 7, 9, 11)]
    (payment,) = found(pays(*days), date(2026, 9, 25))
    assert len(payment.payments) == 6 and payment.stopped
    # Until it is monthly again.
    days = [f"2026-{month:02}-10" for month in (1, 2, 3, 4, 6, 8, 10, 11)]
    days += ["2026-12-10", "2027-01-10"]
    (payment,) = found(pays(*days), date(2027, 1, 20))
    assert len(payment.payments) == 5


def test_two_subscriptions_at_one_merchant_stay_apart() -> None:
    small = pays("2026-09-05", "2026-10-05", "2026-11-05", amount="9.99")
    large = pays("2026-09-07", "2026-10-07", "2026-11-07", amount="12.99")
    rows = [row for pair in zip(small, large, strict=True) for row in pair]
    assert [(p.id, str(p.amount.amount)) for p in found(rows)] == [
        (large[0].id, "12.99"),
        (small[0].id, "9.99"),
    ]
    # Also when they cost the same, on the same day.
    twins = pays(*(f"2026-{month}-05" for month in ("09", "10", "11") for _ in "ab"))
    assert [len(p.payments) for p in found(twins)] == [3, 3]


def test_one_that_ends_does_not_go_on_in_the_other() -> None:
    ended = priced(range(3, 10), *["9.99"] * 7, day=5)
    other = priced(range(3, 12), *["12.99"] * 9, day=7)
    going, stopped = found([*ended, *other])
    assert len(going.payments) == 9 and going.next_on == date(2026, 12, 7)
    assert len(stopped.payments) == 7 and stopped.stopped


def test_a_new_price_keeps_it_one_payment() -> None:
    rows = priced((7, 8, 9, 10, 11), "14.99", "14.99", "14.99", "14.99", "17.99")
    (payment,) = found(rows)
    assert len(payment.payments) == 5 and not payment.varies
    assert payment.before is not None
    assert str(payment.before.amount) == "14.99"
    assert str(payment.amount.amount) == str(payment.expected.amount) == "17.99"
    # Later it is no longer new.
    (payment,) = found([*rows, *priced((12,), "17.99")], date(2026, 12, 21))
    assert payment.before is None and len(payment.payments) == 6
    # It can get cheaper too.
    (payment,) = found(priced((8, 9, 10, 11), "17.99", "17.99", "17.99", "14.99"))
    assert payment.before is not None and str(payment.before.amount) == "17.99"
    # More than double is another payment.
    (payment,) = found(priced((8, 9, 10, 11), "5", "5", "5", "11"))
    assert len(payment.payments) == 3


def test_a_price_that_changes_each_time_is_no_subscription() -> None:
    assert found(priced((7, 8, 9, 10, 11), "12", "17", "13", "19", "14")) == []


def test_a_new_price_has_to_last() -> None:
    # It was paid once before it changed again, so this is not one payment.
    rows = priced((7, 8, 9, 10, 11), "10", "10", "10", "12", "14.50")
    assert [len(p.payments) for p in found(rows)] == [4]
    rows = priced(range(6, 12), "10", "10", "10", "12", "12", "14.50")
    assert [len(p.payments) for p in found(rows)] == [6]


def test_what_is_similar() -> None:
    assert len(found(priced((9, 10, 11), "10.00", "11.00", "10.00"))) == 1
    assert found(priced((9, 10, 11), "10.00", "11.01", "10.00")) == []


def test_a_bill_can_vary() -> None:
    rows = [
        row(f"2026-{month:02}-09", f"-{amount}", Category.UTILITIES, "Power", CHECKING)
        for month, amount in zip(
            range(5, 12),
            ("96.40", "91.15", "78.30", "62.85", "58.10", "74.95", "98.60"),
            strict=True,
        )
    ]
    (payment,) = found(rows)
    assert payment.varies and payment.before is None
    assert str(payment.amount.amount) == "98.60"
    # The middle of the last six: 58.10, 62.85, 74.95, 78.30, 91.15 and 98.60.
    assert str(payment.expected.amount) == "76.63"
    assert str(payment.a_year.amount) == "919.56"
    # The owner's own category does not hide that it is a bill.
    own = [
        replace(r, user_category=Category.OTHER, user_own_category=UUID(int=9))
        for r in rows
    ]
    (payment,) = found(own)
    assert payment.category == UUID(int=9) and payment.varies
    # Also when only our own label said what it is, as for a loan in an uploaded file.
    loan = [
        replace(r, provider_category=None, automatic_category=Category.LOAN_PAYMENTS)
        for r in own
    ]
    (payment,) = found(loan)
    assert payment.category == UUID(int=9) and payment.varies


def test_a_price_in_another_currency_moves_a_little() -> None:
    (payment,) = found(priced((8, 9, 10, 11), "10.87", "10.91", "10.79", "10.95"))
    assert payment.varies and payment.before is None
    assert str(payment.expected.amount) == "10.95"


@pytest.mark.parametrize(
    "rows",
    [
        # Every week, for another amount each time.
        [
            row(f"2026-{month:02}-{day:02}", f"-{amount}", merchant="Corner shop")
            for month in range(6, 12)
            for day, amount in ((3, 68 + month), (10, 54 - month), (17, 81 - month))
        ],
        # Once a month, for nearly the same.
        [
            row(f"2026-{month:02}-13", f"-{amount}", Category.DINING, "Cafe Luna")
            for month, amount in zip(range(7, 12), (31, 32, 30, 33, 31), strict=True)
        ],
        # The same coffee on most days.
        [
            row(f"2026-{month:02}-{day:02}", "-4.50", Category.DINING, "Cafe Luna")
            for month in range(8, 12)
            for day in range(1, 21)
            if date(2026, month, day).weekday() < 5
        ],
        # Twice a week.
        [
            row(f"2026-{month:02}-{day:02}", "-4.50", Category.DINING, "Cafe Luna")
            for month in range(8, 11)
            for day in (3, 6, 10, 13, 17, 20, 24, 27)
        ],
        # The same amount every three months, between many others.
        [
            row(f"2026-{month:02}-{day:02}", f"-{amount}", Category.TRANSPORT, "Fuel")
            for month in range(1, 12)
            for day, amount in ((8, 30 + month % 3), (22, 40 + month % 3))
        ],
    ],
    ids=["groceries", "dining", "daily", "twice a week", "fuel"],
)
def test_shopping_that_only_looks_regular_is_not(rows: list[Transaction]) -> None:
    assert found(rows) == []


def test_a_subscription_at_a_shop_needs_four() -> None:
    bought = [
        row(f"2026-{month:02}-{day:02}", f"-{day}.{month:02}", Category.SHOPPING, "Bay")
        for month in range(1, 12)
        for day in range(1, 21, 2)
    ]
    days = [f"2026-{month:02}-14" for month in range(8, 12)]
    club = pays(*days, amount="14.99", merchant="Bay", category=Category.SHOPPING)
    (payment,) = found([*bought, *club])
    assert [p.id for p in payment.payments] == [r.id for r in club]
    assert found([*bought, *club[1:]]) == []
    # A purchase that happens to come on its day is not its new price.
    chance = row("2026-11-14", "-19.90", Category.SHOPPING, "Bay")
    early = replace(club[0], id=UUID(int=10**9), posted_on=date(2026, 7, 14))
    (payment,) = found([*bought, early, *club[:3], chance])
    assert str(payment.amount.amount) == "14.99"
    # What is bought more than once a month at one price is no subscription.
    days = [f"2026-{month:02}-{day}" for month in range(6, 12) for day in ("06", "20")]
    twice = pays(*days, amount="8.49", merchant="Bay", category=Category.SHOPPING)
    assert found([*bought, *twice]) == []


def test_a_payment_that_stopped() -> None:
    rows = pays("2026-06-10", "2026-07-10", "2026-08-10")
    # Banks can be late, so it takes ten days.
    (payment,) = found(rows, date(2026, 9, 20))
    assert payment.next_on == date(2026, 9, 10) and not payment.stopped
    (payment,) = found(rows, date(2026, 9, 21))
    assert payment.stopped and payment.next_on is None
    # It is not worth a line for ever.
    assert len(found(rows, date(2026, 12, 9))) == 1
    assert found(rows, date(2026, 12, 10)) == []
    # It went on, but on another day.
    moved = pays("2026-08-25", "2026-09-25", "2026-10-25")
    (payment,) = found([*rows, *moved], date(2026, 10, 27))
    assert payment.next_on == date(2026, 11, 25)


def test_an_account_without_news_does_not_say_that_it_stopped() -> None:
    rows = pays("2026-07-10", "2026-08-10", "2026-09-10", account=SAVINGS)
    # The file ends in September. By November the next one is the one in December.
    (payment,) = found(rows, date(2026, 11, 9))
    assert payment.next_on == date(2026, 11, 10) and not payment.stopped
    # The one in October is over, whether it was paid or not.
    due = [day for day, _ in due_payments([payment], date.min, date(2027, 1, 1))]
    assert due == [date(2026, 11, 10), date(2026, 12, 10)]
    assert found(rows, date(2026, 11, 12)) == []
    # The bank was asked yesterday, and has nothing newer.
    (payment,) = found(rows, date(2026, 11, 9), heard={SAVINGS: date(2026, 11, 8)})
    assert payment.stopped
    # What the bank said counts, not a newer row.
    card = pays("2026-08-10", "2026-09-10", "2026-10-10")
    (payment,) = found(card, heard={CARD: date(2026, 11, 12)})
    assert not payment.stopped
    # The account is closed.
    closed = [
        replace(a, archived_at=datetime(2026, 9, 12, tzinfo=UTC)) for a in ACCOUNTS
    ]
    (payment,) = recurring_payments(OWNER, closed, rows, (), date(2026, 9, 20))
    assert payment.stopped


def test_it_can_move_to_another_card() -> None:
    rows = [
        *pays("2026-08-10", "2026-09-10"),
        *pays("2026-10-10", "2026-11-10", account=CHECKING),
    ]
    assert [len(p.payments) for p in found(rows)] == [4]


def test_a_typed_in_account_that_goes_on_at_the_bank() -> None:
    accounts = [
        replace(a, continued_by=CHECKING) if a.id == SAVINGS else a for a in ACCOUNTS
    ]
    rows = [
        *pays("2026-08-10", "2026-09-10", account=SAVINGS),
        *pays("2026-10-10", account=CHECKING),
    ]
    today = date(2026, 11, 21)
    (payment,) = recurring_payments(
        OWNER, accounts, rows, (), today, heard={CHECKING: today}
    )
    # Each row keeps its own account, as in the breakdown.
    assert [p.account_id for p in payment.payments] == [SAVINGS, SAVINGS, CHECKING]
    # The bank was asked about it, also while the newest row is an older one.
    assert payment.stopped
    (payment,) = recurring_payments(
        OWNER,
        accounts,
        pays("2026-07-10", "2026-08-10", "2026-09-10", account=SAVINGS),
        (),
        today,
        heard={CHECKING: today},
    )
    assert payment.stopped
    # Without a bank, the newest row of either counts.
    rows = pays("2026-07-10", "2026-08-10", "2026-09-10", account=SAVINGS)
    fresh = row("2026-11-20", "-1", Category.OTHER, None, SAVINGS)
    (payment,) = recurring_payments(OWNER, accounts, [*rows, fresh], (), today)
    assert payment.stopped


def test_rows_after_the_last_day_do_not_count() -> None:
    rows = pays("2026-09-10", "2026-10-10", "2026-11-10")
    assert recurring_payments(OWNER, ACCOUNTS, rows, (), date(2026, 11, 9)) == []
    # Where it is already tomorrow for the bank, they do.
    day = date(2026, 11, 10)
    assert recurring_payments(
        OWNER, ACCOUNTS, rows, (), date(2026, 11, 9), last_day=day
    )


def test_a_fare_is_no_monthly_payment() -> None:
    # One bus ride costs the same every time, on most days, whatever its category.
    days = [f"{NOW - timedelta(days=ago)}" for ago in range(0, 200, 3)]
    for category in (FUN, None):
        assert found(pays(*days, amount="2.90", category=category)) == []


def test_money_back_is_no_payment() -> None:
    rows = pays("2026-08-10", "2026-09-10", "2026-10-10", "2026-11-10")
    part = row("2026-11-12", "5.00", FUN, "Streamly")
    assert found([*rows, part])[0].next_on == date(2026, 12, 10)
    # The last one was taken back in full, so it does not count as paid.
    back = row("2026-11-12", "15.99", FUN, "Streamly")
    (payment,) = found([*rows, back], date(2026, 11, 20))
    assert len(payment.payments) == 3
    assert found([*rows, back])[0].stopped
    # Also on the same day, in whatever order the two are listed.
    first = row("2026-11-10", "15.99", FUN, "Streamly")
    again = pays("2026-11-10")
    assert len(found([*rows[:3], first, *again], date(2026, 11, 20))[0].payments) == 3
    # Money back a month later undoes nothing older.
    for day, left in (("2026-11-09", 3), ("2026-11-10", 4)):
        rows = pays("2026-07-10", "2026-08-10", "2026-09-10", "2026-10-10")
        back = row(day, "15.99", FUN, "Streamly")
        assert [len(p.payments) for p in found([*rows, back])] == [left]
    refunds = [row(f"2026-{m:02}-10", "20", FUN, "Streamly") for m in (9, 10, 11)]
    assert found(refunds) == []


def test_only_spending_counts() -> None:
    days = ("2026-09-10", "2026-10-10", "2026-11-10")
    for category in (
        Category.TRANSFER,
        Category.CARD_PAYMENT,
        Category.INCOME,
        # Nothing says whom a check or cash went to.
        Category.CASH_AND_CHECKS,
    ):
        assert found(pays(*days, category=category)) == []
    rows = pays(*days)
    assert found([rows[0], replace(rows[1], left_out=True), rows[2]]) == []
    assert found([*rows[:2], replace(rows[2], pending=True)]) == []
    card = [
        replace(r, card="synth store card", card_counts=True)
        for r in pays(*days, category=Category.CARD_PAYMENT, account=CHECKING)
    ]
    assert found(card) == []
    # Without a category, it is spending all the same. Without a name it is not known.
    assert names(pays(*days, category=None)) == ["Streamly"]
    assert found([replace(r, merchant=None) for r in rows]) == []
    # A reference number does not make it another merchant.
    numbered = [replace(r, merchant=f"Streamly {i}4821") for i, r in enumerate(rows)]
    assert names(numbered) == ["Streamly 24821"]


def test_dropping_one() -> None:
    small = pays("2026-09-05", "2026-10-05", "2026-11-05", amount="9.99")
    large = pays("2026-09-07", "2026-10-07", "2026-11-07", amount="30")
    # Any of its payments will do, so that it stays dropped as it goes on.
    payments = found([*small, *large], dropped={small[1].id})
    assert [p.dropped for p in payments] == [False, True]
    assert due_payments(payments, NOW, date(2027, 1, 1)) == [
        (date(2026, 12, 7), payments[0])
    ]


def weeks(*numbers: int, amount: str = "59.94") -> list[Transaction]:
    first = date(2026, 9, 1)
    days = [f"{first + timedelta(weeks=number - 1)}" for number in numbers]
    return pays(*days, amount=amount, merchant="Meal kit", category=Category.GROCERIES)


def test_a_dropped_one_stays_dropped_when_it_skips() -> None:
    rows = weeks(1, 2, 3, 5, 6, 8, 9, 10)
    (payment,) = found(rows, date(2026, 11, 4), dropped={rows[0].id})
    assert payment.dropped and len(payment.payments) == 8
    # A holiday of three weeks makes it a new series, but it is still the same habit.
    rows = weeks(1, 2, 3, 7, 8, 9)
    payments = found(rows, date(2026, 10, 28), dropped={rows[0].id})
    assert [p.payments[0].id for p in payments] == [rows[3].id]
    assert payments[0].dropped_by == {rows[0].id}
    # Without a choice, there is none.
    assert not found(rows, date(2026, 10, 28))[0].dropped


def test_a_dropped_bill_stays_dropped_after_a_break() -> None:
    rows = [
        row(f"2026-{month:02}-09", f"-{amount}", Category.UTILITIES, "Water")
        for month, amount in ((3, 40), (4, 44), (5, 60), (8, 85), (9, 70), (10, 66))
    ]
    payments = found(rows, date(2026, 10, 20), dropped={rows[0].id})
    assert {p.id: p.dropped for p in payments}[rows[3].id]


def test_a_dropped_one_that_begins_again_after_months_is_new() -> None:
    # It was due on September 22, and is listed for 90 days after that.
    first = weeks(1, 2, 3)
    for start, dropped in (("2026-12-21", True), ("2026-12-22", False)):
        day = date.fromisoformat(start)
        days = [f"{day + timedelta(weeks=n)}" for n in range(3)]
        again = pays(
            *days, amount="59.94", merchant="Meal kit", category=Category.GROCERIES
        )
        payments = found(
            [*first, *again], day + timedelta(weeks=2, days=1), dropped={first[0].id}
        )
        by_id = {p.id: p.dropped for p in payments}
        assert by_id[again[0].id] is dropped


def test_a_dropped_one_stays_dropped_at_a_newer_price() -> None:
    # Two new prices in a row make two series of it.
    rows = priced(range(4, 12), *["10"] * 3, "12", *["14.50"] * 4)
    payments = found(rows, dropped={rows[0].id})
    assert payments and all(p.dropped for p in payments)
    # Another subscription that begins later, for more, is not it.
    other = priced((8, 9, 10), "19", "19", "19", day=25)
    small = priced((5, 6, 7), "10", "10", "10", day=5)
    payments = found([*small, *other], dropped={small[0].id})
    payments = [p for p in payments if not p.stopped]
    assert [(str(p.amount.amount), p.dropped) for p in payments] == [("19", False)]


def test_leaving_out_a_payment_does_not_undo_the_choice() -> None:
    rows = pays(*(f"2026-{month:02}-10" for month in range(5, 12)))
    other = pays("2026-08-21", "2026-09-21", "2026-10-21", amount="9.99")
    for index in (0, 3):
        # The choice is on a row that no longer counts.
        gone = [replace(r, left_out=n == index) for n, r in enumerate(rows)]
        payments = found([*gone, *other], dropped={rows[index].id})
        assert {str(p.amount.amount): p.dropped for p in payments} == {
            "15.99": True,
            "9.99": False,
        }


def test_a_choice_stays_with_its_own_payment() -> None:
    # Two that cost nearly the same. Without its first row, the choice stays.
    rows = pays(*(f"2026-{month:02}-05" for month in range(5, 12)), amount="14.99")
    near = pays(*(f"2026-{month:02}-07" for month in range(5, 12)))
    gone = [replace(rows[0], left_out=True), *rows[1:], *near]
    payments = found(gone, dropped={rows[0].id})
    assert {str(p.amount.amount): p.dropped for p in payments} == {
        "14.99": True,
        "15.99": False,
    }
    # Two at one price, on other days of the month.
    twin = pays(*(f"2026-{month:02}-17" for month in range(5, 12)), amount="14.99")
    payments = found([*gone[:7], *twin], dropped={rows[0].id})
    assert {p.id: p.dropped for p in payments} == {rows[1].id: True, twin[0].id: False}
    # When all of it is left out, the choice does not move to the other one.
    gone = [replace(r, left_out=True) for r in rows]
    for other in (near, twin):
        (payment,) = found([*gone, *other], dropped={rows[0].id})
        assert not payment.dropped


@pytest.mark.parametrize(
    "days",
    [
        # Twice a year apart, which looks yearly.
        ("2025-05-20", "2026-05-20"),
        # Every three months, and the next one is due on November 20.
        ("2026-02-20", "2026-05-20", "2026-08-20"),
    ],
)
def test_a_choice_does_not_cover_another_subscription(days: tuple[str, ...]) -> None:
    old = pays(*days, amount="9.99", merchant="App store")
    new = pays(
        *(f"2026-{month:02}-04" for month in (9, 10, 11)),
        amount="9.99",
        merchant="App store",
    )
    payments = found([*old, *new], dropped={old[0].id})
    assert {p.rhythm: p.dropped for p in payments} == {
        payments[0].rhythm: False,
        payments[1].rhythm: True,
    }
    assert payments[0].id == new[0].id and payments[0].rhythm == Rhythm.MONTHLY


def test_a_yearly_one_that_begins_again_much_later_is_new() -> None:
    old = pays("2022-03-10", "2023-03-10", amount="80")
    # It was due on March 10 of 2024.
    for start, dropped in (("2024-06-08", True), ("2024-06-09", False)):
        day = date.fromisoformat(start)
        again = pays(f"{day}", f"{Rhythm.YEARLY.after(day)}", amount="80")
        payments = found([*old, *again], day + timedelta(days=370), dropped={old[0].id})
        assert {p.id: p.dropped for p in payments}[again[0].id] is dropped


def test_a_later_part_can_be_dropped_by_two_choices() -> None:
    rows = weeks(1, 2, 3, 7, 8, 9)
    choices = {rows[0].id, rows[3].id}
    (payment,) = found(rows, date(2026, 10, 28), dropped=choices)
    # Taking it back has to remove both.
    assert payment.dropped_by == choices


def test_one_choice_drops_one_of_two_equal_ones() -> None:
    days = [f"2026-{month:02}-{day}" for month in (9, 10, 11) for day in ("05", "17")]
    rows = pays(*days)
    payments = found(rows, dropped={rows[0].id})
    assert {p.id: p.dropped for p in payments} == {rows[0].id: True, rows[1].id: False}


def test_many_series_at_one_merchant_are_found_quickly() -> None:
    # An uploaded file can have 5,000 rows. This took two minutes once.
    rows = [
        row(f"{NOW - timedelta(days=30 * ago + n % 28)}", f"-{100 + n}", None, "Bay")
        for n in range(1250)
        for ago in range(4)
    ]
    start = perf_counter()
    assert len(found(rows)) > 1000
    assert perf_counter() - start < 10


def test_what_is_due_between_two_days() -> None:
    weekly = pays("2026-11-03", "2026-11-10", "2026-11-17", merchant="Cleaner")
    yearly = pays("2025-01-14", "2026-01-14", merchant="Club")
    monthly = pays("2026-08-31", "2026-09-30", "2026-10-31", merchant="Rent")
    stopped = pays("2026-07-01", "2026-08-01", "2026-09-01", merchant="Gone")
    payments = found([*weekly, *yearly, *monthly, *stopped])

    def due(start: str, end: str) -> list[str]:
        days = date.fromisoformat(start), date.fromisoformat(end)
        return [f"{day} {p.name}" for day, p in due_payments(payments, *days)]

    assert due("2026-12-01", "2027-01-01") == [
        "2026-12-01 Cleaner",
        "2026-12-08 Cleaner",
        "2026-12-15 Cleaner",
        "2026-12-22 Cleaner",
        "2026-12-29 Cleaner",
        "2026-12-31 Rent",
    ]
    assert "2027-01-14 Club" in due("2027-01-01", "2027-02-01")
    assert due("2026-11-21", "2026-12-01") == ["2026-11-24 Cleaner", "2026-11-30 Rent"]


def test_the_most_expensive_comes_first() -> None:
    rows = [
        *pays("2026-09-10", "2026-10-10", "2026-11-10", merchant="Small", amount="5"),
        *pays("2025-01-14", "2026-01-14", merchant="Club", amount="120"),
        *pays("2026-09-01", "2026-10-01", "2026-11-01", merchant="Rent", amount="900"),
    ]
    assert names(rows) == ["Rent", "Club", "Small"]
    assert found([]) == []


def power(
    days: Iterable[str],
    merchants: Iterable[str] = ("Synthetic Power",) * 3,
    amounts: Iterable[str] = ("70", "95", "82"),
    category: Category | None = Category.UTILITIES,
) -> list[Transaction]:
    return [
        row(day, f"-{amount}", category, merchant, CHECKING)
        for day, merchant, amount in zip(days, merchants, amounts, strict=True)
    ]


THREE_MONTHS = ("2026-09-09", "2026-10-09", "2026-11-09")


def test_a_utility_bill_that_varies_is_listed_and_due_next_month() -> None:
    (payment,) = found(power(THREE_MONTHS))
    assert (payment.rhythm, payment.next_on) == (Rhythm.MONTHLY, date(2026, 12, 9))
    assert str(payment.expected.amount) == "82.00"
    due = due_payments([payment], date(2026, 12, 1), date(2027, 1, 1))
    assert [day for day, _ in due] == [date(2026, 12, 9)]
    # Reference numbers in the description do not make it another payee.
    words = ("POWER CO 004411", "POWER CO 004512", "POWER CO 004699")
    assert len(found(power(THREE_MONTHS, words))) == 1


@pytest.mark.parametrize(
    "rows",
    [
        # The day moves by more than five days.
        power(("2026-09-05", "2026-10-12", "2026-11-08")),
        # A word that changes each month makes another payee.
        power(THREE_MONTHS, ("Power SEP", "Power OCT", "Power NOV")),
        # No three in a row, with a month missing.
        power(("2026-08-09", "2026-10-09", "2026-11-09")),
        # More than double the bill before.
        power(THREE_MONTHS, amounts=("40", "95", "82")),
        # Without a category, only similar amounts are one payment.
        power(THREE_MONTHS, category=None),
    ],
    ids=["dates", "description", "gap", "amount", "category"],
)
def test_why_a_utility_bill_can_be_left_out(rows: list[Transaction]) -> None:
    assert found(rows) == []


def test_a_yearly_payment_is_listed_without_being_due_next_month() -> None:
    (payment,) = found(pays("2025-03-10", "2026-03-10", amount="120"))
    assert str(payment.a_month.amount) == "10.00"
    assert due_payments([payment], date(2026, 12, 1), date(2027, 1, 1)) == []
