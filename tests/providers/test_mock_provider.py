from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from itertools import count
from uuid import UUID

import pytest
from capability_suite_test import (
    CapabilitySuite,
    Harness,
    KnownBalance,
    KnownHoldings,
    SyncState,
    assert_covers_signs_and_posting,
    supported,
    sync,
)
from financial_core.accounts import Money
from providers.contracts import (
    Capability,
    ConnectionClosed,
    ConnectionStatus,
    CursorRejected,
    Position,
    ProviderAccount,
    ProviderAccountType,
    ProviderTransaction,
    ReauthRequired,
    Secret,
    Security,
    SecurityType,
    SyncRestartRequired,
    UnreadableTransaction,
    Unsupported,
)
from providers.fixtures import (
    BROKERAGE,
    DISCONNECTED,
    EVERYDAY,
    LOGIN_EXPIRED,
    Delta,
    Scenario,
)
from providers.mock import MockProvider


def usd(amount: str) -> Money:
    return Money(Decimal(amount), "USD")


@dataclass
class MockHarness:
    scenario: Scenario
    capabilities: frozenset[Capability]
    institution: tuple[str, str]
    accounts: Sequence[ProviderAccount]
    balances: Mapping[str, KnownBalance]
    history: Sequence[Mapping[str, Sequence[ProviderTransaction]]] = ()
    unreadable: Sequence[UnreadableTransaction] = ()
    holdings: Mapping[str, KnownHoldings | None] = field(default_factory=dict)
    provider: MockProvider = field(default_factory=MockProvider)
    links: count[int] = field(default_factory=lambda: count(1))

    def public_token(self) -> Secret:
        return self.provider.public_token(self.scenario, next(self.links))

    def wait_until_ready(self, credential: Secret) -> None:
        """Recordings are always ready."""

    def advance(self, credential: Secret) -> None:
        """The saved cursor already selects the next recording."""

    def expire_login(self, credential: Secret) -> None:
        self.provider.expire_login(credential)

    def finish_relink(self, credential: Secret, link_token: Secret) -> None:
        self.provider.finish_relink(link_token)


CHECKING, SAVINGS, CARD = "Everyday Checking", "Rainy Day Savings", "Rewards Card"
PAYROLL = ProviderTransaction(
    "",
    CHECKING,
    usd("2400.00"),
    "PAYROLL",
    posted_on=date(2026, 11, 2),
    category="income",
)
GROCERY = ProviderTransaction(
    "",
    CARD,
    usd("-75.00"),
    "CORNER GROCERY",
    posted_on=date(2026, 11, 3),
    merchant="Corner Grocery",
)
COFFEE = ProviderTransaction(
    "",
    CARD,
    usd("-4.75"),
    "HARBOR COFFEE",
    authorized_on=date(2026, 11, 5),
    merchant="Harbor Coffee",
)
FUEL = ProviderTransaction(
    "", CHECKING, usd("-100.00"), "FUEL HOLD", authorized_on=date(2026, 11, 5)
)
COFFEE_POSTED = ProviderTransaction(
    "",
    CARD,
    usd("-5.25"),
    "HARBOR COFFEE",
    authorized_on=date(2026, 11, 5),
    posted_on=date(2026, 11, 6),
    merchant="Harbor Coffee",
)


def everyday() -> MockHarness:
    return MockHarness(
        EVERYDAY,
        frozenset(Capability) - {Capability.POSITIONS},
        institution=("everyday", "Mock everyday"),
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
                "PAYROLL": [PAYROLL],
                "CORNER GROCERY": [GROCERY],
                "HARBOR COFFEE": [COFFEE],
                "FUEL HOLD": [FUEL],
            },
            {
                "PAYROLL": [PAYROLL],
                "CORNER GROCERY": [GROCERY],
                "HARBOR COFFEE": [replace(COFFEE_POSTED, pending_id="HARBOR COFFEE")],
                "FUEL HOLD": [FUEL],
            },
            {
                "PAYROLL": [PAYROLL],
                "CORNER GROCERY": [replace(GROCERY, amount=usd("-74.30"))],
                "HARBOR COFFEE": [COFFEE_POSTED],
                "FUEL HOLD": [],
            },
        ],
        unreadable=[UnreadableTransaction("", SAVINGS, date(2026, 11, 4))],
    )


def brokerage() -> MockHarness:
    investment = ProviderAccountType.INVESTMENT
    return MockHarness(
        BROKERAGE,
        frozenset(Capability) - {Capability.TRANSACTIONS},
        institution=("brokerage", "Mock brokerage"),
        accounts=[
            ProviderAccount("", "Taxable Brokerage", investment, "USD"),
            ProviderAccount("", "Joint Brokerage", investment, "USD"),
            ProviderAccount("", "Workplace Retirement", investment, "USD"),
            ProviderAccount("", "Digital Wallet", ProviderAccountType.UNKNOWN, None),
        ],
        balances={
            "Taxable Brokerage": KnownBalance(usd("10500.00"), None),
            "Joint Brokerage": KnownBalance(usd("2000.00"), None),
            "Workplace Retirement": KnownBalance(usd("8000.00"), None),
            "Digital Wallet": KnownBalance(None, None),
        },
        holdings={
            "Taxable Brokerage": KnownHoldings(
                True,
                [
                    Position(
                        Security("", "Broad Index", SecurityType.FUND, "SYNX"),
                        Decimal("20"),
                        usd("250.10"),
                        date(2026, 11, 5),
                        usd("5002.00"),
                    ),
                    Position(
                        Security("", "Private Fund", SecurityType.FUND),
                        Decimal("12.5"),
                        None,
                        None,
                        None,
                    ),
                    Position(
                        Security("", "US Dollar", SecurityType.CASH),
                        Decimal("500"),
                        usd("1"),
                        date(2026, 11, 5),
                        usd("500.00"),
                    ),
                ],
            ),
            "Joint Brokerage": KnownHoldings(False, []),
            "Workplace Retirement": None,
        },
    )


class TestMockCapabilities(CapabilitySuite):
    @pytest.fixture(params=[everyday, brokerage])
    def harness(self, request: pytest.FixtureRequest) -> Harness:
        build: Callable[[], Harness] = request.param
        return build()


@pytest.fixture
def mock() -> MockProvider:
    return MockProvider()


def connect(mock: MockProvider, scenario: Scenario) -> Secret:
    return mock.complete_link(mock.public_token(scenario)).credential


def test_replay_is_identical_across_instances() -> None:
    a, b = MockProvider(), MockProvider()
    credential = connect(a, EVERYDAY)
    first = sync(a, credential, SyncState())
    assert sync(b, credential, SyncState()) == first
    assert sync(b, credential, first) == sync(a, credential, first)


def test_page_two_failure_restarts_from_the_original_cursor(mock: MockProvider) -> None:
    credential = connect(mock, EVERYDAY)
    page = supported(mock.sync_transactions(credential, None))
    assert page.has_more
    mock.fail_next(credential, SyncRestartRequired())
    with pytest.raises(SyncRestartRequired):
        mock.sync_transactions(credential, page.next_cursor)
    assert mock.sync_transactions(credential, None) == page

    expected = sync(mock, credential, SyncState())
    mock.fail_next(credential, SyncRestartRequired())
    assert sync(mock, credential, SyncState()) == expected


def test_cursor_from_another_connection_is_rejected(mock: MockProvider) -> None:
    first = mock.complete_link(mock.public_token(EVERYDAY, 1)).credential
    second = mock.complete_link(mock.public_token(EVERYDAY, 2)).credential
    cursor = sync(mock, first, SyncState()).cursor
    with pytest.raises(CursorRejected):
        mock.sync_transactions(second, cursor)


def test_lost_cursor_recovers_without_stale_or_lost_rows() -> None:
    credential = connect(MockProvider(), EVERYDAY)
    stored = sync(MockProvider(), credential, SyncState())
    pending = {r.description for r in stored.rows.values() if r.pending}
    assert pending == {"HARBOR COFFEE", "FUEL HOLD"}
    fee = UnreadableTransaction("fee-pending", "card", None)
    # The payroll row was readable once and has since lost even its date.
    payroll = UnreadableTransaction("payroll", "checking", None)
    markers = {**stored.unreadable, fee.id: fee, payroll.id: payroll}
    stored = replace(stored, unreadable=markers)

    # Later the provider keeps a short history and never mentions those rows again.
    # The coffee and the fee have posted under new IDs and the hold is gone. The
    # payroll and the token reward are too old to return.
    now_unreadable = UnreadableTransaction("grocery", "card", date(2026, 11, 3))
    recent = Delta(
        added=(
            replace(COFFEE_POSTED, id="coffee-posted", account_id="card"),
            replace(COFFEE_POSTED, id="fee", account_id="card", description="FEE"),
        ),
        unreadable=(now_unreadable,),
    )
    later = MockProvider([replace(EVERYDAY, syncs=((recent,),))])
    with pytest.raises(CursorRejected):
        later.sync_transactions(credential, stored.cursor)
    recovered = sync(later, credential, stored)
    assert {r.description: r.amount for r in recovered.rows.values()} == {
        "PAYROLL": usd("2400.00"),
        "CORNER GROCERY": usd("-75.00"),
        "HARBOR COFFEE": usd("-5.25"),
        "FEE": usd("-5.25"),
    }
    assert recovered.unreadable.keys() == {"token-reward", "grocery", "payroll"}


def test_harness_accepts_a_charge_renamed_on_posting() -> None:
    harness = everyday()
    first, second, _ = harness.history
    renamed = replace(
        COFFEE_POSTED, description="HARBOR 42", pending_id="HARBOR COFFEE"
    )
    harness.history = [first, {**second, "HARBOR COFFEE": [], "HARBOR 42": [renamed]}]
    assert_covers_signs_and_posting(harness)
    harness.history = [first]
    with pytest.raises(AssertionError):
        assert_covers_signs_and_posting(harness)


def test_missing_investments_are_unsupported_not_zero(mock: MockProvider) -> None:
    credential = connect(mock, EVERYDAY)
    assert mock.fetch_positions(credential) == Unsupported(Capability.POSITIONS)


def test_unrepresentable_currency_is_not_guessed(mock: MockProvider) -> None:
    accounts = mock.fetch_accounts(connect(mock, BROKERAGE))
    assert {a.name for a in accounts if a.currency is None} == {"Digital Wallet"}


def test_scenarios_can_start_broken(mock: MockProvider) -> None:
    expired = connect(mock, LOGIN_EXPIRED)
    assert mock.fetch_access(expired).status == ConnectionStatus.REAUTH_REQUIRED
    with pytest.raises(ReauthRequired):
        mock.fetch_accounts(expired)
    mock.finish_relink(mock.start_link(UUID(int=1), expired))
    assert mock.fetch_accounts(expired) == EVERYDAY.accounts

    closed = connect(mock, DISCONNECTED)
    assert mock.fetch_access(closed).status == ConnectionStatus.DISCONNECTED
    with pytest.raises(ConnectionClosed):
        mock.sync_transactions(closed, None)
