"""RKI-254 acceptance checks on synthetic accounts."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from uuid import UUID

import pytest
from financial_core.accounts import Account, AccountType, Money
from financial_core.investments import (
    CombinedPosition,
    HoldingsSnapshot,
    Position,
    Security,
    combine_holdings,
)

OWNER = UUID(int=1)
BROKERAGE, RETIREMENT, THIRD = (UUID(int=i) for i in (10, 11, 12))
MONDAY = datetime(2026, 1, 5, 21, tzinfo=UTC)
TUESDAY = MONDAY + timedelta(days=1)

STOCKS = Security(UUID(int=101), "US stocks", "SYNS")
BONDS = Security(UUID(int=102), "Bonds", "SYNB")
ABROAD = Security(UUID(int=103), "International stocks", None)
ESTATE = Security(UUID(int=104), "Real estate", None)
TARGET = Security(UUID(int=105), "Target date fund", None)


def money(amount: str | None, currency: str = "USD") -> Money | None:
    return None if amount is None else Money(Decimal(amount), currency)


def account(
    id: UUID, balance: str | None, currency: str = "USD", owner: UUID = OWNER
) -> Account:
    amount = None if balance is None else Decimal(balance)
    return Account(owner, id, AccountType.INVESTMENT, currency, amount)


def held(
    security: Security, quantity: str, price: str | None, currency: str = "USD"
) -> Position:
    return Position(security, Decimal(quantity), money(price, currency))


def snapshot(
    id: UUID,
    *positions: Position,
    cash: str | None = None,
    as_of: datetime = MONDAY,
    currency: str = "USD",
) -> HoldingsSnapshot:
    return HoldingsSnapshot(
        OWNER, id, as_of, currency, positions, money(cash, currency), complete=True
    )


BROKERAGE_HOLDS = (
    held(STOCKS, "60", "100"),
    held(ABROAD, "40", "60"),
    held(BONDS, "30", "60"),
    held(ESTATE, "15", "80"),
)
RETIREMENT_HOLDS = (held(TARGET, "200", "90"), held(BONDS, "40", "60"))


def rows(positions: tuple[CombinedPosition, ...]) -> list[tuple[object, ...]]:
    return [
        (p.security.name, p.quantity, p.value and p.value.amount, len(p.parts))
        for p in positions
    ]


def test_two_accounts_are_one_portfolio() -> None:
    result = combine_holdings(
        OWNER,
        [account(BROKERAGE, "12000"), account(RETIREMENT, "21000")],
        [
            snapshot(BROKERAGE, *BROKERAGE_HOLDS, cash="600"),
            snapshot(RETIREMENT, *RETIREMENT_HOLDS, cash="600"),
        ],
    )
    assert result.reported.total == money("33000")
    assert result.valued == money("33000")
    assert result.coverage == 1
    assert rows(result.positions) == [
        ("US stocks", 60, 6000, 1),
        ("International stocks", 40, 2400, 1),
        ("Bonds", 70, 4200, 2),
        ("Real estate", 15, 1200, 1),
        ("Target date fund", 200, 18000, 1),
    ]
    bonds = result.positions[2]
    assert bonds.price == money("60")
    assert bonds.share == Fraction(4200, 33000)
    assert [
        (part.account_id, part.position.quantity, part.position.value)
        for part in bonds.parts
    ] == [
        (BROKERAGE, Decimal(30), money("1800")),
        (RETIREMENT, Decimal(40), money("2400")),
    ]
    assert result.cash_total == money("1200")
    assert [entry.cash for entry in result.cash] == [money("600"), money("600")]
    shares = [p.share for p in result.positions]
    assert sum(share for share in [*shares, result.cash_share] if share) == 1


def test_a_missing_price_leaves_a_gap_that_nothing_fills() -> None:
    unpriced = (*BROKERAGE_HOLDS[:3], held(ESTATE, "15", None))
    result = combine_holdings(
        OWNER,
        [account(BROKERAGE, "12000")],
        [snapshot(BROKERAGE, *unpriced, cash="600")],
    )
    assert result.reported.total == money("12000")
    assert result.valued == money("10800")
    assert result.coverage == Fraction(9, 10)
    estate = result.positions[-1]
    assert estate.quantity == 15
    assert (estate.price, estate.value, estate.share) == (None, None, None)


def test_only_the_id_makes_two_positions_the_same_security() -> None:
    lookalike = replace(BONDS, id=UUID(int=999))
    result = combine_holdings(
        OWNER,
        [account(BROKERAGE, "1"), account(RETIREMENT, "1"), account(THIRD, "1")],
        [
            snapshot(BROKERAGE, held(BONDS, "30", "60")),
            snapshot(RETIREMENT, held(lookalike, "40", "60")),
            # Renamed since, and still the same one.
            snapshot(
                THIRD,
                held(replace(BONDS, name="Bond fund"), "1", "60"),
                as_of=TUESDAY,
            ),
        ],
    )
    assert rows(result.positions) == [
        ("Bond fund", 31, 1860, 2),
        ("Bonds", 40, 2400, 1),
    ]


def test_parts_that_a_sum_would_misstate_stay_apart() -> None:
    accounts = [account(UUID(int=i), "1000") for i in range(20, 25)]
    parts = [
        held(BONDS, "30", "60"),
        held(BONDS, "40", None),
        held(BONDS, "5", "50", "EUR"),
        held(BONDS, "-10", "60"),
        held(BONDS, "1", "60"),
    ]
    result = combine_holdings(
        OWNER,
        accounts,
        [snapshot(a.id, part) for a, part in zip(accounts, parts, strict=True)],
    )
    assert rows(result.positions) == [
        ("Bonds", 31, 1860, 2),
        ("Bonds", 40, None, 1),
        ("Bonds", 5, 250, 1),
        ("Bonds", -10, -600, 1),
    ]
    assert result.valued == money("1260")
    # What has no share is the unpriced one and the one in euros.
    assert [p.share is None for p in result.positions] == [False, True, True, False]


def test_prices_of_different_days_keep_each_accounts_value() -> None:
    result = combine_holdings(
        OWNER,
        [account(BROKERAGE, "1800"), account(RETIREMENT, "2440")],
        [
            snapshot(BROKERAGE, held(BONDS, "30", "60")),
            snapshot(RETIREMENT, held(BONDS, "40", "61"), as_of=TUESDAY),
        ],
    )
    [bonds] = result.positions
    assert bonds.quantity == 70
    assert (bonds.price, bonds.value) == (None, money("4240"))
    assert [(p.as_of, p.position.price) for p in bonds.parts] == [
        (MONDAY, money("60")),
        (TUESDAY, money("61")),
    ]


def test_sums_keep_every_digit() -> None:
    result = combine_holdings(
        OWNER,
        [account(BROKERAGE, "0.1"), account(RETIREMENT, "9007199254740993")],
        [
            snapshot(BROKERAGE, held(BONDS, "0.1234567890123456789", "3"), cash="0.10"),
            snapshot(RETIREMENT, held(BONDS, "9007199254740993", "3"), cash="0.20"),
        ],
    )
    [bonds] = result.positions
    assert bonds.quantity == Decimal("9007199254740993.1234567890123456789")
    assert bonds.value == money("27021597764222979.3703703670370370367")
    assert result.cash_total == money("0.30")
    assert result.reported.total == money("9007199254740993.1")


def test_gaps_are_named_and_never_zero() -> None:
    result = combine_holdings(
        OWNER,
        [
            account(BROKERAGE, None),
            account(RETIREMENT, "21000"),
            account(THIRD, "500", "EUR"),
        ],
        [
            snapshot(BROKERAGE, held(STOCKS, "1", "100")),
            snapshot(THIRD, held(STOCKS, "1", "100", "EUR"), currency="EUR"),
        ],
    )
    assert result.reported.total == money("21000")
    assert result.reported.unavailable == (BROKERAGE,)
    assert result.reported.unsupported == (THIRD,)
    assert result.holdings_unavailable == (RETIREMENT,)
    assert result.cash_unavailable == (BROKERAGE,)
    assert (result.cash, result.cash_total, result.cash_share) == ((), None, None)
    # The holdings of the account without a value are no part of the other's.
    assert result.coverage is None
    assert rows(result.positions) == [("US stocks", 1, 100, 1)]


def test_a_missing_balance_in_another_currency_changes_nothing() -> None:
    accounts = [account(BROKERAGE, "200"), account(THIRD, None, "EUR")]
    listed = [snapshot(BROKERAGE, held(STOCKS, "1", "100"))]
    assert combine_holdings(OWNER, accounts, listed).coverage == Fraction(1, 2)


def test_balances_without_holdings_still_make_a_total() -> None:
    accounts = [account(BROKERAGE, "12000"), account(RETIREMENT, "21000")]
    result = combine_holdings(OWNER, accounts, [])
    assert result.reported.total == money("33000")
    assert (result.valued, result.coverage) == (None, Fraction(0))
    assert result.positions == ()
    # An account that holds nothing is not one whose holdings are unknown.
    empty = combine_holdings(OWNER, accounts, [snapshot(BROKERAGE, cash="0")])
    assert empty.holdings_unavailable == (RETIREMENT,)
    assert (empty.cash_total, empty.cash_share) == (money("0"), None)


def test_archived_accounts_do_not_count() -> None:
    old = replace(account(RETIREMENT, "21000"), archived_at=MONDAY)
    result = combine_holdings(
        OWNER,
        [account(BROKERAGE, "1800"), old],
        [
            snapshot(BROKERAGE, held(BONDS, "30", "60"), cash="0"),
            snapshot(RETIREMENT, held(BONDS, "40", "60"), cash="600"),
        ],
    )
    assert result.reported.total == money("1800")
    assert rows(result.positions) == [("Bonds", 30, 1800, 1)]
    assert len(result.cash) == 1
    nothing = combine_holdings(OWNER, [old], [])
    assert nothing.reported.total is None
    assert nothing.coverage is None


def test_debt_gives_no_shares_of_a_total_below_zero() -> None:
    result = combine_holdings(
        OWNER,
        [account(BROKERAGE, "-100")],
        [snapshot(BROKERAGE, held(BONDS, "1", "60"), cash="-160")],
    )
    assert result.valued == money("-100")
    assert result.positions[0].share is None
    assert result.cash_share is None
    assert result.coverage is None


def test_rejects_what_is_not_one_owners_investments() -> None:
    mine = account(BROKERAGE, "1")
    theirs = account(RETIREMENT, "1", owner=UUID(int=2))
    holdings = snapshot(BROKERAGE, held(BONDS, "1", "1"))
    checking = replace(mine, kind=AccountType.CHECKING)
    euros = replace(holdings, currency="EUR")
    for accounts, snapshots in (
        ([mine, theirs], []),
        ([mine, mine], []),
        ([checking], []),
        ([mine], [replace(holdings, owner_id=UUID(int=2))]),
        ([mine], [holdings, holdings]),
        ([mine], [replace(holdings, complete=False)]),
        ([mine], [euros]),
    ):
        with pytest.raises(ValueError):
            combine_holdings(OWNER, accounts, snapshots)
