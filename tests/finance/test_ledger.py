from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from financial_core.accounts import Money
from financial_core.ledger import SPENDING, Category, Transaction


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
    with pytest.raises(ValueError, match="no label"):
        transaction(**label, provider_category=Category.DINING)


@pytest.mark.parametrize("original", sorted(set(Category) - SPENDING))
def test_no_rule_changes_what_the_bank_calls_income_or_a_transfer(
    original: Category,
) -> None:
    for category in Category:
        assert transaction(rule_category=category).category == category
        with pytest.raises(ValueError, match="original category"):
            transaction(rule_category=category, provider_category=original)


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
