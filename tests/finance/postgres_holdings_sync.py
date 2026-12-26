"""Holdings that a refresh fetches, against PostgreSQL. Run by make check-database."""

import logging
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
import sqlalchemy as sa
from alembic import command
from finance_worker.refresh import refresh_connection
from financial_core.accounts import Money
from financial_core.connections import REFRESH_EVERY, ConnectionState
from financial_core.investments import HoldingsSnapshot
from postgres import add_account, admin, runtime  # noqa: F401
from postgres_refresh import close_to, wait
from postgres_sync import (
    CONFIG,
    assert_nothing_to_delete,
    connect,
    row,
    stored,
    worker,  # noqa: F401
)
from providers.contracts import (
    Capability,
    ConnectionClosed,
    Position,
    PositionReport,
    PositionSnapshot,
    ProviderUnavailable,
    ReauthRequired,
    Secret,
    Security,
    SecurityType,
    TransactionPage,
    Unsupported,
)
from providers.fixtures import BROKERAGE, Delta
from providers.mock import MockProvider
from sqlalchemy import Engine, select

from database.connection import owner_transaction
from database.demo import DEMO
from database.holdings import load_holdings
from database.linking import record_consent, use_consent
from database.models import (
    BalanceSnapshot,
    HoldingRow,
    HoldingSnapshotRow,
    ProviderConnection,
    SecurityRow,
    TransactionRow,
)
from database.refresh import withdraw_consent
from database.seed import SECOND

TAXABLE, JOINT = UUID(int=811), UUID(int=812)
ACCOUNTS: dict[str, UUID | None] = {"taxable": TAXABLE, "joint": JOINT, "wallet": None}
NOON = datetime(2026, 11, 5, 12, tzinfo=UTC)
INDEX = Security("index", "Broad Index", SecurityType.FUND, "SYNX")
PRIVATE = Security("private", "Private Fund", SecurityType.FUND)
ABROAD = Security("abroad", "Synthetic Abroad", SecurityType.EQUITY, "SYNA")
DOLLARS = Security("dollars", "US Dollar", SecurityType.CASH)
MARKET = Security("market", "Money Market", SecurityType.CASH, "SYNMM")
EUROS = Security("euros", "Euro", SecurityType.CASH)


def held(
    security: Security, quantity: str | None, price: str | None = "1", unit: str = "USD"
) -> Position:
    return Position(
        security,
        None if quantity is None else Decimal(quantity),
        None if price is None else Money(Decimal(price), unit),
        None,
        None,
    )


class Broker(MockProvider):
    """An institution whose holdings the test sets."""

    def __init__(self) -> None:
        self.scenario = replace(BROKERAGE, syncs=((Delta(added=(row("a"),)),),))
        super().__init__([self.scenario])
        self.asked = 0
        self.before: Callable[[], None] = lambda: None
        self.error: Exception | None = None
        self.unsupported: tuple[str, ...] = ()
        self.shares = True
        self.snapshots: dict[str, PositionSnapshot] = {}
        self.report(NOON, held(INDEX, "20", "250.10"), held(DOLLARS, "500"))

    def report(
        self,
        as_of: datetime,
        *positions: Position,
        account: str = "taxable",
        complete: bool = True,
    ) -> None:
        snapshot = PositionSnapshot(account, as_of, complete, positions)
        self.snapshots[account] = snapshot

    def fetch_positions(self, credential: Secret) -> PositionReport | Unsupported:
        self.asked += 1
        self.before()
        if self.error:
            raise self.error
        if not self.shares:
            return Unsupported(Capability.POSITIONS)
        return PositionReport(tuple(self.snapshots.values()), self.unsupported)


def agree(engine: Engine, connection: UUID, owner: UUID = DEMO) -> None:
    with owner_transaction(engine, owner) as conn:
        consent = record_consent(conn, owner, "mock", "synthetic", ["investments"])
        assert use_consent(conn, owner, consent, connection)


def link(engine: Engine, broker: Broker, owner: UUID = DEMO) -> tuple[UUID, Secret]:
    with owner_transaction(engine, owner) as conn:
        for account in (TAXABLE, JOINT):
            add_account(conn, owner, account.int, kind="investment", source="mock")
    accounts = {**ACCOUNTS, "checking": UUID(int=801), "retirement": None}
    connection, credential = connect(engine, broker.scenario, broker, owner, accounts)
    return connection, credential


class Refresher:
    def __init__(self, admin: Engine, runtime: Engine, worker: Engine) -> None:  # noqa: F811
        self.admin, self.runtime, self.worker = admin, runtime, worker
        self.broker = Broker()
        self.connection, self.credential = link(runtime, self.broker)

    def __call__(self) -> Any:
        """Refresh once, and return the connection's row."""
        result = refresh_connection(
            self.worker, self.broker, DEMO, self.connection, self.credential
        )
        # Whatever happens to the holdings, the connection itself is fine.
        assert (result.state, result.failures) == (ConnectionState.ACTIVE, 0)
        return self.row()

    def row(self) -> Any:
        with self.admin.connect() as conn:
            return conn.execute(
                select(ProviderConnection.__table__).where(
                    ProviderConnection.id == self.connection
                )
            ).one()

    def holdings(self, account: UUID = TAXABLE) -> HoldingsSnapshot | None:
        with owner_transaction(self.runtime, DEMO) as conn:
            return load_holdings(conn, DEMO, account)

    def held(self) -> dict[str, tuple[str, str | None]]:
        found = self.holdings()
        assert found is not None
        return {
            p.security.name: (str(p.quantity), str(p.price.amount) if p.price else None)
            for p in found.positions
        }


@pytest.fixture
def unshared(admin: Engine, runtime: Engine, worker: Engine) -> Refresher:  # noqa: F811
    return Refresher(admin, runtime, worker)


@pytest.fixture
def refresh(unshared: Refresher) -> Iterator[Refresher]:
    agree(unshared.runtime, unshared.connection)
    yield unshared


def test_holdings_are_never_asked_for_before_the_owner_agrees(
    unshared: Refresher,
) -> None:
    refresh = unshared
    found = refresh()
    assert refresh.broker.asked == 0
    assert (found.holdings_state, found.holdings_success_at) == (None, None)
    assert refresh.holdings() is None
    agree(refresh.runtime, refresh.connection)
    found = refresh()
    assert refresh.broker.asked == 1 and found.holdings_state == "updated"
    assert found.holdings_success_at is not None
    assert refresh.held() == {"Broad Index": ("20", "250.10")}


def test_holdings_arrive_without_any_transaction(
    refresh: Refresher, monkeypatch: pytest.MonkeyPatch
) -> None:
    nothing = TransactionPage((), (), (), next_cursor=None, has_more=False)
    monkeypatch.setattr(refresh.broker, "sync_transactions", lambda *_: nothing)
    found = refresh()
    assert found.last_success_at is not None and found.cursor is None
    assert found.holdings_state == "updated"
    assert refresh.held()["Broad Index"] == ("20", "250.10")


def test_a_repeated_answer_stores_nothing_more(refresh: Refresher) -> None:
    refresh()
    tables = ("holding_snapshots", "holdings", "securities")
    first = [stored(refresh.admin)[name] for name in tables]
    for _ in range(2):
        refresh()
    assert [stored(refresh.admin)[name] for name in tables] == first
    before = refresh.holdings()

    # The same security keeps its ID, also in another account and with a new name.
    renamed = held(replace(INDEX, name="Broader Index"), "21", "251")
    refresh.broker.report(NOON + timedelta(days=1), renamed)
    refresh.broker.report(NOON, held(INDEX, "1", "250"), account="joint")
    refresh()
    after, joint = refresh.holdings(), refresh.holdings(JOINT)
    assert before and after and joint
    ids = {s.positions[0].security.id for s in (before, after, joint)}
    assert len(ids) == 1
    assert refresh.held() == {"Broader Index": ("21", "251")}


def test_what_cannot_be_valued_stays_visible(refresh: Refresher) -> None:
    refresh.broker.report(
        NOON,
        held(INDEX, "20", "250.10"),
        held(PRIVATE, "12.5", None),
        held(ABROAD, "3", "40.2", "EUR"),
        held(EUROS, "7", "1", "EUR"),
        held(DOLLARS, "500.25"),
        held(MARKET, "99.75"),
        held(Security("gone", "Sold", SecurityType.FUND), "0", "3"),
    )
    refresh()
    found = refresh.holdings()
    assert found is not None
    # Cash in the account's own currency is not a position. Other cash is one.
    assert found.cash == Money(Decimal("600.00"), "USD")
    assert refresh.held() == {
        "Broad Index": ("20", "250.10"),
        "Private Fund": ("12.5", None),
        "Synthetic Abroad": ("3", "40.2"),
        "Euro": ("7", "1"),
    }


def test_no_reported_cash_is_not_the_same_as_none(refresh: Refresher) -> None:
    refresh.broker.report(NOON, held(INDEX, "1"))
    refresh()
    found = refresh.holdings()
    assert found is not None and found.cash is None
    refresh.broker.report(NOON + timedelta(hours=1), held(DOLLARS, "0"))
    refresh()
    found = refresh.holdings()
    assert found is not None and found.positions == ()
    assert found.cash == Money(Decimal(0), "USD")


def test_a_position_leaves_only_through_a_complete_answer(refresh: Refresher) -> None:
    refresh.broker.report(NOON, held(INDEX, "20"), held(ABROAD, "3"))
    refresh()
    before = refresh.holdings()
    later = NOON + timedelta(days=1)
    kept: list[tuple[Position, ...]] = [(), (held(INDEX, "20"),)]
    for positions in kept:
        refresh.broker.report(later, *positions, complete=False)
        assert refresh().holdings_state == "failed"
        assert refresh.holdings() == before
    # A quantity that is missing leaves the whole list in doubt.
    refresh.broker.report(later, held(INDEX, "20"), held(ABROAD, None))
    assert refresh().holdings_state == "failed"
    assert refresh.holdings() == before
    # So does an account that is suddenly not shared.
    refresh.broker.snapshots, refresh.broker.unsupported = {}, ("taxable",)
    assert refresh().holdings_state == "failed"
    assert refresh.holdings() == before

    refresh.broker.unsupported = ()
    refresh.broker.report(later, held(INDEX, "20"))
    assert refresh().holdings_state == "updated"
    assert refresh.held().keys() == {"Broad Index"}
    refresh.broker.report(later + timedelta(days=1))
    refresh()
    assert refresh.held() == {}


def test_an_older_answer_never_replaces_a_newer_one(refresh: Refresher) -> None:
    refresh()
    refresh.broker.report(NOON - timedelta(days=1), held(ABROAD, "3"))
    assert refresh().holdings_state == "updated"
    assert refresh.held().keys() == {"Broad Index"}
    # A clock that runs ahead must not hide every later answer.
    refresh.broker.report(datetime.now(UTC) + timedelta(days=9), held(PRIVATE, "1"))
    refresh()
    refresh.broker.report(datetime.now(UTC) + timedelta(days=8), held(ABROAD, "2"))
    refresh()
    assert refresh.held().keys() == {"Synthetic Abroad"}


@pytest.mark.parametrize(
    "error",
    [ProviderUnavailable(), ReauthRequired(), ConnectionClosed(), KeyError("SYNX 20")],
)
def test_a_failure_holds_back_neither_balances_nor_transactions(
    refresh: Refresher, error: Exception, caplog: pytest.LogCaptureFixture
) -> None:
    refresh()
    before = refresh.holdings()
    with refresh.admin.begin() as conn:
        conn.execute(sa.delete(BalanceSnapshot))
        conn.execute(sa.delete(TransactionRow).where(TransactionRow.source_id == "a"))
        conn.execute(sa.update(ProviderConnection).values(cursor=None))
    refresh.broker.error = error
    with caplog.at_level(logging.INFO):
        found = refresh()
    assert "SYNX" not in caplog.text and type(error).__name__ in caplog.text
    # Only our own mistake sends an email at once.
    alarms = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert bool(alarms) == isinstance(error, KeyError)
    assert (found.holdings_state, found.holdings_failures) == ("failed", 1)
    assert refresh.holdings() == before
    data = stored(refresh.admin)
    assert data["balance_snapshots"]
    assert any("a" in r for r in data["transactions"])


def test_missing_holdings_are_fetched_again_sooner(
    refresh: Refresher, caplog: pytest.LogCaptureFixture
) -> None:
    refresh.broker.error = ProviderUnavailable()
    for number, delay in enumerate((0.25, 1, 4, 12, 12), 1):
        # Extra attempts, such as those for webhooks, do not use up the short waits.
        for _ in range(2):
            assert refresh().holdings_failures == number
        assert ("5 times in a row" in caplog.text) == (number == 5)
        planned = wait(refresh.runtime, refresh.connection)
        assert close_to(planned, timedelta(hours=delay)), planned
        with refresh.admin.begin() as conn:
            now = sa.func.clock_timestamp()
            conn.execute(sa.update(ProviderConnection).values(next_attempt_at=now))
    refresh.broker.error = None
    found = refresh()
    assert (found.holdings_state, found.holdings_failures) == ("updated", 0)
    assert close_to(wait(refresh.runtime, refresh.connection), REFRESH_EVERY)


def test_one_account_does_not_hold_back_another(refresh: Refresher) -> None:
    refresh.broker.report(NOON, held(ABROAD, "3"), account="joint", complete=False)
    assert refresh().holdings_state == "failed"
    assert refresh.held().keys() == {"Broad Index"}
    assert refresh.holdings(JOINT) is None
    # Nor does one that never shared any, or that has no account here.
    del refresh.broker.snapshots["joint"]
    refresh.broker.unsupported = ("joint", "retirement", "wallet")
    refresh.broker.report(NOON, held(ABROAD, "3"), account="wallet")
    assert refresh().holdings_state == "updated"
    assert refresh.holdings(JOINT) is None


def test_an_institution_that_shares_none_is_not_a_failure(refresh: Refresher) -> None:
    refresh.broker.snapshots, refresh.broker.unsupported = {}, ("taxable",)
    found = refresh()
    assert (found.holdings_state, found.holdings_failures) == ("unsupported", 0)
    assert found.holdings_success_at is None and refresh.holdings() is None
    assert close_to(wait(refresh.runtime, refresh.connection), REFRESH_EVERY)


@pytest.mark.parametrize("answer", ["another account", "no account", "unsupported"])
def test_an_account_that_drops_out_keeps_its_holdings(
    refresh: Refresher, answer: str
) -> None:
    refresh()
    before = refresh.holdings()
    refresh.broker.snapshots = {}
    if answer == "another account":
        refresh.broker.report(NOON, held(ABROAD, "3"), account="joint")
    refresh.broker.shares = answer != "unsupported"
    assert refresh().holdings_state == "failed"
    assert refresh.holdings() == before
    assert (refresh.holdings(JOINT) is not None) == (answer == "another account")


def test_an_account_that_was_empty_has_nothing_to_lose(refresh: Refresher) -> None:
    refresh.broker.report(NOON)
    assert refresh().holdings_state == "updated"
    # It has a value now, and the institution does not list what it is.
    refresh.broker.snapshots, refresh.broker.unsupported = {}, ("taxable",)
    assert refresh().holdings_state == "unsupported"
    # Cash alone is something to lose.
    refresh.broker.unsupported = ()
    refresh.broker.report(NOON + timedelta(days=1), held(DOLLARS, "5"))
    refresh()
    refresh.broker.snapshots, refresh.broker.unsupported = {}, ("taxable",)
    assert refresh().holdings_state == "failed"


def test_nothing_is_saved_once_the_owner_disconnects(refresh: Refresher) -> None:
    def disconnect() -> None:
        with owner_transaction(refresh.runtime, DEMO) as conn:
            withdraw_consent(conn, DEMO, refresh.connection)

    refresh.broker.before = disconnect
    refresh_connection(
        refresh.worker, refresh.broker, DEMO, refresh.connection, refresh.credential
    )
    assert refresh.broker.asked == 1 and refresh.holdings() is None
    assert refresh.row().state == "disconnecting"
    refresh_connection(
        refresh.worker, refresh.broker, DEMO, refresh.connection, refresh.credential
    )
    assert refresh.broker.asked == 1


def test_two_owners_of_one_security_share_nothing(refresh: Refresher) -> None:
    refresh()
    connection, credential = link(refresh.runtime, refresh.broker, SECOND)
    asked = refresh.broker.asked
    refresh_connection(refresh.worker, refresh.broker, SECOND, connection, credential)
    assert refresh.broker.asked == asked, "The other owner's consent does not count"
    agree(refresh.runtime, connection, SECOND)
    refresh.broker.report(NOON, held(replace(INDEX, name="Theirs"), "7"))
    refresh_connection(refresh.worker, refresh.broker, SECOND, connection, credential)
    with owner_transaction(refresh.runtime, SECOND) as conn:
        theirs = load_holdings(conn, SECOND, TAXABLE)
    mine = refresh.holdings()
    assert mine and theirs
    assert theirs.positions[0].security.id != mine.positions[0].security.id
    assert refresh.held() == {"Broad Index": ("20", "250.10")}


def test_the_worker_cannot_change_or_remove_holdings(refresh: Refresher) -> None:
    refresh()
    assert_nothing_to_delete(
        refresh.worker, HoldingRow, HoldingSnapshotRow, SecurityRow
    )
    for statement in (
        sa.update(HoldingRow).values(quantity=1),
        sa.update(HoldingSnapshotRow).values(cash=1),
        sa.update(SecurityRow).values(id=UUID(int=1)),
    ):
        with (
            pytest.raises(sa.exc.ProgrammingError, match="permission denied"),
            owner_transaction(refresh.worker, DEMO) as conn,
        ):
            conn.execute(statement)


def test_rollback_keeps_the_holdings_and_forgets_how_the_refresh_went(
    refresh: Refresher,
) -> None:
    refresh()
    before = refresh.holdings()
    command.downgrade(CONFIG, "0012")
    assert refresh.holdings() == before
    command.upgrade(CONFIG, "head")
    command.check(CONFIG)
    assert refresh.row().holdings_state is None
    assert refresh.holdings() == before
