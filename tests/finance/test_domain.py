from decimal import Decimal, localcontext
from uuid import UUID

import pytest
from financial_core.accounts import Account, AccountType, Money, usd_net_worth

OWNER = UUID(int=1)


def test_exact_money() -> None:
    with localcontext() as ctx:
        ctx.prec = 3
        a = Money(Decimal("10000000000000000000000000000.10"), "USD")
        b = Money(Decimal("0.20"), "USD")
        assert (a + b).amount == Decimal("10000000000000000000000000000.30")
        assert (a + b) - a == b
    eur = Money(Decimal(1), "EUR")
    with pytest.raises(ValueError):
        a + eur
    with pytest.raises(ValueError):
        a - eur
    with pytest.raises(TypeError):
        Money(0.1, "USD")  # type: ignore[arg-type]


@pytest.mark.parametrize("code", ["usd", "ZZZ", "US", "€"])
def test_invalid_currency(code: str) -> None:
    with pytest.raises(ValueError):
        Money(Decimal(0), code)


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity"])
def test_nonfinite(value: str) -> None:
    with pytest.raises(ValueError):
        Money(Decimal(value), "USD")


def test_partial_total() -> None:
    def account(i: int, kind: str, value: str | None, code: str = "USD") -> Account:
        return Account(
            OWNER,
            UUID(int=i),
            AccountType(kind),
            code,
            Decimal(value) if value is not None else None,
        )

    zero = account(1, "savings", "0")
    missing = account(2, "checking", None)
    foreign = account(3, "savings", "10", "EUR")
    assert usd_net_worth(OWNER, [missing]).total is None
    assert usd_net_worth(OWNER, [zero]).total == Money(Decimal(0), "USD")
    result = usd_net_worth(
        OWNER,
        [
            zero,
            missing,
            foreign,
            account(4, "checking", "1000"),
            account(5, "credit_card", "200"),
            account(6, "credit_card", "-5.20"),
        ],
    )
    assert result.total == Money(Decimal("805.20"), "USD")
    assert result.unavailable == (missing.id,)
    assert result.unsupported == (foreign.id,)
    with pytest.raises(ValueError):
        usd_net_worth(UUID(int=2), [missing])
    with pytest.raises(ValueError):
        usd_net_worth(OWNER, [zero, zero])
