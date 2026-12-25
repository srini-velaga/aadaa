"""An offline provider that replays fixtures.

Tokens and cursors name their scenario, so separate processes and repeated calls
get the same answers. Only status changes and queued failures live in memory.
"""

from collections.abc import Iterable
from uuid import UUID

from providers.contracts import (
    Access,
    Capability,
    Connection,
    ConnectionClosed,
    ConnectionStatus,
    CursorRejected,
    Link,
    LinkRejected,
    PositionReport,
    ProviderAccount,
    ProviderBalance,
    ProviderError,
    ReauthRequired,
    Secret,
    TransactionPage,
    Unsupported,
)
from providers.fixtures import SCENARIOS, Delta, Scenario

_PUBLIC = "mock-public:"
_ACCESS = "mock-access:"
_LINK = "mock-link:"


class MockProvider:
    def __init__(self, scenarios: Iterable[Scenario] = SCENARIOS) -> None:
        self._scenarios = {scenario.name: scenario for scenario in scenarios}
        self._status: dict[str, ConnectionStatus] = {}
        self._failures: dict[str, ProviderError] = {}

    # Controls for tests and demos. A real adapter has no equivalent.

    def public_token(self, scenario: Scenario, link: int = 1) -> Secret:
        """Act as an owner finishing sign-in. Each link number is a new connection."""
        return Secret(f"{_PUBLIC}{scenario.name}:{link}")

    def expire_login(self, credential: Secret) -> None:
        self._open(credential)
        self._status[credential.reveal()] = ConnectionStatus.REAUTH_REQUIRED

    def finish_relink(self, link_token: Secret) -> None:
        """Act as an owner finishing the repair that start_link opened."""
        if self._find(_LINK, link_token) is None:
            raise LinkRejected
        credential = Secret(_ACCESS + link_token.reveal().removeprefix(_LINK))
        self._open(credential)
        self._status[credential.reveal()] = ConnectionStatus.ACTIVE

    def fail_next(self, credential: Secret, error: ProviderError) -> None:
        """Make the connection's next fetch fail once.

        A sync from None always replays the first recording, not the latest state.
        To test recovery from CursorRejected, use a second provider whose scenario
        starts with the later history.
        """
        self._failures[credential.reveal()] = error

    # Provider

    def start_link(
        self,
        owner_id: UUID,
        existing: Secret | None = None,
        adding: Capability | None = None,
    ) -> Secret:
        if existing is None:
            return Secret(f"{_LINK}new")
        self._open(existing)
        return Secret(_LINK + existing.reveal().removeprefix(_ACCESS))

    def complete_link(self, public_token: Secret) -> Link:
        key = public_token.reveal().removeprefix(_PUBLIC)
        scenario = self._find(_PUBLIC, public_token)
        if scenario is None:
            raise LinkRejected
        connection = Connection(
            id=key,
            institution_id=scenario.name,
            institution_name=f"Mock {scenario.name}",
            capabilities=scenario.capabilities,
        )
        return Link(connection, Secret(_ACCESS + key))

    def fetch_access(self, credential: Secret) -> Access:
        scenario = self._find(_ACCESS, credential)
        if scenario is None:
            return Access(ConnectionStatus.DISCONNECTED)
        status = self._status.get(credential.reveal(), scenario.status)
        if status != ConnectionStatus.ACTIVE:
            return Access(status)
        return Access(status, scenario.access_expires_at)

    def disconnect(self, credential: Secret) -> None:
        self._status[credential.reveal()] = ConnectionStatus.DISCONNECTED

    def fetch_accounts(self, credential: Secret) -> tuple[ProviderAccount, ...]:
        return self._fetch(credential).accounts

    def fetch_balances(
        self, credential: Secret
    ) -> tuple[ProviderBalance, ...] | Unsupported:
        balances = self._fetch(credential).balances
        return Unsupported(Capability.BALANCES) if balances is None else balances

    def fetch_positions(self, credential: Secret) -> PositionReport | Unsupported:
        positions = self._fetch(credential).positions
        return Unsupported(Capability.POSITIONS) if positions is None else positions

    def sync_transactions(
        self, credential: Secret, cursor: str | None
    ) -> TransactionPage | Unsupported:
        syncs = self._fetch(credential).syncs
        if syncs is None:
            return Unsupported(Capability.TRANSACTIONS)
        pages = [
            (delta, number < len(sync))
            for sync in syncs
            for number, delta in enumerate(sync, 1)
        ]
        prefix = f"mock-cursor:{credential.reveal().removeprefix(_ACCESS)}:"
        cursors = [f"{prefix}{index}" for index in range(len(pages) + 1)]
        if cursor is not None and cursor not in cursors:
            raise CursorRejected
        index = 0 if cursor is None else cursors.index(cursor)
        # Past the last recording there is nothing new and the cursor stays put.
        delta, has_more = pages[index] if index < len(pages) else (Delta(), False)
        return TransactionPage(
            added=delta.added,
            modified=delta.modified,
            removed=delta.removed,
            next_cursor=cursors[min(index + 1, len(pages))],
            has_more=has_more,
            unreadable=delta.unreadable,
        )

    def _find(self, prefix: str, token: Secret) -> Scenario | None:
        value = token.reveal()
        name, _, link = value.removeprefix(prefix).rpartition(":")
        if not value.startswith(prefix) or not link.isdecimal():
            return None
        return self._scenarios.get(name)

    def _open(self, credential: Secret) -> Scenario:
        scenario = self._find(_ACCESS, credential)
        if (
            scenario is None
            or self.fetch_access(credential).status == ConnectionStatus.DISCONNECTED
        ):
            raise ConnectionClosed
        return scenario

    def _fetch(self, credential: Secret) -> Scenario:
        scenario = self._open(credential)
        if self.fetch_access(credential).status == ConnectionStatus.REAUTH_REQUIRED:
            raise ReauthRequired
        failure = self._failures.pop(credential.reveal(), None)
        if failure is not None:
            raise failure
        return scenario
