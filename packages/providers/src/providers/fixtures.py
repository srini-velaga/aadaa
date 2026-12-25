"""Synthetic institutions for the mock provider. All names and amounts are made up."""

from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from decimal import Decimal

from financial_core.accounts import Money

from providers.contracts import (
    REQUIRED,
    Capability,
    ConnectionStatus,
    Position,
    PositionReport,
    PositionSnapshot,
    ProviderAccount,
    ProviderAccountType,
    ProviderBalance,
    ProviderTransaction,
    Security,
    SecurityType,
    UnreadableTransaction,
)


@dataclass(frozen=True)
class Delta:
    added: tuple[ProviderTransaction, ...] = ()
    modified: tuple[ProviderTransaction, ...] = ()
    removed: tuple[str, ...] = ()
    unreadable: tuple[UnreadableTransaction, ...] = ()


@dataclass(frozen=True)
class Scenario:
    """An institution's recorded answers. None means the data is unsupported."""

    name: str
    accounts: tuple[ProviderAccount, ...]
    balances: tuple[ProviderBalance, ...] | None = None
    # Each inner tuple holds the pages of one sync, replayed in order.
    syncs: tuple[tuple[Delta, ...], ...] | None = None
    positions: PositionReport | None = None
    status: ConnectionStatus = ConnectionStatus.ACTIVE
    access_expires_at: datetime | None = None

    @property
    def capabilities(self) -> frozenset[Capability]:
        optional = {
            Capability.BALANCES: self.balances,
            Capability.TRANSACTIONS: self.syncs,
            Capability.POSITIONS: self.positions,
        }
        return REQUIRED | {key for key, data in optional.items() if data is not None}


def _usd(amount: str) -> Money:
    return Money(Decimal(amount), "USD")


_NOW = datetime(2026, 11, 6, 14, 30, tzinfo=UTC)

_COFFEE = ProviderTransaction(
    id="coffee-pending",
    account_id="card",
    amount=_usd("-4.75"),
    description="HARBOR COFFEE",
    authorized_on=date(2026, 11, 5),
    merchant="Harbor Coffee",
)
_FUEL_HOLD = ProviderTransaction(
    id="fuel-hold",
    account_id="checking",
    amount=_usd("-100.00"),
    description="FUEL HOLD",
    authorized_on=date(2026, 11, 5),
)
_GROCERY = ProviderTransaction(
    id="grocery",
    account_id="card",
    amount=_usd("-75.00"),
    description="CORNER GROCERY",
    posted_on=date(2026, 11, 3),
    merchant="Corner Grocery",
)

EVERYDAY = Scenario(
    name="everyday",
    accounts=(
        ProviderAccount(
            "checking", "Everyday Checking", ProviderAccountType.CHECKING, "USD", "0001"
        ),
        ProviderAccount(
            "savings", "Rainy Day Savings", ProviderAccountType.SAVINGS, "USD", "0002"
        ),
        ProviderAccount(
            "card", "Rewards Card", ProviderAccountType.CREDIT_CARD, "USD", "0003"
        ),
    ),
    balances=(
        ProviderBalance("checking", _NOW, _usd("3110.42"), _usd("3010.42")),
        ProviderBalance("savings", _NOW, None, None),
        ProviderBalance("card", _NOW, _usd("79.55"), _usd("1920.45")),
    ),
    syncs=(
        # Pending: a card charge and a fuel hold have not posted yet.
        (
            Delta(
                added=(
                    ProviderTransaction(
                        id="payroll",
                        account_id="checking",
                        amount=_usd("2400.00"),
                        description="PAYROLL",
                        posted_on=date(2026, 11, 2),
                        category="income",
                    ),
                    _GROCERY,
                )
            ),
            Delta(
                added=(_COFFEE, _FUEL_HOLD),
                unreadable=(
                    UnreadableTransaction("token-reward", "savings", date(2026, 11, 4)),
                ),
            ),
        ),
        # Posted: the charge returns under a new ID with a tip. The removal of
        # its pending row arrives on a later page of the same sync.
        (
            Delta(
                added=(
                    replace(
                        _COFFEE,
                        id="coffee-posted",
                        amount=_usd("-5.25"),
                        posted_on=date(2026, 11, 6),
                        pending_id=_COFFEE.id,
                    ),
                )
            ),
            Delta(removed=(_COFFEE.id,)),
        ),
        # Removed: the hold is dropped without ever posting. The shop also
        # corrects a posted amount.
        (
            Delta(
                modified=(replace(_GROCERY, amount=_usd("-74.30")),),
                removed=(_FUEL_HOLD.id,),
            ),
        ),
    ),
)

BROKERAGE = Scenario(
    name="brokerage",
    accounts=(
        ProviderAccount(
            "taxable", "Taxable Brokerage", ProviderAccountType.INVESTMENT, "USD"
        ),
        ProviderAccount(
            "joint", "Joint Brokerage", ProviderAccountType.INVESTMENT, "USD"
        ),
        ProviderAccount(
            "retirement", "Workplace Retirement", ProviderAccountType.INVESTMENT, "USD"
        ),
        ProviderAccount("wallet", "Digital Wallet", ProviderAccountType.UNKNOWN, None),
    ),
    balances=(
        ProviderBalance("taxable", _NOW, _usd("10500.00"), None),
        ProviderBalance("joint", _NOW, _usd("2000.00"), None),
        ProviderBalance("retirement", _NOW, _usd("8000.00"), None),
        ProviderBalance("wallet", _NOW, None, None),
    ),
    positions=PositionReport(
        snapshots=(
            PositionSnapshot(
                "taxable",
                _NOW,
                complete=True,
                positions=(
                    Position(
                        Security("index", "Broad Index", SecurityType.FUND, "SYNX"),
                        Decimal("20"),
                        _usd("250.10"),
                        date(2026, 11, 5),
                        _usd("5002.00"),
                    ),
                    Position(
                        Security("private", "Private Fund", SecurityType.FUND),
                        Decimal("12.5"),
                        None,
                        None,
                        None,
                    ),
                    Position(
                        Security("cash", "US Dollar", SecurityType.CASH),
                        Decimal("500.00"),
                        _usd("1"),
                        date(2026, 11, 5),
                        _usd("500.00"),
                    ),
                ),
            ),
            PositionSnapshot("joint", _NOW, complete=False, positions=()),
        ),
        unsupported=("retirement",),
    ),
)

LOGIN_EXPIRED = replace(
    EVERYDAY, name="login-expired", status=ConnectionStatus.REAUTH_REQUIRED
)
DISCONNECTED = replace(
    EVERYDAY, name="disconnected", status=ConnectionStatus.DISCONNECTED
)

SCENARIOS = (EVERYDAY, BROKERAGE, LOGIN_EXPIRED, DISCONNECTED)
