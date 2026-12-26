"""An account that was typed in and that a bank brought later. Only one counts."""

from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

import pytest
from financial_core.accounts import Account, AccountType, Money
from financial_core.cash_flow import TransferDecision, TransferPair, cash_flow
from financial_core.ledger import Category, Transaction
from financial_core.overview import (
    DatedBalance,
    DayTotals,
    monthly_cash_flow,
    net_worth_by_day,
    net_worth_change,
)

OWNER, TYPED, BANK, OTHER = (UUID(int=i) for i in range(1, 5))
# 9 PM in New York, when it is the 21st in UTC already.
EVENING = datetime(2026, 12, 21, 2, tzinfo=UTC)
DAYS = [date(2026, 12, day) for day in range(18, 24)]


def account(id: UUID, kind: AccountType = AccountType.SAVINGS) -> Account:
    return Account(OWNER, id, kind, "USD", None)


def pair(kind: AccountType = AccountType.SAVINGS) -> list[Account]:
    typed = replace(account(TYPED, kind), archived_at=EVENING, continued_by=BANK)
    return [typed, account(BANK, kind)]


def entry(id: UUID, day: int, amount: int | None) -> DatedBalance:
    known = None if amount is None else Decimal(amount)
    return DatedBalance(id, date(2026, 12, day), known)


def totals(accounts: list[Account], *balances: DatedBalance) -> list[DayTotals]:
    return net_worth_by_day(OWNER, accounts, balances, DAYS)


def amounts(found: list[DayTotals]) -> list[int | None]:
    return [None if day.total is None else int(day.total.amount) for day in found]


@pytest.mark.parametrize("first", range(18, 24))
def test_every_day_counts_one_of_the_two(first: int) -> None:
    """Whenever the bank's first balance is from, also before the owner answered."""
    found = totals(pair(), entry(TYPED, 1, 100), entry(BANK, first, 107))
    assert amounts(found) == [107 if day.day >= first else 100 for day in DAYS]
    for day in found:
        assert day.included == {BANK if day.day.day >= first else TYPED}
        assert not day.partial
    # The owner chose on 2026-12-26 that what they typed and what the bank says are
    # not compared.
    change = net_worth_change(found[0], found[-1])
    assert (change.amount is None) is (first > 18)


def test_the_typed_in_balance_counts_until_the_bank_tells_one() -> None:
    typed = entry(TYPED, 1, 100)
    assert amounts(totals(pair(), typed)) == [100] * 6
    # Unknown is not a balance.
    unknown = entry(BANK, 19, None)
    assert amounts(totals(pair(), typed, unknown)) == [100] * 6
    found = totals(pair(), typed, unknown, entry(BANK, 21, 7), entry(BANK, 23, None))
    assert amounts(found) == [100, 100, 100, 7, 7, None]
    assert found[-1].gaps == (BANK,)


def test_a_typed_in_account_without_a_balance_is_the_one_missing() -> None:
    found = totals(pair(), entry(BANK, 20, 7))
    assert amounts(found) == [None, None, 7, 7, 7, 7]
    assert [day.unavailable for day in found[1:3]] == [(TYPED,), ()]


def test_what_was_typed_for_the_banks_days_does_not_count() -> None:
    late = [entry(TYPED, day, 50) for day in (20, 22)]
    found = totals(pair(), entry(TYPED, 1, 100), *late, entry(BANK, 20, 7))
    assert amounts(found) == [100, 100, 7, 7, 7, 7]


def test_a_debt_stays_a_debt() -> None:
    found = totals(
        pair(AccountType.CREDIT_CARD), entry(TYPED, 1, 100), entry(BANK, 20, 90)
    )
    assert amounts(found) == [-100, -100, -90, -90, -90, -90]


def test_archiving_the_banks_account_ends_both() -> None:
    typed, bank = pair()
    archived = replace(bank, archived_at=datetime(2026, 12, 22, 12, tzinfo=UTC))
    found = totals([typed, archived], entry(TYPED, 1, 100))
    assert amounts(found) == [100, 100, 100, 100, None, None]


@pytest.mark.parametrize(
    "bank",
    [
        account(BANK, AccountType.LOAN),
        replace(account(BANK), currency="EUR"),
        account(OTHER),
        replace(account(BANK), continued_by=OTHER),
    ],
)
def test_only_accounts_that_can_be_one_are_joined(bank: Account) -> None:
    with pytest.raises(ValueError):
        totals([pair()[0], bank], entry(TYPED, 1, 100))


def row(id: int, account_id: UUID, amount: int, day: date) -> Transaction:
    return Transaction(
        owner_id=OWNER,
        id=UUID(int=id),
        account_id=account_id,
        amount=Money(Decimal(amount), "USD"),
        posted_on=day,
        pending=False,
        merchant="Synthetic shop",
        provider_category=Category.SHOPPING if amount < 0 else Category.INCOME,
    )


def test_cash_flow_covers_the_months_of_both() -> None:
    months = [date(2026, 10, 1), date(2026, 11, 1)]
    rows = [
        row(1, TYPED, -10, date(2026, 10, 5)),
        row(2, BANK, -20, date(2026, 11, 5)),
    ]
    found = monthly_cash_flow(OWNER, pair(), rows, [], months, date(2026, 12, 22))
    assert found.included == (BANK,) and not found.unavailable
    assert [month.partial for month in found.months] == [False, False]
    assert found.total is not None and found.total.spending.amount == 30


def test_the_two_have_no_transfers_between_them() -> None:
    day = date(2026, 11, 5)
    rows = [
        replace(row(1, TYPED, -10, day), provider_category=Category.TRANSFER),
        replace(row(2, BANK, 10, day), provider_category=Category.TRANSFER),
    ]
    accepted = TransferDecision(TransferPair(rows[0].id, rows[1].id), True)
    for answers in ([], [accepted]):
        flow = cash_flow(OWNER, pair(), rows, answers)
        assert not flow.transfers.matched and not flow.transfers.review
        assert set(flow.one_sided) == {rows[0].id, rows[1].id}
