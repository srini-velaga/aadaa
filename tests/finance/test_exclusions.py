"""Why a row is left out of the totals must agree with the totals themselves."""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

import pytest
from financial_core.accounts import Account, AccountType, Money
from financial_core.cash_flow import TransferDecision, TransferPair, cash_flow
from financial_core.exclusions import Exclusion, ExclusionKind, explain
from financial_core.ledger import Category, Transaction

OWNER = UUID(int=1)
CHECKING, SAVINGS, CARD, LOAN, EURO = (UUID(int=i) for i in range(101, 106))
ACCOUNTS = [
    Account(OWNER, CHECKING, AccountType.CHECKING, "USD", None),
    Account(OWNER, SAVINGS, AccountType.SAVINGS, "USD", None),
    Account(OWNER, CARD, AccountType.CREDIT_CARD, "USD", None),
    Account(OWNER, LOAN, AccountType.LOAN, "USD", None),
    Account(OWNER, EURO, AccountType.CASH, "EUR", None),
]
T, C = Category.TRANSFER, Category.CARD_PAYMENT


def row(
    i: int,
    account: UUID,
    amount: str,
    category: Category | None,
    *,
    pending: bool = False,
    override: Category | None = None,
) -> Transaction:
    return Transaction(
        owner_id=OWNER,
        id=UUID(int=i),
        account_id=account,
        amount=Money(Decimal(amount), "EUR" if account == EURO else "USD"),
        posted_on=date(2026, 3, 1) + timedelta(days=i % 3),
        pending=pending,
        merchant=None,
        provider_category=category,
        user_category=override,
    )


ROWS = [
    row(1, CHECKING, "-300", T),
    row(2, SAVINGS, "300", T),
    # Providers often call a card payment a transfer. It is one if a card got it.
    row(3, CHECKING, "-75", T),
    row(4, CARD, "75", T),
    # A cash advance leaves a card, so it pays nothing off.
    row(5, CARD, "-40", T),
    row(6, CHECKING, "40", T),
    # No other side is known for these.
    row(7, CHECKING, "-120", T),
    row(8, CHECKING, "-90", C),
    row(9, CARD, "65", T),
    # The owner says these two match, although the money went to a loan.
    row(10, CHECKING, "-500", C),
    row(11, LOAN, "500", None),
    row(12, CARD, "-6.75", Category.DINING, pending=True),
    row(13, CHECKING, "-8", T, pending=True),
    row(14, EURO, "-3.10", Category.TRAVEL),
    row(15, CHECKING, "20", None),
    row(21, CHECKING, "35", None, override=Category.RECEIVED_FROM_PEOPLE),
    # Everything below counts.
    row(16, CHECKING, "2450", Category.INCOME),
    row(17, CARD, "-82.37", Category.GROCERIES),
    row(18, CARD, "20.25", Category.SHOPPING),
    row(19, CHECKING, "-9", None),
    row(20, CHECKING, "-33", C, override=Category.HOUSING),
]
DECISIONS = [TransferDecision(TransferPair(UUID(int=10), UUID(int=11)), True)]


def exclusions(
    accounts: list[Account],
    rows: list[Transaction],
    decisions: list[TransferDecision] | None = None,
) -> dict[UUID, Exclusion]:
    return explain(cash_flow(OWNER, accounts, rows, decisions or []), accounts, rows)


def test_every_reason() -> None:
    found = exclusions(ACCOUNTS, ROWS, DECISIONS)
    transfer, card = ExclusionKind.INTERNAL_TRANSFER, ExclusionKind.CARD_PAYMENT
    assert {i.int: (e.kind, e.counterpart_account_id) for i, e in found.items()} == {
        1: (transfer, SAVINGS),
        2: (transfer, CHECKING),
        3: (card, CARD),
        4: (card, CHECKING),
        5: (transfer, CHECKING),
        6: (transfer, CARD),
        7: (transfer, None),
        8: (card, None),
        9: (card, None),
        10: (transfer, LOAN),
        11: (transfer, CHECKING),
        12: (ExclusionKind.PENDING, None),
        13: (ExclusionKind.PENDING, None),
        14: (ExclusionKind.UNSUPPORTED_CURRENCY, None),
        15: (ExclusionKind.UNCATEGORIZED, None),
        21: (ExclusionKind.NOT_COUNTED_CATEGORY, None),
    }


def test_an_own_category_that_does_not_count_is_the_reason() -> None:
    own = {"user_category": T, "user_own_category": UUID(int=900)}
    rows = [replace(r, **own) if r.id.int in (1, 16) else r for r in ROWS]  # type: ignore[arg-type]
    found = exclusions(ACCOUNTS, rows, DECISIONS)
    assert found[UUID(int=16)] == Exclusion(ExclusionKind.NOT_COUNTED_CATEGORY)
    # A transfer that matches is still one.
    assert found[UUID(int=1)] == Exclusion(ExclusionKind.INTERNAL_TRANSFER, SAVINGS)
    # Nobody has to look for the other side.
    assert UUID(int=16) not in cash_flow(OWNER, ACCOUNTS, rows).one_sided


def test_rows_without_a_reason_add_up_to_the_totals() -> None:
    found = exclusions(ACCOUNTS, ROWS, DECISIONS)
    flow = cash_flow(OWNER, ACCOUNTS, ROWS, DECISIONS)
    counted = sum(
        (r.amount.amount for r in ROWS if r.id not in found), start=Decimal(0)
    )
    assert counted == flow.income.amount - flow.spending.amount != 0


def test_a_matched_transfer_in_another_currency_names_its_other_side() -> None:
    other = Account(OWNER, UUID(int=106), AccountType.SAVINGS, "EUR", None)
    pair = [row(1, EURO, "-10", T), row(2, EURO, "10", T)]
    pair[1] = Transaction(**{**vars(pair[1]), "account_id": other.id})
    assert exclusions([*ACCOUNTS, other], pair) == {
        UUID(int=1): Exclusion(ExclusionKind.INTERNAL_TRANSFER, other.id),
        UUID(int=2): Exclusion(ExclusionKind.INTERNAL_TRANSFER, EURO),
    }


@pytest.mark.parametrize("left_out", ROWS, ids=lambda r: str(r.id.int))
def test_leaving_a_row_out_changes_nothing_else(left_out: Transaction) -> None:
    before = exclusions(ACCOUNTS, ROWS, DECISIONS)
    rows = [replace(r, left_out=True) if r == left_out else r for r in ROWS]
    after = exclusions(ACCOUNTS, rows, DECISIONS)
    assert after == before | {left_out.id: Exclusion(ExclusionKind.LEFT_OUT_BY_OWNER)}
    # Only the row's own amount goes, and nothing if it did not count before.
    counted = Decimal(0) if left_out.id in before else left_out.amount.amount
    old = cash_flow(OWNER, ACCOUNTS, ROWS, DECISIONS)
    new = cash_flow(OWNER, ACCOUNTS, rows, DECISIONS)
    assert old.net.amount - new.net.amount == counted
    assert new.transfers == old.transfers
