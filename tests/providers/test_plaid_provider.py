"""Plaid's documented responses, replayed offline. No keys, account or network.

The JSON in plaid_sandbox/ is made up. Its shape follows the response objects at
https://plaid.com/docs/api/.
"""

import json
from collections.abc import Callable, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from decimal import Decimal
from itertools import count
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from capability_suite_test import (
    CapabilitySuite,
    Harness,
    KnownBalance,
    KnownHoldings,
    SyncState,
    assert_no_provider_detail,
    supported,
    sync,
)
from financial_core.accounts import Money
from financial_core.ledger import Category
from providers.contracts import (
    Access,
    Capability,
    ConnectionClosed,
    ConnectionStatus,
    CursorRejected,
    KeysRejected,
    LinkRejected,
    LinkUnusable,
    Position,
    ProviderAccount,
    ProviderAccountType,
    ProviderError,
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
from providers.plaid import PlaidProvider, Reply, WebhookKey

# https://plaid.com/docs/errors/
ERROR_TYPES = {
    "INVALID_WEBHOOK_VERIFICATION_KEY_ID": "INVALID_INPUT",
    "ACCESS_NOT_GRANTED": "ITEM_ERROR",
    "ADDITIONAL_CONSENT_REQUIRED": "INVALID_INPUT",
    "INSTITUTION_DOWN": "INSTITUTION_ERROR",
    "INSTITUTION_NOT_AVAILABLE": "INSTITUTION_ERROR",
    "INSTITUTION_NOT_RESPONDING": "INSTITUTION_ERROR",
    "INSTITUTION_NO_LONGER_SUPPORTED": "INSTITUTION_ERROR",
    "INSUFFICIENT_CREDENTIALS": "ITEM_ERROR",
    "INTERNAL_SERVER_ERROR": "API_ERROR",
    "INVALID_ACCESS_TOKEN": "INVALID_INPUT",
    "INVALID_API_KEYS": "INVALID_INPUT",
    "INVALID_CREDENTIALS": "ITEM_ERROR",
    "INVALID_FIELD": "INVALID_REQUEST",
    "INVALID_MFA": "ITEM_ERROR",
    "INVALID_PUBLIC_TOKEN": "INVALID_INPUT",
    "ITEM_CONCURRENTLY_DELETED": "ITEM_ERROR",
    "ITEM_LOCKED": "ITEM_ERROR",
    "ITEM_LOGIN_REQUIRED": "ITEM_ERROR",
    "ITEM_NOT_FOUND": "ITEM_ERROR",
    "NO_INVESTMENT_ACCOUNTS": "ITEM_ERROR",
    "PASSWORD_RESET_REQUIRED": "ITEM_ERROR",
    "PRODUCTS_NOT_SUPPORTED": "ITEM_ERROR",
    "PRODUCT_NOT_ENABLED": "ITEM_ERROR",
    "PRODUCT_NOT_READY": "ITEM_ERROR",
    "TRANSACTIONS_LIMIT": "RATE_LIMIT_EXCEEDED",
    "TRANSACTIONS_SYNC_ITEM_LIMIT_EXCEEDED": "TRANSACTIONS_ERROR",
    "TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION": "TRANSACTIONS_ERROR",
    "USER_PERMISSION_REVOKED": "INVALID_INPUT",
    "USER_SETUP_REQUIRED": "ITEM_ERROR",
}
DETAIL = "synthetic provider detail"
# Valid JSON that Python cannot hold.
HUGE_EXPONENT = b'{"amount": 1e99999999999999999999}'
DEEP_NESTING = b"[" * 200_000


def load(name: str) -> Any:
    path = Path(__file__).with_name("plaid_sandbox") / f"{name}.json"
    return json.loads(path.read_text())


def usd(amount: str) -> Money:
    return Money(Decimal(amount), "USD")


def failure(code: str) -> dict[str, object]:
    return {
        "error_type": ERROR_TYPES[code],
        "error_code": code,
        "error_message": DETAIL,
        "display_message": None,
        "request_id": "synthetic",
    }


def reply(payload: object, status: int = 200) -> Reply:
    return Reply(status, json.dumps(payload).encode())


def rejected(code: str, status: int = 400) -> Reply:
    return reply(failure(code), status)


@dataclass
class FakeItem:
    item_id: str
    # How many syncs have been recorded so far.
    step: int = 1
    error: str | None = None


@dataclass
class FakePlaid:
    """Answers the endpoints the adapter uses, the way Plaid documents them."""

    name: str
    item: dict[str, Any] = field(init=False)
    accounts: dict[str, Any] = field(init=False)
    syncs: list[list[dict[str, Any]]] = field(default_factory=list)
    # None means that the institution has no investments.
    holdings: dict[str, Any] | None = None
    items: dict[str, FakeItem] = field(default_factory=dict)
    requests: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    # Answers that replace the next real ones for an endpoint.
    queued: dict[str, list[Reply | OSError]] = field(default_factory=dict)
    links: count[int] = field(default_factory=lambda: count(1))

    def __post_init__(self) -> None:
        self.item = load(f"{self.name}_item")
        self.accounts = load(f"{self.name}_accounts")

    def post(self, path: str, body: Mapping[str, object]) -> Reply:
        # A real transport sends JSON, so nothing else may reach it.
        request = json.loads(json.dumps(body))
        self.requests.append((path, request))
        if self.queued.get(path):
            queued = self.queued[path].pop(0)
            if isinstance(queued, OSError):
                raise queued
            return queued
        if path == "/item/public_token/exchange":
            return self._exchange(request["public_token"])
        if path == "/link/token/create" and "access_token" not in request:
            return self._link_token("new")
        token = request["access_token"]
        if token not in self.items:
            known = token.startswith("access-sandbox-")
            return rejected("ITEM_NOT_FOUND" if known else "INVALID_ACCESS_TOKEN")
        item = self.items[token]
        if path == "/link/token/create":
            return self._link_token(token)
        if path == "/item/remove":
            del self.items[token]
            return reply({"request_id": "synthetic"})
        if path == "/item/get":
            answer = deepcopy(self.item)
            answer["item"]["item_id"] = item.item_id
            answer["item"]["error"] = item.error and failure(item.error)
            return reply(answer)
        if item.error:
            return rejected(item.error)
        if path == "/accounts/get":
            return reply(self.accounts)
        if path == "/investments/holdings/get":
            if self.holdings is None:
                return rejected("PRODUCTS_NOT_SUPPORTED")
            return reply(self.holdings | {"accounts": self.accounts["accounts"]})
        assert path == "/transactions/sync"
        return self._sync(item, request.get("cursor"))

    def paths(self) -> list[str]:
        return [path for path, _ in self.requests]

    def _exchange(self, public_token: str) -> Reply:
        prefix, _, number = public_token.rpartition("-")
        if prefix != "public-sandbox":
            return rejected("INVALID_PUBLIC_TOKEN")
        access_token = f"access-sandbox-{number}"
        self.items[access_token] = FakeItem(f"item{number}")
        return reply(
            {
                "access_token": access_token,
                "item_id": f"item{number}",
                "request_id": "synthetic",
            }
        )

    def _link_token(self, target: str) -> Reply:
        return reply(
            {
                "link_token": f"link-sandbox-{target}",
                "expiration": "2026-11-06T18:30:00Z",
                "request_id": "synthetic",
            }
        )

    def _sync(self, item: FakeItem, cursor: str | None) -> Reply:
        pages = [page for recorded in self.syncs[: item.step] for page in recorded]
        cursors = [f"{item.item_id}-{number}" for number in range(len(pages) + 1)]
        if cursor is not None and cursor not in cursors:
            return rejected("INVALID_FIELD")
        index = cursors.index(cursor) if cursor else 0
        nothing = {**pages[0], "added": [], "modified": [], "removed": []}
        page = pages[index] if index < len(pages) else nothing
        following = min(index + 1, len(pages))
        more = {"next_cursor": cursors[following], "has_more": following < len(pages)}
        return reply(page | more)


@dataclass
class PlaidHarness:
    plaid: FakePlaid
    capabilities: frozenset[Capability]
    institution: tuple[str, str]
    accounts: Sequence[ProviderAccount]
    balances: Mapping[str, KnownBalance]
    history: Sequence[Mapping[str, Sequence[ProviderTransaction]]] = ()
    unreadable: Sequence[UnreadableTransaction] = ()
    holdings: Mapping[str, KnownHoldings | None] = field(default_factory=dict)
    provider: PlaidProvider = field(init=False)

    def __post_init__(self) -> None:
        self.provider = PlaidProvider(self.plaid)

    def public_token(self) -> Secret:
        return Secret(f"public-sandbox-{next(self.plaid.links)}")

    def wait_until_ready(self, credential: Secret) -> None:
        """Recordings are always ready."""

    def advance(self, credential: Secret) -> None:
        self.plaid.items[credential.reveal()].step += 1

    def expire_login(self, credential: Secret) -> None:
        self.plaid.items[credential.reveal()].error = "ITEM_LOGIN_REQUIRED"

    def finish_relink(self, credential: Secret, link_token: Secret) -> None:
        access_token = link_token.reveal().removeprefix("link-sandbox-")
        assert access_token == credential.reveal()
        self.plaid.items[access_token].error = None


CHECKING, SAVINGS, CARD = "Everyday Checking", "Rainy Day Savings", "Rewards Card"
PAYROLL = ProviderTransaction(
    "",
    CHECKING,
    usd("2400"),
    "PAYROLL",
    posted_on=date(2026, 11, 2),
    category="income",
    category_detail="INCOME_SALARY",
    category_confidence="HIGH",
)
GROCERY = ProviderTransaction(
    "",
    CARD,
    usd("-75"),
    "CORNER GROCERY",
    posted_on=date(2026, 11, 3),
    merchant="Corner Grocery",
    category="groceries",
    category_detail="FOOD_AND_DRINK_GROCERIES",
    category_confidence="HIGH",
)
REFUND = replace(
    GROCERY,
    amount=usd("20.10"),
    description="CORNER GROCERY REFUND",
    posted_on=date(2026, 11, 4),
)
COFFEE = ProviderTransaction(
    "",
    CARD,
    usd("-4.75"),
    "HARBOR COFFEE",
    authorized_on=date(2026, 11, 5),
    merchant="Harbor Coffee",
)
COFFEE_POSTED = replace(
    COFFEE,
    amount=usd("-5.25"),
    posted_on=date(2026, 11, 6),
    category="dining",
    category_detail="FOOD_AND_DRINK_COFFEE",
    category_confidence="HIGH",
)
FUEL = ProviderTransaction(
    "", CHECKING, usd("-100"), "FUEL HOLD", authorized_on=date(2026, 11, 5)
)


def bank() -> PlaidHarness:
    settled = {"PAYROLL": [PAYROLL], "CORNER GROCERY REFUND": [REFUND]}
    return PlaidHarness(
        FakePlaid("bank", syncs=load("bank_syncs")),
        frozenset(Capability) - {Capability.POSITIONS},
        institution=("ins_000001", "Synthetic Harbor Bank"),
        accounts=[
            ProviderAccount("", CHECKING, ProviderAccountType.CHECKING, "USD", "0001"),
            ProviderAccount("", SAVINGS, ProviderAccountType.SAVINGS, "USD", "0002"),
            ProviderAccount("", CARD, ProviderAccountType.CREDIT_CARD, "USD", "0003"),
        ],
        balances={
            CHECKING: KnownBalance(usd("3110.42"), usd("3010.42")),
            SAVINGS: KnownBalance(None, None),
            CARD: KnownBalance(usd("79.55"), usd("1920.45")),
        },
        history=[
            {
                **settled,
                "CORNER GROCERY": [GROCERY],
                "HARBOR COFFEE": [COFFEE],
                "FUEL HOLD": [FUEL],
            },
            {
                **settled,
                "CORNER GROCERY": [GROCERY],
                "HARBOR COFFEE": [replace(COFFEE_POSTED, pending_id="HARBOR COFFEE")],
                "FUEL HOLD": [FUEL],
            },
            {
                **settled,
                "CORNER GROCERY": [replace(GROCERY, amount=usd("-74.30"))],
                "HARBOR COFFEE": [COFFEE_POSTED],
                "FUEL HOLD": [],
            },
        ],
        unreadable=[UnreadableTransaction("", SAVINGS, date(2026, 11, 4))],
    )


def brokerage() -> PlaidHarness:
    investment, unknown = ProviderAccountType.INVESTMENT, ProviderAccountType.UNKNOWN
    priced = date(2026, 11, 5)
    euros = Money(Decimal("40.2"), "EUR")
    return PlaidHarness(
        FakePlaid("brokerage", holdings=load("brokerage_holdings")),
        frozenset(Capability) - {Capability.TRANSACTIONS},
        institution=("ins_000002", "Synthetic Brokerage"),
        accounts=[
            ProviderAccount("", "Taxable Brokerage", investment, "USD", "6666"),
            ProviderAccount("", "Workplace Retirement", investment, "USD", "7777"),
            ProviderAccount("", "Emptied IRA", investment, "USD", "8888"),
            ProviderAccount("", "Digital Wallet", unknown, None),
        ],
        balances={
            "Taxable Brokerage": KnownBalance(usd("23631.9805"), None),
            "Workplace Retirement": KnownBalance(usd("8000"), None),
            "Emptied IRA": KnownBalance(usd("0"), None),
            "Digital Wallet": KnownBalance(None, None),
        },
        holdings={
            "Taxable Brokerage": KnownHoldings(
                complete=True,
                positions=[
                    # Two rows at the institution, for two ways of paying in.
                    Position(
                        Security("", "Broad Index", SecurityType.FUND, "SYNX", "etf"),
                        Decimal("50.5"),
                        usd("250.1"),
                        priced,
                        usd("12630.05"),
                    ),
                    # Quoted for 100 of face value, and returned for 1.
                    Position(
                        Security(
                            "",
                            "Synthetic Treasury 4.5%",
                            SecurityType.BOND,
                            type="fixed income",
                        ),
                        Decimal(5000),
                        usd("0.985"),
                        priced,
                        usd("4925"),
                    ),
                    Position(
                        Security(
                            "", "Private Fund", SecurityType.FUND, type="mutual fund"
                        ),
                        Decimal("12.5"),
                        None,
                        None,
                        None,
                    ),
                    Position(
                        Security(
                            "",
                            "Synthetic Euro Works",
                            SecurityType.EQUITY,
                            "SYNE",
                            "equity",
                        ),
                        Decimal(3),
                        euros,
                        priced,
                        Money(Decimal("120.6"), "EUR"),
                    ),
                    Position(
                        Security(
                            "",
                            "Synthetic Money Market",
                            SecurityType.FUND,
                            "SYNMM",
                            "cash",
                        ),
                        Decimal(100),
                        usd("1"),
                        priced,
                        usd("100"),
                    ),
                    Position(
                        Security(
                            "", "U S Dollar", SecurityType.CASH, "CUR:USD", "cash"
                        ),
                        Decimal("500.74"),
                        usd("1"),
                        priced,
                        usd("500.74"),
                    ),
                ],
            ),
            # It has a value and lists nothing, so its holdings are not known.
            "Workplace Retirement": None,
            "Emptied IRA": KnownHoldings(complete=True, positions=[]),
        },
    )


class TestPlaidCapabilities(CapabilitySuite):
    @pytest.fixture(params=[bank, brokerage])
    def harness(self, request: pytest.FixtureRequest) -> Harness:
        build: Callable[[], Harness] = request.param
        return build()


@pytest.fixture
def harness() -> PlaidHarness:
    return bank()


@pytest.fixture
def credential(harness: PlaidHarness) -> Secret:
    credential = harness.provider.complete_link(harness.public_token()).credential
    harness.plaid.requests.clear()
    return credential


def row(**changes: object) -> dict[str, Any]:
    """A posted $12.34 card purchase in Plaid's own sign, with changes."""
    grocery: dict[str, Any] = load("bank_syncs")[0][0]["added"][1]
    return grocery | {"amount": 12.34} | changes


# What Plaid's Sandbox answers for good if no account has a transaction.
NOTHING: dict[str, object] = {
    "next_cursor": "",
    "transactions_update_status": "HISTORICAL_UPDATE_COMPLETE",
}


def page(harness: PlaidHarness, credential: Secret, **changes: object) -> Any:
    """Fetch one page that holds only the given rows."""
    empty = {**load("bank_syncs")[0][0], "added": [], "next_cursor": "next"}
    answer = reply(empty | {"has_more": False} | changes)
    harness.plaid.queued["/transactions/sync"] = [answer]
    return supported(harness.provider.sync_transactions(credential, None))


# Signs


@pytest.mark.parametrize(
    ("plaid", "ours"),
    [
        (12.34, "-12.34"),  # A purchase or withdrawal
        (-12.34, "12.34"),  # A refund, deposit or payment to a card
        (74.3, "-74.30"),
        (10000000000000001, "-10000000000000001"),
    ],
)
def test_amounts_are_negated_exactly_once(
    harness: PlaidHarness, credential: Secret, plaid: object, ours: str
) -> None:
    for change in ("added", "modified"):
        result = page(harness, credential, **{change: [row(amount=plaid)]})
        (found,) = getattr(result, change)
        assert found.amount == usd(ours)


def test_large_amounts_never_pass_through_a_float(
    harness: PlaidHarness, credential: Secret
) -> None:
    amount = "1234567890123456.78"
    whole = load("bank_syncs")[0][1] | {"next_cursor": "next", "has_more": False}
    body = json.dumps(whole).replace('"amount": 4.75', f'"amount": {amount}')
    harness.plaid.queued["/transactions/sync"] = [Reply(200, body.encode())]
    result = supported(harness.provider.sync_transactions(credential, None))
    assert result.added[0].amount == usd(f"-{amount}")


def test_a_zero_amount_has_no_sign(harness: PlaidHarness, credential: Secret) -> None:
    result = page(harness, credential, added=[row(amount=0.0)])
    assert not result.added[0].amount.amount.is_signed()


@pytest.mark.parametrize("owed", ["410.55", "-25.10"])
@pytest.mark.parametrize(
    ("type", "subtype"), [("credit", "credit card"), ("loan", "student")]
)
def test_debt_balances_keep_their_sign(
    harness: PlaidHarness, credential: Secret, type: str, subtype: str, owed: str
) -> None:
    """Plaid and we both report money owed as positive, and overpaid as negative."""
    account = harness.plaid.accounts["accounts"][2]
    account |= {"type": type, "subtype": subtype}
    account["balances"]["current"] = float(owed)
    balances = supported(harness.provider.fetch_balances(credential))
    assert balances[2].current == usd(owed)


# Accounts and balances


@pytest.mark.parametrize(
    ("type", "subtype", "expected"),
    [
        ("depository", "checking", ProviderAccountType.CHECKING),
        ("depository", "cash management", ProviderAccountType.CHECKING),
        ("depository", "savings", ProviderAccountType.SAVINGS),
        ("depository", "money market", ProviderAccountType.SAVINGS),
        ("depository", "cd", ProviderAccountType.SAVINGS),
        ("depository", "prepaid", ProviderAccountType.OTHER_ASSET),
        ("depository", None, ProviderAccountType.OTHER_ASSET),
        ("credit", "credit card", ProviderAccountType.CREDIT_CARD),
        ("credit", "paypal", ProviderAccountType.CREDIT_CARD),
        ("loan", "mortgage", ProviderAccountType.MORTGAGE),
        ("loan", "student", ProviderAccountType.LOAN),
        ("loan", None, ProviderAccountType.LOAN),
        ("investment", "401k", ProviderAccountType.INVESTMENT),
        ("brokerage", "brokerage", ProviderAccountType.INVESTMENT),
        # A credit line filed under investments could be money owed.
        ("investment", "line of credit", ProviderAccountType.UNKNOWN),
        ("payroll", "payroll", ProviderAccountType.UNKNOWN),
        ("other", None, ProviderAccountType.UNKNOWN),
        ("something new", "checking", ProviderAccountType.UNKNOWN),
    ],
)
def test_account_types(
    harness: PlaidHarness,
    credential: Secret,
    type: str,
    subtype: str | None,
    expected: ProviderAccountType,
) -> None:
    harness.plaid.accounts["accounts"][0] |= {"type": type, "subtype": subtype}
    assert harness.provider.fetch_accounts(credential)[0].kind == expected


def test_account_labels_fit_the_contract(
    harness: PlaidHarness, credential: Secret
) -> None:
    first, second, third = harness.plaid.accounts["accounts"]
    first |= {"name": "", "mask": "990001"}
    second |= {"name": "", "official_name": None, "mask": ""}
    accounts = harness.provider.fetch_accounts(credential)
    assert [(a.name, a.mask) for a in accounts] == [
        ("Synthetic Everyday Checking", "0001"),
        ("Unnamed account", None),
        (third["name"], third["mask"]),
    ]


def test_balances_are_dated_by_the_last_update(
    harness: PlaidHarness, credential: Secret
) -> None:
    """Plaid serves cached balances, so the request time would look too fresh."""
    updated = datetime(2026, 11, 6, 14, 30, tzinfo=UTC)
    balances = supported(harness.provider.fetch_balances(credential))
    assert {balance.observed_at for balance in balances} == {updated}

    # One institution dates each balance itself.
    own = harness.plaid.accounts["accounts"][0]["balances"]
    own["last_updated_datetime"] = "2026-11-06T15:00:00Z"
    balances = supported(harness.provider.fetch_balances(credential))
    assert balances[0].observed_at == datetime(2026, 11, 6, 15, tzinfo=UTC)
    assert balances[1].observed_at == updated


def test_only_credit_has_a_credit_limit(
    harness: PlaidHarness, credential: Secret
) -> None:
    [checking, _, card] = harness.plaid.accounts["accounts"]

    def limits() -> list[Money | None]:
        found = supported(harness.provider.fetch_balances(credential))
        return [balance.credit_limit for balance in found]

    # Plaid calls an agreed overdraft on a checking account a limit too.
    checking["balances"]["limit"] = 500
    assert limits() == [None, None, usd("2000")]
    for unknown in ({"limit": None}, {"limit": "2000"}, {"iso_currency_code": None}):
        card["balances"] = card["balances"] | {"limit": 2000} | unknown
        assert limits() == [None, None, None]


def test_balances_wait_for_the_first_update(
    harness: PlaidHarness, credential: Secret
) -> None:
    # A time without an offset does not say when the update was.
    for update in (None, {"last_successful_update": "2026-11-06T14:30:00"}):
        harness.plaid.item["status"]["transactions"] = update
        with pytest.raises(ProviderUnavailable):
            harness.provider.fetch_balances(credential)


# Transactions


def test_sync_requests(harness: PlaidHarness, credential: Secret) -> None:
    harness.provider.sync_transactions(credential, None)
    harness.provider.sync_transactions(credential, "item1-1")
    first, second = [
        body for path, body in harness.plaid.requests if path == "/transactions/sync"
    ]
    # Version 1 files payment apps under account transfers, which would hide them.
    assert first == {
        "access_token": credential.reveal(),
        "count": 500,
        "options": {"personal_finance_category_version": "v2"},
    }
    assert second == {**first, "cursor": "item1-1"}


def test_the_details_of_a_row_are_kept(
    harness: PlaidHarness, credential: Secret
) -> None:
    details = {
        "merchant_entity_id": "synthetic-merchant",
        "authorized_date": "2026-11-01",
        "personal_finance_category": {
            "primary": "TRAVEL",
            "detailed": "TRAVEL_FLIGHTS",
            "confidence_level": "VERY_HIGH",
        },
    }
    unknown = dict.fromkeys(details)
    codes = {"personal_finance_category": {"primary": "TRAVEL", "detailed": 7}}

    def found(changes: dict[str, Any]) -> tuple[Any, ...]:
        [kept] = page(harness, credential, added=[row(**changes)]).added
        assert kept.posted_on == date(2026, 11, 3)
        return (
            kept.merchant_id,
            kept.authorized_on,
            kept.category_detail,
            kept.category_confidence,
        )

    day = date(2026, 11, 1)
    assert found(details) == ("synthetic-merchant", day, "TRAVEL_FLIGHTS", "VERY_HIGH")
    assert found(unknown) == found(unknown | codes) == (None,) * 4


@pytest.mark.parametrize("bad", ["\0", "\ud83d", "\udc00"])
def test_text_that_postgresql_cannot_store_is_replaced(
    harness: PlaidHarness, credential: Secret, bad: str
) -> None:
    changes = {"merchant_name": f"Synthetic{bad} shop \N{HOT BEVERAGE}"}
    [kept] = page(harness, credential, added=[row(**changes)]).added
    assert kept.merchant == "Synthetic\N{REPLACEMENT CHARACTER} shop \N{HOT BEVERAGE}"


def test_a_pending_row_is_dated_when_it_happened(
    harness: PlaidHarness, credential: Secret
) -> None:
    rows = [
        row(
            transaction_id="a",
            pending=True,
            authorized_date=None,
            pending_transaction_id="earlier",
        ),
        row(transaction_id="b", pending=True, authorized_date="2026-11-01"),
    ]
    first, second = page(harness, credential, added=rows).added
    assert (first.authorized_on, first.posted_on) == (date(2026, 11, 3), None)
    assert first.pending_id is None
    assert (second.authorized_on, second.posted_on) == (date(2026, 11, 1), None)


@pytest.mark.parametrize(
    ("changes", "posted_on"),
    [
        ({"iso_currency_code": "SEK"}, date(2026, 11, 3)),
        ({"iso_currency_code": None}, date(2026, 11, 3)),
        ({"amount": None}, date(2026, 11, 3)),
        ({"amount": "12.34"}, date(2026, 11, 3)),
        ({"amount": True}, date(2026, 11, 3)),
        ({"name": None, "merchant_name": None}, date(2026, 11, 3)),
        ({"date": "soon"}, None),
        ({"date": None}, None),
        ({"pending": None}, None),
        ({"pending": True, "amount": None}, None),
    ],
)
def test_a_row_that_cannot_be_read_is_reported(
    harness: PlaidHarness,
    credential: Secret,
    changes: dict[str, object],
    posted_on: date | None,
) -> None:
    broken = row(**changes)
    result = page(harness, credential, added=[broken])
    marker = UnreadableTransaction(
        broken["transaction_id"], broken["account_id"], posted_on
    )
    assert (result.added, result.unreadable) == ((), (marker,))


def test_only_the_newest_version_on_a_page_is_kept(
    harness: PlaidHarness, credential: Secret
) -> None:
    result = page(
        harness,
        credential,
        added=[row(transaction_id="a"), row(transaction_id="b", amount=1)],
        modified=[
            row(transaction_id="a", amount=2),
            row(transaction_id="c", amount=3),
            row(transaction_id="c", amount=4),
            row(transaction_id="b", amount=None),
        ],
    )
    # The caller has not seen "a" yet, so it is still an addition.
    assert [(r.id, r.amount) for r in result.added] == [("a", usd("-2"))]
    assert [(r.id, r.amount) for r in result.modified] == [("c", usd("-4"))]
    assert [r.id for r in result.unreadable] == ["b"]


@pytest.mark.parametrize(
    ("primary", "detailed", "expected"),
    [
        ("INCOME", "INCOME_SALARY", Category.INCOME),
        ("LOAN_PAYMENTS", "LOAN_PAYMENTS_CREDIT_CARD_PAYMENT", Category.CARD_PAYMENT),
        *(
            (way, f"{way}_{kind}", Category.TRANSFER)
            for way in ("TRANSFER_IN", "TRANSFER_OUT")
            for kind in (
                "ACCOUNT_TRANSFER",
                "INVESTMENT_AND_RETIREMENT_FUNDS",
                "SAVINGS",
            )
        ),
        ("BANK_FEES", "BANK_FEES_ATM_FEES", Category.FEES),
        ("ENTERTAINMENT", "ENTERTAINMENT_VIDEO_GAMES", Category.ENTERTAINMENT),
        ("GENERAL_MERCHANDISE", "GENERAL_MERCHANDISE_ELECTRONICS", Category.SHOPPING),
        (
            "GOVERNMENT_AND_NON_PROFIT",
            "GOVERNMENT_AND_NON_PROFIT_DONATIONS",
            Category.OTHER,
        ),
        ("HOME_IMPROVEMENT", "HOME_IMPROVEMENT_HARDWARE", Category.HOUSING),
        ("MEDICAL", "MEDICAL_DENTAL_CARE", Category.HEALTH),
        ("PERSONAL_CARE", "PERSONAL_CARE_HAIR_AND_BEAUTY", Category.OTHER),
        ("TRANSPORTATION", "TRANSPORTATION_PARKING", Category.TRANSPORT),
        ("TRAVEL", "TRAVEL_FLIGHTS", Category.TRAVEL),
        ("FOOD_AND_DRINK", "FOOD_AND_DRINK_GROCERIES", Category.GROCERIES),
        ("FOOD_AND_DRINK", "FOOD_AND_DRINK_COFFEE", Category.DINING),
        ("RENT_AND_UTILITIES", "RENT_AND_UTILITIES_RENT", Category.HOUSING),
        ("RENT_AND_UTILITIES", "RENT_AND_UTILITIES_WATER", Category.UTILITIES),
        ("GENERAL_SERVICES", "GENERAL_SERVICES_AUTOMOTIVE", Category.TRANSPORT),
        ("GENERAL_SERVICES", "GENERAL_SERVICES_INSURANCE", Category.OTHER),
        # These could be spending, income or a move between owned accounts.
        ("LOAN_PAYMENTS", "LOAN_PAYMENTS_MORTGAGE_PAYMENT", None),
        ("LOAN_DISBURSEMENTS", "LOAN_DISBURSEMENTS_PERSONAL", None),
        ("TRANSFER_IN", "TRANSFER_IN_DEPOSIT", None),
        ("TRANSFER_OUT", "TRANSFER_OUT_WITHDRAWAL", None),
        ("TRANSFER_OUT", "TRANSFER_OUT_TRANSFER_OUT_FROM_APPS", None),
        ("OTHER", "OTHER_OTHER", None),
        ("SOMETHING_NEW", "SOMETHING_NEW_ENTIRELY", None),
        (None, None, None),
    ],
)
def test_categories_use_our_names(
    harness: PlaidHarness,
    credential: Secret,
    primary: str | None,
    detailed: str | None,
    expected: Category | None,
) -> None:
    category = {"primary": primary, "detailed": detailed, "version": "v2"}
    result = page(harness, credential, added=[row(personal_finance_category=category)])
    assert result.added[0].category == expected


def test_a_change_during_paging_restarts_the_sync(
    harness: PlaidHarness, credential: Secret
) -> None:
    expected = sync(harness.provider, credential, SyncState())
    first = supported(harness.provider.sync_transactions(credential, None))
    assert first.has_more
    changed = rejected("TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION")
    harness.plaid.queued["/transactions/sync"] = [changed]
    with pytest.raises(SyncRestartRequired) as error:
        harness.provider.sync_transactions(credential, first.next_cursor)
    assert_no_provider_detail(error.value)
    harness.plaid.queued["/transactions/sync"] = [changed]
    assert sync(harness.provider, credential, SyncState()) == expected


@pytest.mark.parametrize(
    "changes",
    [
        {"next_cursor": "", "transactions_update_status": "NOT_READY"},
        {"next_cursor": "", "transactions_update_status": "unknown"},
        {"next_cursor": "next", "transactions_update_status": "NOT_READY"},
        # Older transactions can still arrive.
        {"next_cursor": "", "transactions_update_status": "INITIAL_UPDATE_COMPLETE"},
        # Contradictions, which would lose rows or pages.
        NOTHING | {"removed": [{"transaction_id": "a"}]},
        NOTHING | {"has_more": True},
    ],
)
def test_a_history_still_being_prepared_is_not_an_empty_page(
    harness: PlaidHarness, credential: Secret, changes: dict[str, object]
) -> None:
    with pytest.raises(ProviderUnavailable):
        page(harness, credential, **changes)


def test_a_bank_without_any_transaction_is_up_to_date(
    harness: PlaidHarness, credential: Secret
) -> None:
    empty = page(harness, credential, **NOTHING)
    assert empty == TransactionPage((), (), (), next_cursor=None, has_more=False)
    # A saved cursor comes from a bank that had some.
    harness.plaid.queued["/transactions/sync"] = [
        reply({"added": [], "modified": [], "removed": [], "has_more": False} | NOTHING)
    ]
    with pytest.raises(ProviderUnavailable):
        harness.provider.sync_transactions(credential, "cursor")


def test_only_a_sent_cursor_can_be_rejected(
    harness: PlaidHarness, credential: Secret
) -> None:
    """Otherwise a bad request would send the caller into recovery."""
    harness.plaid.queued["/transactions/sync"] = [rejected("INVALID_FIELD")] * 2
    with pytest.raises(CursorRejected):
        harness.provider.sync_transactions(credential, "cursor")
    with pytest.raises(ProviderError) as error:
        harness.provider.sync_transactions(credential, None)
    assert not isinstance(error.value, CursorRejected)


def test_transactions_are_never_added_to_a_connection_without_them() -> None:
    """Plaid adds and bills a product when its endpoint is first called."""
    harness = brokerage()
    credential = harness.provider.complete_link(harness.public_token()).credential
    result = harness.provider.sync_transactions(credential, None)
    assert result == Unsupported(Capability.TRANSACTIONS)
    assert "/transactions/sync" not in harness.plaid.paths()


@pytest.mark.parametrize("cursor", [None, "cursor"])
@pytest.mark.parametrize(
    "code",
    ["PRODUCTS_NOT_SUPPORTED", "PRODUCT_NOT_ENABLED", "ADDITIONAL_CONSENT_REQUIRED"],
)
def test_withdrawn_transactions_become_unsupported(
    harness: PlaidHarness, credential: Secret, code: str, cursor: str | None
) -> None:
    harness.plaid.queued["/transactions/sync"] = [rejected(code)]
    result = harness.provider.sync_transactions(credential, cursor)
    assert result == Unsupported(Capability.TRANSACTIONS)


# Investments


HOLDINGS = "/investments/holdings/get"


@pytest.fixture
def holder() -> tuple[PlaidHarness, Secret]:
    harness = brokerage()
    credential = harness.provider.complete_link(harness.public_token()).credential
    harness.plaid.requests.clear()
    return harness, credential


def held(holder: tuple[PlaidHarness, Secret], *changes: dict[str, Any]) -> Position:
    """Fetch rows of one index fund, each with its own changes."""
    harness, credential = holder
    assert harness.plaid.holdings
    fund = load("brokerage_holdings")["holdings"][0]
    harness.plaid.holdings["holdings"] = [fund | change for change in changes]
    report = supported(harness.provider.fetch_positions(credential))
    [found] = [s for s in report.snapshots if s.positions]
    [position] = found.positions
    return position


def test_holdings_are_dated_by_the_last_update(
    holder: tuple[PlaidHarness, Secret],
) -> None:
    harness, credential = holder
    status = harness.plaid.item["status"]
    status["transactions"] = {"last_successful_update": "2026-11-07T00:00:00Z"}
    report = supported(harness.provider.fetch_positions(credential))
    updated = datetime(2026, 11, 5, 21, tzinfo=UTC)
    assert {snapshot.as_of for snapshot in report.snapshots} == {updated}
    assert harness.plaid.paths() == ["/item/get", HOLDINGS, "/item/get"]


def test_an_update_during_the_request_is_read_again(
    holder: tuple[PlaidHarness, Secret],
) -> None:
    """Otherwise two different lists could carry the same time."""
    harness, credential = holder
    older = deepcopy(harness.plaid.item)
    older["item"]["error"] = None
    older["status"]["investments"]["last_successful_update"] = "2026-11-04T21:00:00Z"
    harness.plaid.queued["/item/get"] = [reply(older)]
    report = supported(harness.provider.fetch_positions(credential))
    assert report.snapshots[0].as_of == datetime(2026, 11, 5, 21, tzinfo=UTC)
    assert harness.plaid.paths().count(HOLDINGS) == 2

    # The first request can also be what makes Plaid read the investments.
    older["status"]["investments"] = None
    harness.plaid.queued["/item/get"] = [reply(older)]
    assert supported(harness.provider.fetch_positions(credential)) == report
    harness.plaid.item["status"]["investments"] = None
    with pytest.raises(ProviderUnavailable):
        harness.provider.fetch_positions(credential)


@pytest.mark.parametrize(
    ("changes", "price", "value"),
    [
        # As reported. Both are rounded, so they can differ by less than a cent.
        ({"quantity": 3, "institution_price": 3.333}, "3.333", "10"),
        # The value counts where the two disagree, here through a rounded price.
        ({"quantity": 4000, "institution_price": 0.01}, "0.0025", "10"),
        ({"quantity": 4, "institution_price": None}, "2.5", "10"),
        # Without a value there is only the price.
        ({"institution_price": 7, "institution_value": None}, "7", None),
        ({"institution_price": None, "institution_value": None}, None, None),
        # A short position is owed, so both are negative.
        (
            {"quantity": -4, "institution_price": 2.5, "institution_value": -10},
            "2.5",
            "-10",
        ),
        # The two contradict each other, so neither can be trusted.
        ({"quantity": -4, "institution_price": 2.5}, None, "10"),
        ({"quantity": 4, "institution_price": -2.5}, "2.5", "10"),
        (
            {"quantity": 4, "institution_price": -2.5, "institution_value": None},
            None,
            None,
        ),
        ({"quantity": 4, "institution_price": 2.5, "institution_value": 0}, None, None),
        ({"quantity": 4, "institution_price": 0, "institution_value": 0}, "0", "0"),
        ({"quantity": 4, "institution_price": None, "institution_value": 0}, "0", "0"),
    ],
)
def test_a_price_is_for_one_unit_and_explains_the_value(
    holder: tuple[PlaidHarness, Secret],
    changes: dict[str, Any],
    price: str | None,
    value: str | None,
) -> None:
    found = held(holder, {"institution_value": 10} | changes)
    assert found.price == (price and usd(price))
    assert found.value == (value and usd(value))


@pytest.mark.parametrize(
    ("kind", "price"),
    [
        ("equity", "98.5"),
        ("etf", "98.5"),
        ("mutual fund", "98.5"),
        ("cash", "98.5"),
        ("fixed income", None),
        ("derivative", None),
        ("loan", None),
        ("not listed yet", None),
        (None, None),
    ],
)
def test_a_price_alone_counts_only_where_it_is_for_one_unit(
    holder: tuple[PlaidHarness, Secret], kind: str | None, price: str | None
) -> None:
    """Otherwise it could be for 100 of face value, and count a hundred times."""
    assert holder[0].plaid.holdings
    holder[0].plaid.holdings["securities"][0] |= {"type": kind}
    found = held(holder, {"institution_price": 98.5, "institution_value": None})
    assert found.price == (price and usd(price))


def test_rows_of_one_security_are_added_up(
    holder: tuple[PlaidHarness, Secret],
) -> None:
    one = {"quantity": 0.1, "institution_price": 10, "institution_value": 1}
    two = {"quantity": 0.2, "institution_price": 11, "institution_value": 2.2}
    found = held(holder, one, two | {"institution_price_as_of": "2026-11-04"})
    assert (found.quantity, found.value) == (Decimal("0.3"), usd("3.2"))
    assert found.price and found.price.amount == Decimal("10.666666666667")
    assert found.price_as_of == date(2026, 11, 4)
    # One part that is not known makes the sum unknown.
    assert held(holder, one, two | {"quantity": None}).quantity is None
    found = held(holder, one, two | {"institution_value": None})
    assert (found.price, found.value) == (None, None)
    found = held(holder, one, two | {"iso_currency_code": "EUR"})
    assert (found.price, found.value) == (None, None)


def test_what_was_paid_is_added_up_or_unknown(
    holder: tuple[PlaidHarness, Secret],
) -> None:
    one, two = {"cost_basis": 100.1}, {"cost_basis": 0.2}
    assert held(holder, one, two).cost_basis == usd("100.3")
    assert held(holder, {"cost_basis": 0}).cost_basis == usd("0")
    # Part of a price would look like a gain that never was.
    assert held(holder, one, {"cost_basis": None}).cost_basis is None
    assert held(holder, one, two | {"iso_currency_code": "EUR"}).cost_basis is None


def test_the_kind_of_a_security_is_kept_in_plaids_words(
    holder: tuple[PlaidHarness, Secret],
) -> None:
    holdings = holder[0].plaid.holdings
    assert holdings
    for kind, sector in (("cryptocurrency", "Finance"), (None, None)):
        holdings["securities"][0] |= {"type": kind, "sector": sector}
        security = held(holder, {}).security
        assert (security.type, security.sector) == (kind, sector)
        assert security.kind == SecurityType.OTHER


def test_a_margin_loan_belongs_to_its_account(
    holder: tuple[PlaidHarness, Secret],
) -> None:
    harness, credential = holder
    assert harness.plaid.holdings

    def loans() -> list[Money | None]:
        report = supported(harness.provider.fetch_positions(credential))
        return [snapshot.margin_loan for snapshot in report.snapshots]

    assert loans() == [None, None]
    owing = deepcopy(harness.plaid.accounts["accounts"])
    owing[0]["balances"]["margin_loan_amount"] = 1500.25
    answer = harness.plaid.holdings | {"accounts": owing}
    harness.plaid.queued[HOLDINGS] = [reply(answer)]
    assert loans() == [usd("1500.25"), None]


@pytest.mark.parametrize("security", ["secIndex", "secCash"])
def test_a_value_of_zero_beside_a_real_price_is_not_believed(
    holder: tuple[PlaidHarness, Secret], security: str
) -> None:
    row = {"security_id": security, "institution_price": 1, "quantity": 400}
    zero, real = row | {"institution_value": 0}, row | {"institution_value": 400}
    for rows in ([zero], [real, zero], [zero, zero]):
        found = held(holder, *rows)
        assert (found.price, found.value) == (None, None)
        assert found.quantity == 400 * len(rows)
    for quantity in (-400, 0.01):
        found = held(holder, zero | {"quantity": quantity})
        assert (found.price, found.value) == (None, None)


def test_a_currency_that_is_not_supported_has_no_price(
    holder: tuple[PlaidHarness, Secret],
) -> None:
    code = {"iso_currency_code": None, "unofficial_currency_code": "BTC"}
    found = held(holder, code)
    assert (found.quantity, found.price, found.value) == (Decimal(20), None, None)


@pytest.mark.parametrize(
    ("kind", "subtype", "expected"),
    [
        ("cash", "cash", SecurityType.CASH),
        ("cash", None, SecurityType.CASH),
        ("cash", "money market fund", SecurityType.FUND),
        ("equity", "common stock", SecurityType.EQUITY),
        ("etf", "etf", SecurityType.FUND),
        ("mutual fund", "mutual fund", SecurityType.FUND),
        ("fixed income", "bond", SecurityType.BOND),
        ("derivative", "option", SecurityType.OTHER),
        ("cryptocurrency", "cryptocurrency", SecurityType.OTHER),
        (None, None, SecurityType.OTHER),
    ],
)
def test_security_types(
    holder: tuple[PlaidHarness, Secret],
    kind: str | None,
    subtype: str | None,
    expected: SecurityType,
) -> None:
    assert holder[0].plaid.holdings
    holder[0].plaid.holdings["securities"][0] |= {"type": kind, "subtype": subtype}
    assert held(holder, {}).security.kind == expected


def test_an_account_with_an_undescribed_security_is_incomplete(
    holder: tuple[PlaidHarness, Secret],
) -> None:
    """It could be cash, and saving it would replace the name that we know."""
    harness, credential = holder
    assert harness.plaid.holdings
    row = harness.plaid.holdings["holdings"][0]
    harness.plaid.holdings["holdings"] = [
        row,
        row | {"security_id": "secOther"},
        row | {"account_id": "cDw8retireV6c"},
    ]
    report = supported(harness.provider.fetch_positions(credential))
    complete = {s.account_id: s.complete for s in report.snapshots}
    assert complete["cDw8taxableT4a"] is False and complete["cDw8retireV6c"] is True


def test_a_security_without_a_name_is_still_listed(
    holder: tuple[PlaidHarness, Secret],
) -> None:
    assert holder[0].plaid.holdings
    holder[0].plaid.holdings["securities"][0] |= {"name": None}
    assert held(holder, {}).security.name == "SYNX"
    holder[0].plaid.holdings["securities"][0] |= {"ticker_symbol": None}
    assert held(holder, {}).security.name == "Unnamed security"


def test_cash_is_counted_in_its_own_currency(
    holder: tuple[PlaidHarness, Secret],
) -> None:
    cash = {"security_id": "secCash", "institution_value": 12.5}
    for quantity, price in ((None, None), (1, 12.5), (12.5, 1)):
        row = cash | {"quantity": quantity, "institution_price": price}
        found = held(holder, row)
        assert (found.quantity, found.price) == (Decimal("12.5"), usd("1"))


@pytest.mark.parametrize(
    "code",
    [
        "PRODUCTS_NOT_SUPPORTED",
        "PRODUCT_NOT_ENABLED",
        "ADDITIONAL_CONSENT_REQUIRED",
        "NO_INVESTMENT_ACCOUNTS",
        # The owner left investments out at the bank. The sign-in itself works.
        "ACCESS_NOT_GRANTED",
    ],
)
def test_holdings_that_are_not_shared_are_unsupported(
    holder: tuple[PlaidHarness, Secret], code: str
) -> None:
    harness, credential = holder
    harness.plaid.queued[HOLDINGS] = [rejected(code)]
    result = harness.provider.fetch_positions(credential)
    assert result == Unsupported(Capability.POSITIONS)


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (rejected("PRODUCT_NOT_READY"), ProviderUnavailable),
        (rejected("INVALID_API_KEYS"), KeysRejected),
        (Reply(200, b"not JSON"), ProviderError),
        (reply({"accounts": [], "holdings": []}), ProviderError),
        # An account that is not in the answer.
        (
            reply(
                {
                    "accounts": [],
                    "securities": [],
                    "holdings": load("brokerage_holdings")["holdings"],
                }
            ),
            ProviderError,
        ),
    ],
)
def test_holdings_failures(
    holder: tuple[PlaidHarness, Secret], answer: Reply, expected: type[ProviderError]
) -> None:
    harness, credential = holder
    harness.plaid.queued[HOLDINGS] = [answer]
    with pytest.raises(ProviderError) as error:
        harness.provider.fetch_positions(credential)
    assert type(error.value) is expected
    assert_no_provider_detail(error.value)


def test_a_sign_in_that_expires_during_the_request_is_not_unsupported(
    holder: tuple[PlaidHarness, Secret],
) -> None:
    harness, credential = holder
    working = harness.provider._item(credential)
    harness.expire_login(credential)
    harness.plaid.queued["/item/get"] = [reply(json.loads(json.dumps(working)))]
    with pytest.raises(ReauthRequired):
        harness.provider.fetch_positions(credential)


# Failures


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        *(
            (rejected(code), ReauthRequired)
            for code in (
                "ACCESS_NOT_GRANTED",
                "INSUFFICIENT_CREDENTIALS",
                "INVALID_CREDENTIALS",
                "INVALID_MFA",
                "ITEM_LOCKED",
                "ITEM_LOGIN_REQUIRED",
                "PASSWORD_RESET_REQUIRED",
                "USER_SETUP_REQUIRED",
            )
        ),
        (rejected("ITEM_CONCURRENTLY_DELETED"), ConnectionClosed),
        (rejected("ITEM_NOT_FOUND"), ConnectionClosed),
        (rejected("USER_PERMISSION_REVOKED"), ConnectionClosed),
        (rejected("INSTITUTION_DOWN"), ProviderUnavailable),
        (rejected("INSTITUTION_NOT_AVAILABLE"), ProviderUnavailable),
        (rejected("INSTITUTION_NOT_RESPONDING"), ProviderUnavailable),
        (rejected("PRODUCT_NOT_READY"), ProviderUnavailable),
        (rejected("TRANSACTIONS_LIMIT", 429), ProviderUnavailable),
        (rejected("INTERNAL_SERVER_ERROR", 500), ProviderUnavailable),
        # The code is enough without the status, and the status without a body.
        (rejected("TRANSACTIONS_LIMIT"), ProviderUnavailable),
        (rejected("INTERNAL_SERVER_ERROR"), ProviderUnavailable),
        (Reply(429, b""), ProviderUnavailable),
        (Reply(502, b"<html>Bad gateway</html>"), ProviderUnavailable),
        (Reply(502, HUGE_EXPONENT), ProviderUnavailable),
        (Reply(502, DEEP_NESTING), ProviderUnavailable),
        (ConnectionResetError(DETAIL), ProviderUnavailable),
        # Trying these again would not help, and they do not end the connection.
        (rejected("INVALID_API_KEYS"), KeysRejected),
        # Plaid also answers this when the token belongs to another environment.
        (rejected("INVALID_ACCESS_TOKEN"), KeysRejected),
        (rejected("INSTITUTION_NO_LONGER_SUPPORTED"), ProviderError),
        (rejected("TRANSACTIONS_SYNC_ITEM_LIMIT_EXCEEDED"), ProviderError),
        (Reply(200, b"not JSON"), ProviderError),
        (Reply(200, b"[]"), ProviderError),
        (Reply(200, HUGE_EXPONENT), ProviderError),
        (Reply(200, DEEP_NESTING), ProviderError),
        (Reply(200, b'{"added": NaN}'), ProviderError),
        (reply({"added": [{"amount": DETAIL}]}), ProviderError),
    ],
)
def test_failures(
    harness: PlaidHarness,
    credential: Secret,
    answer: Reply | OSError,
    expected: type[ProviderError],
) -> None:
    harness.plaid.queued["/transactions/sync"] = [answer]
    with pytest.raises(ProviderError) as error:
        harness.provider.sync_transactions(credential, "cursor")
    assert type(error.value) is expected
    assert_no_provider_detail(error.value)


@pytest.mark.parametrize(
    ("answer", "code"),
    [
        (rejected("PRODUCT_NOT_READY"), "PRODUCT_NOT_READY"),
        (rejected("INSTITUTION_DOWN", 500), "INSTITUTION_DOWN"),
        (rejected("ITEM_LOGIN_REQUIRED"), "ITEM_LOGIN_REQUIRED"),
        # One that the adapter has no rule for says most.
        (reply({"error_code": "A_NEW_CODE"}, 400), "A_NEW_CODE"),
        (Reply(502, b"<html>Bad gateway</html>"), None),
        (ConnectionResetError(DETAIL), None),
        # Only the shape of a code gets into the log.
        (reply({"error_code": "access-sandbox-1"}, 400), None),
        (reply({"error_code": "Synthetic Cafe"}, 400), None),
        (reply({"error_code": "ITEM_LOGIN_REQUIRED\n"}, 400), None),
        (reply({"error_code": "A" * 65}, 400), None),
        (reply({"error_code": ["ITEM_LOCKED"]}, 400), None),
    ],
)
def test_a_failure_keeps_only_plaids_code(
    harness: PlaidHarness, credential: Secret, answer: Reply | OSError, code: str | None
) -> None:
    harness.plaid.queued["/transactions/sync"] = [answer]
    with pytest.raises(ProviderError) as error:
        harness.provider.sync_transactions(credential, "cursor")
    assert error.value.provider_code == code


@pytest.mark.parametrize("code", [None, "INSTITUTION_DOWN"])
def test_a_bank_that_was_never_read_says_why(
    holder: tuple[PlaidHarness, Secret], code: str | None
) -> None:
    harness, credential = holder
    never: Any = {**harness.provider._item(credential), "status": {}}
    never["item"] = never["item"] | {"error": code and failure(code)}
    provider = harness.provider
    for fetch in (provider.fetch_balances, provider.fetch_positions):
        harness.plaid.queued["/item/get"] = [reply(never)] * 4
        with pytest.raises(ProviderUnavailable) as error:
            fetch(credential)
        assert error.value.provider_code == code


@pytest.mark.parametrize("has_more", [None, "false"])
def test_a_page_must_say_whether_more_follow(
    harness: PlaidHarness, credential: Secret, has_more: object
) -> None:
    with pytest.raises(ProviderError):
        page(harness, credential, has_more=has_more)


def test_a_configuration_mistake_does_not_look_like_a_removal(
    harness: PlaidHarness, credential: Secret
) -> None:
    wrong_environment = rejected("INVALID_ACCESS_TOKEN")
    for path, call in (
        ("/item/get", harness.provider.fetch_access),
        ("/item/remove", harness.provider.disconnect),
    ):
        harness.plaid.queued[path] = [wrong_environment]
        with pytest.raises(ProviderError) as error:
            call(credential)
        assert type(error.value) is KeysRejected


def test_an_expired_sign_in_is_noticed_behind_cached_data(
    harness: PlaidHarness, credential: Secret
) -> None:
    harness.expire_login(credential)
    cached = [reply(harness.plaid.accounts)] * 2
    harness.plaid.queued["/accounts/get"] = list(cached)
    for fetch in (harness.provider.fetch_accounts, harness.provider.fetch_balances):
        with pytest.raises(ReauthRequired):
            fetch(credential)


def test_the_end_of_the_owners_permission_is_read(
    harness: PlaidHarness, credential: Secret
) -> None:
    item = harness.plaid.item["item"]
    # A time without an offset does not say when it ends.
    for value, expected in (
        ("2027-11-06T14:30:00Z", datetime(2027, 11, 6, 14, 30, tzinfo=UTC)),
        ("2027-11-06T14:30:00", None),
        (None, None),
    ):
        item["consent_expiration_time"] = value
        access = harness.provider.fetch_access(credential)
        assert access == Access(ConnectionStatus.ACTIVE, expected)


def test_an_institution_outage_does_not_end_the_connection(
    harness: PlaidHarness, credential: Secret
) -> None:
    harness.plaid.items[credential.reveal()].error = "INSTITUTION_DOWN"
    status = harness.provider.fetch_access(credential).status
    assert status == ConnectionStatus.ACTIVE
    harness.plaid.queued["/item/get"] = [rejected("INTERNAL_SERVER_ERROR", 500)]
    with pytest.raises(ProviderUnavailable):
        harness.provider.fetch_access(credential)


# Linking


def test_a_first_sign_in_asks_for_transactions_and_a_repair_does_not(
    harness: PlaidHarness, credential: Secret
) -> None:
    owner = UUID(int=7)
    harness.provider.start_link(owner)
    harness.provider.start_link(owner, credential)
    (_, first), (_, repair) = harness.plaid.requests
    assert first["user"] == repair["user"] == {"client_user_id": str(owner)}
    assert first["products"] == ["transactions"]
    assert first["transactions"] == {"days_requested": 730}
    assert "access_token" not in first
    assert repair["access_token"] == credential.reveal()
    assert not repair.keys() & {"products", "transactions"}
    assert "additional_consented_products" not in repair

    harness.provider.start_link(owner, credential, Capability.POSITIONS)
    _, added = harness.plaid.requests[-1]
    assert added == repair | {"additional_consented_products": ["investments"]}


@pytest.mark.parametrize(
    "answer",
    [
        rejected("INTERNAL_SERVER_ERROR", 500),
        Reply(200, HUGE_EXPONENT),
        reply({"item": {"error": None, "products": None}}),
    ],
)
def test_a_link_that_cannot_finish_leaves_nothing_behind(answer: Reply) -> None:
    """Only a new sign-in can help, so the failure must not look temporary."""
    harness = bank()
    harness.plaid.queued["/item/get"] = [answer]
    with pytest.raises(LinkUnusable) as error:
        harness.provider.complete_link(harness.public_token())
    assert harness.plaid.items == {}
    assert_no_provider_detail(error.value)

    # A failed cleanup does not change the answer.
    harness.plaid.queued["/item/get"] = [answer]
    harness.plaid.queued["/item/remove"] = [rejected("INTERNAL_SERVER_ERROR", 500)]
    with pytest.raises(LinkUnusable):
        harness.provider.complete_link(harness.public_token())


def test_an_outage_while_linking_is_not_a_bad_sign_in(harness: PlaidHarness) -> None:
    path = "/item/public_token/exchange"
    harness.plaid.queued[path] = [rejected("INTERNAL_SERVER_ERROR", 500)]
    with pytest.raises(ProviderUnavailable):
        harness.provider.complete_link(harness.public_token())
    with pytest.raises(LinkRejected) as error:
        harness.provider.complete_link(Secret("public-development-1"))
    # Plaid never finished this one.
    assert not isinstance(error.value, LinkUnusable)


def test_replies_stay_out_of_reprs() -> None:
    assert DETAIL not in repr(rejected("INVALID_FIELD"))


def test_a_webhook_key_is_looked_up_by_its_id(harness: PlaidHarness) -> None:
    path = "/webhook_verification_key/get"
    jwk = {"kid": "key-1", "kty": "EC", "crv": "P-256", "x": "x", "y": "y"}
    provider = harness.provider
    for expired_at in (None, 1560466150):
        key = jwk | {"expired_at": expired_at}
        harness.plaid.queued[path] = [reply({"key": key, "request_id": "synthetic"})]
        assert provider.webhook_key("key-1") == WebhookKey(key, expired_at)
    assert harness.plaid.requests[-1] == (path, {"key_id": "key-1"})
    harness.plaid.queued[path] = [rejected("INVALID_WEBHOOK_VERIFICATION_KEY_ID")]
    assert provider.webhook_key("key-2") is None


@pytest.mark.parametrize(
    "answer",
    [
        # Wrong API keys must not make a genuine webhook look forged.
        rejected("INVALID_API_KEYS"),
        rejected("INTERNAL_SERVER_ERROR", 500),
        reply({"request_id": "synthetic"}),
        reply({"key": {"expired_at": "soon"}}),
        OSError(),
    ],
)
def test_a_failed_key_lookup_is_not_an_unknown_key(
    harness: PlaidHarness, answer: Reply | OSError
) -> None:
    harness.plaid.queued["/webhook_verification_key/get"] = [answer]
    with pytest.raises(ProviderError):
        harness.provider.webhook_key("key-1")
