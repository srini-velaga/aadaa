from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from financial_core.accounts import Money
from financial_core.ledger import CATEGORY_NAMES, SPENDING, Category, Transaction
from financial_core.own_categories import STAND_INS, CountsAs, is_built_in


def transaction(**changes: Any) -> Transaction:
    values: dict[str, Any] = {
        "owner_id": UUID(int=1),
        "id": UUID(int=2),
        "account_id": UUID(int=3),
        "amount": Money(Decimal("-12.50"), "USD"),
        "posted_on": date(2026, 3, 10),
        "pending": False,
        "merchant": None,
        "provider_category": None,
        "user_category": None,
    }
    return Transaction(**values | changes)


def test_user_category_survives_provider_changes() -> None:
    assert transaction().category is None
    assert transaction(provider_category=Category.DINING).category == Category.DINING
    for provider in (None, Category.DINING, Category.TRANSFER):
        row = transaction(provider_category=provider, user_category=Category.GROCERIES)
        assert row.category == Category.GROCERIES


def test_a_rule_replaces_the_provider_but_never_the_owners_choice() -> None:
    rule = {"rule_category": Category.DINING}
    for provider in (None, Category.SHOPPING):
        assert transaction(provider_category=provider, **rule).category == "dining"
        for choice in (Category.HEALTH, Category.TRANSFER):
            row = transaction(provider_category=provider, user_category=choice, **rule)
            assert row.category == choice


def test_an_automatic_label_comes_last() -> None:
    label = {"automatic_category": Category.SENT_TO_PEOPLE}
    assert transaction(**label).category == Category.SENT_TO_PEOPLE
    assert transaction(**label).known_category is None
    for choice in ("rule_category", "user_category"):
        assert transaction(**label, **{choice: Category.HOUSING}).category == "housing"
    own = {"user_category": Category.OTHER, "user_own_category": UUID(int=8)}
    assert transaction(**label).shown_category == Category.SENT_TO_PEOPLE
    assert transaction(**label, **own).shown_category == UUID(int=8)
    with pytest.raises(ValueError, match="no label"):
        transaction(**label, provider_category=Category.DINING)


@pytest.mark.parametrize("original", sorted(set(Category) - SPENDING))
def test_no_rule_changes_what_the_bank_calls_income_or_a_transfer(
    original: Category,
) -> None:
    for category in set(Category) - {Category.UNLINKED_CARDS}:
        assert transaction(rule_category=category).category == category
        with pytest.raises(ValueError, match="original category"):
            transaction(rule_category=category, provider_category=original)


def test_only_a_card_payment_can_go_to_an_unlinked_card() -> None:
    payment = {"provider_category": Category.CARD_PAYMENT, "card": "synth card"}
    counted = {"rule_category": Category.UNLINKED_CARDS}
    assert transaction(**payment).category == Category.CARD_PAYMENT
    assert transaction(**payment, **counted).category == Category.UNLINKED_CARDS
    # The owner's choice for this one still wins.
    chosen = transaction(**payment, **counted, user_category=Category.HOUSING)
    assert chosen.category == Category.HOUSING
    with pytest.raises(ValueError, match="card payment"):
        transaction(**counted)
    with pytest.raises(ValueError, match="no card"):
        transaction(card="synth card", provider_category=Category.DINING)


def test_an_own_category_is_shown_but_counts_as_a_built_in_one() -> None:
    own, other = UUID(int=8), UUID(int=9)
    ruled = {"rule_category": Category.INCOME, "rule_own_category": own}
    row = transaction(provider_category=Category.DINING, **ruled)
    assert (row.category, row.shown_category) == ("income", own)
    # The choice for this one wins, whether it is built in or not.
    chosen = {"user_category": Category.OTHER, "user_own_category": other}
    row = transaction(**ruled, **chosen)
    assert (row.category, row.shown_category) == ("other", other)
    row = transaction(**ruled, user_category=Category.HEALTH)
    assert (row.category, row.shown_category) == ("health", "health")
    assert transaction().shown_category is None
    for alone in ({"user_own_category": own}, {"rule_own_category": own}):
        with pytest.raises(ValueError, match="counts as"):
            transaction(**alone)


def test_every_category_has_a_name_that_nobody_else_can_take() -> None:
    assert CATEGORY_NAMES.keys() == set(Category)
    assert all(is_built_in(name.lower()) for name in CATEGORY_NAMES.values())
    assert is_built_in("card payment") and is_built_in("uncategorized")
    assert not is_built_in("pets")
    assert STAND_INS.keys() == set(CountsAs)


@pytest.mark.parametrize(
    "changes",
    [
        {"amount": Decimal("-12.50")},
        {"posted_on": datetime(2026, 3, 10, tzinfo=UTC)},
        {"posted_on": None},
        {"pending": None},
        {"left_out": None},
        {"provider_category": "dining"},
        {"user_category": "groceries"},
        {"rule_category": "groceries"},
        {"automatic_category": "groceries"},
    ],
)
def test_invalid_fields(changes: dict[str, Any]) -> None:
    with pytest.raises(TypeError):
        transaction(**changes)
