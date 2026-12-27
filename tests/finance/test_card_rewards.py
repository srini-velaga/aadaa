"""What the words of a card list mean. All cards and shops are made up."""

from decimal import Decimal

import pytest
from financial_core.card_rewards import (
    CardRate,
    LimitPeriod,
    RateKind,
    RateLimit,
    RewardCategory,
)


def rate(
    label: str | None,
    amount: int | None = None,
    currency: str | None = None,
    period: str | None = None,
) -> CardRate:
    return CardRate(
        label=label,
        rate=Decimal(3),
        limit_amount=None if amount is None else Decimal(amount),
        limit_currency=currency or ("USD" if amount is not None else None),
        limit_period=period,
    )


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("Restaurants", "dining"),
        ("3X points at restaurants", "dining"),
        ("U.S. restaurants, including takeout and delivery", "dining"),
        ("Dining (restaurants, bars, fast food)", "dining"),
        ("U.S. Supermarkets & Gas", "groceries gas"),
        ("Grocery stores (excludes superstores)", "groceries"),
        ("Gas stations and EV charging stations", "gas"),
        ("Earn 3 points per $1 spent on eligible gas and dining", "gas dining"),
        ("Travel (airlines, hotels, car rentals)", "travel"),
        ("Airfare, hotels and car rentals", "flights hotels car_rentals"),
        ("Flights booked directly with airlines or through Harbor Travel", "flights"),
        ("Hotel stays booked with the hotel", "hotels"),
        ("Local transit and commuting (including rideshare)", "transit"),
        ("Select streaming services", "streaming"),
        ("Drugstores; home improvement stores", "drugstores home_improvement"),
        ("Office supplies, or internet and utilities", "office_supplies "
         "internet_and_phone utilities"),
        ("Entertainment", "entertainment"),
        # What stands in brackets explains it, and does not restrict it.
        ("Hotels (purchases made directly with hotels)", "hotels"),
        ("Restaurants (combined, worldwide)", "dining"),
        ("Streaming services (e.g. Zanzibar Films)", "streaming"),
        # What we don't know beside it is left out.
        ("Grocery stores and wholesale clubs", "groceries"),
        ("Dining and Zanzibar Lantern Shop purchases", "dining"),
    ],
)  # fmt: skip
def test_simple_words_are_matched(label: str, expected: str) -> None:
    assert rate(label).kind == RateKind.FIXED
    assert rate(label).categories == {RewardCategory(c) for c in expected.split()}


@pytest.mark.parametrize(
    "label",
    [
        # A bank's own travel site.
        "Hotels and rental cars booked through Harbor Travel",
        "Flights, hotels and dining booked on harbortravel.com",
        "Travel purchased through Harbor Travel",
        "Prepaid hotels and flights in the Travel Center",
        "Harbor Travel purchases",
        # One shop or brand.
        "Gas at Zanzibar Club",
        "Zanzibar Airlines purchases",
        "Hotels participating in Harbor Rewards",
        "Zanzibar hotels and resorts",
        "Zanzibar Lantern Shop",
        # Only for some people, times or ways to pay.
        "Restaurants on Harbor Nights (Friday and Saturday)",
        "Dining (new cardmembers, first 6 months)",
        "Dining (through 12/31/2026)",
        "Gas and dining with an eligible membership",
        "Dining when you pay with the Harbor app",
        "Online grocery purchases",
        "Dining (Friday and Saturday only)",
        "Dining (Fridays, Saturdays and Sundays)",
        "Hotels (Harbor Rewards properties only)",
        "Hotels (Harbor Rewards properties)",
        # Decided by what someone buys most.
        "Top spend category each month (including gas, groceries and dining)",
        "Airlines, gas or groceries, whichever category has the most spend",
        # A limit that the data doesn't have.
        "Dining (first $2,000 each quarter, then 1X)",
        "Gas stations (on transactions of $200 or less)",
        "Wholesale clubs",
    ],
)
def test_a_rate_for_less_than_a_category_is_not_matched(label: str) -> None:
    assert rate(label).kind == RateKind.FIXED
    assert rate(label).categories == frozenset()


@pytest.mark.parametrize(
    ("label", "kind"),
    [
        ("Rotating quarterly categories (activation required)", RateKind.ROTATING),
        ("Quarterly bonus categories after activation", RateKind.ROTATING),
        ("5% cash back rotating quarterly categories", RateKind.ROTATING),
        ("Choice category (gas, dining, or travel)", RateKind.CHOSEN),
        ("5% cash back on two categories you choose each quarter", RateKind.CHOSEN),
        ("3% Spend Category (quarterly choice)", RateKind.CHOSEN),
        ("Chosen monthly category of dining or gas", RateKind.CHOSEN),
        ("Selected 3X category (dining or grocery)", RateKind.CHOSEN),
        # Neither is about a category.
        ("Zanzibar purchases when the rewards option is chosen", RateKind.FIXED),
        ("Choice Harbor hotels", RateKind.FIXED),
    ],
)
def test_rotating_and_chosen_categories_are_marked(label: str, kind: RateKind) -> None:
    assert rate(label).kind == kind
    assert rate(label).categories == frozenset()


def test_the_base_rate_has_no_categories() -> None:
    assert rate(None).kind == RateKind.FIXED
    assert rate(None).categories == frozenset()


@pytest.mark.parametrize(
    ("words", "period"),
    [
        ("month", LimitPeriod.MONTH),
        ("monthly", LimitPeriod.MONTH),
        ("billing_cycle", LimitPeriod.MONTH),
        ("quarter", LimitPeriod.QUARTER),
        ("calendar_quarter", LimitPeriod.QUARTER),
        ("year", LimitPeriod.YEAR),
        ("per_account_year", LimitPeriod.YEAR),
        ("account_anniversary_year", LimitPeriod.YEAR),
        ("calendar year (1% back thereafter)", LimitPeriod.YEAR),
    ],
)
def test_limits_are_read(words: str, period: LimitPeriod) -> None:
    limited = rate("Dining (first $1,500, then 1%)", 1500, period=words)
    assert limited.limit == RateLimit(Decimal(1500), period)
    assert limited.categories == {RewardCategory.DINING}


@pytest.mark.parametrize(
    "limited",
    [
        rate("Dining", 1500, period="first_6_months"),
        rate("Dining", 1500, period="first year"),
        rate("Dining", 1500, period="quarterly_event"),
        rate("Dining", 1500),
        rate("Dining", 1500, "harbor_points", "year"),
        rate("Dining", None, "USD", "year"),
    ],
)
def test_a_limit_that_nobody_can_apply_matches_nothing(limited: CardRate) -> None:
    """Counting it without its limit would make the estimate too high."""
    assert limited.limited and limited.limit is None
    assert limited.categories == frozenset()
