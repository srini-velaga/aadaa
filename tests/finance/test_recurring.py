"""Payments that come back every week, month or year. See ADR 0044."""

from collections.abc import Collection, Iterable, Mapping
from dataclasses import replace
from datetime import UTC, date, datetime
from uuid import UUID

import pytest
from financial_core.ledger import Category, Transaction
from financial_core.recurring import (
    RecurringPayment,
    Rhythm,
    due_payments,
    recurring_payments,
)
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


def test_one_missed_payment_is_allowed_for() -> None:
    rows = pays("2026-05-10", "2026-06-10", "2026-07-10", "2026-09-10", "2026-10-10")
    (payment,) = found([*rows, *pays("2026-11-10")])
    assert len(payment.payments) == 6
    # Every second month is no monthly payment.
    assert found(pays("2026-05-10", "2026-07-10", "2026-09-10", "2026-11-10")) == []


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
    assert found(rows, date(2026, 11, 12)) == []
    # The bank was asked yesterday, and has nothing newer.
    (payment,) = found(rows, date(2026, 11, 9), heard={SAVINGS: date(2026, 11, 8)})
    assert payment.stopped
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
