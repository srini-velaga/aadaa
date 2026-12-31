"""Brokerage holdings, their value and allocation. See docs/adr/0008, and 0061 for
those of several accounts together.

The reported account value is the only figure that belongs in net worth. The
positions explain that value, so never add the two together.
"""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Context, Decimal, Inexact, localcontext
from fractions import Fraction
from uuid import UUID

from financial_core.accounts import (
    CURRENCIES,
    Account,
    AccountType,
    Money,
    NetWorth,
    add_exactly,
    usd_net_worth,
)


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


@dataclass(frozen=True)
class AccountPosition:
    """What one account holds of a security, at the time of its own snapshot."""

    account_id: UUID
    as_of: datetime
    position: Position


@dataclass(frozen=True)
class CombinedPosition:
    """The same security in one or more accounts.

    The price is None when there is none, or when the accounts have different ones.
    The value is the sum of what each account's own price gives.
    """

    security: Security
    parts: tuple[AccountPosition, ...]
    quantity: Decimal
    price: Money | None
    value: Money | None
    share: Fraction | None


@dataclass(frozen=True)
class AccountCash:
    account_id: UUID
    as_of: datetime
    cash: Money


@dataclass(frozen=True)
class CombinedHoldings:
    """The investment accounts of one owner together, in USD.

    reported is the portfolio's value: every reported balance once. valued sums the
    priced holdings and cash. It explains that value, and is never added to it.
    """

    reported: NetWorth
    valued: Money | None
    coverage: Fraction | None
    positions: tuple[CombinedPosition, ...]
    cash: tuple[AccountCash, ...]
    cash_total: Money | None
    cash_share: Fraction | None
    cash_unavailable: tuple[UUID, ...]
    holdings_unavailable: tuple[UUID, ...]


def _total(values: Iterable[Money]) -> Money | None:
    total = None
    for value in values:
        total = value if total is None else total + value
    return total


def _combine(parts: list[AccountPosition]) -> CombinedPosition:
    first = parts[0].position
    quantity = first.quantity
    for part in parts[1:]:
        quantity = add_exactly(quantity, part.position.quantity)
    same = all(part.position.price == first.price for part in parts)
    return CombinedPosition(
        # The newest name, as in storage.
        security=max(parts, key=lambda part: part.as_of).position.security,
        parts=tuple(parts),
        quantity=quantity,
        price=first.price if same else None,
        # They all have a price in one currency, or none has.
        value=_total(p.position.value for p in parts if p.position.value is not None),
        share=None,
    )


def combine_holdings(
    owner_id: UUID, accounts: Iterable[Account], snapshots: Iterable[HoldingsSnapshot]
) -> CombinedHoldings:
    """Add up one owner's active investment accounts, and what they hold.

    Only the ID says that two positions are the same security. Those that a sum could
    misstate stay apart: a position without a price, one priced in another currency and
    a short one each keep a row of their own beside the others of that security.
    """
    accounts = [account for account in accounts if account.archived_at is None]
    if any(account.kind != AccountType.INVESTMENT for account in accounts):
        raise ValueError("Expected investment accounts")
    reported = usd_net_worth(owner_id, accounts)
    held: dict[UUID, HoldingsSnapshot] = {}
    for snapshot in snapshots:
        if snapshot.owner_id != owner_id or snapshot.account_id in held:
            raise ValueError("Expected one snapshot per account of a single owner")
        if not snapshot.complete:
            raise ValueError("Expected complete holdings")
        held[snapshot.account_id] = snapshot

    groups: dict[tuple[object, ...], list[AccountPosition]] = {}
    cash = []
    cash_unavailable = []
    holdings_unavailable = []
    for account in accounts:
        # No exchange rate is assumed, so nothing of such an account is counted.
        if account.currency != "USD":
            continue
        found = held.get(account.id)
        if found is None:
            holdings_unavailable.append(account.id)
            continue
        if found.currency != account.currency:
            raise ValueError("Expected the holdings in the account currency")
        if found.cash is None:
            cash_unavailable.append(account.id)
        else:
            cash.append(AccountCash(account.id, found.as_of, found.cash))
        for position in found.positions:
            currency = position.price.currency if position.price else None
            key = (position.security.id, currency, position.quantity < 0)
            part = AccountPosition(account.id, found.as_of, position)
            groups.setdefault(key, []).append(part)

    positions = [_combine(parts) for parts in groups.values()]
    cash_total = _total(entry.cash for entry in cash)
    known = [p.value for p in positions if p.value and p.value.currency == "USD"]
    valued = _total([*known, *([cash_total] if cash_total else [])])
    # Shares of a zero or negative total would mislead.
    base = Fraction(valued.amount) if valued and valued.amount > 0 else None

    def share(value: Money | None) -> Fraction | None:
        if base is None or value is None or value.currency != "USD":
            return None
        return Fraction(value.amount) / base

    # One in another currency is left out in any case.
    unknown = any(a.currency == "USD" and a.balance is None for a in accounts)
    return CombinedHoldings(
        reported=reported,
        valued=valued,
        # Without one account's value, the total says nothing about its holdings.
        coverage=None if unknown else _coverage(valued, reported.total),
        positions=tuple(replace(p, share=share(p.value)) for p in positions),
        cash=tuple(cash),
        cash_total=cash_total,
        cash_share=share(cash_total),
        cash_unavailable=tuple(cash_unavailable),
        holdings_unavailable=tuple(holdings_unavailable),
    )
