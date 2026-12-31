"""Checks on the generated demo portfolio that need no database."""

from datetime import date
from decimal import Decimal
from itertools import pairwise
from uuid import UUID

from financial_core.investments import AccountValue, allocate

from database.demo import DEMO
from database.history import BROKERAGE, month_ends, transactions
from database.portfolio import BONDS, STOCKS, WORLD, snapshots, values

ROWS = snapshots()


def test_portfolio_is_repeatable() -> None:
    assert snapshots() == ROWS and values() == values()
    assert {(r.owner_id, r.account_id) for r in ROWS} == {(DEMO, BROKERAGE)}
    # Hosted rows were stored under this ID before the names became readable.
    assert STOCKS.id == UUID("842a6e92-6166-5361-8db1-c4d6a84dc8cd")
    # Every month end that the other accounts have, so no chart has a gap here.
    assert [r.as_of.date() for r in ROWS] == month_ends()


def test_every_holding_has_a_price_and_explains_the_reported_value() -> None:
    reported = {v.as_of: v.value for v in values()}
    for row in ROWS:
        value = AccountValue(DEMO, BROKERAGE, row.as_of, reported[row.as_of.date()])
        result = allocate(row, value)
        assert not (result.unpriced or result.unsupported or result.cash_unavailable)
        assert result.coverage == 1
        assert sum(s.share or 0 for s in result.slices) == 1
        assert row.cash is not None and row.cash.amount > 0
    last = ROWS[-1]
    assert [
        (p.security, p.quantity, p.value.amount) for p in last.positions if p.value
    ] == [
        (STOCKS, Decimal(105), Decimal(10500)),
        (WORLD, Decimal(70), Decimal(4200)),
        (BONDS, Decimal(40), Decimal(2400)),
    ]
    assert last.cash is not None and last.cash.amount == Decimal("686.20")
    assert reported[date(2026, 1, 1)].amount == Decimal("17786.20")


def test_deposits_pay_for_what_was_bought() -> None:
    for before, after in pairwise(ROWS):
        assert before.cash is not None and after.cash is not None
        held = {p.security: p.quantity for p in before.positions}
        paid = sum(
            (p.quantity - held[p.security]) * p.price.amount
            for p in after.positions
            if p.price
        )
        deposited = sum(
            r.amount.amount
            for r in transactions()
            if r.account_id == BROKERAGE
            and before.as_of.date() < r.posted_on <= after.as_of.date()
        )
        assert before.cash.amount + deposited - paid == after.cash.amount


def test_the_day_of_the_last_deposit_counts_it() -> None:
    *_, november, deposit, december, new_year = values()
    assert (november.as_of, deposit.as_of) == (date(2025, 11, 30), date(2025, 12, 19))
    assert deposit.value.amount == november.value.amount + 1800
    assert december.value == new_year.value
