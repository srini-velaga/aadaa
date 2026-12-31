"""Owner-scoped account snapshots. Positive debt balances are amounts owed."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, Inexact, localcontext
from enum import StrEnum
from uuid import UUID

# Explicit ISO 4217 allowlist. Extend with a matching database migration.
CURRENCIES = frozenset(
    "USD EUR GBP CAD AUD NZD CHF INR JPY CNY HKD SGD MXN KWD".split()
)


def _validate(amount: Decimal | None, currency: str) -> None:
    if currency not in CURRENCIES:
        raise ValueError("Unsupported ISO 4217 code")
    if amount is not None:
        if not isinstance(amount, Decimal):
            raise TypeError("Expected Decimal")
        if not amount.is_finite():
            raise ValueError("Amounts must be finite")


def add_exactly(a: Decimal, b: Decimal) -> Decimal:
    """Add without rounding, whatever the precision of the current context."""
    # Align the decimal points and reserve one digit for a carry.
    with localcontext() as ctx:
        scale = max(0, -int(a.as_tuple().exponent), -int(b.as_tuple().exponent))
        ctx.prec = max(0, a.adjusted(), b.adjusted()) + scale + 2
        ctx.traps[Inexact] = True
        return a + b


@dataclass(frozen=True)
class Money:
    amount: Decimal
    currency: str

    def __post_init__(self) -> None:
        if self.amount is None:
            raise TypeError("Money requires a known amount")
        _validate(self.amount, self.currency)

    def __add__(self, other: Money) -> Money:
        if self.currency != other.currency:
            raise ValueError("Cannot combine different currencies")
        return Money(add_exactly(self.amount, other.amount), self.currency)

    def __sub__(self, other: Money) -> Money:
        return self + Money(other.amount.copy_negate(), other.currency)


class AccountType(StrEnum):
    CHECKING = "checking"
    SAVINGS = "savings"
    CASH = "cash"
    INVESTMENT = "investment"
    OTHER_ASSET = "other_asset"
    CREDIT_CARD = "credit_card"
    LOAN = "loan"
    MORTGAGE = "mortgage"
    OTHER_DEBT = "other_debt"

    @property
    def is_debt(self) -> bool:
        return self in DEBTS


DEBTS = frozenset(
    {
        AccountType.CREDIT_CARD,
        AccountType.LOAN,
        AccountType.MORTGAGE,
        AccountType.OTHER_DEBT,
    }
)


@dataclass(frozen=True)
class Account:
    owner_id: UUID
    id: UUID
    kind: AccountType
    currency: str
    balance: Decimal | None
    archived_at: datetime | None = None
    # The bank's account that this typed-in one turned out to be. See ADR 0034.
    continued_by: UUID | None = None

    def __post_init__(self) -> None:
        _validate(self.balance, self.currency)
        if not isinstance(self.kind, AccountType):
            raise TypeError("Expected AccountType")

    @property
    def contribution(self) -> Money | None:
        if self.balance is None:
            return None
        if self.kind.is_debt:
            return Money(self.balance.copy_negate(), self.currency)
        return Money(self.balance, self.currency)


def continued_accounts(accounts: Mapping[UUID, Account]) -> dict[UUID, UUID]:
    """Map each typed-in account that goes on as a bank's account to that one."""
    found = {a.id: a.continued_by for a in accounts.values() if a.continued_by}
    if len(set(found.values())) < len(found):
        raise ValueError("Expected one typed-in account for a bank's account")
    for old_id, new_id in found.items():
        old, new = accounts[old_id], accounts.get(new_id)
        if (
            new is None
            or new.continued_by is not None
            or new.currency != old.currency
            or new.kind.is_debt != old.kind.is_debt
        ):
            raise ValueError("Expected a bank's account of the same currency and side")
    return found


@dataclass(frozen=True)
class NetWorth:
    total: Money | None
    unavailable: tuple[UUID, ...]
    unsupported: tuple[UUID, ...]


def usd_net_worth(owner_id: UUID, accounts: Iterable[Account]) -> NetWorth:
    """Sum known USD contributions once per account and report coverage gaps.

    Archived accounts are neither counted nor reported as gaps.
    """
    total = None
    unavailable = []
    unsupported = []
    seen: set[UUID] = set()
    for account in accounts:
        if account.owner_id != owner_id or account.id in seen:
            raise ValueError("Expected distinct accounts for a single owner")
        seen.add(account.id)
        if account.archived_at is not None:
            continue
        value = account.contribution
        if value is None:
            unavailable.append(account.id)
        elif value.currency != "USD":
            unsupported.append(account.id)
        else:
            total = value if total is None else total + value
    return NetWorth(total, tuple(unavailable), tuple(unsupported))
