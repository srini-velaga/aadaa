from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from financial_core.accounts import Money
from financial_core.ledger import Category, Transaction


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
    ],
)
def test_invalid_fields(changes: dict[str, Any]) -> None:
    with pytest.raises(TypeError):
        transaction(**changes)
