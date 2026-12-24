"""Which incoming rows the owner should look at before importing them."""

from datetime import date
from decimal import Decimal
from uuid import UUID

from financial_core.accounts import Money
from financial_core.imports import Duplicate, ImportRow, find_duplicates
from financial_core.ledger import Transaction

DAY = date(2026, 3, 1)


def incoming(
    line: int, amount: str = "-5", merchant: str | None = "Cafe", day: date = DAY
) -> ImportRow:
    money = Money(Decimal(amount), "USD")
    return ImportRow(
        line=line, last_line=line, posted_on=day, amount=money, merchant=merchant
    )


def stored(i: int, amount: str = "-5", merchant: str | None = "Cafe") -> Transaction:
    return Transaction(
        owner_id=UUID(int=1),
        id=UUID(int=i),
        account_id=UUID(int=2),
        amount=Money(Decimal(amount), "USD"),
        posted_on=DAY,
        pending=False,
        merchant=merchant,
        provider_category=None,
    )


def test_a_stored_row_explains_only_one_incoming_row() -> None:
    rows = [incoming(2), incoming(3)]
    assert find_duplicates(rows, [stored(1)]) == {
        2: Duplicate("Cafe", transaction_id=UUID(int=1)),
        3: Duplicate("Cafe", line=2),
    }
    both = find_duplicates(rows, [stored(1), stored(2)])
    assert {d.transaction_id for d in both.values()} == {UUID(int=1), UUID(int=2)}


def test_the_same_merchant_is_preferred_and_a_different_one_still_flagged() -> None:
    ledger = [stored(1, merchant="CAFE  "), stored(2, merchant="Parking")]
    rows = [incoming(2, merchant=None), incoming(3, "-5.00", "cafe")]
    assert find_duplicates(rows, ledger) == {
        2: Duplicate("Parking", transaction_id=UUID(int=2)),
        3: Duplicate("CAFE  ", transaction_id=UUID(int=1)),
    }


def test_repeats_within_a_file_need_the_same_merchant() -> None:
    rows = [incoming(2), incoming(3, merchant="Parking"), incoming(4), incoming(5)]
    assert find_duplicates(rows, []) == {
        4: Duplicate("Cafe", line=2),
        5: Duplicate("Cafe", line=2),
    }


def test_other_days_amounts_and_signs_are_not_duplicates() -> None:
    rows = [incoming(2, "5"), incoming(3, "-5.01"), incoming(4, day=date(2026, 3, 2))]
    assert find_duplicates(rows, [stored(1)]) == {}
