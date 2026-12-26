"""Plaid's responses mapped to the provider contracts.

Nothing here opens a connection or holds API keys. The caller supplies a
Transport, such as the one in providers.plaid_http. See docs/adr/0013-plaid-mapping.md
for the choices made below.
"""

import json
import logging
import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Protocol
from uuid import UUID

from financial_core.account_matching import UNNAMED
from financial_core.accounts import CURRENCIES, Money
from financial_core.ledger import Category

from providers.contracts import (
    REQUIRED,
    Access,
    Capability,
    Connection,
    ConnectionClosed,
    ConnectionStatus,
    CursorRejected,
    EventKind,
    KeysRejected,
    Link,
    LinkRejected,
    LinkUnusable,
    Position,
    PositionReport,
    PositionSnapshot,
    ProviderAccount,
    ProviderAccountType,
    ProviderBalance,
    ProviderError,
    ProviderEvent,
    ProviderTransaction,
    ProviderUnavailable,
    ReauthRequired,
    Secret,
    Security,
    SecurityType,
    SyncRestartRequired,
    TransactionPage,
    UnreadableTransaction,
    Unsupported,
)

type Payload = dict[str, Any]

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Reply:
    status: int
    # Unparsed, so that amounts never pass through a float.
    body: bytes = field(repr=False)


class Transport(Protocol):
    def post(self, path: str, body: Mapping[str, object]) -> Reply:
        """Send body as JSON with the API keys and return whatever Plaid answers.

        Raise OSError when Plaid cannot be reached. Never log the body, which
        holds access tokens.
        """


class _NotOffered(ProviderError):
    """The connection does not include the product."""


class _InvalidField(ProviderError):
    """Plaid refused a value in the request."""


class _UnknownKey(ProviderError):
    """Plaid has no such webhook key in this environment."""


@dataclass(frozen=True)
class WebhookKey:
    """A public key, so it is not a Secret."""

    jwk: Payload
    expired_at: int | None


# https://plaid.com/docs/errors/. INVALID_ACCESS_TOKEN can also mean that the API keys
# belong to another Plaid environment, so it does not show that the access has ended.
_ERRORS: Mapping[str, type[ProviderError]] = {
    "INVALID_ACCESS_TOKEN": KeysRejected,
    "INVALID_API_KEYS": KeysRejected,
    "INVALID_PUBLIC_TOKEN": LinkRejected,
    # The owner can repair these through a new sign-in.
    "ACCESS_NOT_GRANTED": ReauthRequired,
    "INSUFFICIENT_CREDENTIALS": ReauthRequired,
    "INVALID_CREDENTIALS": ReauthRequired,
    "INVALID_MFA": ReauthRequired,
    "ITEM_LOCKED": ReauthRequired,
    "ITEM_LOGIN_REQUIRED": ReauthRequired,
    "PASSWORD_RESET_REQUIRED": ReauthRequired,
    "USER_SETUP_REQUIRED": ReauthRequired,
    "ITEM_CONCURRENTLY_DELETED": ConnectionClosed,
    "ITEM_NOT_FOUND": ConnectionClosed,
    "USER_PERMISSION_REVOKED": ConnectionClosed,
    "INSTITUTION_DOWN": ProviderUnavailable,
    "INSTITUTION_NOT_AVAILABLE": ProviderUnavailable,
    "INSTITUTION_NOT_RESPONDING": ProviderUnavailable,
    "PRODUCT_NOT_READY": ProviderUnavailable,
    "TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION": SyncRestartRequired,
    "ADDITIONAL_CONSENT_REQUIRED": _NotOffered,
    "NO_INVESTMENT_ACCOUNTS": _NotOffered,
    "PRODUCTS_NOT_SUPPORTED": _NotOffered,
    "PRODUCT_NOT_ENABLED": _NotOffered,
    "INVALID_FIELD": _InvalidField,
    "INVALID_WEBHOOK_VERIFICATION_KEY_ID": _UnknownKey,
}

# https://plaid.com/docs/api/items/#webhooks and the pages of the two products. Other
# events are ignored, such as those for /transactions/get, which Plaid sends as well.
_EVENTS: Mapping[tuple[str | None, str | None], EventKind] = {
    ("TRANSACTIONS", "SYNC_UPDATES_AVAILABLE"): EventKind.CHANGED,
    ("HOLDINGS", "DEFAULT_UPDATE"): EventKind.CHANGED,
    ("ITEM", "ERROR"): EventKind.CHANGED,
    ("ITEM", "USER_PERMISSION_REVOKED"): EventKind.CHANGED,
    ("ITEM", "LOGIN_REPAIRED"): EventKind.REPAIRED,
}

_DEPOSITS: Mapping[str | None, ProviderAccountType] = {
    "checking": ProviderAccountType.CHECKING,
    "cash management": ProviderAccountType.CHECKING,
    "savings": ProviderAccountType.SAVINGS,
    "money market": ProviderAccountType.SAVINGS,
    "cd": ProviderAccountType.SAVINGS,
}

# https://plaid.com/docs/api/products/investments/. Options and crypto are "other".
_SECURITIES: Mapping[str | None, SecurityType] = {
    "cash": SecurityType.CASH,
    "equity": SecurityType.EQUITY,
    "etf": SecurityType.FUND,
    "fixed income": SecurityType.BOND,
    "mutual fund": SecurityType.FUND,
}

_PRICED_PER_UNIT = (SecurityType.CASH, SecurityType.EQUITY, SecurityType.FUND)

# https://plaid.com/documents/pfc-taxonomy-all.csv, version 2. The detailed code
# is looked up first. Codes that are absent from both tables stay uncategorized.
_DETAILED: Mapping[str | None, Category] = {
    "LOAN_PAYMENTS_CREDIT_CARD_PAYMENT": Category.CARD_PAYMENT,
    "TRANSFER_IN_ACCOUNT_TRANSFER": Category.TRANSFER,
    "TRANSFER_IN_INVESTMENT_AND_RETIREMENT_FUNDS": Category.TRANSFER,
    "TRANSFER_IN_SAVINGS": Category.TRANSFER,
    "TRANSFER_OUT_ACCOUNT_TRANSFER": Category.TRANSFER,
    "TRANSFER_OUT_INVESTMENT_AND_RETIREMENT_FUNDS": Category.TRANSFER,
    "TRANSFER_OUT_SAVINGS": Category.TRANSFER,
    "FOOD_AND_DRINK_GROCERIES": Category.GROCERIES,
    "GENERAL_SERVICES_AUTOMOTIVE": Category.TRANSPORT,
    "RENT_AND_UTILITIES_RENT": Category.HOUSING,
}
_PRIMARY: Mapping[str | None, Category] = {
    "INCOME": Category.INCOME,
    "BANK_FEES": Category.FEES,
    "ENTERTAINMENT": Category.ENTERTAINMENT,
    "FOOD_AND_DRINK": Category.DINING,
    "GENERAL_MERCHANDISE": Category.SHOPPING,
    "GENERAL_SERVICES": Category.OTHER,
    "GOVERNMENT_AND_NON_PROFIT": Category.OTHER,
    "HOME_IMPROVEMENT": Category.HOUSING,
    "MEDICAL": Category.HEALTH,
    "PERSONAL_CARE": Category.OTHER,
    "RENT_AND_UTILITIES": Category.UTILITIES,
    "TRANSPORTATION": Category.TRANSPORT,
    "TRAVEL": Category.TRAVEL,
}


class PlaidProvider:
    def __init__(self, transport: Transport, webhook_url: str | None = None) -> None:
        """Without a webhook address, Plaid sends no events for new connections."""
        self._transport = transport
        self._webhook_url = webhook_url

    def start_link(
        self,
        owner_id: UUID,
        existing: Secret | None = None,
        adding: Capability | None = None,
    ) -> Secret:
        body: dict[str, object] = {
            "client_name": "aadaa",
            "country_codes": ["US"],
            "language": "en",
            "user": {"client_user_id": str(owner_id)},
        }
        if existing is None:
            # The history length cannot be raised after the first sign-in.
            body |= {
                "products": ["transactions"],
                "transactions": {"days_requested": 730},
            }
            if self._webhook_url is not None:
                body["webhook"] = self._webhook_url
        else:
            body["access_token"] = existing.reveal()
            if adding == Capability.POSITIONS:
                body["additional_consented_products"] = ["investments"]
        return Secret(_text(self._post("/link/token/create", body), "link_token"))

    def complete_link(self, public_token: Secret) -> Link:
        body = {"public_token": public_token.reveal()}
        exchanged = self._post("/item/public_token/exchange", body)
        credential = Secret(_text(exchanged, "access_token"))
        try:
            item = self._item(credential)["item"]
            offered = {Capability.BALANCES}
            if "transactions" in item["products"]:
                offered.add(Capability.TRANSACTIONS)
            if "investments" in item["products"]:
                offered.add(Capability.POSITIONS)
            connection = Connection(
                id=_text(item, "item_id"),
                institution_id=_text(item, "institution_id"),
                institution_name=_text(item, "institution_name"),
                capabilities=REQUIRED | offered,
            )
        except ProviderError:
            # The caller never gets this credential, so remove the Item and ask for
            # a new sign-in. Exchanging the same public token again cannot help.
            try:
                self.disconnect(credential)
            except ProviderError:
                # Nothing is stored, so only this ID leads back to the Item.
                item_id = _optional_text(exchanged, "item_id")
                logger.error("Plaid Item %s was linked but not removed", item_id)
            raise LinkUnusable from None
        return Link(connection, credential)

    def fetch_access(self, credential: Secret) -> Access:
        try:
            item = self._item(credential)["item"]
        except ReauthRequired:
            return Access(ConnectionStatus.REAUTH_REQUIRED)
        except ConnectionClosed:
            return Access(ConnectionStatus.DISCONNECTED)
        expires_at = _time(item, "consent_expiration_time")
        return Access(ConnectionStatus.ACTIVE, expires_at)

    def disconnect(self, credential: Secret) -> None:
        with suppress(ConnectionClosed):
            self._post("/item/remove", {"access_token": credential.reveal()})

    def fetch_accounts(self, credential: Secret) -> tuple[ProviderAccount, ...]:
        # Plaid serves cached accounts, so ask separately if access has ended.
        self._item(credential)
        return tuple(_account(account) for account in self._accounts(credential))

    def fetch_balances(
        self, credential: Secret
    ) -> tuple[ProviderBalance, ...] | Unsupported:
        # Read the time first. The balances are then at least as recent.
        updated = _last_update(self._item(credential))
        return tuple(
            _balance(account, updated) for account in self._accounts(credential)
        )

    def fetch_positions(self, credential: Secret) -> PositionReport | Unsupported:
        item = self._item(credential)
        for _ in range(3):
            try:
                body = {"access_token": credential.reveal()}
                found = self._post("/investments/holdings/get", body)
            except _NotOffered:
                return Unsupported(Capability.POSITIONS)
            except ReauthRequired:
                # Plaid also answers this if only the investments were not shared. Ask
                # whether the sign-in itself still works.
                self._item(credential)
                return Unsupported(Capability.POSITIONS)
            # The answer has no time of its own. If Plaid updated it meanwhile, neither
            # time is certain to be right.
            before = _updated(item, "investments")
            item = self._item(credential)
            updated = _updated(item, "investments")
            if updated is not None and updated == before:
                return _positions(found, updated)
        raise _not_read(item)

    def sync_transactions(
        self, credential: Secret, cursor: str | None
    ) -> TransactionPage | Unsupported:
        # Plaid adds and bills a product when its endpoint is first called. A saved
        # cursor shows that this connection already has transactions.
        if (
            cursor is None
            and "transactions" not in self._item(credential)["item"]["products"]
        ):
            return Unsupported(Capability.TRANSACTIONS)
        body: dict[str, object] = {
            "access_token": credential.reveal(),
            "count": 500,
            "options": {"personal_finance_category_version": "v2"},
        }
        if cursor is not None:
            body["cursor"] = cursor
        try:
            page = self._post("/transactions/sync", body)
        except _NotOffered:
            return Unsupported(Capability.TRANSACTIONS)
        except _InvalidField:
            # The cursor is the only value here that changes between requests.
            if cursor is None:
                raise
            raise CursorRejected from None
        if cursor is None and _is_empty(page):
            return TransactionPage((), (), (), next_cursor=None, has_more=False)
        return _page(page)

    def webhook_key(self, key_id: str) -> WebhookKey | None:
        """Look up the key that signed a webhook. None if Plaid does not have it."""
        try:
            reply = self._post("/webhook_verification_key/get", {"key_id": key_id})
        except _UnknownKey:
            return None
        key = _object(reply, "key")
        expired_at = key.get("expired_at")
        if expired_at is not None and type(expired_at) is not int:
            raise ProviderError
        return WebhookKey(key, expired_at)

    def _accounts(self, credential: Secret) -> list[Payload]:
        body = {"access_token": credential.reveal()}
        return _objects(self._post("/accounts/get", body), "accounts")

    def _item(self, credential: Secret) -> Payload:
        """Return the /item/get response, or raise if access has ended."""
        payload = self._post("/item/get", {"access_token": credential.reveal()})
        item = _object(payload, "item")
        if not isinstance(item.get("products"), list):
            raise ProviderError
        if item.get("error") is not None:
            error = _error(_object(item, "error"))
            # Anything else, such as an outage, leaves the connection in place.
            if isinstance(error, ReauthRequired | ConnectionClosed):
                raise error
        return payload

    def _post(self, path: str, body: Mapping[str, object]) -> Payload:
        try:
            reply = self._transport.post(path, body)
        except OSError:
            raise ProviderUnavailable from None
        payload = _parse(reply.body)
        if reply.status == 200 and payload is not None:
            return payload
        busy = reply.status == 429 or reply.status >= 500
        raise _error(payload or {}, ProviderUnavailable if busy else None)


def webhook_event(body: bytes) -> ProviderEvent | None:
    """Read a verified webhook. None if it does not call for any work."""
    payload = _parse(body) or {}
    kind = _EVENTS.get(
        (
            _optional_text(payload, "webhook_type"),
            _optional_text(payload, "webhook_code"),
        )
    )
    connection_id = _optional_text(payload, "item_id")
    if kind is None or connection_id is None:
        return None
    return ProviderEvent(connection_id, kind)


def _parse(body: bytes) -> Payload | None:
    def reject(constant: str) -> None:
        raise ValueError(constant)

    try:
        payload = json.loads(body, parse_float=Decimal, parse_constant=reject)
    # Valid JSON can still hold an exponent or nesting that Python cannot.
    except ValueError, ArithmeticError, RecursionError:
        return None
    return payload if isinstance(payload, dict) else None


def _error(payload: Payload, kind: type[ProviderError] | None = None) -> ProviderError:
    code = str(payload.get("error_code"))
    if kind is None:
        kind = _ERRORS.get(code)
    if kind is None:
        busy = payload.get("error_type") in ("API_ERROR", "RATE_LIMIT_EXCEEDED")
        kind = ProviderUnavailable if busy else ProviderError
    error = kind()
    # The log gets it, so nothing that looks like a name or a token may pass.
    if re.fullmatch(r"[A-Z_]{1,64}", code):
        error.provider_code = code
    return error


# A response without these fields is not one that Plaid documents.


def _text(payload: Payload, key: str) -> str:
    value = _optional_text(payload, key)
    if value is None:
        raise ProviderError
    return value


def _object(payload: Payload, key: str) -> Payload:
    value = payload.get(key)
    if not isinstance(value, dict):
        raise ProviderError
    return value


def _objects(payload: Payload, key: str) -> list[Payload]:
    values = payload.get(key)
    if not isinstance(values, list) or not all(isinstance(v, dict) for v in values):
        raise ProviderError
    return values


# These return None when Plaid does not report a value or it cannot be read.


def _optional_text(payload: Payload, key: str) -> str | None:
    value = payload.get(key)
    if not isinstance(value, str) or not value:
        return None
    # PostgreSQL stores neither, and one of them would fail the whole update.
    return re.sub("[\0\ud800-\udfff]", "\N{REPLACEMENT CHARACTER}", value)


def _optional_object(payload: Payload, key: str) -> Payload:
    value = payload.get(key)
    return value if isinstance(value, dict) else {}


def _date(payload: Payload, key: str) -> date | None:
    try:
        return date.fromisoformat(_optional_text(payload, key) or "")
    except ValueError:
        return None


def _time(payload: Payload, key: str) -> datetime | None:
    try:
        value = datetime.fromisoformat(_optional_text(payload, key) or "")
    except ValueError:
        return None
    return value if value.utcoffset() is not None else None


def _currency(payload: Payload) -> str | None:
    code = _optional_text(payload, "iso_currency_code")
    return code if code in CURRENCIES else None


def _number(payload: Payload, key: str) -> Decimal | None:
    value = payload.get(key)
    # A bool is an int, and quoted numbers are not part of Plaid's format.
    if isinstance(value, bool) or not isinstance(value, int | Decimal):
        return None
    return Decimal(value)


def _money(payload: Payload, key: str) -> Money | None:
    value, currency = _number(payload, key), _currency(payload)
    return None if value is None or currency is None else Money(value, currency)


def _account_type(account: Payload) -> ProviderAccountType:
    subtype = _optional_text(account, "subtype")
    match account.get("type"):
        case "depository":
            return _DEPOSITS.get(subtype, ProviderAccountType.OTHER_ASSET)
        case "credit":
            return ProviderAccountType.CREDIT_CARD
        case "loan" if subtype == "mortgage":
            return ProviderAccountType.MORTGAGE
        case "loan":
            return ProviderAccountType.LOAN
        # A credit line filed under investments could be money owed.
        case "investment" | "brokerage" if subtype != "line of credit":
            return ProviderAccountType.INVESTMENT
    return ProviderAccountType.UNKNOWN


def _account(account: Payload) -> ProviderAccount:
    mask = _optional_text(account, "mask")
    return ProviderAccount(
        id=_text(account, "account_id"),
        name=(
            _optional_text(account, "name")
            or _optional_text(account, "official_name")
            or UNNAMED
        ),
        kind=_account_type(account),
        currency=_currency(_object(account, "balances")),
        mask=mask and mask[-4:],
    )


def _updated(payload: Payload, product: str) -> datetime | None:
    """When Plaid last read this product at the institution."""
    status = _optional_object(_optional_object(payload, "status"), product)
    return _time(status, "last_successful_update")


def _last_update(payload: Payload) -> datetime:
    """When Plaid last read the institution, which is how old balances can be."""
    for product in ("transactions", "investments"):
        updated = _updated(payload, product)
        if updated is not None:
            return updated
    raise _not_read(payload)


def _not_read(payload: Payload) -> ProviderError:
    """The institution was not read yet. Its /item/get response may say why."""
    item = _optional_object(payload, "item")
    return _error(_optional_object(item, "error"), ProviderUnavailable)


def _balance(account: Payload, updated: datetime) -> ProviderBalance:
    # Plaid and the contracts agree that money owed on a debt is positive.
    balances = _object(account, "balances")
    # On a deposit account, Plaid's limit is an agreed overdraft.
    has_credit = account.get("type") != "depository"
    return ProviderBalance(
        account_id=_text(account, "account_id"),
        observed_at=_time(balances, "last_updated_datetime") or updated,
        current=_money(balances, "current"),
        available=_money(balances, "available"),
        credit_limit=_money(balances, "limit") if has_credit else None,
    )


def _positions(payload: Payload, as_of: datetime) -> PositionReport:
    """Plaid calls each answer a complete list of the holdings."""
    securities = {_text(s, "security_id"): s for s in _objects(payload, "securities")}
    accounts = {_text(a, "account_id"): a for a in _objects(payload, "accounts")}
    held: dict[str, dict[str, list[Payload]]] = {
        id: defaultdict(list) for id in accounts
    }
    for row in _objects(payload, "holdings"):
        if (account_id := _text(row, "account_id")) not in held:
            raise ProviderError
        held[account_id][_text(row, "security_id")].append(row)
    snapshots, unsupported = [], []
    for id, account in accounts.items():
        if _account_type(account) != ProviderAccountType.INVESTMENT:
            continue
        balances = _object(account, "balances")
        value = _money(balances, "current")
        if not held[id] and (value is None or value.amount != 0):
            # It holds something, so an empty list would close positions that exist.
            unsupported.append(id)
            continue
        positions = tuple(
            _position(security_id, securities.get(security_id, {}), rows)
            for security_id, rows in held[id].items()
        )
        # An undescribed one could be cash, and its known name must not be lost.
        complete = held[id].keys() <= securities.keys()
        margin_loan = _money(balances, "margin_loan_amount")
        snapshots.append(PositionSnapshot(id, as_of, complete, positions, margin_loan))
    return PositionReport(tuple(snapshots), tuple(unsupported))


def _position(id: str, security: Payload, rows: Sequence[Payload]) -> Position:
    """Combine an account's rows of one security, such as one for each way to pay in."""
    kind = _SECURITIES.get(_optional_text(security, "type"), SecurityType.OTHER)
    if _optional_text(security, "subtype") == "money market fund":
        kind = SecurityType.FUND
    ticker = _optional_text(security, "ticker_symbol")
    quantity = _sum([_number(row, "quantity") for row in rows])
    value = _total([_money(row, "institution_value") for row in rows])
    prices = {_money(row, "institution_price") for row in rows}
    price = prices.pop() if len(prices) == 1 else None
    if any(map(_wrongly_zero, rows)):
        price = value = None
    if kind == SecurityType.CASH and value is not None:
        # Institutions differ in what they call the quantity and the price of cash.
        quantity, price = value.amount, Money(Decimal(1), value.currency)
    days = [_date(row, "institution_price_as_of") for row in rows]
    known = [day for day in days if day is not None]
    return Position(
        security=Security(
            id=id,
            name=_optional_text(security, "name") or ticker or "Unnamed security",
            kind=kind,
            ticker=ticker,
            type=_optional_text(security, "type"),
            sector=_optional_text(security, "sector"),
        ),
        quantity=quantity,
        price=_unit_price(kind, quantity, price, value),
        price_as_of=min(known) if len(known) == len(days) else None,
        value=value,
        cost_basis=_total([_money(row, "cost_basis") for row in rows]),
    )


def _wrongly_zero(row: Payload) -> bool:
    """Whether a value of 0 contradicts the row's own price."""
    value, price = _number(row, "institution_value"), _number(row, "institution_price")
    quantity = _number(row, "quantity")
    if value != 0 or price is None or quantity is None:
        return False
    return abs(quantity * price) >= Decimal("0.01")


def _unit_price(
    kind: SecurityType,
    quantity: Decimal | None,
    price: Money | None,
    value: Money | None,
) -> Money | None:
    """Return the price of one unit, which explains the reported value.

    Many bonds are quoted for 100 of face value, and some prices are rounded. The
    value then decides. None if there is no price that fits.
    """
    if price is not None and price.amount < 0:
        price = None
    if value is None or not quantity:
        # Nothing shows what the price of anything else is for.
        return price if kind in _PRICED_PER_UNIT else None
    if price is not None:
        if abs(quantity * price.amount - value.amount) < Decimal("0.01"):
            return price
    unit = value.amount / quantity
    return None if unit < 0 else Money(round(unit, 12), value.currency)


def _sum(amounts: Sequence[Decimal | None]) -> Decimal | None:
    """None if any part is not known."""
    known = [amount for amount in amounts if amount is not None]
    return sum(known, Decimal(0)) if len(known) == len(amounts) else None


def _total(amounts: Sequence[Money | None]) -> Money | None:
    """None if any part is not known, or if they are in several currencies."""
    total = _sum([money.amount if money else None for money in amounts])
    currencies = {money.currency for money in amounts if money}
    if total is None or len(currencies) != 1:
        return None
    return Money(total, *currencies)


def _inflow(plaid: Money) -> Money:
    """The one place where Plaid's sign, positive for money out, is turned around."""
    return Money(plaid.amount.copy_negate() or Decimal(0), plaid.currency)


def _category(codes: Payload) -> str | None:
    category = _DETAILED.get(_optional_text(codes, "detailed")) or _PRIMARY.get(
        _optional_text(codes, "primary")
    )
    return category and category.value


def _transaction(row: Payload) -> ProviderTransaction | UnreadableTransaction:
    id, account_id = _text(row, "transaction_id"), _text(row, "account_id")
    day, authorized_on = _date(row, "date"), _date(row, "authorized_date")
    dated = posted_on = None
    # Plaid's date is when a posted row posted and when a pending one happened.
    if row.get("pending") is False:
        dated = posted_on = day
    elif row.get("pending") is True:
        dated = authorized_on = authorized_on or day
    amount = _money(row, "amount")
    merchant = _optional_text(row, "merchant_name")
    description = _optional_text(row, "name") or merchant
    codes = _optional_object(row, "personal_finance_category")
    if amount is None or description is None or dated is None:
        return UnreadableTransaction(id, account_id, posted_on)
    return ProviderTransaction(
        id=id,
        account_id=account_id,
        amount=_inflow(amount),
        description=description,
        authorized_on=authorized_on,
        posted_on=posted_on,
        pending_id=(
            _optional_text(row, "pending_transaction_id") if posted_on else None
        ),
        merchant=merchant,
        merchant_id=_optional_text(row, "merchant_entity_id"),
        category=_category(codes),
        category_detail=_optional_text(codes, "detailed"),
        category_confidence=_optional_text(codes, "confidence_level"),
    )


def _is_empty(page: Payload) -> bool:
    """Whether Plaid has read the whole history, and no account has a transaction.

    It then never sends a cursor, for example if the owner shares only a brokerage
    account.
    """
    return (
        page.get("transactions_update_status") == "HISTORICAL_UPDATE_COMPLETE"
        and page.get("next_cursor") == ""
        and page.get("has_more") is False
        and not any(page.get(key) for key in ("added", "modified", "removed"))
    )


def _page(page: Payload) -> TransactionPage:
    cursor = page.get("next_cursor")
    # Until the first history arrives, Plaid answers with empty lists.
    if cursor == "" or page.get("transactions_update_status") == "NOT_READY":
        raise ProviderUnavailable
    if not isinstance(page.get("has_more"), bool):
        raise ProviderError
    # Plaid lists the oldest change first, so the last version of a row wins. One
    # that was added and then modified is still new to the caller.
    added = {_text(r, "transaction_id"): r for r in _objects(page, "added")}
    modified = {_text(r, "transaction_id"): r for r in _objects(page, "modified")}
    for id in added.keys() & modified.keys():
        added[id] = modified.pop(id)
    new = [_transaction(row) for row in added.values()]
    changed = [_transaction(row) for row in modified.values()]
    return TransactionPage(
        added=tuple(r for r in new if isinstance(r, ProviderTransaction)),
        modified=tuple(r for r in changed if isinstance(r, ProviderTransaction)),
        removed=tuple(_text(r, "transaction_id") for r in _objects(page, "removed")),
        next_cursor=_text(page, "next_cursor"),
        has_more=page["has_more"],
        unreadable=tuple(
            r for r in (*new, *changed) if isinstance(r, UnreadableTransaction)
        ),
    )
