import json
import pickle
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from financial_core.accounts import Money
from providers.contracts import (
    Connection,
    Link,
    Position,
    PositionSnapshot,
    ProviderAccount,
    ProviderAccountType,
    ProviderBalance,
    ProviderTransaction,
    ProviderUnavailable,
    Secret,
    Security,
    SecurityType,
    TransactionPage,
    UnreadableTransaction,
)

NOW = datetime(2026, 11, 6, tzinfo=UTC)
DAY = date(2026, 11, 6)
USD = Money(Decimal("1.10"), "USD")
EUR = Money(Decimal("1.10"), "EUR")
FUND = Security("s", "Fund", SecurityType.FUND)
ROW = ProviderTransaction("t", "a", USD, "x", posted_on=DAY)
UNREADABLE = UnreadableTransaction("t", "a", DAY)
HELD = Position(FUND, Decimal(1), USD, DAY, USD)


@pytest.mark.parametrize(
    "build",
    [
        lambda: ProviderTransaction("t", "a", 1.1, "x", posted_on=DAY),  # type: ignore[arg-type]
        lambda: ProviderTransaction("t", "a", Decimal(1), "x", posted_on=DAY),  # type: ignore[arg-type]
        lambda: ProviderTransaction("t", "a", USD, "x"),
        lambda: ProviderTransaction("t", "a", USD, "x", DAY, pending_id="p"),
        lambda: TransactionPage((ROW,), (ROW,), (), "c", False),
        lambda: TransactionPage((ROW,), (), (), "c", False, (UNREADABLE,)),
        lambda: TransactionPage((), (), ("t",), None, False),
        lambda: TransactionPage((), (), (), None, True),
        lambda: ProviderBalance("a", NOW.replace(tzinfo=None), USD, None),
        lambda: ProviderBalance("a", NOW, 0.0, None),  # type: ignore[arg-type]
        lambda: ProviderBalance("a", NOW, USD, EUR),
        lambda: Position(FUND, 1.5, None, None, None),  # type: ignore[arg-type]
        lambda: Position(FUND, Decimal("NaN"), None, None, None),
        lambda: Position(FUND, Decimal(1), USD, None, EUR),
        lambda: PositionSnapshot("a", NOW.replace(tzinfo=None), True, ()),
        lambda: PositionSnapshot("a", NOW, True, (HELD, HELD)),
        lambda: ProviderAccount("a", "n", ProviderAccountType.SAVINGS, "ZZZ"),
        lambda: ProviderAccount(
            "a", "n", ProviderAccountType.SAVINGS, "USD", "123456789"
        ),
    ],
)
def test_invalid_values_are_refused(build: Callable[[], object]) -> None:
    with pytest.raises((TypeError, ValueError)):
        build()


def test_full_account_numbers_stay_out_of_errors() -> None:
    with pytest.raises(ValueError) as error:
        ProviderAccount("a", "n", ProviderAccountType.SAVINGS, "USD", "123456789")
    assert "123456789" not in str(error.value)


def test_errors_survive_a_copy() -> None:
    error = ProviderUnavailable(timedelta(seconds=30))
    copied = pickle.loads(pickle.dumps(error))
    assert (str(copied), copied.retry_after) == (error.message, error.retry_after)


def test_secrets_do_not_leak_when_printed_or_serialized() -> None:
    link = Link(Connection("c", "i", "Bank", frozenset()), Secret("token-value"))
    assert link.credential.reveal() == "token-value"
    assert "token-value" not in f"{link} {link!r} {asdict(link)}"
    with pytest.raises(TypeError):
        json.dumps(asdict(link)["credential"])
