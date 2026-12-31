"""What the demo shows about its made-up card. Needs no database."""

from datetime import date
from decimal import Decimal

from financial_core.accounts import Account, AccountType, Money
from financial_core.alerts import quarter_alerts
from financial_core.card_rewards import RewardCategory
from financial_core.cash_flow import cash_flow
from financial_core.estimated_rewards import card_rewards

from database.demo import DEMO
from database.history import BROKERAGE, CARD, transactions
from database.sample_card import HELD, PRODUCT
from database.seed import ACCOUNTS

OWNED = [
    *(a for a in ACCOUNTS if a.owner_id == DEMO),
    Account(DEMO, BROKERAGE, AccountType.INVESTMENT, "USD", None),
]
ROWS = transactions()


def usd(amount: str) -> Money:
    return Money(Decimal(amount), "USD")


def test_every_rate_and_amount_of_the_sample_card() -> None:
    today = max(row.posted_on for row in ROWS)
    (card,) = card_rewards(DEMO, OWNED, ROWS, [], [HELD], today)
    assert (PRODUCT.name, PRODUCT.issuer) == ("Quarterly Cash", "Sample Bank")
    assert PRODUCT.annual_fee == 95
    assert (card.account_id, card.since) == (CARD, date(2025, 1, 4))
    assert [(r.dated.rate.label, r.dated.rate.rate, r.earned) for r in card.rates] == [
        ("Rotating quarterly categories", Decimal(5), None),
        ("Groceries", Decimal(3), usd("93.68")),
        ("Wholesale clubs", Decimal(2), None),
        (None, Decimal(1), usd("36.54")),
    ]
    (dining,) = card.added
    assert dining.added.rate == 5 and dining.earned == usd("18.30")
    assert dining.added.categories == {RewardCategory.DINING}
    assert card.earned == usd("148.52")


def test_the_amounts_agree_with_the_transactions() -> None:
    """Every posted purchase less refunds earns exactly one of the rates."""
    today = max(row.posted_on for row in ROWS)
    (card,) = card_rewards(DEMO, OWNED, ROWS, [], [HELD], today)
    amounts = dict.fromkeys(("groceries", "dining", "rest"), Decimal(0))
    for row in cash_flow(DEMO, OWNED, ROWS).spent:
        if row.account_id == CARD:
            kind = "groceries" if row.category == "groceries" else "rest"
            if row.category == "dining" and row.posted_on >= date(2025, 10, 1):
                kind = "dining"
            amounts[kind] -= row.amount.amount
    exact = 3 * amounts["groceries"] + 5 * amounts["dining"] + amounts["rest"]
    assert card.earned is not None
    # Each of the three rates is rounded to a cent.
    assert abs(card.earned.amount - exact / 100) <= Decimal("0.015")


def test_only_the_next_quarter_needs_its_categories() -> None:
    today = max(row.posted_on for row in ROWS)
    (alert,) = quarter_alerts(HELD, PRODUCT.id, PRODUCT.name, PRODUCT.unit, today)
    assert (alert.account_id, alert.card) == (CARD, "Quarterly Cash")
    assert alert.rate == 5
    assert (alert.starts_on, alert.ends_on) == (date(2026, 1, 1), date(2026, 3, 31))
