"""Checks on the generated demo portfolio that need no database."""

from datetime import date
from decimal import Decimal
from uuid import UUID

from financial_core.investments import AccountValue, allocate

from database.demo import DEMO
from database.portfolio import BROKERAGE, SOLD, UNPRICED, snapshots, values

ROWS = snapshots()


def test_portfolio_is_repeatable() -> None:
    assert snapshots() == ROWS and values() == values()
    assert {(r.owner_id, r.account_id) for r in ROWS} == {(DEMO, BROKERAGE)}
    # Hosted rows were stored under this ID before the names became readable.
    assert UNPRICED.name == "Private note"
    assert UNPRICED.id == UUID("8a69df38-e0d0-5a92-82f7-d964c45c98a8")
    # Every month end that the other accounts have, so no chart has a gap here.
    days = [r.as_of.date() for r in ROWS]
    assert days[0] == date(2024, 12, 31) and days[-1] == date(2025, 12, 31)
    assert len(set(days)) == 13
    assert [v.as_of for v in values()] == [*days, date(2026, 1, 1)]


def test_one_position_is_sold_for_cash() -> None:
    held = [SOLD.id in {p.security.id for p in r.positions} for r in ROWS]
    sold = held.index(False)
    assert 0 < sold and not any(held[sold:])
    before, after = ROWS[sold - 1].cash, ROWS[sold].cash
    assert before is not None and after is not None and after.amount > before.amount


def test_one_position_is_unpriced_and_lowers_coverage() -> None:
    for row, value in zip(ROWS, values(), strict=False):
        reported = AccountValue(DEMO, BROKERAGE, row.as_of, value.value)
        result = allocate(row, reported)
        assert [p.security for p in result.unpriced] == [UNPRICED]
        assert not result.unsupported and not result.cash_unavailable
        assert result.coverage is not None
        assert Decimal("0.8") < result.coverage < 1
        assert sum(s.share or 0 for s in result.slices) == 1
