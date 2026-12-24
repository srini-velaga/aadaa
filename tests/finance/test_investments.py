"""RKI-36 acceptance checks on synthetic positions."""

from dataclasses import fields, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal, localcontext
from fractions import Fraction
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from financial_core.accounts import Account, AccountType, Money, usd_net_worth
from financial_core.investments import (
    AccountValue,
    BalanceChange,
    HoldingsSnapshot,
    Position,
    Security,
    allocate,
    apply_snapshot,
    balance_change,
)

OWNER = UUID(int=1)
BROKERAGE = UUID(int=10)
MONDAY = datetime(2026, 1, 5, 21, tzinfo=UTC)
TUESDAY = MONDAY + timedelta(days=1)

FUND = Security(UUID(int=101), "Synthetic Index Fund", "SYNX")
BOND = Security(UUID(int=102), "Synthetic Bond", None)
STOCK = Security(UUID(int=103), "Synthetic Stock", "SYNS")


def usd(amount: str) -> Money:
    return Money(Decimal(amount), "USD")


def position(security: Security, quantity: str, price: str | None) -> Position:
    return Position(security, Decimal(quantity), usd(price) if price else None)


def snapshot(
    *positions: Position,
    as_of: datetime = MONDAY,
    cash: Money | None = None,
    complete: bool = True,
    account_id: UUID = BROKERAGE,
    owner_id: UUID = OWNER,
) -> HoldingsSnapshot:
    return HoldingsSnapshot(
        owner_id, account_id, as_of, "USD", positions, cash, complete=complete
    )


def reported(
    amount: str | None,
    as_of: datetime = MONDAY,
    account_id: UUID = BROKERAGE,
    owner_id: UUID = OWNER,
) -> AccountValue:
    value = usd(amount) if amount is not None else None
    return AccountValue(owner_id, account_id, as_of, value)


def test_position_value_is_exact() -> None:
    with localcontext() as ctx:
        ctx.prec = 3
        held = position(FUND, "1234567.123456789", "98765.4321")
        assert held.value == usd("121932555404.6638112635269")
    ones = "1" * 20
    assert position(FUND, ones, ones).value == usd(str(int(ones) ** 2))
    assert position(FUND, "2", None).value is None
    assert position(FUND, "2", "0").value == usd("0")


@pytest.mark.parametrize("quantity", ["0", "NaN", "Infinity"])
def test_position_rejects_unusable_quantity(quantity: str) -> None:
    with pytest.raises(ValueError):
        position(FUND, quantity, "1")


def test_position_rejects_float_quantity_and_negative_price() -> None:
    with pytest.raises(TypeError):
        Position(FUND, 0.1, None)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        position(FUND, "1", "-1")


def test_snapshot_rejects_ambiguous_input() -> None:
    held = position(FUND, "1", "10")
    with pytest.raises(ValueError):
        snapshot(held, position(FUND, "2", "10"))
    with pytest.raises(ValueError):
        snapshot(held, as_of=datetime(2026, 1, 5))
    with pytest.raises(ValueError):
        snapshot(held, cash=Money(Decimal(1), "EUR"))
    with pytest.raises(ValueError):
        HoldingsSnapshot(OWNER, BROKERAGE, MONDAY, "ZZZ", (), None, complete=True)


def test_complete_snapshot_closes_sold_positions() -> None:
    before = snapshot(position(FUND, "3", "100"), position(STOCK, "1", "50"))
    after = snapshot(position(FUND, "3", "110"), as_of=TUESDAY)
    assert apply_snapshot(before, after) == after
    sold_everything = snapshot(as_of=TUESDAY, cash=usd("350"))
    assert apply_snapshot(before, sold_everything) == sold_everything


def test_incomplete_snapshot_keeps_earlier_holdings() -> None:
    before = snapshot(position(FUND, "3", "100"), position(STOCK, "1", "50"))
    failed_page = snapshot(
        position(FUND, "4", "110"), as_of=TUESDAY, cash=usd("9"), complete=False
    )
    kept = apply_snapshot(before, failed_page)
    assert kept == before
    assert kept is not None and kept.as_of == MONDAY
    # Without earlier holdings the answer is unknown, not an empty account.
    assert apply_snapshot(None, failed_page) is None


def test_replayed_and_late_snapshots_are_safe() -> None:
    monday = snapshot(position(STOCK, "1", "50"))
    tuesday = snapshot(as_of=TUESDAY, cash=usd("50"))
    assert apply_snapshot(None, monday) == monday
    assert apply_snapshot(tuesday, tuesday) == tuesday
    assert apply_snapshot(tuesday, monday) == tuesday


def test_conflicting_snapshots_for_one_instant_are_rejected() -> None:
    held = snapshot(position(FUND, "1", "10"), position(STOCK, "1", "50"))
    # Accepting either would let a replay reopen a closed position.
    with pytest.raises(ValueError):
        apply_snapshot(held, snapshot())
    with pytest.raises(ValueError):
        apply_snapshot(snapshot(), held)
    with pytest.raises(ValueError):
        apply_snapshot(snapshot(cash=usd("1")), snapshot(cash=usd("2")))
    reordered = snapshot(*reversed(held.positions))
    assert apply_snapshot(held, reordered) == held
    renamed = snapshot(
        position(replace(FUND, symbol="NEWX"), "1", "10"), position(STOCK, "1", "50")
    )
    assert apply_snapshot(held, renamed) == held
    assert apply_snapshot(held, snapshot(complete=False)) == held


@pytest.mark.parametrize(("quantity", "price"), [("2", "10"), ("1", "11"), ("1", None)])
def test_same_instant_quantity_or_price_conflict_is_rejected(
    quantity: str, price: str | None
) -> None:
    held = snapshot(position(FUND, "1", "10"))
    with pytest.raises(ValueError):
        apply_snapshot(held, snapshot(position(FUND, quantity, price)))


def test_instants_are_ordered_across_a_repeated_local_hour() -> None:
    # 01:50 EDT is 20 minutes before 01:10 EST on the night clocks go back.
    zone = ZoneInfo("America/New_York")
    first = datetime(2026, 11, 1, 1, 50, tzinfo=zone)
    second = datetime(2026, 11, 1, 1, 10, tzinfo=zone, fold=1)
    held = snapshot(position(FUND, "1", "10"), as_of=first)
    sold = snapshot(as_of=second)
    assert apply_snapshot(held, sold) == sold
    assert apply_snapshot(sold, held) == sold
    change = balance_change(reported("1", first), reported("3", second))
    assert change.change == usd("2")
    assert change.end - change.start == timedelta(minutes=20)


def test_snapshot_never_crosses_accounts_or_owners() -> None:
    current = snapshot()
    with pytest.raises(ValueError):
        apply_snapshot(current, snapshot(as_of=TUESDAY, account_id=UUID(int=11)))
    with pytest.raises(ValueError):
        apply_snapshot(current, snapshot(as_of=TUESDAY, owner_id=UUID(int=2)))
    with pytest.raises(ValueError):
        apply_snapshot(snapshot(complete=False), snapshot(as_of=TUESDAY))


def test_allocation_reports_unpriced_positions_and_coverage() -> None:
    bond = position(BOND, "2", None)
    holdings = snapshot(
        position(FUND, "3", "100"), bond, position(STOCK, "1", "50"), cash=usd("50")
    )
    result = allocate(holdings, reported("500"))
    assert [(s.security, s.value, s.share) for s in result.slices] == [
        (FUND, usd("300"), Fraction(3, 4)),
        (STOCK, usd("50"), Fraction(1, 8)),
        (None, usd("50"), Fraction(1, 8)),
    ]
    assert result.unpriced == (bond,)
    assert result.valued == usd("400")
    assert result.coverage == Fraction(4, 5)
    assert not result.cash_unavailable
    later = allocate(holdings, reported("500", TUESDAY))
    assert later.as_of == MONDAY
    assert later.account_value == reported("500", TUESDAY)


def test_other_currencies_are_reported_not_converted() -> None:
    foreign = Position(STOCK, Decimal(1), Money(Decimal(70), "EUR"))
    result = allocate(
        snapshot(position(FUND, "1", "30"), foreign, cash=usd("0")), reported("100")
    )
    assert result.unsupported == (foreign,)
    assert result.valued == usd("30")
    assert result.coverage == Fraction(3, 10)


def test_unknown_amounts_stay_unknown() -> None:
    holdings = snapshot(position(BOND, "2", None))
    result = allocate(holdings, reported("500"))
    assert result.slices == ()
    assert result.valued is None
    assert result.coverage == 0
    assert result.cash_unavailable
    for missing in (None, reported(None)):
        priced = allocate(snapshot(position(FUND, "1", "10")), missing)
        assert priced.valued == usd("10")
        assert priced.coverage is None
    # A measured zero is known, but gives no base for a percentage.
    empty = allocate(snapshot(cash=usd("0")), reported("0"))
    assert (empty.valued, empty.coverage) == (usd("0"), None)
    assert [s.share for s in empty.slices] == [None]


def test_coverage_is_never_clamped_and_debt_keeps_its_sign() -> None:
    over = allocate(snapshot(position(FUND, "1", "101")), reported("100"))
    assert over.coverage == Fraction(101, 100)
    margin = allocate(
        snapshot(position(FUND, "1", "150"), cash=usd("-50")), reported("100")
    )
    assert [s.share for s in margin.slices] == [Fraction(3, 2), Fraction(-1, 2)]
    assert margin.coverage == 1
    short = allocate(snapshot(position(FUND, "-1", "150")), reported("100"))
    assert short.valued == usd("-150")
    assert short.slices[0].share is None
    assert short.coverage is None
    overdrawn = allocate(snapshot(position(FUND, "1", "10")), reported("-5"))
    assert overdrawn.coverage is None


def test_allocation_rejects_mismatched_inputs() -> None:
    with pytest.raises(ValueError):
        allocate(snapshot(complete=False), reported("1"))
    with pytest.raises(ValueError):
        allocate(snapshot(), reported("1", account_id=UUID(int=11)))
    with pytest.raises(ValueError):
        allocate(snapshot(), reported("1", owner_id=UUID(int=2)))
    euros = AccountValue(OWNER, BROKERAGE, MONDAY, Money(Decimal(1), "EUR"))
    with pytest.raises(ValueError):
        allocate(snapshot(), euros)


def test_brokerage_value_and_positions_are_never_added() -> None:
    value = reported("500")
    result = allocate(snapshot(position(FUND, "4", "100"), cash=usd("100")), value)
    assert result.account_value == value
    assert result.valued == usd("500")
    # Net worth takes the reported brokerage value once. SAVINGS stands in for
    # an asset account until RKI-33 adds the investment type.
    assert value.value is not None
    accounts = [
        Account(OWNER, UUID(int=1), AccountType.CHECKING, "USD", Decimal(1000)),
        Account(OWNER, BROKERAGE, AccountType.SAVINGS, "USD", value.value.amount),
        Account(OWNER, UUID(int=2), AccountType.CREDIT_CARD, "USD", Decimal(200)),
    ]
    assert usd_net_worth(OWNER, accounts).total == usd("1300")
    # Positions never stand in for a missing account value.
    unknown = allocate(snapshot(position(FUND, "4", "100")), reported(None))
    assert unknown.account_value == reported(None)


def test_balance_change_is_not_a_return() -> None:
    # A 1000 deposit with flat prices is a 1000 change and says nothing of return.
    change = balance_change(reported("500"), reported("1500", TUESDAY))
    assert change == BalanceChange(MONDAY, TUESDAY, usd("1000"))
    assert {f.name for f in fields(BalanceChange)} == {"start", "end", "change"}
    assert balance_change(reported(None), reported("1", TUESDAY)).change is None
    with pytest.raises(ValueError):
        balance_change(reported("1", TUESDAY), reported("1"))
    with pytest.raises(ValueError):
        balance_change(reported("1"), reported("2"))
    with pytest.raises(ValueError):
        reported("1", datetime(2026, 1, 5))
    with pytest.raises(ValueError):
        balance_change(reported("1"), reported("1", TUESDAY, UUID(int=11)))
