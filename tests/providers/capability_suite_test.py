"""Checks every provider adapter must pass.

Subclass CapabilitySuite in a test module and override the harness fixture. The
harness supplies what differs per provider: how a sign-in is simulated and a few
facts read by hand from the source data. This module has no tests of its own. Its
_test suffix makes pytest show the values when an assertion here fails.
"""

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, fields, is_dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from itertools import pairwise
from typing import NamedTuple, Protocol
from uuid import UUID

import pytest
from financial_core.accounts import Money
from providers.contracts import (
    REQUIRED,
    Capability,
    ConnectionClosed,
    ConnectionStatus,
    CursorRejected,
    Link,
    LinkRejected,
    Position,
    Provider,
    ProviderAccount,
    ProviderAccountType,
    ProviderError,
    ProviderTransaction,
    ReauthRequired,
    Secret,
    SyncRestartRequired,
    UnreadableTransaction,
    Unsupported,
)

FETCHES: Mapping[Capability, Callable[[Provider, Secret], object]] = {
    Capability.ACCOUNTS: lambda p, c: p.fetch_accounts(c),
    Capability.BALANCES: lambda p, c: p.fetch_balances(c),
    Capability.TRANSACTIONS: lambda p, c: p.sync_transactions(c, None),
    Capability.POSITIONS: lambda p, c: p.fetch_positions(c),
}


class KnownBalance(NamedTuple):
    current: Money | None
    available: Money | None


class KnownHoldings(NamedTuple):
    complete: bool
    positions: Sequence[Position]


class Harness(Protocol):
    """Read the known facts from the source by hand, not from the adapter.

    The suite can only catch mistakes that the test data can show. Use a page size
    small enough that a sync spans several pages, and include a missing balance and
    an amount such as 74.30 that a float cannot hold exactly.

    IDs can differ per connection. Leave every id blank, write the account's name as
    account_id and write the pending row's description as pending_id. All other
    fields must match exactly.
    """

    @property
    def provider(self) -> Provider: ...

    @property
    def capabilities(self) -> frozenset[Capability]: ...

    @property
    def institution(self) -> tuple[str, str]:
        """The provider's institution ID and its name."""

    @property
    def accounts(self) -> Sequence[ProviderAccount]: ...

    @property
    def balances(self) -> Mapping[str, KnownBalance]:
        """Every account. None is unavailable and money owed is positive."""

    @property
    def history(self) -> Sequence[Mapping[str, Sequence[ProviderTransaction]]]:
        """Rows by description after each sync. List a removed row as empty.

        Include an inflow, an outflow, a charge that goes from pending to posted
        and, if there is a card, a purchase on it. A pending_id is expected only
        when the step before still held the pending row.
        """

    @property
    def unreadable(self) -> Sequence[UnreadableTransaction]:
        """Every transaction that cannot be normalized, after each sync."""

    @property
    def holdings(self) -> Mapping[str, KnownHoldings | None]:
        """Every investment account. None means its holdings are unsupported."""

    def public_token(self) -> Secret:
        """Finish a new sign-in and return its one-time token."""

    def wait_until_ready(self, credential: Secret) -> None:
        """Wait for a new connection's history, if the provider prepares it."""

    def advance(self, credential: Secret) -> None:
        """Make the next step of history available."""

    def expire_login(self, credential: Secret) -> None: ...

    def finish_relink(self, credential: Secret, link_token: Secret) -> None:
        """Finish the sign-in that start_link opened with this token."""


@dataclass(frozen=True)
class SyncState:
    """What a worker stores for a connection. Commit all of it together."""

    cursor: str | None = None
    rows: Mapping[str, ProviderTransaction] = field(default_factory=dict)
    unreadable: Mapping[str, UnreadableTransaction] = field(default_factory=dict)


def connect(harness: Harness) -> Link:
    link = harness.provider.complete_link(harness.public_token())
    harness.wait_until_ready(link.credential)
    return link


def supported[T](result: T | Unsupported) -> T:
    assert not isinstance(result, Unsupported)
    return result


def sync(provider: Provider, credential: Secret, saved: SyncState) -> SyncState:
    """Run one full sync the way a worker must."""
    for _ in range(3):
        cursor, rows, unreadable = saved.cursor, dict(saved.rows), {**saved.unreadable}
        try:
            while True:
                page = supported(provider.sync_transactions(credential, cursor))
                for skipped in page.unreadable:
                    unreadable[skipped.id] = skipped
                for row in (*page.added, *page.modified):
                    rows[row.id] = row
                    unreadable.pop(row.id, None)
                for removed in page.removed:
                    rows.pop(removed, None)
                    unreadable.pop(removed, None)
                cursor = page.next_cursor
                if not page.has_more:
                    return SyncState(cursor, rows, unreadable)
        except SyncRestartRequired:
            continue
        except CursorRejected:
            assert saved.cursor is not None
            return _recover(saved, sync(provider, credential, SyncState()))
    raise AssertionError("Sync kept restarting")


def _recover(saved: SyncState, full: SyncState) -> SyncState:
    """Replace what is stored, except posted items the new history is too short for."""
    oldest: dict[str, date] = {}
    returned: list[ProviderTransaction | UnreadableTransaction] = [
        *full.rows.values(),
        *full.unreadable.values(),
    ]
    for item in returned:
        if item.posted_on:
            known = oldest.get(item.account_id, item.posted_on)
            oldest[item.account_id] = min(known, item.posted_on)

    def predates(item: ProviderTransaction | UnreadableTransaction) -> bool:
        start = oldest.get(item.account_id, date.max)
        return item.posted_on is not None and item.posted_on < start

    # An unreadable row still exists, so its last readable version stays.
    rows = {
        id: row
        for id, row in saved.rows.items()
        if predates(row) or id in full.unreadable
    }
    unreadable = {
        id: marker
        for id, marker in saved.unreadable.items()
        if (predates(marker) or id in rows) and id not in full.rows
    }
    return SyncState(
        full.cursor, {**rows, **full.rows}, {**unreadable, **full.unreadable}
    )


def assert_normalized(value: object) -> None:
    """Reject raw payloads, floats and SDK objects at any depth."""
    if isinstance(value, tuple | frozenset):
        for item in value:
            assert_normalized(item)
    elif is_dataclass(value):
        assert type(value) is Money or type(value).__module__ == "providers.contracts"
        for item in fields(value):
            assert_normalized(getattr(value, item.name))
    elif isinstance(value, Enum):
        assert type(value).__module__ == "providers.contracts"
    else:
        assert type(value) in {str, bool, Decimal, date, datetime, type(None)}, value


def assert_no_provider_detail(error: ProviderError) -> None:
    """A chained SDK error would put its raw response in logs."""
    assert str(error) == type(error).message
    assert error.__cause__ is None
    assert error.__context__ is None or error.__suppress_context__


def assert_fetches_raise(
    expected: type[ProviderError], harness: Harness, credential: Secret
) -> None:
    for capability in harness.capabilities & FETCHES.keys():
        with pytest.raises(expected) as error:
            FETCHES[capability](harness.provider, credential)
        assert_no_provider_detail(error.value)


def assert_covers_signs_and_posting(harness: Harness) -> None:
    """A harness that leaves these out could not catch the usual mistakes."""
    known = [row for step in harness.history for rows in step.values() for row in rows]
    assert {row.amount.amount > 0 for row in known} == {True, False}
    cards = {
        account.name
        for account in harness.accounts
        if account.kind == ProviderAccountType.CREDIT_CARD
    }
    assert cards <= {row.account_id for row in known if row.amount.amount < 0}
    # The description may change on posting, in which case pending_id links the two.
    assert any(
        not row.pending
        and [r.pending for r in before.get(row.pending_id or text, ())] == [True]
        for before, after in pairwise(harness.history)
        for text, rows in after.items()
        for row in rows
    ), "The harness history needs a charge that goes from pending to posted"


class CapabilitySuite:
    @pytest.fixture
    def harness(self) -> Harness:
        raise NotImplementedError("Override this fixture for each adapter")

    @pytest.fixture
    def credential(self, harness: Harness) -> Secret:
        return connect(harness).credential

    def test_link(self, harness: Harness) -> None:
        assert harness.provider.start_link(UUID(int=1)).reveal()
        first, second = connect(harness), connect(harness)
        assert first.connection.id != second.connection.id
        assert first.credential.reveal() != second.credential.reveal()
        assert first.credential.reveal() not in f"{first!r} {first}"
        assert_normalized(first.connection)
        institution = (
            first.connection.institution_id,
            first.connection.institution_name,
        )
        assert institution == harness.institution
        status = harness.provider.fetch_access(first.credential).status
        assert status == ConnectionStatus.ACTIVE

    def test_rejected_link(self, harness: Harness) -> None:
        with pytest.raises(LinkRejected) as error:
            harness.provider.complete_link(Secret("never-issued"))
        assert_no_provider_detail(error.value)

    def test_declared_capabilities_match_results(self, harness: Harness) -> None:
        link = connect(harness)
        assert link.connection.capabilities == harness.capabilities
        assert harness.capabilities >= REQUIRED
        for capability, fetch in FETCHES.items():
            result = fetch(harness.provider, link.credential)
            if capability in harness.capabilities:
                assert not isinstance(result, Unsupported)
                assert_normalized(result)
            else:
                assert result == Unsupported(capability)

    def test_accounts_and_balances(self, harness: Harness, credential: Secret) -> None:
        accounts = {a.id: a for a in harness.provider.fetch_accounts(credential)}
        found = [replace(a, id="") for a in harness.provider.fetch_accounts(credential)]
        assert len(accounts) == len(found) > 0
        assert Counter(found) == Counter(harness.accounts)
        if Capability.BALANCES not in harness.capabilities:
            pytest.skip("Balances unsupported")
        balances = supported(harness.provider.fetch_balances(credential))
        assert sorted(b.account_id for b in balances) == sorted(accounts)
        for balance in balances:
            for money in (balance.current, balance.available):
                currency = accounts[balance.account_id].currency
                assert money is None or money.currency == currency
        # A missing balance stays None and is never reported as zero.
        assert {
            accounts[b.account_id].name: (b.current, b.available) for b in balances
        } == harness.balances

    def test_transactions(self, harness: Harness, credential: Secret) -> None:
        if Capability.TRANSACTIONS not in harness.capabilities:
            pytest.skip("Transactions unsupported")
        provider = harness.provider
        accounts = {a.id: a for a in provider.fetch_accounts(credential)}
        assert_covers_signs_and_posting(harness)
        state = SyncState()
        for step, expected in enumerate(harness.history):
            if step:
                harness.advance(credential)
            saved, state = state, sync(provider, credential, state)
            for description, known in expected.items():
                found = []
                for row in state.rows.values():
                    if row.description != description:
                        continue
                    pending = saved.rows.get(row.pending_id or "")
                    found.append(
                        replace(
                            row,
                            id="",
                            account_id=accounts[row.account_id].name,
                            pending_id=pending.description if pending else None,
                        )
                    )
                assert Counter(found) == Counter(known)
            # A replaced pending row is removed in the same sync that posts it.
            replaced = {row.pending_id for row in state.rows.values()}
            assert not replaced & state.rows.keys()
            unreadable = [
                replace(u, id="", account_id=accounts[u.account_id].name)
                for u in state.unreadable.values()
            ]
            assert Counter(unreadable) == Counter(harness.unreadable)
            # A redelivered event repeats the sync and changes nothing.
            again = SyncState(saved.cursor, state.rows, state.unreadable)
            for start in (saved, again):
                repeated = sync(provider, credential, start)
                assert repeated.rows == state.rows
                assert repeated.unreadable == state.unreadable

    def test_rejected_cursor(self, harness: Harness, credential: Secret) -> None:
        if Capability.TRANSACTIONS not in harness.capabilities:
            pytest.skip("Transactions unsupported")
        with pytest.raises(CursorRejected) as error:
            harness.provider.sync_transactions(credential, "never-issued")
        assert_no_provider_detail(error.value)

    def test_positions(self, harness: Harness, credential: Secret) -> None:
        if Capability.POSITIONS not in harness.capabilities:
            pytest.skip("Positions unsupported")
        accounts = {a.id: a for a in harness.provider.fetch_accounts(credential)}
        report = supported(harness.provider.fetch_positions(credential))
        found = {accounts[s.account_id].name: s for s in report.snapshots}
        unsupported = {accounts[account_id].name for account_id in report.unsupported}
        assert len(found) == len(report.snapshots)
        # Holdings the institution does not share are named, never shown as empty.
        assert not found.keys() & unsupported
        assert found.keys() | unsupported == harness.holdings.keys()
        assert harness.holdings.keys() == {
            a.name for a in harness.accounts if a.kind == ProviderAccountType.INVESTMENT
        }
        for name, known in harness.holdings.items():
            if known is None:
                assert name in unsupported
                continue
            assert found[name].complete == known.complete
            positions = [
                replace(p, security=replace(p.security, id=""))
                for p in found[name].positions
            ]
            assert Counter(positions) == Counter(known.positions)

    def test_reauthorization(self, harness: Harness, credential: Secret) -> None:
        provider = harness.provider
        before = provider.fetch_accounts(credential)
        harness.expire_login(credential)
        status = provider.fetch_access(credential).status
        assert status == ConnectionStatus.REAUTH_REQUIRED
        assert_fetches_raise(ReauthRequired, harness, credential)
        link_token = provider.start_link(UUID(int=1), credential)
        harness.finish_relink(credential, link_token)
        assert provider.fetch_access(credential).status == ConnectionStatus.ACTIVE
        assert provider.fetch_accounts(credential) == before

    def test_disconnect(self, harness: Harness, credential: Secret) -> None:
        provider = harness.provider
        other = connect(harness).credential
        provider.disconnect(credential)
        provider.disconnect(credential)
        status = provider.fetch_access(credential).status
        assert status == ConnectionStatus.DISCONNECTED
        assert_fetches_raise(ConnectionClosed, harness, credential)
        with pytest.raises(ConnectionClosed) as error:
            provider.start_link(UUID(int=1), credential)
        assert_no_provider_detail(error.value)
        assert provider.fetch_accounts(other)
