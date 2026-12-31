"""Cash flow by category, period and vendor. See ADR 0041."""

from collections.abc import Iterable
from dataclasses import replace
from datetime import date
from decimal import Decimal
from itertools import count
from uuid import UUID

import pytest
from financial_core.accounts import Account, AccountType, Money
from financial_core.breakdown import (
    MAX_LISTED,
    PeriodFlow,
    breakdown,
    vendors,
)
from financial_core.breakdown import Interval as By
from financial_core.ledger import Category, Transaction
from financial_core.overview import monthly_cash_flow

OWNER = UUID(int=1)
CHECKING, CARD, SAVINGS = (UUID(int=i) for i in (101, 102, 103))
ACCOUNTS = [
    Account(OWNER, CHECKING, AccountType.CHECKING, "USD", None),
    Account(OWNER, CARD, AccountType.CREDIT_CARD, "USD", None),
    Account(OWNER, SAVINGS, AccountType.SAVINGS, "USD", None),
]
LATER = date(2027, 6, 1)
ids = count(1)


def usd(amount: str) -> Money:
    return Money(Decimal(amount), "USD")


def row(
    day: str,
    amount: str,
    category: Category | None = Category.GROCERIES,
    merchant: str | None = "Green Grocer",
    account: UUID = CARD,
    pending: bool = False,
    left_out: bool = False,
) -> Transaction:
    return Transaction(
        owner_id=OWNER,
        id=UUID(int=next(ids)),
        account_id=account,
        amount=usd(amount),
        posted_on=date.fromisoformat(day),
        pending=pending,
        merchant=merchant,
        provider_category=category,
        left_out=left_out,
    )


def report(
    rows: Iterable[Transaction], by: By = By.MONTH, today: date = LATER
) -> dict[str, PeriodFlow]:
    found = breakdown(OWNER, ACCOUNTS, rows, (), by, today)
    return {period.label: period for period in found}


def spending(
    period: PeriodFlow,
) -> dict[Category | UUID | None, tuple[str, str | None]]:
    return {
        category: (
            str(share.amount.amount),
            None if share.before is None else str(share.before.amount),
        )
        for category, share in period.categories
    }


def test_payments_to_an_unlinked_card_are_a_category() -> None:
    def paid(day: str, amount: str, counts: bool) -> Transaction:
        paid = row(day, amount, Category.CARD_PAYMENT, "Synth store card", CHECKING)
        return replace(paid, card="synth store card", card_counts=counts)

    days = (("2026-01-05", "-30"), ("2026-02-05", "-50"), ("2026-02-07", "-5"))
    bought = [row("2026-01-02", "-8"), row("2026-02-02", "-9")]
    asked = report([*bought, *(paid(*day, False) for day in days)])
    assert spending(asked["2026-02"]) == {Category.GROCERIES: ("9", "8")}
    counted = report([*bought, *(paid(*day, True) for day in days)])
    february = counted["2026-02"]
    assert spending(february)[Category.UNLINKED_CARDS] == ("55", "30")
    assert february.spending == usd("64")
    (card,) = vendors(february, Category.UNLINKED_CARDS)
    assert (card.name, card.count) == ("Synth store card", 3)


def test_two_unlinked_cards_of_one_bank_are_two_vendors() -> None:
    def paid(amount: str, digits: str) -> Transaction:
        name = f"Payment to Synth card ending in {digits}"
        paid = row("2026-01-05", amount, Category.CARD_PAYMENT, name, CHECKING)
        return replace(paid, card=name.lower(), card_counts=True)

    january = report([paid("-30", "1234"), paid("-50", "5678")])["2026-01"]
    cards = vendors(january, Category.UNLINKED_CARDS)
    assert [card.share.amount for card in cards] == [usd("50"), usd("30")]


def test_each_category_has_its_amount_the_month_before() -> None:
    periods = report(
        [
            row("2026-01-02", "-80.10"),
            row("2026-01-05", "-30.00", Category.DINING),
            row("2026-02-02", "-90.35"),
            row("2026-02-09", "-20.00", Category.TRAVEL),
        ]
    )
    assert list(periods) == ["2026-01", "2026-02"]
    january, february = periods.values()
    assert spending(january) == {
        Category.GROCERIES: ("80.10", None),
        Category.DINING: ("30.00", None),
    }
    assert january.spending_before is None and january.compared_until is None
    # One that only the month before has is listed too, because its change counts.
    assert spending(february) == {
        Category.GROCERIES: ("90.35", "80.10"),
        Category.TRAVEL: ("20.00", "0"),
        Category.DINING: ("0", "30.00"),
    }
    assert february.spending_before == usd("110.10")
    assert dict(february.categories)[Category.DINING].change == usd("-30.00")
    assert february.compared_until == date(2026, 2, 1)


@pytest.mark.parametrize(
    ("by", "labels"),
    [
        (By.MONTH, [f"2025-{month}" for month in (11, 12)] + ["2026-01", "2026-02"]),
        (By.QUARTER, ["2025-Q4", "2026-Q1"]),
        (By.YEAR, ["2025", "2026"]),
    ],
)
def test_every_interval_adds_up_to_the_monthly_report(
    by: By, labels: list[str]
) -> None:
    rows = [
        row("2025-11-01", "2600", Category.INCOME, "Payroll", CHECKING),
        row("2025-11-03", "-80.10"),
        row("2025-12-24", "-512.34", Category.SHOPPING, "Gift shop"),
        row("2026-01-07", "-90.01", None, "Corner store"),
        row("2026-02-01", "2600", Category.INCOME, "Payroll", CHECKING),
        row("2026-02-08", "12.50", Category.SHOPPING, "Gift shop"),
        # None of these count.
        row("2026-02-09", "-999", left_out=True),
        row("2026-02-09", "-999", pending=True),
        row("2026-02-09", "-999", Category.CARD_PAYMENT, "Payment", CHECKING),
    ]
    periods = report(rows, by)
    assert list(periods) == labels
    months = [
        date(2025, 11, 1),
        date(2025, 12, 1),
        date(2026, 1, 1),
        date(2026, 2, 1),
    ]
    total = monthly_cash_flow(OWNER, ACCOUNTS, rows, (), months, LATER).total
    assert total is not None
    zero = usd("0")
    assert sum((p.income or zero for p in periods.values()), zero) == total.income
    assert sum((p.spending or zero for p in periods.values()), zero) == total.spending
    for period in periods.values():
        parts = (share.amount for _, share in period.categories)
        assert sum(parts, zero) == period.spending
        assert sum((amount for _, amount in period.sources), zero) == period.income


def test_an_unfinished_period_is_compared_with_the_same_days() -> None:
    rows = [
        row("2025-10-03", "-10"),
        row("2025-11-20", "-20"),
        row("2025-11-28", "-400"),
        row("2025-12-10", "-30"),
    ]
    december = report(rows, today=date(2025, 12, 27))["2025-12"]
    assert spending(december) == {Category.GROCERIES: ("30", "20")}
    assert december.compared_until == date(2025, 11, 28) and december.partial
    # On its last day a month is compared with all of the one before.
    december = report(rows, today=date(2025, 12, 31))["2025-12"]
    assert spending(december) == {Category.GROCERIES: ("30", "420")}
    # The second month of a quarter goes with the second month of the one before.
    rows += [row("2026-01-05", "-1"), row("2026-02-11", "-2")]
    quarter = report(rows, By.QUARTER, date(2026, 2, 27))["2026-Q1"]
    assert spending(quarter) == {Category.GROCERIES: ("3", "30")}
    assert quarter.compared_until == date(2025, 11, 28)


def test_a_day_that_has_begun_somewhere_counts() -> None:
    rows = [row("2026-02-01", "-5"), row("2026-02-20", "-7"), row("2026-03-01", "-9")]
    day, tomorrow = date(2026, 2, 28), date(2026, 3, 1)

    def on(rows: list[Transaction]) -> dict[str, PeriodFlow]:
        found = breakdown(OWNER, ACCOUNTS, rows, (), By.MONTH, day, last_day=tomorrow)
        return {period.label: period for period in found}

    assert list(on(rows)) == ["2026-02", "2026-03"] and list(on(rows[2:]))
    # March 1 is compared with February 1, and not with what UTC has reached.
    assert spending(on(rows)["2026-03"]) == {Category.GROCERIES: ("9", "5")}
    # A date that no calendar has reached opens no period.
    assert list(on([*rows, row("2026-05-01", "-9")])) == ["2026-02", "2026-03"]
    assert not on([row("2026-05-01", "-9")])


def test_a_short_month_before_counts_in_full() -> None:
    rows = [row("2026-02-01", "-5"), row("2026-02-28", "-7"), row("2026-03-02", "-9")]
    march = report(rows, today=date(2026, 3, 30))["2026-03"]
    assert spending(march) == {Category.GROCERIES: ("9", "12")}


def test_an_account_that_starts_later_is_no_rise_in_spending() -> None:
    rows = [
        row("2026-01-02", "-50", account=CHECKING),
        row("2026-02-02", "-50", account=CHECKING),
        row("2026-02-20", "-10"),
        row("2026-03-02", "-300"),
        row("2026-04-02", "-300"),
        row("2026-05-02", "-310"),
    ]
    periods = report(rows)
    compared = {label: p.spending_before is not None for label, p in periods.items()}
    assert compared == {
        "2026-01": False,
        "2026-02": False,
        "2026-03": False,
        "2026-04": True,
        "2026-05": True,
    }
    # A new account without spending takes nothing away.
    opened = row("2026-04-20", "500", Category.TRANSFER, "Move", SAVINGS)
    assert report([*rows, opened])["2026-05"].spending_before is not None


def test_an_account_that_begins_within_a_period_is_named() -> None:
    paid = row("2026-01-01", "2400", Category.INCOME, "Payroll", CHECKING)
    rows = [paid, row("2026-02-18", "-592.40"), row("2026-03-02", "-10")]
    months = report(rows)
    assert [period.late for period in months.values()] == [
        (),
        ((CARD, date(2026, 2, 18)),),
        (),
    ]
    # What a period needs is a week for its first transaction, however long it is.
    assert report(rows, By.YEAR)["2026"].late == ((CARD, date(2026, 2, 18)),)
    assert report([row("2026-01-08", "-1")])["2026-01"].late != ()
    assert report([row("2026-01-07", "-1")])["2026-01"].late == ()
    # Money moved between accounts is neither income nor spending.
    saved = row("2026-01-20", "5", Category.TRANSFER, None, SAVINGS)
    assert report([paid, saved])["2026-01"].late == ()


def test_income_is_compared_like_spending() -> None:
    def paid(day: str, amount: str, account: UUID = CHECKING) -> Transaction:
        return row(day, amount, Category.INCOME, "Payroll", account)

    rows = [
        row("2026-01-02", "-10"),
        paid("2026-01-02", "4500"),
        row("2026-02-02", "-20"),
        paid("2026-02-02", "4800"),
        paid("2026-02-20", "100"),
    ]
    january, february = report(rows).values()
    assert january.income_before is None
    assert (february.income, february.income_before) == (usd("4900"), usd("4500"))
    # The same days, while the month has not ended.
    so_far = report([*rows, paid("2026-01-20", "9")], today=date(2026, 2, 5))
    assert so_far["2026-02"].income_before == usd("4500")
    # One that began later would look like a rise in income.
    late = report([*rows, paid("2026-02-03", "7", SAVINGS)])["2026-02"]
    assert late.spending_before == usd("10") and late.income_before is None


def test_a_continued_account_keeps_its_own_rows() -> None:
    typed_in = Account(
        OWNER, SAVINGS, AccountType.CHECKING, "USD", None, continued_by=CHECKING
    )
    rows = [
        row("2026-01-02", "-10", account=SAVINGS),
        row("2026-02-20", "-20", account=CHECKING),
    ]
    accounts = [ACCOUNTS[0], typed_in]
    _, february = breakdown(OWNER, accounts, rows, (), By.MONTH, LATER)
    # They are one account, so the bank's later start hides nothing.
    assert spending(february) == {Category.GROCERIES: ("20", "10")}
    (vendor,) = vendors(february, Category.GROCERIES)
    assert vendor.transactions == (rows[1], rows[0])


def test_a_month_without_rows_is_unknown_and_not_compared() -> None:
    periods = report([row("2026-01-02", "-50"), row("2026-03-02", "-60")])
    february, march = periods["2026-02"], periods["2026-03"]
    assert february.income is february.spending is None and february.partial
    assert not february.categories and march.spending_before is None


def test_refunds_can_exceed_purchases() -> None:
    periods = report([row("2026-01-02", "-50"), row("2026-02-02", "20.50")])
    assert spending(periods["2026-02"]) == {Category.GROCERIES: ("-20.50", "50")}


def test_nothing_to_report() -> None:
    assert report([]) == report([row("2026-01-02", "-5", pending=True)]) == {}


def test_a_long_history_keeps_its_latest_periods() -> None:
    rows = [row("1990-01-01", "-1"), row("2026-02-01", "-2")]
    for by, first, size in (
        (By.MONTH, "2016-03", 120),
        (By.QUARTER, "2016-Q2", 40),
        (By.YEAR, "2017", 10),
    ):
        periods = report(rows, by)
        assert (next(iter(periods)), len(periods)) == (first, size)


def test_vendors_explain_the_change() -> None:
    before = [
        row("2026-01-02", "-40", merchant="GREEN GROCER #1034"),
        row("2026-01-08", "-15", merchant="Corner Market"),
        row("2026-01-09", "-99", Category.DINING, "Cafe"),
    ]
    now = [
        row("2026-02-02", "-60", merchant="Green Grocer #2210"),
        row("2026-02-04", "-5.25", merchant="Green grocer"),
        row("2026-02-05", "-7", merchant=None),
    ]
    february = report([*before, *now])["2026-02"]
    found = vendors(february, Category.GROCERIES)
    assert [(v.name, v.share.amount, v.share.before) for v in found] == [
        ("Green grocer", usd("65.25"), usd("40")),
        (None, usd("7"), usd("0")),
        ("Corner Market", usd("0"), usd("15")),
    ]
    # Newest first, with those of the month before, which explain what went down.
    assert list(found[0].transactions) == [now[1], now[0], before[0]]
    assert found[0].count == 3
    assert sum((v.share.amount for v in found), usd("0")) == usd("72.25")


def test_vendors_without_a_comparison() -> None:
    january = report([row("2026-01-02", "-40", None, "Corner store")])["2026-01"]
    (vendor,) = vendors(january, None)
    assert vendor.share.before is vendor.share.change is None
    assert vendors(january, Category.DINING) == []


def test_a_vendor_lists_only_its_newest_transactions() -> None:
    rows = [row("2026-01-05", "-1") for _ in range(MAX_LISTED + 5)]
    (vendor,) = vendors(report(rows)["2026-01"], Category.GROCERIES)
    assert len(vendor.transactions) == MAX_LISTED
    assert vendor.count == MAX_LISTED + 5
    assert vendor.share.amount == usd(str(MAX_LISTED + 5))
