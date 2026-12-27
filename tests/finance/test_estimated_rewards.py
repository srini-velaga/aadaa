"""What a card earned in a year. See ADR 0047. All cards and purchases are made up."""

from collections.abc import Iterable
from dataclasses import replace
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from financial_core.card_rewards import (
    CardRate,
    DatedRate,
    LimitPeriod,
    RateLimit,
    RewardCategory,
)
from financial_core.estimated_rewards import (
    OF_DETAIL,
    AddedRate,
    CardRewards,
    HeldCard,
    card_rewards,
    reward_categories,
)
from financial_core.ledger import Category, Transaction
from test_breakdown import ACCOUNTS, CARD, CHECKING, OWNER, row

TODAY = date(2026, 12, 27)
GROCERIES, FOOD = Category.GROCERIES, "FOOD_AND_DRINK_GROCERIES"
CLUBS, ROTATING = "Wholesale clubs", "Rotating quarterly categories"


def listed(
    label: str | None,
    rate: str,
    limit: int | None = None,
    period: str = "year",
    starts_on: date | None = None,
    ended_on: date | None = None,
) -> DatedRate:
    words = CardRate(
        label=label,
        rate=Decimal(rate),
        limit_amount=None if limit is None else Decimal(limit),
        limit_currency=None if limit is None else "USD",
        limit_period=None if limit is None else period,
    )
    return DatedRate(words, starts_on, ended_on)


def added(
    rate: str,
    *categories: RewardCategory,
    starts_on: date | None = None,
    ends_on: date | None = None,
) -> AddedRate:
    return AddedRate(uuid4(), Decimal(rate), frozenset(categories), starts_on, ends_on)


def bought(
    day: str,
    amount: str,
    detail: str | None = FOOD,
    category: Category | None = GROCERIES,
    account: UUID = CARD,
) -> Transaction:
    """A purchase, or with a minus a refund."""
    signed = amount.removeprefix("-") if amount.startswith("-") else f"-{amount}"
    made = row(f"2026-{day}", signed, category, "Synthetic shop", account)
    return replace(made, category_detail=detail)


def estimate(
    rows: Iterable[Transaction],
    *rates: DatedRate,
    own: Iterable[AddedRate] = (),
    today: date = TODAY,
) -> CardRewards:
    """With a purchase of 0 on January 1, so that the whole year is known."""
    first = replace(bought("01-01", "0"), posted_on=date(today.year, 1, 1))
    held = HeldCard(CARD, rates, tuple(own))
    [found] = card_rewards(OWNER, ACCOUNTS, [first, *rows], (), [held], today)
    return found


def amounts(found: CardRewards) -> list[str | None]:
    """Of each rate of the list, then of each added one, then all of it."""
    each = [*(r.earned for r in found.rates), *(a.earned for a in found.added)]
    return [
        None if money is None else str(money.amount) for money in (*each, found.earned)
    ]


BASE = listed(None, "1")


def test_a_matched_rate_counts_and_the_rest_earns_the_normal_one() -> None:
    rows = [
        bought("02-01", "200"),
        bought("02-02", "50.55", "GENERAL_MERCHANDISE_SUPERSTORES", Category.SHOPPING),
    ]
    # The shop is a wholesale club, but nothing says so.
    found = estimate(rows, listed("Groceries", "3"), listed(CLUBS, "2"), BASE)
    assert amounts(found) == ["6.00", None, "0.51", "6.51"]
    assert found.since == date(2026, 1, 1)


def test_the_higher_of_two_rates_counts() -> None:
    rows = [bought("02-01", "100", "TRAVEL_FLIGHTS", Category.TRAVEL)]
    rates = (listed("Travel", "2"), listed("Flights", "5"), BASE)
    assert amounts(estimate(rows, *rates)) == ["0.00", "5.00", "0.00", "5.00"]


def test_a_rotating_rate_needs_an_added_one_and_gives_it_its_limit() -> None:
    quarter = {"starts_on": date(2026, 4, 1), "ends_on": date(2026, 6, 30)}
    rows = [
        bought("03-31", "100"),
        bought("04-01", "1000"),
        bought("06-30", "1000"),
        bought("07-01", "100"),
    ]
    rotating = listed(ROTATING, "5", 1500, "quarter")
    assert amounts(estimate(rows, rotating, BASE)) == [None, "22.00", "22.00"]
    own = added("5", RewardCategory.GROCERIES, **quarter)
    found = estimate(rows, rotating, BASE, own=[own])
    assert amounts(found) == [None, "7.00", "75.00", "82.00"]
    assert found.added[0].limit == RateLimit(Decimal(1500), LimitPeriod.QUARTER)
    # Two entries for one quarter share it. Another quarter has its own.
    gas = bought("05-01", "1000", "TRANSPORTATION_GAS", Category.TRANSPORT)
    both = [own, added("5", RewardCategory.GAS, **quarter)]
    found = estimate([*rows, gas], rotating, BASE, own=both)
    assert amounts(found) == [None, "17.00", "50.00", "25.00", "92.00"]
    always = added("5", RewardCategory.GROCERIES)
    found = estimate([*rows, bought("08-01", "1500")], rotating, BASE, own=[always])
    # 100 in the first quarter, then 1500 of 2000 and 1500 of 1600.
    assert amounts(found) == [None, "6.00", "155.00", "161.00"]


def test_an_added_rate_follows_a_limit_that_changes() -> None:
    july = date(2026, 7, 1)
    old = listed(ROTATING, "5", 1000, "quarter", ended_on=july)
    new = listed(ROTATING, "5", 1500, "quarter", starts_on=july)
    own = added("5", RewardCategory.GROCERIES)
    rows = [bought("02-01", "1500")]
    # In the order in which the list is read, and in the other one.
    for rates in ((new, old, BASE), (old, new, BASE)):
        found = estimate(rows, *rates, own=[own])
        assert amounts(found) == [None, None, "5.00", "50.00", "55.00"]
        # The one that counts now is told.
        assert found.added[0].limit == RateLimit(Decimal(1500), LimitPeriod.QUARTER)
    both = [*rows, bought("08-01", "2000")]
    found = estimate(both, new, old, BASE, own=[own])
    assert amounts(found) == [None, None, "10.00", "125.00", "135.00"]
    # In the middle of a period, what was spent before still counts.
    may = date(2026, 5, 1)
    old = listed(ROTATING, "5", 1000, "quarter", ended_on=may)
    new = listed(ROTATING, "5", 1500, "quarter", starts_on=may)
    rows = [bought("04-01", "1000"), bought("05-01", "1000")]
    found = estimate(rows, new, old, BASE, own=[own])
    assert amounts(found) == [None, None, "5.00", "75.00", "80.00"]
    # For an entry that is over, it is the one that counted at its end.
    past = added("5", RewardCategory.GROCERIES, ends_on=date(2026, 3, 31))
    found = estimate(rows, new, old, BASE, own=[past])
    assert found.added[0].limit == RateLimit(Decimal(1000), LimitPeriod.QUARTER)


def test_an_added_rate_wins_also_over_a_higher_one() -> None:
    rows = [bought("02-01", "100"), bought("03-01", "100")]
    march = added("2", RewardCategory.GROCERIES, starts_on=date(2026, 3, 1))
    rates = (listed("Groceries", "6", 6000), BASE)
    found = estimate(rows, *rates, own=[march])
    assert amounts(found) == ["6.00", "0.00", "2.00", "8.00"]
    assert found.added[0].limit is None
    # Without dates it always counts, and of two the higher one does.
    own = [added("2", RewardCategory.GROCERIES), added("4", *RewardCategory)]
    found = estimate(rows, *rates, own=own)
    assert amounts(found) == ["0.00", "0.00", "0.00", "8.00", "8.00"]


def test_a_reached_limit_leaves_the_rest_to_the_next_rate() -> None:
    rows = [bought("02-01", "4000"), bought("08-01", "3000")]
    yearly = listed("Groceries", "6", 6000)
    assert amounts(estimate(rows, yearly, BASE)) == ["360.00", "10.00", "370.00"]
    # The one of a month begins again each month.
    monthly = listed("Groceries", "6", 3500, "month")
    assert amounts(estimate(rows, monthly, BASE)) == ["390.00", "5.00", "395.00"]


def test_two_rates_at_the_same_time_have_their_own_limits() -> None:
    july = date(2026, 7, 1)
    yearly = listed("Groceries", "6", 1000)
    monthly = listed("Groceries", "3", 500, "month")
    rows = [bought("01-05", "2000")]
    assert amounts(estimate(rows, yearly, monthly, BASE)) == [
        "60.00",
        "15.00",
        "5.00",
        "80.00",
    ]
    # Each goes on with its own when both are reworded on one day.
    old = [replace(rate, ended_on=july) for rate in (yearly, monthly)]
    new = [
        listed("U.S. groceries", "3", 500, "month", starts_on=july),
        listed("U.S. groceries", "6", 1000, starts_on=july),
    ]
    rows = [bought("01-05", "900"), bought("08-01", "1000")]
    for rates in ((*old, *new), (*reversed(new), *old)):
        found = estimate(rows, *rates, BASE)
        # 900 and 100 at 6%, 500 at 3% and 400 at 1%.
        assert amounts(found)[-1] == "79.00"


def test_a_limit_of_another_length_counts_what_was_spent_since_it_began() -> None:
    may = date(2026, 5, 1)
    old = listed("Groceries", "6", 1000, "month", ended_on=may)
    new = listed("Groceries", "6", 1500, starts_on=may)
    rows = [bought("02-01", "600"), bought("04-01", "600"), bought("05-01", "600")]
    assert amounts(estimate(rows, old, new, BASE)) == [
        "72.00",
        "18.00",
        "3.00",
        "93.00",
    ]


def test_a_refund_takes_back_what_the_purchase_earned() -> None:
    yearly = (listed("Groceries", "6", 6000), BASE)
    rows = [bought("02-01", "100"), bought("02-03", "-40")]
    assert amounts(estimate(rows, *yearly)) == ["3.60", "0.00", "3.60"]
    # Above the limit it first lowers what earned less.
    rows = [bought("02-01", "7000"), bought("08-01", "-100")]
    assert amounts(estimate(rows, *yearly)) == ["360.00", "9.00", "369.00"]
    # And then makes room below it. What others earned at the normal rate stays.
    rows = [
        bought("02-01", "6100"),
        bought("02-02", "500", "GENERAL_MERCHANDISE_SUPERSTORES", Category.SHOPPING),
        bought("08-01", "-600"),
        bought("09-01", "200"),
    ]
    assert amounts(estimate(rows, *yearly)) == ["342.00", "5.00", "347.00"]
    # In a month below the limit, what an earlier month had above it does not matter.
    monthly = (listed("Groceries", "6", 1000, "month"), BASE)
    rows = [bought("02-01", "1200"), bought("03-01", "50"), bought("03-02", "-50")]
    assert amounts(estimate(rows, *monthly)) == ["60.00", "2.00", "62.00"]
    # For a purchase of last year, so the bank takes it from this year's.
    rows = [bought("01-02", "-100")]
    assert amounts(estimate(rows, *yearly)) == ["-6.00", "0.00", "-6.00"]


def test_a_refund_takes_back_what_was_earned_before_the_rates_changed() -> None:
    july = date(2026, 7, 1)
    old = listed("Groceries", "6", 6000, ended_on=july)
    rows = [
        bought("02-01", "6000"),
        bought("08-01", "-100"),
        bought("09-01", "100"),
    ]
    # Only the words are new, so the refund makes room for the next purchase.
    new = listed("U.S. groceries", "6", 6000, starts_on=july)
    assert amounts(estimate(rows, old, new, BASE)) == [
        "354.00",
        "6.00",
        "0.00",
        "360.00",
    ]
    # The same with another rate: 6% goes back, and the next purchase earns 4%.
    new = listed("U.S. groceries", "4", 6000, starts_on=july)
    assert amounts(estimate(rows, old, new, BASE)) == [
        "354.00",
        "4.00",
        "0.00",
        "358.00",
    ]
    # And when an added rate begins in between, which leaves the list's its room.
    august = added(
        "3",
        RewardCategory.GROCERIES,
        starts_on=date(2026, 8, 1),
        ends_on=date(2026, 8, 31),
    )
    always = listed("Groceries", "6", 6000)
    found = estimate(rows, always, BASE, own=[august])
    assert amounts(found) == ["360.00", "0.00", "0.00", "360.00"]
    # What was above the limit still goes back first.
    rows = [bought("02-01", "7000"), bought("08-01", "-100")]
    new = listed("U.S. groceries", "6", 6000, starts_on=july)
    assert amounts(estimate(rows, old, new, BASE)) == [
        "360.00",
        "0.00",
        "9.00",
        "369.00",
    ]
    # Also when that earned more, because the added rate with the limit came first.
    own = [added("5", RewardCategory.GROCERIES)]
    rates = (listed(ROTATING, "5", 1000), listed("Groceries", "6"), BASE)
    rows = [bought("02-01", "1100"), bought("08-01", "-100")]
    found = estimate(rows, *rates, own=own)
    assert amounts(found) == [None, "0.00", "0.00", "50.00", "50.00"]
    # A limit that the purchase never came to does not matter when it begins again.
    monthly = listed("Groceries", "6", 1000, "month")
    past = added("3", RewardCategory.GROCERIES, ends_on=date(2026, 2, 28))
    rows = [bought("02-01", "100"), bought("03-01", "-100")]
    found = estimate(rows, monthly, BASE, own=[past])
    assert amounts(found) == ["0.00", "0.00", "0.00", "0.00"]
    # A purchase with the rates of today comes before one with earlier rates.
    old = listed("Groceries", "3", ended_on=july)
    new = listed("Groceries", "5", starts_on=july)
    rows = [bought("02-01", "100"), bought("08-01", "100"), bought("08-02", "-100")]
    assert amounts(estimate(rows, old, new, BASE)) == ["3.00", "0.00", "0.00", "3.00"]


def test_a_changed_rate_counts_from_its_day() -> None:
    july = date(2026, 7, 1)
    rows = [bought("06-30", "1000"), bought("07-01", "1000")]
    old = listed("Groceries", "6", 1500, ended_on=july)
    new = listed("U.S. groceries", "4", 1500, starts_on=july)
    # The limit of the year goes on, although the rate has another one.
    assert amounts(estimate(rows, old, new, BASE)) == [
        "60.00",
        "20.00",
        "5.00",
        "85.00",
    ]
    # One that ended before this year is no longer told.
    older = listed("Groceries", "9", ended_on=date(2026, 1, 1))
    found = estimate(rows, older, old, new, BASE)
    assert [r.dated for r in found.rates] == [old, new, BASE]
    # Neither is one that was replaced on the day it was first seen.
    never = listed("Groceries", "9", starts_on=july, ended_on=july)
    assert never not in [r.dated for r in estimate(rows, never, BASE).rates]


@pytest.mark.parametrize(
    ("amount", "detail", "category"),
    [
        ("-500", "LOAN_PAYMENTS_CREDIT_CARD_PAYMENT", Category.CARD_PAYMENT),
        ("35", "BANK_FEES_LATE_FEES", Category.FEES),
        # The owner calls it something else, and it is still a fee.
        ("35", "BANK_FEES_INTEREST_CHARGE", Category.OTHER),
        ("-35", "BANK_FEES_LATE_FEES", Category.FEES),
        ("35", None, Category.FEES),
        ("300", "TRANSFER_OUT_WITHDRAWAL", Category.CASH_AND_CHECKS),
        ("300", "LOAN_PAYMENTS_CASH_ADVANCES", Category.LOAN_PAYMENTS),
        ("300", None, Category.SENT_TO_PEOPLE),
        ("-25", "INCOME_OTHER_INCOME", Category.INCOME),
        # It may be a payment or a refund.
        ("-25", None, None),
    ],
)
def test_what_is_no_purchase_earns_nothing(
    amount: str, detail: str | None, category: Category | None
) -> None:
    rows = [bought("02-01", "100"), bought("02-02", amount, detail, category)]
    own = [added("5", *RewardCategory)]
    assert amounts(estimate(rows, BASE, own=own)) == ["0.00", "5.00", "5.00"]


def test_only_posted_purchases_with_this_card_in_this_year_count() -> None:
    kept = bought("02-01", "100")
    rows = [
        kept,
        bought("02-01", "100", account=CHECKING),
        replace(bought("02-01", "100"), pending=True),
        replace(bought("02-01", "100"), left_out=True),
        replace(kept, id=uuid4(), posted_on=date(2025, 12, 31)),
        replace(kept, id=uuid4(), posted_on=date(2027, 1, 1)),
    ]
    assert amounts(estimate(rows, BASE)) == ["1.00", "1.00"]


def test_it_says_since_when_it_counts() -> None:
    held = HeldCard(CARD, (BASE,), ())
    rows = [bought("08-05", "100"), bought("02-01", "100", account=CHECKING)]
    [found] = card_rewards(OWNER, ACCOUNTS, rows, (), [held], TODAY)
    assert (found.since, amounts(found)) == (date(2026, 8, 5), ["1.00", "1.00"])
    # Nothing is known about a card without transactions, so it did not earn 0.
    [found] = card_rewards(OWNER, ACCOUNTS, rows[1:], (), [held], TODAY)
    assert (found.since, amounts(found)) == (None, [None, None])


def test_without_a_normal_rate_the_rest_is_not_guessed() -> None:
    rows = [
        bought("02-01", "100"),
        bought("02-02", "100", "TRANSPORTATION_GAS", Category.TRANSPORT),
    ]
    assert amounts(estimate(rows, listed("Groceries", "3"))) == ["3.00", "3.00"]
    # What is above a limit earns nothing, and a refund comes off that first.
    capped = listed("Groceries", "6", 6000)
    rows = [bought("02-01", "7000"), bought("08-01", "-100")]
    assert amounts(estimate(rows, capped)) == ["360.00", "360.00"]
    rows.append(bought("08-02", "-1000"))
    assert amounts(estimate(rows, capped)) == ["354.00", "354.00"]
    # No rate of this one can be used.
    assert amounts(estimate(rows, listed(CLUBS, "3"))) == [None, None]


def test_amounts_are_exact_until_the_end() -> None:
    # Half a cent each time.
    rows = [bought("02-01", "0.50") for _ in range(3)]
    assert amounts(estimate(rows, BASE)) == ["0.02", "0.02"]


@pytest.mark.parametrize(
    ("detail", "category", "expected"),
    [
        ("TRAVEL_LODGING", Category.TRAVEL, "hotels travel"),
        ("TRANSPORTATION_TAXIS_AND_RIDE_SHARES", Category.TRANSPORT, "transit"),
        ("ENTERTAINMENT_TV_AND_MOVIES", None, "entertainment streaming"),
        ("RENT_AND_UTILITIES_TELEPHONE", Category.UTILITIES, "internet_and_phone"),
        ("GENERAL_MERCHANDISE_SUPERSTORES", Category.SHOPPING, ""),
        # What the bank says comes first, because it is what the card goes by.
        ("GENERAL_MERCHANDISE_SUPERSTORES", GROCERIES, ""),
        # Uploaded, so only the category is known.
        (None, GROCERIES, "groceries"),
        (None, Category.DINING, "dining"),
        (None, Category.TRAVEL, "travel"),
        (None, Category.UTILITIES, ""),
        (None, None, ""),
    ],
)
def test_kinds_of_purchases(
    detail: str | None, category: Category | None, expected: str
) -> None:
    found = reward_categories(bought("02-01", "1", detail, category))
    assert found == {RewardCategory(c) for c in expected.split()}


def test_every_category_can_be_matched() -> None:
    assert frozenset().union(*OF_DETAIL.values()) == set(RewardCategory)
