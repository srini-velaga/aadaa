"""Daily balance snapshots and broken connections. Run by make check-database."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from secrets import token_hex
from threading import Barrier, Thread
from typing import Any
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from fastapi.testclient import TestClient
from finance_api import app
from finance_worker.refresh import refresh_connection
from financial_core.accounts import AccountType, Money, usd_net_worth
from financial_core.cash_flow import TransferPair
from financial_core.connections import (
    REFRESH_EVERY,
    RETRY_DELAYS,
    ConnectionState,
    is_stale,
)
from postgres import add_account, admin, runtime  # noqa: F401
from postgres_ledger import CARD as OLD_CARD
from postgres_ledger import CHECKING as OLD_CHECKING
from postgres_ledger import record
from postgres_overview import BROKERAGE as OLD_BROKERAGE
from postgres_overview import Call, codes, get, owners  # noqa: F401
from postgres_sync import (
    ACCOUNTS,
    CARD,
    CHECKING,
    CONFIG,
    SAVINGS,
    Bank,
    assert_nothing_to_delete,
    connect,
    cursor_of,
    ledger,
    row,
    stored,
    worker,  # noqa: F401
)
from providers.contracts import (
    ConnectionClosed,
    KeysRejected,
    ProviderBalance,
    ProviderError,
    ProviderUnavailable,
    ReauthRequired,
    Secret,
    SyncRestartRequired,
    Unsupported,
)
from providers.fixtures import BROKERAGE, Delta
from providers.mock import MockProvider
from sqlalchemy import Engine, select

import database.ledger
from database.balances import accounts_on, shown_balances
from database.connection import owner_transaction
from database.demo import DEMO, reader_engine
from database.history import seed_history
from database.ledger import answer_transfer
from database.models import (
    BalanceSnapshot,
    Observation,
    ProviderAccountRow,
    ProviderConnection,
    TransactionRow,
)
from database.provision_demo import provision
from database.refresh import (
    BalanceReading,
    ConnectionHealth,
    due_connections,
    linked_balances,
    load_health,
    record_success,
    resume_connection,
    save_balances,
)
from database.seed import SECOND, seed
from database.sync import (
    Gap,
    SourcePage,
    SyncChanges,
    add_connection,
    link_account,
    load_cursor,
    save_sync,
)

MORNING = datetime(2026, 3, 5, 14, tzinfo=UTC)
FIFTH = date(2026, 3, 5)


@pytest.fixture
def refresher(worker: Engine) -> Engine:  # noqa: F811
    return worker


class Branch(Bank):
    """A bank whose balances the test sets. Each change needs its own source time."""

    def __init__(self) -> None:
        super().__init__((Delta(added=(row("a"),)),))
        self.report(MORNING, checking="100.10", savings="50", card="20.05")

    def report(self, source_at: datetime, **amounts: str | None) -> None:
        self.balances: tuple[ProviderBalance, ...] | Unsupported = tuple(
            ProviderBalance(
                account,
                source_at,
                None if amount is None else Money(Decimal(amount), "USD"),
                None,
            )
            for account, amount in amounts.items()
        )

    def fetch_balances(
        self, credential: Secret
    ) -> tuple[ProviderBalance, ...] | Unsupported:
        super().fetch_balances(credential)  # Fails as the mock was told to.
        return self.balances


def entries(engine: Engine, owner: UUID = DEMO) -> dict[UUID, list[tuple[Any, ...]]]:
    """Every stored entry of the linked accounts, oldest first."""
    found: dict[UUID, list[tuple[Any, ...]]] = {}
    query = (
        select(Observation.__table__)
        .where(Observation.account_id.in_(ACCOUNTS.values()))
        .order_by(Observation.observed_at)
    )
    with owner_transaction(engine, owner) as conn:
        for r in conn.execute(query):
            amount = None if r.amount is None else str(r.amount)
            found.setdefault(r.account_id, []).append((r.as_of, amount))
    return found


def snapshots(engine: Engine, account: UUID = CHECKING) -> list[tuple[Any, ...]]:
    """Each day's closing amount and its source time, through the stored pointer."""
    query = (
        select(BalanceSnapshot.as_of, Observation.amount, BalanceSnapshot.source_at)
        .join(
            Observation,
            sa.and_(
                Observation.owner_id == BalanceSnapshot.owner_id,
                Observation.account_id == BalanceSnapshot.account_id,
                Observation.observed_at == BalanceSnapshot.observed_at,
            ),
        )
        .where(BalanceSnapshot.account_id == account)
        .order_by(BalanceSnapshot.as_of)
    )
    with owner_transaction(engine, DEMO) as conn:
        found = [tuple(r) for r in conn.execute(query)]
        # The pointer agrees with the entry that every total uses.
        shown = conn.execute(
            shown_balances(DEMO).where(Observation.account_id == account)
        )
        assert {(r.as_of, r.amount) for r in shown} == {r[:2] for r in found}
    return found


def health(engine: Engine, connection: UUID, owner: UUID = DEMO) -> ConnectionHealth:
    with owner_transaction(engine, owner) as conn:
        return load_health(conn, owner, connection)


def wait(engine: Engine, connection: UUID) -> timedelta:
    """How long until the next attempt."""
    with owner_transaction(engine, DEMO) as conn:
        now: datetime = conn.execute(select(sa.func.clock_timestamp())).scalar_one()
        planned = load_health(conn, DEMO, connection).next_attempt_at
    assert planned is not None
    return planned - now


def close_to(actual: timedelta, expected: timedelta) -> bool:
    return expected - timedelta(minutes=1) < actual <= expected


def test_duplicate_runs_store_one_closing_snapshot(
    admin: Engine,  # noqa: F811
    runtime: Engine,  # noqa: F811
    refresher: Engine,
) -> None:
    bank = Branch()
    connection, credential = connect(runtime, bank.scenario, bank)

    def refresh() -> None:
        result = refresh_connection(refresher, bank, DEMO, connection, credential)
        assert result.state == ConnectionState.ACTIVE and result.failures == 0

    def balances() -> tuple[object, object]:
        data = stored(admin)
        return data["balance_observations"], data["balance_snapshots"]

    refresh()
    assert entries(runtime) == {
        CHECKING: [(FIFTH, "100.10")],
        SAVINGS: [(FIFTH, "50")],
        CARD: [(FIFTH, "20.05")],
    }
    assert ledger(runtime).keys() == {"a"}
    first = balances()
    for _ in range(3):
        refresh()
    assert balances() == first

    # A later reading of the same amount moves the source time and adds no entry.
    noon = MORNING + timedelta(hours=2)
    bank.report(noon, checking="100.1", savings="50", card="20.05")
    refresh()
    assert balances()[0] == first[0]
    assert snapshots(runtime) == [(FIFTH, Decimal("100.10"), noon)]
    # The last reading before midnight in New York closes the day.
    evening = datetime(2026, 3, 6, 4, 30, tzinfo=UTC)
    bank.report(evening, checking="80", savings="50", card="20.05")
    refresh()
    refresh()
    assert snapshots(runtime) == [(FIFTH, Decimal("80"), evening)]
    assert [amount for _, amount in entries(runtime)[CHECKING]] == ["100.10", "80"]
    # A new day has its own snapshot, also when nothing changed.
    next_day = evening + timedelta(hours=1)
    bank.report(next_day, checking="80", savings="50", card="20.05")
    refresh()
    refresh()
    assert snapshots(runtime) == [
        (FIFTH, Decimal("80"), evening),
        (date(2026, 3, 6), Decimal("80"), next_day),
    ]
    # An answer that is older than what is stored arrives too late to count.
    before = balances()
    bank.report(noon, checking="1", savings="2", card="3")
    refresh()
    assert balances() == before


def test_the_same_source_time_can_carry_a_corrected_amount(
    runtime: Engine,  # noqa: F811
    refresher: Engine,
) -> None:
    # Plaid's time is that of its last update, so the amount can be newer.
    bank = Branch()
    connection, credential = connect(runtime, bank.scenario, bank)
    for amount in ("100", "90", "100"):
        bank.report(MORNING, checking=amount)
        refresh_connection(refresher, bank, DEMO, connection, credential)
    assert [amount for _, amount in entries(runtime)[CHECKING]] == ["100", "90", "100"]
    assert snapshots(runtime) == [(FIFTH, Decimal("100"), MORNING)]


def test_runs_at_the_same_time_store_one_snapshot(
    runtime: Engine,  # noqa: F811
    refresher: Engine,
) -> None:
    bank = Branch()
    connection, _ = connect(runtime, bank.scenario, bank)
    reading = BalanceReading("checking", Money(Decimal("100.10"), "USD"), MORNING)
    start = Barrier(4)
    failures: list[BaseException] = []

    def save() -> None:
        try:
            with owner_transaction(refresher, DEMO) as conn:
                start.wait(10)
                save_balances(conn, DEMO, connection, [reading])
        except BaseException as error:
            failures.append(error)

    threads = [Thread(target=save) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not failures
    assert entries(runtime) == {CHECKING: [(FIFTH, "100.10")]}
    assert len(snapshots(runtime)) == 1


def test_a_missing_balance_is_unknown_and_never_zero(
    runtime: Engine,  # noqa: F811
    refresher: Engine,
) -> None:
    bank = Branch()
    connection, credential = connect(runtime, bank.scenario, bank)
    euro = ProviderBalance("card", MORNING, Money(Decimal(5), "EUR"), None)
    bank.report(MORNING, checking=None, savings="0")
    assert isinstance(bank.balances, tuple)
    bank.balances += (euro,)
    for _ in range(2):
        refresh_connection(refresher, bank, DEMO, connection, credential)
    assert entries(runtime) == {
        CHECKING: [(FIFTH, None)],
        SAVINGS: [(FIFTH, "0")],
        CARD: [(FIFTH, None)],
    }


def test_a_source_time_in_the_future_does_not_block_later_readings(
    runtime: Engine,  # noqa: F811
    refresher: Engine,
) -> None:
    bank = Branch()
    connection, credential = connect(runtime, bank.scenario, bank)
    before = datetime.now(UTC)
    for amount in ("1", "2"):
        bank.report(MORNING.replace(year=2999), checking=amount)
        refresh_connection(refresher, bank, DEMO, connection, credential)
    *_, (_, amount, source_at) = snapshots(runtime)
    assert amount == 2 and source_at < before + timedelta(minutes=5)


def test_an_outage_keeps_the_last_value_and_shows_its_age(
    admin: Engine,  # noqa: F811
    runtime: Engine,  # noqa: F811
    refresher: Engine,
) -> None:
    bank = Branch()
    connection, credential = connect(runtime, bank.scenario, bank)
    good = refresh_connection(refresher, bank, DEMO, connection, credential)
    assert close_to(wait(runtime, connection), REFRESH_EVERY)
    before = stored(admin)

    def net_worth() -> object:
        with owner_transaction(runtime, DEMO) as conn:
            accounts = accounts_on(conn, DEMO, date(2026, 3, 20))
        return usd_net_worth(DEMO, [a for a in accounts if a.id in ACCOUNTS.values()])

    total = net_worth()
    bank.fail_next(credential, ProviderUnavailable())
    failed = refresh_connection(refresher, bank, DEMO, connection, credential)
    assert failed.failures == 1 and failed.last_success_at == good.last_success_at
    after = stored(admin)
    changed = {name for name in before if before[name] != after[name]}
    assert changed == {"provider_connections"}
    assert net_worth() == total
    with owner_transaction(runtime, DEMO) as conn:
        [found] = [
            r for r in conn.execute(linked_balances(DEMO)) if r.account_id == CHECKING
        ]
    assert (found.connection_id, found.as_of) == (connection, FIFTH)
    assert is_stale(AccountType(found.kind), found.source_at, datetime.now(UTC))
    # Recovery needs no help and clears the failure.
    fixed = refresh_connection(refresher, bank, DEMO, connection, credential)
    assert fixed.failures == 0
    assert fixed.last_success_at and good.last_success_at
    assert fixed.last_success_at > good.last_success_at


def make_due(engine: Engine, connection: UUID) -> None:
    """Act as if the wait for the next attempt is over."""
    with owner_transaction(engine, DEMO) as conn:
        conn.execute(
            sa.update(ProviderConnection)
            .where(ProviderConnection.id == connection)
            .values(next_attempt_at=sa.func.clock_timestamp())
        )


def test_our_own_wrong_keys_do_not_pause_a_bank(
    runtime: Engine,  # noqa: F811
    refresher: Engine,
    admin: Engine,  # noqa: F811
) -> None:
    bank = Branch()
    connection, credential = connect(runtime, bank.scenario, bank)
    for _ in range(len(RETRY_DELAYS) + 2):
        with admin.begin() as conn:
            conn.execute(
                sa.update(ProviderConnection).values(
                    next_attempt_at=sa.func.clock_timestamp()
                )
            )
        bank.fail_next(credential, KeysRejected())
        result = refresh_connection(refresher, bank, DEMO, connection, credential)
        assert result.state == ConnectionState.ACTIVE and result.next_attempt_at
    result = refresh_connection(refresher, bank, DEMO, connection, credential)
    assert result.failures == 0


def test_extra_attempts_do_not_use_up_the_retries(
    runtime: Engine,  # noqa: F811
    refresher: Engine,
) -> None:
    bank = Branch()
    connection, credential = connect(runtime, bank.scenario, bank)
    results = []
    # Webhooks and repeated tasks can arrive many times during one outage.
    for _ in range(len(RETRY_DELAYS) + 2):
        bank.fail_next(credential, ProviderUnavailable())
        results.append(
            refresh_connection(refresher, bank, DEMO, connection, credential)
        )
    assert results[0].failures == 1 and set(results) == {results[0]}
    # An early attempt that succeeds still counts, and so does an expired sign-in.
    result = refresh_connection(refresher, bank, DEMO, connection, credential)
    assert result.failures == 0 and result.last_success_at
    bank.fail_next(credential, ProviderUnavailable())
    result = refresh_connection(refresher, bank, DEMO, connection, credential)
    assert result.failures == 1
    bank.expire_login(credential)
    result = refresh_connection(refresher, bank, DEMO, connection, credential)
    assert result.state == ConnectionState.REAUTH_REQUIRED


def test_recovery_is_bounded(
    runtime: Engine,  # noqa: F811
    refresher: Engine,
) -> None:
    bank = Branch()
    connection, credential = connect(runtime, bank.scenario, bank)
    for number, delay in enumerate(RETRY_DELAYS, start=1):
        bank.fail_next(credential, ProviderUnavailable())
        result = refresh_connection(refresher, bank, DEMO, connection, credential)
        assert (result.state, result.failures) == (ConnectionState.ACTIVE, number)
        assert close_to(wait(runtime, connection), delay)
        make_due(runtime, connection)
    bank.fail_next(credential, ProviderUnavailable())
    result = refresh_connection(refresher, bank, DEMO, connection, credential)
    assert result.state == ConnectionState.PAUSED and result.next_attempt_at is None
    bank.asked.clear()
    assert refresh_connection(refresher, bank, DEMO, connection, credential) == result
    assert not bank.asked
    with owner_transaction(runtime, DEMO) as conn:
        assert not due_connections(conn, DEMO)
        assert resume_connection(conn, DEMO, connection)
        assert due_connections(conn, DEMO) == [connection]
    result = refresh_connection(refresher, bank, DEMO, connection, credential)
    assert (result.state, result.failures) == (ConnectionState.ACTIVE, 0)
    assert ledger(runtime).keys() == {"a"}


def test_a_provider_can_ask_for_a_later_retry(
    runtime: Engine,  # noqa: F811
    refresher: Engine,
) -> None:
    bank = Branch()
    connection, credential = connect(runtime, bank.scenario, bank)
    bank.fail_next(credential, ProviderUnavailable(timedelta(hours=3)))
    refresh_connection(refresher, bank, DEMO, connection, credential)
    assert close_to(wait(runtime, connection), timedelta(hours=3))


def test_an_expired_sign_in_stops_retries_until_it_is_repaired(
    admin: Engine,  # noqa: F811
    runtime: Engine,  # noqa: F811
    refresher: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = Branch()
    connection, credential = connect(runtime, bank.scenario, bank)
    refresh_connection(refresher, bank, DEMO, connection, credential)
    balances = entries(runtime)
    bank.expire_login(credential)
    result = refresh_connection(refresher, bank, DEMO, connection, credential)
    assert result.state == ConnectionState.REAUTH_REQUIRED
    assert result.next_attempt_at is None
    assert entries(runtime) == balances
    with owner_transaction(runtime, DEMO) as conn:
        assert not due_connections(conn, DEMO)

    # A repeated or late task does not reach the provider at all.
    def refuse(*args: object) -> None:
        pytest.fail("asked a provider that needs a new sign-in")

    before = stored(admin)
    with monkeypatch.context() as patch:
        for name in ("fetch_balances", "sync_transactions", "connection_status"):
            patch.setattr(bank, name, refuse)
        for _ in range(3):
            again = refresh_connection(refresher, bank, DEMO, connection, credential)
            assert again == result
    assert stored(admin) == before

    bank.finish_relink(bank.start_link(DEMO, credential))
    with owner_transaction(runtime, DEMO) as conn:
        assert resume_connection(conn, DEMO, connection)
        assert due_connections(conn, DEMO) == [connection]
    bank.report(MORNING + timedelta(days=1), checking="7")
    result = refresh_connection(refresher, bank, DEMO, connection, credential)
    assert result.state == ConnectionState.ACTIVE
    assert entries(runtime)[CHECKING][-1] == (date(2026, 3, 6), "7")


def test_a_closed_connection_cannot_be_resumed(
    runtime: Engine,  # noqa: F811
    refresher: Engine,
) -> None:
    bank = Branch()
    connection, credential = connect(runtime, bank.scenario, bank)
    bank.disconnect(credential)
    result = refresh_connection(refresher, bank, DEMO, connection, credential)
    assert result.state == ConnectionState.DISCONNECTED
    with owner_transaction(runtime, DEMO) as conn:
        assert not resume_connection(conn, DEMO, connection)
    assert health(runtime, connection) == result


@pytest.mark.parametrize("error", [ReauthRequired, ConnectionClosed, ProviderError])
def test_a_slow_run_cannot_undo_a_repair(
    runtime: Engine,  # noqa: F811
    refresher: Engine,
    error: type[ProviderError],
) -> None:
    bank = Branch()
    connection, credential = connect(runtime, bank.scenario, bank)

    def repaired_meanwhile(call: int) -> None:
        with owner_transaction(runtime, DEMO) as conn:
            assert resume_connection(conn, DEMO, connection)
        raise error

    bank.before = repaired_meanwhile
    result = refresh_connection(refresher, bank, DEMO, connection, credential)
    assert (result.state, result.failures) == (ConnectionState.ACTIVE, 0)
    with owner_transaction(runtime, DEMO) as conn:
        assert due_connections(conn, DEMO) == [connection]


def test_a_failed_sync_still_saves_the_balances(
    runtime: Engine,  # noqa: F811
    refresher: Engine,
) -> None:
    bank = Branch()
    connection, credential = connect(runtime, bank.scenario, bank)

    def change(call: int) -> None:
        raise SyncRestartRequired

    bank.before = change
    result = refresh_connection(refresher, bank, DEMO, connection, credential)
    assert result.failures == 1 and result.last_success_at is None
    assert entries(runtime)[CHECKING] == [(FIFTH, "100.10")]
    assert not ledger(runtime) and cursor_of(runtime, connection) is None


def test_an_unexpected_error_counts_and_is_raised(
    runtime: Engine,  # noqa: F811
    refresher: Engine,
) -> None:
    bank = Branch()
    connection, credential = connect(runtime, bank.scenario, bank)

    def crash(call: int) -> None:
        raise RuntimeError("synthetic")

    bank.before = crash
    with pytest.raises(RuntimeError, match="synthetic"):
        refresh_connection(refresher, bank, DEMO, connection, credential)
    assert health(runtime, connection).failures == 1


def test_accounts_that_are_not_linked(
    runtime: Engine,  # noqa: F811
    refresher: Engine,
) -> None:
    bank = Branch()
    connection, credential = connect(
        runtime, bank.scenario, bank, accounts={"checking": CHECKING, "card": None}
    )
    # Savings was opened later. The others stay current while it waits for a link.
    result = refresh_connection(refresher, bank, DEMO, connection, credential)
    assert result.failures == 1
    assert entries(runtime) == {CHECKING: [(FIFTH, "100.10")]}
    assert ledger(runtime).keys() == {"a"}
    with owner_transaction(runtime, DEMO) as conn:
        link_account(conn, DEMO, connection, "savings", SAVINGS)
    result = refresh_connection(refresher, bank, DEMO, connection, credential)
    assert result.failures == 0
    assert entries(runtime).keys() == {CHECKING, SAVINGS}


def test_an_institution_without_transactions_or_balances(
    runtime: Engine,  # noqa: F811
    refresher: Engine,
) -> None:
    provider = MockProvider([replace(BROKERAGE, balances=None)])
    connection, credential = connect(runtime, BROKERAGE, provider, accounts={})
    result = refresh_connection(refresher, provider, DEMO, connection, credential)
    assert (result.state, result.failures) == (ConnectionState.ACTIVE, 0)
    assert not entries(runtime)


def test_owners_cannot_reach_each_others_connections(
    admin: Engine,  # noqa: F811
    runtime: Engine,  # noqa: F811
    refresher: Engine,
) -> None:
    bank = Branch()
    connections = {
        owner: connect(runtime, bank.scenario, bank, owner) for owner in (DEMO, SECOND)
    }
    connection, credential = connections[DEMO]
    refresh_connection(refresher, bank, DEMO, connection, credential)
    assert not entries(runtime, SECOND)
    assert health(runtime, connections[SECOND][0], SECOND).last_success_at is None
    before = stored(admin)
    with pytest.raises(sa.exc.NoResultFound):
        refresh_connection(refresher, bank, SECOND, connection, credential)
    seen = health(runtime, connection)
    reading = BalanceReading("checking", None, MORNING + timedelta(days=1))
    with owner_transaction(runtime, SECOND) as conn:
        assert not resume_connection(conn, SECOND, connection)
        assert not resume_connection(conn, DEMO, connection)
        record_success(conn, DEMO, connection, seen)
        for owner in (DEMO, SECOND):
            with pytest.raises(sa.exc.NoResultFound):
                save_balances(conn, owner, connection, [reading])
        assert not due_connections(conn, DEMO)
        assert not conn.execute(linked_balances(DEMO)).all()
        assert set(conn.scalars(select(BalanceSnapshot.owner_id))) <= {SECOND}
    with runtime.connect() as conn:
        assert not conn.execute(select(BalanceSnapshot.owner_id)).all()
    assert stored(admin) == before


def test_a_worker_cannot_change_saved_balances(
    runtime: Engine,  # noqa: F811
    refresher: Engine,
) -> None:
    bank = Branch()
    connection, credential = connect(runtime, bank.scenario, bank)
    refresh_connection(refresher, bank, DEMO, connection, credential)
    for forbidden in (
        sa.update(Observation).values(amount=0),
        sa.update(BalanceSnapshot).values(as_of=FIFTH),
    ):
        with (
            pytest.raises(sa.exc.ProgrammingError, match="permission denied"),
            owner_transaction(refresher, DEMO) as conn,
        ):
            conn.execute(forbidden)
    assert_nothing_to_delete(refresher, BalanceSnapshot, Observation)


def test_only_an_active_connection_has_a_next_attempt(
    admin: Engine,  # noqa: F811
    runtime: Engine,  # noqa: F811
) -> None:
    bank = Branch()
    connect(runtime, bank.scenario, bank)
    for values in (
        {"state": "reauth_required"},
        {"next_attempt_at": None},
        {"state": "unknown", "next_attempt_at": None},
        {"failures": -1},
    ):
        with pytest.raises(sa.exc.IntegrityError), admin.begin() as conn:
            conn.execute(sa.update(ProviderConnection).values(**values))


def test_rollback_keeps_the_balances(
    admin: Engine,  # noqa: F811
    runtime: Engine,  # noqa: F811
    refresher: Engine,
) -> None:
    bank = Branch()
    connection, credential = connect(runtime, bank.scenario, bank)
    refresh_connection(refresher, bank, DEMO, connection, credential)
    before = entries(runtime)
    command.downgrade(CONFIG, "0007")
    assert "balance_snapshots" not in sa.inspect(admin).get_table_names()
    assert entries(runtime) == before
    command.upgrade(CONFIG, "head")
    command.check(CONFIG)
    with admin.begin() as conn:
        again = load_health(conn, DEMO, connection)
    assert again.state == ConnectionState.ACTIVE and again.next_attempt_at


def test_the_demo_works_without_this_revision(
    admin: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    command.upgrade(CONFIG, "0007")
    seed(admin)
    seed_history(admin)
    monkeypatch.setenv("DEMO_DB_PASSWORD", token_hex(16))
    provision()
    with TestClient(app) as client:
        for path in ("accounts", "overview", "transactions", "cash-flow"):
            result = client.get(f"/v1/demo/{path}")
            assert result.status_code == 200, result.text
    reader_engine().dispose()


def link(
    engine: Engine, owner: UUID, account: UUID, source_at: datetime | None
) -> UUID:
    """Store a connection with one account, and its last reading if there is one."""
    with engine.begin() as conn:
        connection = add_connection(conn, owner, "mock", f"bank-{account.int}")
        link_account(conn, owner, connection, "source", account)
        if source_at is not None:
            amount = Money(Decimal("10.50"), "USD")
            reading = BalanceReading("source", amount, source_at)
            assert not save_balances(conn, owner, connection, [reading])
        return connection


def test_the_api_reports_stale_balances_and_the_reconnect_action(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    get: Call,  # noqa: F811
) -> None:
    now = datetime.now(UTC)
    old, fresh = now - timedelta(days=5), now - timedelta(minutes=5)
    broken = link(admin, owners[1], OLD_CHECKING, old)
    healthy = link(admin, owners[1], OLD_CARD, fresh)
    unread = UUID(int=850)
    with admin.begin() as conn:
        add_account(conn, owners[1], unread.int, kind="savings", source="mock")
        add_account(
            conn, owners[1], 851, kind="savings", source="mock", archived_at=now
        )
    waiting = link(admin, owners[1], unread, None)
    archived = link(admin, owners[1], UUID(int=851), old)
    theirs = link(admin, owners[2], OLD_CHECKING, fresh)

    def set_state(connection: UUID, **values: object) -> None:
        with admin.begin() as conn:
            conn.execute(
                sa.update(ProviderConnection)
                .where(ProviderConnection.id == connection)
                .values(**values)
            )

    set_state(broken, state="reauth_required", next_attempt_at=None)
    set_state(healthy, last_success_at=fresh)
    set_state(waiting, failures=2)
    set_state(archived, state="disconnected", next_attempt_at=None)

    found = {c["id"]: c for c in get(1, "/v1/connections")}
    assert found.keys() == {str(c) for c in (broken, healthy, waiting, archived)}
    first = found[str(broken)]
    assert (first["state"], first["action"]) == ("reauth_required", "reconnect")
    assert first["next_attempt_at"] is None
    [account] = first["accounts"]
    assert account["account_id"] == str(OLD_CHECKING) and account["stale"] is True
    assert datetime.fromisoformat(account["source_at"]) == old
    good = found[str(healthy)]
    assert (good["state"], good["action"]) == ("active", None)
    assert good["last_update_failed"] is False
    assert datetime.fromisoformat(good["last_success_at"]) == fresh
    assert good["accounts"][0]["stale"] is False
    retrying = found[str(waiting)]
    assert retrying["last_update_failed"] and retrying["next_attempt_at"]
    assert retrying["last_success_at"] is None
    assert retrying["accounts"] == [
        {"account_id": str(unread), "as_of": None, "source_at": None, "stale": False}
    ]
    assert (found[str(archived)]["action"], found[str(archived)]["accounts"]) == (
        None,
        [],
    )
    assert [c["id"] for c in get(2, "/v1/connections")] == [str(theirs)]
    set_state(broken, state="paused")
    paused = {c["id"]: c for c in get(1, "/v1/connections")}[str(broken)]
    assert paused["action"] == "retry"

    # The last value still counts, with a warning.
    report = get(1, "/v1/overview")
    assert (report["assets"], report["debts"]) == ("10.50", "10.50")
    [warning] = [w for w in report["warnings"] if w["code"] == "stale_balances"]
    assert warning["account_ids"] == [str(OLD_CHECKING)]
    assert "1 account" in warning["message"]
    assert "stale_balances" not in codes(get(2, "/v1/overview"))
    # A range that ends before the last reading does not use it.
    earlier = get(1, "/v1/overview", end=str(account["as_of"]))
    assert "stale_balances" not in codes(earlier)


def test_the_api_says_which_transactions_could_not_be_saved(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    get: Call,  # noqa: F811
) -> None:
    owner, fresh = owners[1], datetime.now(UTC)
    checking = link(admin, owner, OLD_CHECKING, fresh)
    link(admin, owner, OLD_CARD, fresh)
    theirs = link(admin, owners[2], OLD_CHECKING, fresh)

    reported: dict[UUID, list[Gap]] = {}

    def report(
        connection: UUID, *gaps: tuple[str, date | None], owner: UUID = owner
    ) -> None:
        """Replace everything that could not be saved."""
        closed = [gap.source_id for gap in reported.get(connection, [])]
        found = reported[connection] = [Gap(f"private-{uuid4()}", *gap) for gap in gaps]
        changes = SyncChanges("next", False, [SourcePage([], found, closed)])
        with admin.begin() as conn:
            start = load_cursor(conn, owner, connection)
            assert save_sync(conn, owner, connection, start, changes)

    def cash_flow(**params: str) -> tuple[list[bool], Any]:
        found = get(1, "/v1/cash-flow", **params)
        assert "private-" not in str(found)
        unsaved = [w for w in found["warnings"] if w["code"] == "unsaved_transactions"]
        assert found["total"]["spending"] == "60"
        return [m["partial"] for m in found["months"]], (unsaved or [None])[0]

    def unsaved(**params: str) -> list[tuple[str | None, int]]:
        page = get(1, "/v1/transactions", **params)
        assert "private-" not in str(page)
        return [(u["account_id"], u["count"]) for u in page["unsaved"]]

    with admin.begin() as conn:
        for month in (1, 2):
            for account in (OLD_CHECKING, OLD_CARD, OLD_BROKERAGE):
                day = date(2026, month, 5)
                name = f"{account.int}-{month}"
                record(conn, owner, name, "-10", posted_on=day, account_id=account)
    whole = {"start": "2026-01", "end": "2026-03"}
    assert cash_flow(**whole) == ([False, False], None)
    assert unsaved() == []

    # The provider account "other" has no account here, because its type is unknown.
    with admin.begin() as conn:
        link_account(conn, owner, checking, "other", None)
    january, february = date(2026, 1, 20), date(2026, 2, 20)
    report(checking, ("source", january), ("source", february), ("other", january))
    report(theirs, ("source", january), owner=owners[2])

    listed = {a["id"]: a["unsaved_transactions"] for a in get(1, "/v1/accounts")}
    assert listed[str(OLD_CHECKING)] == 2
    assert sum(listed.values()) == 2
    detail = get(1, f"/v1/accounts/{OLD_CHECKING}")
    assert detail["unsaved_transactions"] == 2

    mine = (str(OLD_CHECKING), 2)
    assert unsaved() == [mine, (None, 1)]
    assert unsaved(account_id=str(OLD_CHECKING)) == [mine]
    assert unsaved(account_id=str(OLD_CARD)) == []
    assert unsaved(start="2026-02-20") == [(str(OLD_CHECKING), 1)]
    assert unsaved(end="2026-02-20") == [(str(OLD_CHECKING), 1), (None, 1)]
    # Nothing tells whether a row that is not stored has this name.
    assert unsaved(search="nothing") == [mine, (None, 1)]

    partial, warning = cash_flow(**whole)
    assert partial == [True, True]
    assert warning["account_ids"] == [str(OLD_CHECKING)]
    assert warning["message"].startswith("3 bank transactions")

    # Net worth adds up balances, which arrive separately, and still says so.
    [warning] = [
        w
        for w in get(1, "/v1/overview")["warnings"]
        if w["code"] == "unsaved_transactions"
    ]
    assert warning["account_ids"] == [str(OLD_CHECKING)]
    assert all(p["partial"] for p in get(1, "/v1/overview")["history"][-1:])

    # Only the months that can be missing something are partial.
    report(checking, ("source", february))
    partial, warning = cash_flow(**whole)
    assert partial == [False, True]
    assert warning["message"].startswith("1 bank transaction ")
    january_only = get(1, "/v1/cash-flow", start="2026-01", end="2026-02")
    assert "unsaved_transactions" not in codes(january_only)
    # An account with nothing but unsaved transactions in a range does have some.
    for day, silent in ((date(2026, 3, 31), True), (date(2026, 4, 9), False)):
        report(checking, ("source", day))
        april = get(1, "/v1/cash-flow", start="2026-04", end="2026-05")
        [none] = [w for w in april["warnings"] if w["code"] == "missing_transactions"]
        assert (str(OLD_CHECKING) in none["account_ids"]) == silent
        assert "unsaved_transactions" in codes(april)
    # Without a date it can belong anywhere, also in a filtered list.
    report(checking, ("source", None))
    assert cash_flow(**whole)[0] == [True, True]
    assert unsaved(start="2026-02-20") == [(str(OLD_CHECKING), 1)]
    # The latest month is reported even if nothing in it could be saved.
    report(checking, ("source", date(2026, 3, 9)))
    assert get(1, "/v1/cash-flow")["months"][-1] == {
        "period": "2026-03",
        "income": None,
        "spending": None,
        "net": None,
        "partial": True,
    }
    # Once everything is saved, nothing is said.
    report(checking)
    assert cash_flow(**whole) == ([False, False], None)
    assert unsaved() == []

    # A placeholder is not a date. It could stand for any day.
    for placeholder in (date.min, date.max):
        report(checking, ("source", placeholder))
        assert cash_flow(**whole)[0] == [True, True]
        assert unsaved(end="2026-02-01") == [(str(OLD_CHECKING), 1)]
        report(checking)

    # January still counts the older version of a row that moved to another account.
    with admin.begin() as conn:
        start = load_cursor(conn, owner, checking)
        moved = Gap(f"{OLD_CHECKING.int}-1", "other", february)
        changes = SyncChanges("next", False, [SourcePage([], [moved], [])])
        assert save_sync(conn, owner, checking, start, changes)
    partial, warning = cash_flow(**whole)
    assert partial == [True, True]
    assert warning["account_ids"] == [str(OLD_CHECKING)]
    assert unsaved(end="2026-02-01") == [(str(OLD_CHECKING), 1)]
    assert unsaved() == [(str(OLD_CHECKING), 1), (None, 1)]

    # The owner accepted it as a transfer that arrived in April.
    april = {"start": "2026-04", "end": "2026-05"}
    assert "unsaved_transactions" not in codes(get(1, "/v1/cash-flow", **april))
    with admin.begin() as conn:
        day = date(2026, 4, 15)
        arrived = record(conn, owner, "in", "10", posted_on=day, account_id=OLD_CARD)
        sent = conn.scalar(
            sa.select(TransactionRow.id).where(
                TransactionRow.owner_id == owner,
                TransactionRow.source_id == f"{OLD_CHECKING.int}-1",
            )
        )
        assert sent and answer_transfer(conn, owner, TransferPair(sent, arrived), True)
    found = get(1, "/v1/cash-flow", **april)
    assert "unsaved_transactions" in codes(found)
    assert found["months"][0]["partial"]


@pytest.mark.parametrize("closes", [True, False])
def test_a_sync_during_a_read_never_hides_what_could_not_be_saved(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    get: Call,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    closes: bool,
) -> None:
    connection = link(admin, owners[1], OLD_CHECKING, datetime.now(UTC))
    gap = Gap("gap", "source", date(2026, 1, 20))

    def sync(gaps: list[Gap], removed: list[str]) -> None:
        with admin.begin() as conn:
            start = load_cursor(conn, owners[1], connection)
            changes = SyncChanges("next", False, [SourcePage([], gaps, removed)])
            assert save_sync(conn, owners[1], connection, start, changes)

    if closes:
        sync([gap], [])
    real = database.ledger.load_ledger

    def interrupted(*args: Any, **kwargs: Any) -> Any:
        """The sync commits just before or just after the ledger is read."""
        if not closes:
            sync([gap], [])
        found = real(*args, **kwargs)
        if closes:
            sync([], ["gap"])
        return found

    monkeypatch.setattr("database.sync.load_ledger", interrupted)
    assert get(1, "/v1/transactions")["unsaved"] == [
        {"account_id": str(OLD_CHECKING), "count": 1}
    ]


def test_a_manual_account_never_receives_a_reading(
    runtime: Engine,  # noqa: F811
    refresher: Engine,
) -> None:
    bank = Branch()
    connection, credential = connect(runtime, bank.scenario, bank)
    with owner_transaction(runtime, DEMO) as conn:
        add_account(conn, DEMO, 860)
        links = set(conn.scalars(select(ProviderAccountRow.account_id)))
    refresh_connection(refresher, bank, DEMO, connection, credential)
    with owner_transaction(runtime, DEMO) as conn:
        assert set(conn.scalars(select(BalanceSnapshot.account_id))) == links
