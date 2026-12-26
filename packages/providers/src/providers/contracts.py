"""What the platform needs from a financial data provider.

Adapters return only the types below and never pass on provider payloads or
messages. See docs/adr/0006-provider-contracts.md.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import ClassVar, Protocol
from uuid import UUID

from financial_core.accounts import CURRENCIES, Money


class Capability(StrEnum):
    CONNECTION = "connection"
    ACCOUNTS = "accounts"
    BALANCES = "balances"
    TRANSACTIONS = "transactions"
    POSITIONS = "positions"


REQUIRED = frozenset({Capability.CONNECTION, Capability.ACCOUNTS})


@dataclass(frozen=True)
class Unsupported:
    """The institution does not offer this data. It is neither empty nor zero."""

    capability: Capability


class Secret:
    """A token that stays out of logs, reprs and serialized dataclasses."""

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        self._value = value

    def reveal(self) -> str:
        return self._value

    def __repr__(self) -> str:
        return "Secret(***)"


class ConnectionStatus(StrEnum):
    ACTIVE = "active"
    REAUTH_REQUIRED = "reauth_required"
    DISCONNECTED = "disconnected"


@dataclass(frozen=True)
class Access:
    status: ConnectionStatus
    # When the owner's permission at the institution runs out. None if the provider
    # names no such time.
    expires_at: datetime | None = None

    def __post_init__(self) -> None:
        if self.expires_at is not None:
            _require_aware(self.expires_at)


@dataclass(frozen=True)
class Connection:
    id: str
    institution_id: str
    institution_name: str
    capabilities: frozenset[Capability]


@dataclass(frozen=True)
class Link:
    connection: Connection
    credential: Secret


class ProviderAccountType(StrEnum):
    CHECKING = "checking"
    SAVINGS = "savings"
    INVESTMENT = "investment"
    OTHER_ASSET = "other_asset"
    CREDIT_CARD = "credit_card"
    LOAN = "loan"
    MORTGAGE = "mortgage"
    OTHER_DEBT = "other_debt"
    # Asset or debt is not known, so leave it out of totals until classified.
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class ProviderAccount:
    id: str
    name: str
    kind: ProviderAccountType
    # None when Money cannot hold the account's currency. Its amounts are omitted.
    currency: str | None
    mask: str | None = None

    def __post_init__(self) -> None:
        if self.currency is not None and self.currency not in CURRENCIES:
            raise ValueError("Unsupported ISO 4217 code")
        if self.mask is not None and len(self.mask) > 4:
            raise ValueError("A mask holds at most four characters")


@dataclass(frozen=True)
class ProviderBalance:
    """None means unavailable. Money owed on a debt account is positive."""

    account_id: str
    observed_at: datetime
    current: Money | None
    available: Money | None
    credit_limit: Money | None = None

    def __post_init__(self) -> None:
        _require_aware(self.observed_at)
        _require_one_currency(self.current, self.available, self.credit_limit)


@dataclass(frozen=True)
class ProviderTransaction:
    """Money coming in to the owner is positive and money going out is negative."""

    id: str
    account_id: str
    amount: Money
    description: str
    authorized_on: date | None = None
    posted_on: date | None = None
    # The pending transaction that this posted one replaces, when known.
    pending_id: str | None = None
    merchant: str | None = None
    # The provider's ID for the merchant, the same at every bank.
    merchant_id: str | None = None
    category: str | None = None
    # The provider's own finer category, and how sure it is of it.
    category_detail: str | None = None
    category_confidence: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.amount, Money):
            raise TypeError("Expected Money")
        if self.posted_on is None and self.authorized_on is None:
            raise ValueError("A transaction needs a date")
        if self.pending and self.pending_id is not None:
            raise ValueError("Only a posted transaction replaces a pending one")

    @property
    def pending(self) -> bool:
        return self.posted_on is None


@dataclass(frozen=True)
class UnreadableTransaction:
    """A row the adapter could not normalize, such as one in another currency.

    Keep any stored version and report the account's transactions as incomplete
    until a later change makes the row readable or removes it.
    """

    id: str
    account_id: str
    # None when the transaction is pending or its date cannot be read either.
    posted_on: date | None


@dataclass(frozen=True)
class TransactionPage:
    """Changes since a cursor.

    A transaction appears once across added, modified and unreadable, in its newest
    version. Apply removed last.
    """

    added: tuple[ProviderTransaction, ...]
    modified: tuple[ProviderTransaction, ...]
    removed: tuple[str, ...]
    # None if no transaction exists yet, so that the next sync starts from none again.
    next_cursor: str | None
    has_more: bool
    # Never drop a row silently. The checkpoint would hide the loss for good.
    unreadable: tuple[UnreadableTransaction, ...] = ()

    def __post_init__(self) -> None:
        ids = [row.id for row in (*self.added, *self.modified)]
        ids += [row.id for row in self.unreadable]
        if len(ids) != len(set(ids)):
            raise ValueError("Expected only the newest version of a transaction")
        if self.next_cursor is None and (ids or self.removed or self.has_more):
            raise ValueError("Expected a cursor after a change")


class SecurityType(StrEnum):
    CASH = "cash"
    EQUITY = "equity"
    FUND = "fund"
    BOND = "bond"
    OTHER = "other"


@dataclass(frozen=True)
class Security:
    id: str
    name: str
    kind: SecurityType
    ticker: str | None = None
    # In the provider's words. The type is finer than ours, which knows no crypto.
    type: str | None = None
    sector: str | None = None


@dataclass(frozen=True)
class Position:
    """The price is for a single unit. None means the provider did not report it."""

    security: Security
    quantity: Decimal | None
    price: Money | None
    price_as_of: date | None
    value: Money | None
    # What the owner paid for all of it.
    cost_basis: Money | None = None

    def __post_init__(self) -> None:
        if self.quantity is not None:
            if not isinstance(self.quantity, Decimal):
                raise TypeError("Expected Decimal")
            if not self.quantity.is_finite():
                raise ValueError("Quantities must be finite")
        _require_one_currency(self.price, self.value)


@dataclass(frozen=True)
class PositionSnapshot:
    account_id: str
    as_of: datetime
    # Only a complete snapshot shows that a missing position was sold.
    complete: bool
    positions: tuple[Position, ...]
    # Money borrowed from the institution to invest. More debt is a larger amount.
    margin_loan: Money | None = None

    def __post_init__(self) -> None:
        _require_aware(self.as_of)
        ids = [position.security.id for position in self.positions]
        if len(ids) != len(set(ids)):
            raise ValueError("Expected one position per security")


@dataclass(frozen=True)
class PositionReport:
    snapshots: tuple[PositionSnapshot, ...]
    # Investment accounts whose holdings the institution does not share.
    unsupported: tuple[str, ...]


class ProviderError(Exception):
    """A failure with fixed wording. Raise it `from None` to drop SDK details."""

    message: ClassVar[str] = "The provider request failed."
    # What the provider calls it, for the log. Never any other text of its answer.
    provider_code: str | None = None

    def __init__(self) -> None:
        super().__init__()

    def __str__(self) -> str:
        return self.message


class LinkRejected(ProviderError):
    message = "The sign-in is invalid or has expired."


class LinkUnusable(LinkRejected):
    """The provider finished the sign-in, and may charge for it, but it is no use."""


class ReauthRequired(ProviderError):
    message = "The owner must sign in to the institution again."


class KeysRejected(ProviderError):
    """Our own keys are wrong, or belong to another environment than the token does."""

    message = "The provider does not accept our keys for this connection."


class ConnectionClosed(ProviderError):
    message = "The connection has been closed."


class SyncRestartRequired(ProviderError):
    """Drop every page of this sync and start again from its first cursor."""

    message = "The transactions changed during the sync."


class CursorRejected(ProviderError):
    """The saved cursor is expired or unknown. Sync the full history from None.

    The result does not list earlier removals. See the ADR for which stored rows
    it replaces.
    """

    message = "The saved sync position is no longer valid."


class ProviderUnavailable(ProviderError):
    """Temporary, including while a new connection's history is prepared."""

    message = "The provider is temporarily unavailable."

    def __init__(self, retry_after: timedelta | None = None) -> None:
        super().__init__()
        self.retry_after = retry_after


class ConnectionLifecycle(Protocol):
    def start_link(
        self,
        owner_id: UUID,
        existing: Secret | None = None,
        adding: Capability | None = None,
    ) -> Secret:
        """Return a short-lived token that opens the provider's sign-in.

        Pass the existing credential to repair a connection, or to let its owner share
        one more kind of data. Its ID, credential and account IDs stay the same, so
        complete_link is not called again.
        """

    def complete_link(self, public_token: Secret) -> Link:
        """Exchange the token from a finished first sign-in."""

    def fetch_access(self, credential: Secret) -> Access:
        """Say whether the sign-in still works. An ended one is an answer, no error."""

    def disconnect(self, credential: Secret) -> None:
        """Revoke access. Repeating it is safe."""


class EventKind(StrEnum):
    # Something changed, so refresh the connection to see what.
    CHANGED = "changed"
    # The owner repaired the sign-in outside this app.
    REPAIRED = "repaired"


@dataclass(frozen=True)
class ProviderEvent:
    connection_id: str
    kind: EventKind


# Every fetch raises ReauthRequired or ConnectionClosed when access has ended.
class AccountSource(Protocol):
    def fetch_accounts(self, credential: Secret) -> tuple[ProviderAccount, ...]: ...


class BalanceSource(Protocol):
    def fetch_balances(
        self, credential: Secret
    ) -> tuple[ProviderBalance, ...] | Unsupported:
        """Return one entry per account, with None for a missing balance."""


class TransactionSource(Protocol):
    def sync_transactions(
        self, credential: Secret, cursor: str | None
    ) -> TransactionPage | Unsupported:
        """Return the page after cursor, or the first page for None.

        Transaction IDs are unique within a connection.
        """


class PositionSource(Protocol):
    def fetch_positions(self, credential: Secret) -> PositionReport | Unsupported:
        """Return each investment account in a snapshot or as unsupported.

        The first call can add this data, and what it costs, to the connection. So call
        it only once the owner has agreed to share it.
        """


class Provider(
    ConnectionLifecycle,
    AccountSource,
    BalanceSource,
    TransactionSource,
    PositionSource,
    Protocol,
):
    """A live provider. Depend on the narrower interfaces where possible."""


def _require_aware(value: datetime) -> None:
    if value.utcoffset() is None:
        raise ValueError("Expected a timezone-aware time")


def _require_one_currency(*amounts: Money | None) -> None:
    known = [amount for amount in amounts if amount is not None]
    if not all(isinstance(amount, Money) for amount in known):
        raise TypeError("Expected Money")
    if len({amount.currency for amount in known}) > 1:
        raise ValueError("Expected a single currency")
