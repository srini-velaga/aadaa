"""What Overview tells the owner without being asked. See ADR 0043."""

from collections.abc import Collection, Iterable
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

import pytest
from financial_core.accounts import Money
from financial_core.alerts import (
    Alert,
    CategoryAlert,
    PaycheckAlert,
    PriceAlert,
    QuarterAlert,
    alerts,
    bank_alert,
    price_alerts,
    quarter_alerts,
)
from financial_core.card_rewards import DatedRate, RewardCategory, RewardUnit
from financial_core.connections import ConnectionState
from financial_core.estimated_rewards import AddedRate, HeldCard
from financial_core.ledger import Category, Transaction
from test_breakdown import ACCOUNTS, CARD, CHECKING, OWNER, SAVINGS, row, usd
from test_estimated_rewards import ROTATING, added, listed
from test_recurring import found, pays, priced

MONTHS = ("2026-05", "2026-06", "2026-07", "2026-08", "2026-09", "2026-10")
NOW = date(2026, 11, 21)


def told(
    rows: Iterable[Transaction], today: date = NOW, last_day: date | None = None
) -> list[Alert]:
    return alerts(OWNER, ACCOUNTS, rows, (), today, last_day=last_day)


def said(rows: Iterable[Transaction], today: date = NOW) -> list[tuple[str, ...]]:
    """The category alerts as kind, category, spent and usual."""
    return [
        (alert.kind, str(alert.category), str(alert.spent.amount), str(alert.usual))
        for alert in told(rows, today)
        if isinstance(alert, CategoryAlert)
    ]


def each_month(
    *amounts: str, day: int = 20, category: Category | None = Category.DINING
) -> list[Transaction]:
    """One purchase in each of the months that end with October."""
    months = MONTHS[-len(amounts) :]
    return [
        row(f"{month}-{day:02}", f"-{amount}", category)
        for month, amount in zip(months, amounts, strict=True)
    ] + [row(f"{month}-02", "-1", Category.OTHER) for month in months]


def test_the_usual_month_is_the_middle_of_the_last_six() -> None:
    # The very expensive May does not change it, and April is too long ago.
    rows = [
        *(row("2026-04-02", "-9000", c) for c in (Category.DINING, Category.OTHER)),
        *each_month("4000", "220", "230", "250", "260", "210"),
        row("2026-11-12", "-300", Category.DINING),
        row("2026-11-19", "-23.40", Category.DINING),
    ]
    (alert,) = [a for a in told(rows) if isinstance(a, CategoryAlert)]
    assert alert.kind == "above_usual" and alert.category == Category.DINING
    assert str(alert.usual.amount) == "240.00"
    assert str(alert.spent.amount) == "323.40"
    assert str(alert.over.amount) == "83.40"
    assert alert.period == "2026-11"
    assert alert.id == "above_usual:dining:2026-11"


def test_half_a_cent_is_rounded() -> None:
    rows = [
        *each_month("100.01", "100.02", "100.02", "100.01"),
        row("2026-11-12", "-200", Category.DINING),
    ]
    assert said(rows)[0][3] == str(row("2026-11-01", "100.02").amount)


@pytest.mark.parametrize(("months", "expected"), [(2, 0), (3, 1)])
def test_it_takes_three_full_months(months: int, expected: int) -> None:
    rows = [
        *each_month(*["200"] * months),
        row("2026-11-12", "-400", Category.DINING),
    ]
    assert len(said(rows)) == expected


def test_a_month_in_which_the_account_began_late_is_not_full() -> None:
    # The first row of the card is on August 20, so August is not known.
    rows = [
        *(row(f"{m}-20", "-200", Category.DINING) for m in MONTHS[-3:]),
        *(row(f"{m}-02", "-1", Category.OTHER, account=CHECKING) for m in MONTHS),
        row("2026-11-12", "-400", Category.DINING),
    ]
    assert said(rows) == []


def test_the_last_six_full_months_can_begin_earlier() -> None:
    # The checking account began late in October, and had dining in it then.
    amounts = ("100", "100", "100", "200", "200", "200")
    rows = [
        *(
            row(f"2026-{month:02}-02", f"-{amount}", Category.DINING)
            for month, amount in zip(range(4, 10), amounts, strict=True)
        ),
        row("2026-10-15", "-900", Category.DINING, account=CHECKING),
        row("2026-11-02", "-400", Category.DINING),
    ]
    (alert,) = [a for a in told(rows) if isinstance(a, CategoryAlert)]
    assert str(alert.usual.amount) == "150.00"


def test_a_label_that_is_new_has_no_usual_month() -> None:
    # What was spent on it before had another category, so nothing is known.
    own = UUID(int=77)
    chosen = [
        replace(
            row(day, "-60", Category.DINING),
            user_category=Category.OTHER,
            user_own_category=own,
        )
        for day in ("2026-11-03", "2026-11-04")
    ]
    before = each_month("300", "300", "300", "300")
    assert said([*before, *chosen]) == []
    unnamed = each_month("300", "300", "300", category=None)
    assert said([*unnamed, row("2026-11-02", "-300", Category.GROCERIES)]) == []
    # With a month that has it, there is something to compare.
    earlier = replace(
        chosen[0], id=UUID(int=78), posted_on=date(2026, 10, 9), amount=usd("-10")
    )
    ((kind, category, spent, _),) = said([*before, earlier, *chosen])
    assert (kind, category, spent) == ("above_usual", str(own), "120")


def test_a_category_that_is_rarely_used_is_told() -> None:
    # The trip of last year shows that the category itself is not new.
    rows = [
        row("2025-11-05", "-1200", Category.TRAVEL),
        row("2025-11-02", "-1", Category.OTHER),
        *each_month("1", "1", "1", "1", "1", "1", category=Category.OTHER),
        row("2026-11-05", "-1500", Category.TRAVEL),
    ]
    assert [(kind, category) for kind, category, *_ in said(rows)] == [
        ("above_usual", "travel")
    ]


def test_a_category_that_is_usually_empty_needs_more_than_ever() -> None:
    # October is not full, because the savings account began late, but it had more.
    rows = [
        *each_month("1", "1", "1", "1", "1", category=Category.OTHER),
        row("2026-10-15", "-400", Category.GROCERIES, account=SAVINGS),
        row("2026-11-03", "-60", Category.GROCERIES),
    ]
    assert said(rows) == []
    assert len(said([*rows, row("2026-11-04", "-341", Category.GROCERIES)])) == 1


def test_a_new_card_only_hides_the_categories_it_was_used_for() -> None:
    rows = [
        *each_month("200", "200", "200"),
        *each_month("90", "90", "90", category=Category.SHOPPING),
        row("2026-11-12", "-400", Category.DINING),
        row("2026-11-12", "-300", Category.SHOPPING, account=SAVINGS),
    ]
    assert [(kind, category) for kind, category, *_ in said(rows)] == [
        ("above_usual", "dining")
    ]


def test_a_month_without_the_category_counts_as_zero() -> None:
    rows = [
        *each_month("1", "1", "1", "1", "1", category=Category.OTHER),
        row("2026-07-03", "-90", Category.HEALTH),
        row("2026-11-12", "-100", Category.HEALTH),
    ]
    assert said(rows) == [
        ("above_usual", "health", "100", str(row("2026-11-01", "0.00").amount))
    ]
    # An ordinary visit is no news, because one of those months had as much.
    assert said([*rows[:-1], row("2026-11-12", "-90", Category.HEALTH)]) == []


@pytest.mark.parametrize(
    ("usual", "now", "expected"),
    [
        ("100", "149.99", 0),
        ("100", "150", 1),
        # A fifth of a large category is more than 50 dollars.
        ("1000", "1199", 0),
        ("1000", "1200", 1),
    ],
)
def test_a_small_difference_is_not_above(usual: str, now: str, expected: int) -> None:
    rows = [
        *each_month(usual, usual, usual, day=20),
        row("2026-11-20", f"-{now}", Category.DINING),
    ]
    assert len(said(rows)) == expected


GROCERIES = [
    row(f"{month}-{day}", "-100", Category.GROCERIES)
    for month in MONTHS
    for day in ("07", "14", "21", "28")
]


def test_reaching_the_usual_month_early_is_said() -> None:
    now = [
        row(f"2026-11-{day}", "-100", Category.GROCERIES) for day in ("05", "10", "15")
    ]
    assert said([*GROCERIES, *now]) == []
    # The last quarter of it usually comes on the 28th.
    rows = [*GROCERIES, *now, row("2026-11-23", "-100", Category.GROCERIES)]
    (alert,) = told(rows, date(2026, 11, 23))
    assert isinstance(alert, CategoryAlert)
    assert alert.kind == "usual_reached" and alert.over.amount == 0
    assert alert.id == "usual_reached:groceries:2026-11"
    # It stays for the rest of the month, and more spending makes it the other one.
    end = date(2026, 11, 30)
    assert [kind for kind, *_ in said(rows, end)] == ["usual_reached"]
    more = [*rows, row("2026-11-24", "-90", Category.GROCERIES)]
    assert [kind for kind, *_ in said(more, end)] == ["above_usual"]
    # A refund can take it back.
    less = [*rows, row("2026-11-24", "10", Category.GROCERIES)]
    assert said(less, end) == []
    # With less than a week left, it is an ordinary month.
    late = [*GROCERIES, *now, row("2026-11-24", "-100", Category.GROCERIES)]
    assert said(late, end) == []


def test_a_refund_counts_for_when_the_usual_month_was_reached() -> None:
    end = date(2026, 11, 30)
    bought = row("2026-11-03", "-400", Category.GROCERIES)
    # It was only reached for good on the 28th.
    for refund_day in ("03", "04"):
        rows = [
            *GROCERIES,
            bought,
            row(f"2026-11-{refund_day}", "390", Category.GROCERIES),
            row("2026-11-28", "-390", Category.GROCERIES),
        ]
        assert said(rows, end) == []


def test_a_small_category_is_not_said_to_be_reached() -> None:
    rows = [
        *(row(f"{m}-{d}", "-20", Category.DINING) for m in MONTHS for d in (10, 25)),
        *(row(f"2026-11-{day}", "-20", Category.DINING) for day in (10, 12)),
    ]
    assert said(rows) == []


def test_bills_that_vary_are_no_news() -> None:
    # Each comes on the 9th. This one is a little higher than the usual one.
    rows = each_month("96", "91", "78", "62", "101", "83", day=9)
    assert said([*rows, row("2026-11-09", "-95", Category.DINING)]) == []


def test_a_bill_that_comes_every_month_is_no_news() -> None:
    rent = each_month("2000", "2000", "2000", "2000", day=1, category=Category.HOUSING)
    bill = row("2026-11-01", "-2000", Category.HOUSING)
    assert said([*rent, bill], date(2026, 11, 2)) == []
    # A slightly higher one is none either, but a much higher one is.
    raised = row("2026-11-01", "-2040", Category.HOUSING)
    assert said([*rent, raised], date(2026, 11, 2)) == []
    much = row("2026-11-01", "-2500", Category.HOUSING)
    assert len(said([*rent, much], date(2026, 11, 2))) == 1


def test_spending_without_a_category_has_no_usual_month() -> None:
    rows = [
        *each_month("10", "10", "10", category=None),
        row("2026-11-12", "-900", None),
    ]
    assert said(rows) == []


def test_only_the_current_month_is_told() -> None:
    rows = [*each_month("100", "100", "100", "900")]
    assert len(said(rows, date(2026, 10, 31))) == 1
    assert said(rows, date(2026, 11, 1)) == []


def test_a_row_from_tomorrow_does_not_end_the_month() -> None:
    # Where it is already December, a bank can report one.
    today, tomorrow = date(2026, 11, 30), date(2026, 12, 1)
    rows = [
        *each_month("400", "400", "400"),
        row("2026-11-12", "-600", Category.DINING),
        row("2026-12-01", "-5", Category.DINING),
    ]
    (alert,) = told(rows, today, tomorrow)
    assert isinstance(alert, CategoryAlert)
    assert (alert.period, str(alert.spent.amount)) == ("2026-11", "600")
    assert told(rows, tomorrow, tomorrow) == []


def test_january_is_compared_with_the_year_before() -> None:
    rows = [
        *each_month("100", "100"),
        row("2026-11-20", "-100", Category.DINING),
        row("2026-12-20", "-100", Category.DINING),
        row("2027-01-04", "-200", Category.DINING),
        pay("2026-12-16"),
        pay("2026-12-31"),
    ]
    found = told(rows, date(2027, 1, 5))
    assert [(a.kind, a.period) for a in found if isinstance(a, CategoryAlert)] == [
        ("above_usual", "2027-01")
    ]
    assert paychecks(rows, date(2027, 1, 5)) == ["2026-12-31 1300 Payroll 8812"]


def test_what_is_above_usual_comes_before_what_was_reached() -> None:
    rows = [
        *GROCERIES,
        *each_month("100", "100", "100"),
        row("2026-11-10", "-440", Category.GROCERIES),
        row("2026-11-12", "-150", Category.DINING),
        pay("2026-11-06"),
        pay("2026-11-20"),
    ]
    assert [alert.id.split(":")[0] for alert in told(rows)] == [
        "above_usual",
        "usual_reached",
        "paycheck",
    ]


def test_the_largest_difference_comes_first() -> None:
    rows = [
        *each_month("100", "100", "100"),
        *each_month("100", "100", "100", category=Category.TRAVEL),
        row("2026-11-12", "-200", Category.DINING),
        row("2026-11-12", "-700", Category.TRAVEL),
    ]
    assert [category for _, category, *_ in said(rows)] == ["travel", "dining"]


def pay(
    day: str,
    amount: str = "1300",
    merchant: str | None = "Payroll 8812",
    category: Category = Category.INCOME,
) -> Transaction:
    return row(day, amount, category, merchant, CHECKING)


def paychecks(rows: Iterable[Transaction], today: date = NOW) -> list[str]:
    return [
        f"{alert.posted_on} {alert.amount.amount} {alert.source}"
        for alert in told(rows, today)
        if isinstance(alert, PaycheckAlert)
    ]


def test_a_paycheck_is_told_for_a_week() -> None:
    rows = [pay("2026-10-30"), pay("2026-11-14", merchant="Payroll 9034")]
    assert paychecks(rows) == ["2026-11-14 1300 Payroll 9034"]
    assert paychecks(rows, date(2026, 11, 22)) == []
    # Also after the month has ended, and before the new one has any transaction.
    assert paychecks([pay("2026-10-16"), pay("2026-10-30")], date(2026, 11, 2)) == [
        "2026-10-30 1300 Payroll 8812"
    ]


def test_only_the_newest_of_a_source_is_told() -> None:
    # The pay is split between two accounts, and the week before had one too.
    rows = [
        pay("2026-11-07"),
        pay("2026-11-14"),
        pay("2026-11-20", "200"),
        pay("2026-11-20", "1100"),
    ]
    assert paychecks(rows) == ["2026-11-20 1100 Payroll 8812"]


def test_the_second_part_of_a_paycheck_is_not_another_one() -> None:
    first = [pay("2026-11-06"), pay("2026-11-19", "1100")]
    ids = [a.id for a in told(first) if isinstance(a, PaycheckAlert)]
    both = told([*first, pay("2026-11-20", "200")])
    assert [a.id for a in both if isinstance(a, PaycheckAlert)] == ids


def test_pay_a_few_days_after_the_last_is_another_one() -> None:
    # A holiday moved the one before to Monday, and this one is a little smaller.
    rows = [pay("2026-11-06"), pay("2026-11-16"), pay("2026-11-20", "1250")]
    assert paychecks(rows) == ["2026-11-20 1250 Payroll 8812"]
    # Two people at one employer, with the same pay on different days.
    rows = [pay(f"2026-11-{day}") for day in ("10", "13", "17", "20")]
    assert paychecks(rows) == ["2026-11-20 1300 Payroll 8812"]


def test_the_second_half_of_a_paycheck_keeps_it_read() -> None:
    before, half = pay("2026-11-06"), pay("2026-11-20", "650")
    ids = {
        alert.id
        for rows in (
            [half],
            [half, replace(half, id=UUID(int=1))],
            [half, pay("2026-11-21", "650")],
            [half, pay("2026-11-21", "800")],
        )
        for alert in told([before, *rows])
    }
    assert len(ids) == 1


def test_a_paycheck_split_over_two_days_is_told_by_its_larger_part() -> None:
    rows = [pay("2026-11-06"), pay("2026-11-19", "780"), pay("2026-11-20", "520")]
    assert paychecks(rows) == ["2026-11-19 780 Payroll 8812"]


def test_a_paycheck_that_was_taken_back_is_not_told() -> None:
    rows = [pay("2026-11-06"), pay("2026-11-19"), pay("2026-11-20", "-1300")]
    assert paychecks(rows) == []
    # The next one is.
    later = [*rows, pay("2026-11-21")]
    assert paychecks(later) == ["2026-11-21 1300 Payroll 8812"]


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("INTEREST-PAID", 0),
        ("Dividend/Interest", 0),
        ("INTRST PYMNT", 0),
        ("VANGUARD BND DIV", 0),
        ("INT EARNED", 0),
        ("SCHWAB QUAL DIV 11/20", 0),
        ("DIV PAYMENT", 0),
        ("VANGUARD DIVIDEND DIRECT DEPOSIT", 0),
        ("PENSION FUND INTEREST", 0),
        ("Int'l Paper Co", 1),
        ("NJ DIV OF PENSIONS", 1),
        ("ACME DIV 12 DIR DEP", 1),
        ("Sweetwater INT Payroll", 1),
        ("Pinterest Inc", 1),
    ],
)
def test_interest_is_told_apart_by_its_name(name: str, expected: int) -> None:
    rows = [pay("2026-11-06", merchant=name), pay("2026-11-20", merchant=name)]
    assert len(paychecks(rows)) == expected


@pytest.mark.parametrize(
    "rows",
    [
        # The first one from this source.
        [pay("2026-11-20")],
        # The earlier part of the same pay is no earlier paycheck.
        [pay("2026-11-18"), pay("2026-11-20")],
        # Too long ago.
        [pay("2026-09-20"), pay("2026-11-20")],
        # Too small.
        [pay("2026-11-06", "99"), pay("2026-11-20", "99")],
        # Nobody's name.
        [pay("2026-11-06", merchant=None), pay("2026-11-20", merchant=None)],
        # Not pay.
        [
            pay("2026-10-20", merchant="INTEREST PAYMENT"),
            pay("2026-11-20", merchant="INTEREST PAYMENT"),
        ],
        [
            pay("2026-11-06", category=Category.RECEIVED_FROM_PEOPLE),
            pay("2026-11-20", category=Category.RECEIVED_FROM_PEOPLE),
        ],
    ],
)
def test_what_is_not_a_paycheck(rows: list[Transaction]) -> None:
    assert paychecks(rows) == []


def test_an_empty_ledger_tells_nothing() -> None:
    assert told([]) == []


@pytest.mark.parametrize("state", list(ConnectionState))
def test_a_bank_is_told_only_when_the_owner_has_to_sign_in(
    state: ConnectionState,
) -> None:
    found = bank_alert(UUID(int=9), "Synthetic Bank", state, None)
    assert (found is not None) == (state == ConnectionState.REAUTH_REQUIRED)


def test_a_bank_that_breaks_again_is_a_new_alert() -> None:
    def told_at(success: datetime | None) -> str:
        found = bank_alert(UUID(int=9), None, ConnectionState.REAUTH_REQUIRED, success)
        assert found
        return found.id

    first, second = (datetime(2026, 11, day, 9, tzinfo=UTC) for day in (3, 4))
    assert len({told_at(None), told_at(first), told_at(second)}) == 3
    assert told_at(first) == told_at(first)


def risen(
    rows: Iterable[Transaction], today: date = NOW, dropped: Collection[UUID] = ()
) -> list[PriceAlert]:
    return price_alerts(found(rows, today, dropped=dropped), today)


def rises(rows: Iterable[Transaction], today: date = NOW) -> list[str]:
    return [f"{a.name} {a.before.amount} {a.amount.amount}" for a in risen(rows, today)]


def test_a_recurring_payment_that_went_up_is_told() -> None:
    rows = priced((8, 9, 10, 11), "15.49", "15.49", "15.49", "17.99")
    (alert,) = risen(rows)
    assert alert == PriceAlert(
        id=f"price_rise:{rows[3].id}",
        payment_id=rows[0].id,
        name="Streamly",
        category=Category.ENTERTAINMENT,
        posted_on=date(2026, 11, 10),
        before=usd("15.49"),
        amount=usd("17.99"),
    )
    assert alert.rise == usd("2.50")
    # The ID is what is stored once it was read. Older history does not bring it back.
    (same,) = risen([*priced((7,), "15.49"), *rows])
    assert same.id == alert.id and same.payment_id != alert.payment_id


def test_a_rise_is_told_once_for_a_month() -> None:
    rows = priced((7, 8, 9, 10, 11), "15", "15", "15", "18", "18")
    assert risen(rows[:3], date(2026, 10, 9)) == []
    (first,) = risen(rows[:4], date(2026, 10, 10))
    assert risen(rows[:4], date(2026, 11, 9)) == [first]
    assert risen(rows, date(2026, 11, 10)) == []
    # A weekly one is told as long, although it was paid at the new price since then.
    weekly = [
        *pays("2026-10-20", "2026-10-27", "2026-11-03", amount="20"),
        *pays("2026-11-10", "2026-11-17", amount="25"),
    ]
    (alert,) = risen(weekly)
    assert alert.id == f"price_rise:{weekly[3].id}"
    assert alert.posted_on == date(2026, 11, 10)


def test_a_second_rise_is_another_alert() -> None:
    rows = priced((5, 6, 7, 8, 9, 10, 11), "10", "10", "10", "12", "12", "12", "15")
    (first,) = risen(rows[:4], date(2026, 8, 20))
    (second,) = risen(rows)
    assert (first.before, first.amount) == (usd("10"), usd("12"))
    assert (second.before, second.amount) == (usd("12"), usd("15"))
    assert first.payment_id == second.payment_id and first.id != second.id


def test_a_bill_that_varies_did_not_go_up() -> None:
    def power(*amounts: str) -> list[Transaction]:
        first = 12 - len(amounts)
        return [
            replace(r, provider_category=Category.UTILITIES)
            for r in priced(range(first, 12), *amounts, merchant="Power")
        ]

    assert rises(power("81", "95", "120", "88", "110")) == []
    # A few equal ones, such as the lowest bill all summer, do not make it steady. With
    # nothing before them, it cannot be known.
    year = ("120", "100", "80", "60", "45", "30", "30", "30", "30", "30", "45")
    assert rises(power(*year)) == []
    assert rises(power(*year[5:])) == ["Power 30 45"]
    # Neither is one that was steady for long, but is not any more.
    recent = ("80", "95", "110", "90", "90", "120")
    assert rises(power(*["80"] * 5, *recent)) == []
    # Neither is one that goes up twice in a row.
    assert rises(power("80", "80", "80", "90", "100")) == []
    # One that cost the same each time is told.
    assert rises(power("80", "80", "80", "80", "90")) == ["Power 80 90"]


def test_the_old_price_has_to_be_known() -> None:
    # The first payment can be for a part of the time.
    weekly = [
        *pays("2026-10-28", amount="8"),
        *pays("2026-11-04", "2026-11-11", "2026-11-18", amount="15"),
    ]
    assert [len(p.payments) for p in found(weekly)] == [4]
    assert rises(weekly) == []
    # A yearly one is known after two, and then once is enough.
    yearly = [
        *pays("2025-11-12", amount="600", merchant="Insurance"),
        *pays("2026-11-12", amount="640", merchant="Insurance"),
    ]
    assert rises(yearly) == ["Insurance 600 640"]


def test_a_cheaper_price_is_no_alert() -> None:
    assert rises(priced((8, 9, 10, 11), "18", "18", "18", "15")) == []
    # Neither is one that went up and came down again.
    weekly = [
        *pays("2026-10-13", "2026-10-20", "2026-10-27", amount="20"),
        *pays("2026-11-03", "2026-11-10", amount="25"),
        *pays("2026-11-17", amount="20"),
    ]
    assert len(found(weekly)) == 1
    assert rises(weekly) == []


@pytest.mark.parametrize(("now", "expected"), [("55.99", 0), ("56", 1)])
def test_less_than_a_dollar_is_no_news(now: str, expected: int) -> None:
    assert len(risen(priced((8, 9, 10, 11), "55", "55", "55", now))) == expected


def test_another_currency_is_not_a_new_price() -> None:
    abroad = [
        replace(r, amount=Money(r.amount.amount, "EUR"))
        for r in priced((5, 6, 7, 8), "15", "15", "15", "15")
    ]
    rows = [*abroad, *priced((9, 10, 11), "18", "18", "18")]
    assert len(found(rows)) == 1
    assert risen(rows) == []
    assert risen([*abroad, *priced((11,), "18")]) == []


def test_a_dropped_or_ended_payment_did_not_go_up() -> None:
    rows = priced((8, 9, 10, 11), "15", "15", "15", "18")
    assert len(risen(rows)) == 1
    assert risen(rows, dropped={rows[0].id}) == []
    weekly = [
        *pays("2026-10-13", "2026-10-20", "2026-10-27", amount="20"),
        *pays("2026-11-03", amount="25"),
    ]
    assert len(risen(weekly, date(2026, 11, 4))) == 1
    assert [p.stopped for p in found(weekly)] == [True]
    assert risen(weekly) == []


def test_the_largest_rise_comes_first() -> None:
    rows = [
        *priced((8, 9, 10, 11), "15", "15", "15", "18", merchant="Streamly"),
        *priced((8, 9, 10, 11), "90", "90", "90", "99", merchant="Gym", day=3),
    ]
    assert rises(rows) == ["Gym 90 99", "Streamly 15 18"]


ROTATES = listed(ROTATING, "5", 1500, "quarter")
DINING, GAS = RewardCategory.DINING, RewardCategory.GAS
OCTOBER, JANUARY = date(2026, 10, 1), date(2027, 1, 1)


def quarters(
    today: date,
    *own: AddedRate,
    rates: Iterable[DatedRate] = (ROTATES, listed(None, "1")),
    card_id: str = "us-harbor",
) -> list[QuarterAlert]:
    held = HeldCard(CARD, tuple(rates), own)
    return quarter_alerts(held, card_id, "Harbor Quarterly", RewardUnit.PERCENT, today)


def starts(
    today: date,
    *own: AddedRate,
    rates: Iterable[DatedRate] = (ROTATES, listed(None, "1")),
) -> list[date]:
    return [alert.starts_on for alert in quarters(today, *own, rates=rates)]


def test_a_new_quarter_is_told_two_weeks_before() -> None:
    fall = added("5", DINING, starts_on=OCTOBER, ends_on=date(2026, 12, 31))
    assert quarters(date(2026, 12, 17), fall) == []
    (alert,) = quarters(date(2026, 12, 18), fall)
    assert alert == QuarterAlert(
        id=alert.id,
        account_id=CARD,
        card="Harbor Quarterly",
        unit=RewardUnit.PERCENT,
        rate=Decimal(5),
        starts_on=JANUARY,
        ends_on=date(2027, 3, 31),
    )
    # It stays the same alert until the quarter ends.
    assert quarters(JANUARY, fall) == [alert]
    assert quarters(date(2027, 3, 31), fall)[-1] == alert
    assert alert not in quarters(date(2027, 4, 1), fall)


@pytest.mark.parametrize(
    ("today", "start", "end"),
    [
        ("2027-01-31", "2027-01-01", "2027-03-31"),
        ("2027-05-31", "2027-04-01", "2027-06-30"),
        ("2028-09-01", "2028-07-01", "2028-09-30"),
        ("2028-12-17", "2028-10-01", "2028-12-31"),
    ],
)
def test_the_quarters_are_those_of_the_calendar(
    today: str, start: str, end: str
) -> None:
    (alert,) = quarters(date.fromisoformat(today))
    assert (f"{alert.starts_on}", f"{alert.ends_on}") == (start, end)


def test_the_next_quarter_comes_before_one_without_a_category() -> None:
    first, second = quarters(date(2026, 12, 27))
    assert (first.starts_on, second.starts_on) == (JANUARY, OCTOBER)
    assert first.id != second.id


@pytest.mark.parametrize(
    ("first", "last", "covers"),
    [
        ("2027-01-01", "2027-03-31", True),
        # Added late, or only for a part of it.
        ("2027-01-20", "2027-03-31", True),
        ("2027-02-01", "2027-02-28", True),
        # Without dates, or with one of them.
        (None, None, True),
        ("2026-10-01", None, True),
        (None, "2027-03-31", True),
        # For the quarter before, also with a last day that is a little too late.
        ("2026-10-01", "2026-12-31", False),
        ("2026-10-01", "2027-01-01", False),
        (None, "2026-12-31", False),
        ("2027-04-01", "2027-06-30", False),
    ],
)
def test_a_category_for_the_quarter_ends_it(
    first: str | None, last: str | None, covers: bool
) -> None:
    own = added(
        "5",
        DINING,
        starts_on=date.fromisoformat(first) if first else None,
        ends_on=date.fromisoformat(last) if last else None,
    )
    assert (JANUARY not in starts(date(2026, 12, 27), own)) == covers


def test_only_a_category_at_the_rotating_rate_counts() -> None:
    # Such as a rate that the list doesn't have. It says nothing about the quarter.
    assert starts(date(2026, 11, 5), added("3", GAS)) == [OCTOBER]
    # The list changed the rate after the category was added.
    changed = (
        listed(ROTATING, "5", ended_on=date(2026, 11, 1)),
        listed(ROTATING, "6", starts_on=date(2026, 11, 1)),
    )
    own = added("5", GAS, starts_on=OCTOBER, ends_on=date(2026, 12, 31))
    assert starts(date(2026, 11, 5), own, rates=changed) == []
    (alert,) = quarters(date(2026, 11, 5), rates=changed)
    assert alert.rate == 6


def test_a_card_that_does_not_rotate_has_no_quarters() -> None:
    today = date(2026, 12, 27)
    chosen = listed("Category of your choice", "5", 500, "quarter")
    assert starts(today, rates=(listed("Dining", "3"), chosen, listed(None, "1"))) == []
    # Neither has one that stopped rotating.
    gone = listed(ROTATING, "5", ended_on=today)
    assert starts(today, rates=(gone, listed(None, "1"))) == []
    # Two rotating rates are one alert, with the higher one.
    both = (listed(ROTATING, "2"), ROTATES)
    assert [a.rate for a in quarters(date(2026, 11, 5), rates=both)] == [5]


def test_another_card_for_the_account_is_another_alert() -> None:
    today = date(2026, 11, 5)
    (alert,) = quarters(today)
    (other,) = quarters(today, card_id="us-" + "long name " * 20)
    assert alert.id != other.id
    # The ID is stored once read. It fits, and doesn't name the card.
    assert len(alert.id) == len(other.id) <= 100
    assert "harbor" not in alert.id
