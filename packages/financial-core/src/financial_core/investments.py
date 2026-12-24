"""Brokerage holdings, their value and allocation. See docs/adr/0008.

The reported account value is the only figure that belongs in net worth. The
positions explain that value, so never add the two together.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Context, Decimal, Inexact, localcontext
from fractions import Fraction
from uuid import UUID

from financial_core.accounts import CURRENCIES, Money


def _utc(value: datetime) -> datetime:
    """Local times in one zone compare by wall clock, which repeats an hour."""
    if value.utcoffset() is None:
        raise ValueError("Expected a timezone-aware instant")
    return value.astimezone(UTC)


@dataclass(frozen=True)
class Security:
    """Identified by ID. A symbol is only a label and can be reused."""

    id: UUID
    name: str
    symbol: str | None


@dataclass(frozen=True)
class Position:
    """A holding with its price per single unit. Short quantities are negative."""

    security: Security
    quantity: Decimal
    price: Money | None

    def __post_init__(self) -> None:
        if not isinstance(self.quantity, Decimal):
            raise TypeError("Expected Decimal")
        if not self.quantity.is_finite() or self.quantity == 0:
            raise ValueError("Quantities must be finite and non-zero")
        if self.price is not None and self.price.amount < 0:
            raise ValueError("Prices cannot be negative")

    @property
    def value(self) -> Money | None:
        if self.price is None:
            return None
        a, b = self.quantity, self.price.amount
        # A product never needs more digits than its factors have together.
        digits = len(a.as_tuple().digits) + len(b.as_tuple().digits)
        with localcontext(Context(prec=digits)) as ctx:
            ctx.traps[Inexact] = True
            return Money(a * b, self.price.currency)


@dataclass(frozen=True)
class HoldingsSnapshot:
    """One account's holdings at an instant, in the account's currency.

    Set complete only when every page of positions was read. Cash is None when
    it was not reported.
    """

    owner_id: UUID
    account_id: UUID
    as_of: datetime
    currency: str
    positions: tuple[Position, ...]
    cash: Money | None
    complete: bool

    def __post_init__(self) -> None:
        object.__setattr__(self, "as_of", _utc(self.as_of))
        if self.currency not in CURRENCIES:
            raise ValueError("Unsupported ISO 4217 code")
        if self.cash is not None and self.cash.currency != self.currency:
            raise ValueError("Expected cash in the account currency")
        if len({p.security.id for p in self.positions}) != len(self.positions):
            raise ValueError("Expected one position per security")


@dataclass(frozen=True)
class AccountValue:
    """The total the brokerage reported. None means it was not available."""

    owner_id: UUID
    account_id: UUID
    as_of: datetime
    value: Money | None

    def __post_init__(self) -> None:
        object.__setattr__(self, "as_of", _utc(self.as_of))


def _require_same_account(
    a: HoldingsSnapshot | AccountValue, b: HoldingsSnapshot | AccountValue
) -> None:
    if (a.owner_id, a.account_id) != (b.owner_id, b.account_id):
        raise ValueError("Expected a single account and owner")


def _contents(snapshot: HoldingsSnapshot) -> tuple[object, ...]:
    """What a replay must repeat. Row order and security labels may differ."""
    rows = {p.security.id: (p.quantity, p.price) for p in snapshot.positions}
    return snapshot.currency, snapshot.cash, rows


def apply_snapshot(
    current: HoldingsSnapshot | None, incoming: HoldingsSnapshot
) -> HoldingsSnapshot | None:
    """Return the holdings to keep after a sync. None means still unknown.

    A complete snapshot replaces everything, which closes the positions it
    leaves out. An incomplete, older or repeated one changes nothing.
    """
    if current is None:
        return incoming if incoming.complete else None
    _require_same_account(current, incoming)
    if not current.complete:
        raise ValueError("Expected complete current holdings")
    if not incoming.complete or incoming.as_of < current.as_of:
        return current
    if incoming.as_of == current.as_of:
        if _contents(incoming) != _contents(current):
            raise ValueError("Conflicting snapshots for one instant")
        return current
    return incoming


@dataclass(frozen=True)
class Slice:
    """A valued part of the allocation. A security of None is cash."""

    security: Security | None
    value: Money
    share: Fraction | None


@dataclass(frozen=True)
class Allocation:
    """Shares of the holdings that have a value, plus everything left out.

    valued sums the slices. It explains account_value and is never added to it
    or used in its place.
    """

    as_of: datetime
    slices: tuple[Slice, ...]
    unpriced: tuple[Position, ...]
    unsupported: tuple[Position, ...]
    cash_unavailable: bool
    valued: Money | None
    account_value: AccountValue | None
    coverage: Fraction | None


def _coverage(valued: Money | None, account: Money | None) -> Fraction | None:
    if account is None or account.amount <= 0:
        return None
    if valued is None:
        return Fraction(0)
    if valued.amount < 0:
        return None
    return Fraction(valued.amount) / Fraction(account.amount)


def allocate(
    holdings: HoldingsSnapshot, account_value: AccountValue | None
) -> Allocation:
    """Split known holdings value into exact shares and report coverage gaps."""
    if not holdings.complete:
        raise ValueError("Expected complete holdings")
    account = None
    if account_value is not None:
        _require_same_account(holdings, account_value)
        account = account_value.value
        if account is not None and account.currency != holdings.currency:
            raise ValueError("Expected the account value in the account currency")

    known: list[tuple[Security | None, Money]] = []
    unpriced = []
    unsupported = []
    for position in holdings.positions:
        value = position.value
        if value is None:
            unpriced.append(position)
        elif value.currency != holdings.currency:
            unsupported.append(position)
        else:
            known.append((position.security, value))
    if holdings.cash is not None:
        known.append((None, holdings.cash))

    valued: Money | None = None
    for _, value in known:
        valued = value if valued is None else valued + value
    # Shares of a zero or negative total would mislead.
    base = Fraction(valued.amount) if valued and valued.amount > 0 else None
    return Allocation(
        as_of=holdings.as_of,
        slices=tuple(
            Slice(security, value, Fraction(value.amount) / base if base else None)
            for security, value in known
        ),
        unpriced=tuple(unpriced),
        unsupported=tuple(unsupported),
        cash_unavailable=holdings.cash is None,
        valued=valued,
        account_value=account_value,
        coverage=_coverage(valued, account),
    )


@dataclass(frozen=True)
class BalanceChange:
    """Difference between two reported values, including deposits, withdrawals
    and fees. Never present it as investment return.
    """

    start: datetime
    end: datetime
    change: Money | None


def balance_change(earlier: AccountValue, later: AccountValue) -> BalanceChange:
    _require_same_account(earlier, later)
    if earlier.as_of >= later.as_of:
        raise ValueError("Expected the earlier value first")
    change = None
    if earlier.value is not None and later.value is not None:
        change = later.value - earlier.value
    return BalanceChange(earlier.as_of, later.as_of, change)
