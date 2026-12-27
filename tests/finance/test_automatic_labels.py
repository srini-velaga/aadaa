"""Labels for what neither the owner nor the source has named. See ADR 0040."""

from decimal import Decimal

import pytest
from financial_core.automatic_labels import automatic_category
from financial_core.ledger import Category

SENT = Category.SENT_TO_PEOPLE
RECEIVED = Category.RECEIVED_FROM_PEOPLE
CASH = Category.CASH_AND_CHECKS
LOAN = Category.LOAN_PAYMENTS
OUT, IN = Decimal("-40"), Decimal("40")


@pytest.mark.parametrize(
    ("description", "amount", "expected"),
    [
        ("Zelle payment to J. Rivera 99812345", OUT, SENT),
        ("ZELLE TO MAPLE STREET", OUT, SENT),
        ("VENMO PAYMENT 1034", OUT, SENT),
        ("Cash App*Sam", OUT, SENT),
        ("Zelle payment from J. Rivera", IN, RECEIVED),
        ("VENMO CASHOUT", IN, RECEIVED),
        # Money that came back was not sent by a person.
        ("Zelle payment returned", IN, None),
        ("CASH REDEMPTION", IN, Category.INCOME),
        ("Rewards redemption", IN, Category.INCOME),
        ("CASHBACK BONUS", IN, Category.INCOME),
        ("Cash back reward", IN, Category.INCOME),
        # Paying for it, or giving it back, is no income.
        ("CASH REDEMPTION", OUT, None),
        ("Cash redemption reversal", IN, None),
        ("Bond fund redemption", IN, None),
        ("ATM WITHDRAWAL 0012 MAIN ST", OUT, CASH),
        ("WITHDRAWAL ATM 0012", OUT, CASH),
        ("Cash withdrawal", OUT, CASH),
        ("ATM withdrawal fee", OUT, None),
        ("CHECK 1042", OUT, CASH),
        ("Check # 1042", OUT, CASH),
        ("CHECK PAID #1042", OUT, CASH),
        ("Check deposit 1042", IN, None),
        ("Checkers 1042", OUT, None),
        ("Check into fitness 24", OUT, None),
        ("Corner shop", OUT, None),
        ("Gazelle sports", OUT, None),
        (None, OUT, None),
        ("Zelle", Decimal(0), None),
    ],
)
def test_the_description_decides(
    description: str | None, amount: Decimal, expected: Category | None
) -> None:
    assert automatic_category(description, amount) == expected


@pytest.mark.parametrize(
    ("detail", "amount", "expected"),
    [
        ("LOAN_PAYMENTS_MORTGAGE_PAYMENT", OUT, LOAN),
        ("LOAN_PAYMENTS_CAR_PAYMENT", OUT, LOAN),
        # The other side of it, in the loan's own account.
        ("LOAN_PAYMENTS_MORTGAGE_PAYMENT", IN, None),
        ("TRANSFER_OUT_WITHDRAWAL", OUT, CASH),
        ("TRANSFER_IN_DEPOSIT", IN, None),
        ("LOAN_DISBURSEMENTS_PERSONAL", IN, None),
        ("TRANSFER_OUT_WIRE", OUT, None),
        # An app is not always a person.
        ("TRANSFER_OUT_TRANSFER_OUT_FROM_APPS", OUT, None),
        ("SOMETHING_NEW", OUT, None),
    ],
)
def test_the_banks_detail_decides_where_the_words_do_not(
    detail: str, amount: Decimal, expected: Category | None
) -> None:
    assert automatic_category("Synthetic", amount, detail, "HIGH") == expected


def test_the_words_come_before_the_detail() -> None:
    detail = "TRANSFER_OUT_WITHDRAWAL"
    assert automatic_category("Zelle to Sam", OUT, detail, "VERY_HIGH") == SENT


@pytest.mark.parametrize(
    ("confidence", "expected"),
    [("VERY_HIGH", LOAN), ("MEDIUM", LOAN), (None, LOAN), ("LOW", None)],
)
def test_a_detail_that_the_bank_doubts_is_not_used(
    confidence: str | None, expected: Category | None
) -> None:
    detail = "LOAN_PAYMENTS_CAR_PAYMENT"
    assert automatic_category("Synthetic", OUT, detail, confidence) == expected
    assert automatic_category("Synthetic", OUT, detail, "UNKNOWN") is None
