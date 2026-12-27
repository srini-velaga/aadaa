"""Names for transactions that neither the owner nor the source has named.

They come last, and are no answer to whether something is a transfer. See ADR 0040.
"""

import re
from collections.abc import Mapping
from decimal import Decimal

from financial_core.ledger import Category

_PEOPLE = re.compile(r"\b(zelle|venmo|cash ?app|apple cash)\b")
_REWARD = re.compile(
    r"\bcash ?back\b|\b(cash|points?|rewards?)\b.*\bredemption\b"
    r"|\bredemption\b.*\b(cash|points?|rewards?)\b"
)
# Money that comes back was neither sent by a person nor earned.
_RETURNED = re.compile(r"\b(refund|return|revers)")
_CASH = re.compile(r"\b(atm|cash)\b.*\bwithdra|\bwithdra.*\b(atm|cash)\b")
_FEE = re.compile(r"\bfees?\b")
# A check has a number. Without one, the word can be part of a name.
_CHECK = re.compile(r"^check( paid)?( no\.?| number)? ?#? ?\d+\b")

# Plaid's detailed codes, stored with a transaction since ADR 0028.
_SPENT: Mapping[str, Category] = {
    "LOAN_PAYMENTS_BNPL": Category.LOAN_PAYMENTS,
    "LOAN_PAYMENTS_CAR_PAYMENT": Category.LOAN_PAYMENTS,
    "LOAN_PAYMENTS_CASH_ADVANCES": Category.LOAN_PAYMENTS,
    "LOAN_PAYMENTS_EWA": Category.LOAN_PAYMENTS,
    "LOAN_PAYMENTS_MORTGAGE_PAYMENT": Category.LOAN_PAYMENTS,
    "LOAN_PAYMENTS_OTHER_PAYMENT": Category.LOAN_PAYMENTS,
    "LOAN_PAYMENTS_PERSONAL_LOAN_PAYMENT": Category.LOAN_PAYMENTS,
    "LOAN_PAYMENTS_STUDENT_LOAN_PAYMENT": Category.LOAN_PAYMENTS,
    "TRANSFER_OUT_WITHDRAWAL": Category.CASH_AND_CHECKS,
}
_DOUBTED = frozenset({"LOW", "UNKNOWN"})


def automatic_category(
    description: str | None,
    amount: Decimal,
    detail: str | None = None,
    confidence: str | None = None,
) -> Category | None:
    """Name a transaction without a category. None if nothing clear says what it is.

    The detail is the source's own finer category, and the confidence how sure it is.
    """
    text = " ".join((description or "").lower().split())
    if amount > 0:
        if _RETURNED.search(text):
            return None
        if _PEOPLE.search(text):
            return Category.RECEIVED_FROM_PEOPLE
        return Category.INCOME if _REWARD.search(text) else None
    if amount == 0:
        return None
    if _PEOPLE.search(text):
        return Category.SENT_TO_PEOPLE
    if _CHECK.search(text) or (_CASH.search(text) and not _FEE.search(text)):
        return Category.CASH_AND_CHECKS
    return None if confidence in _DOUBTED else _SPENT.get(detail or "")
