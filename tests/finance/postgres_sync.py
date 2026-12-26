"""Bank transaction sync against PostgreSQL. Run by make check-database."""

import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from secrets import token_hex
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from finance_worker.sync import sync_connection
from financial_core.accounts import Money
from financial_core.cash_flow import (
    CashFlow,
    TransferDecision,
    TransferPair,
    cash_flow,
)
from financial_core.ledger import Category, Transaction
from postgres import add_account, admin, runtime  # noqa: F401
from providers.contracts import (
    Access,
    ConnectionClosed,
    ConnectionStatus,
    CursorRejected,
    ProviderError,
    ProviderTransaction,
    ProviderUnavailable,
    ReauthRequired,
    Secret,
    SyncRestartRequired,
    TransactionPage,
    UnreadableTransaction,
    Unsupported,
)
from providers.fixtures import BROKERAGE, EVERYDAY, Delta, Scenario
from providers.mock import MockProvider
from sqlalchemy import Engine, select

from database.balances import accounts_on
from database.connection import owner_transaction, service_engine
from database.demo import DEMO
from database.ledger import (
    answer_transfer,
    load_ledger,
    set_category,
    set_left_out,
)
from database.models import (
    Base,
    ImportRecord,
    ProviderAccountRow,
    ProviderConnection,
    TransactionRow,
    UnreadableRow,
)
from database.provision_worker import WORKER, provision_worker
from database.seed import SECOND
from database.sync import (
    Gap,
    SourcePage,
    SyncChanges,
    UnknownAccount,
    add_connection,
    link_account,
    load_cursor,
    save_sync,
)

CHECKING, SAVINGS, CARD = UUID(int=801), UUID(int=802), UUID(int=803)
ACCOUNTS = {"checking": CHECKING, "savings": SAVINGS, "card": CARD}
CONFIG = Config("database/alembic.ini")
ADRS = Path(__file__).parents[2] / "docs/adr"
# The logins that each of these has statements for, in the same order.
UPDATES = {
    "0031-activity-log.md": ("finance_private", WORKER),
    "0032-usage.md": ("finance_private", WORKER),
    "0033-costs.md": (WORKER, "finance_usage"),
    "0036-passkeys.md": ("finance_private", WORKER),
}


def upgrade_with_log(admin: Engine) -> None:  # noqa: F811
    """After a downgrade, as an update of a hosted environment: the revisions and
    then exactly what the ADRs say. The API answers no request without it."""
    command.upgrade(CONFIG, "head")
    for name, logins in UPDATES.items():
        blocks = re.findall(r"```sql\n(.*?)```", (ADRS / name).read_text(), re.S)
        for login, block in zip(logins, blocks, strict=False):
            with admin.begin() as conn:
                if conn.scalar(sa.text("SELECT to_regrole(:name)"), {"name": login}):
                    conn.exec_driver_sql(block)


@pytest.fixture
def worker(
    admin: Engine,  # noqa: F811
    runtime: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Engine]:
    """The login that the hosted worker uses."""
    password = token_hex(16)
    monkeypatch.setenv("WORKER_DB_PASSWORD", password)
    monkeypatch.setenv("WEBHOOK_DB_PASSWORD", token_hex(16))
    provision_worker()
    engine = service_engine(WORKER, password)
    yield engine
    engine.dispose()


class Bank(MockProvider):
    """The mock with a hook before each page. It records the cursors asked for."""

    def __init__(self, *syncs: Sequence[Delta], name: str = "bank") -> None:
        self.scenario = replace(
            EVERYDAY, name=name, syncs=tuple(tuple(pages) for pages in syncs)
        )
        super().__init__([self.scenario])
        self.asked: list[str | None] = []
        self.before: Callable[[int], None] = lambda call: None

    def sync_transactions(
        self, credential: Secret, cursor: str | None
    ) -> TransactionPage | Unsupported:
        self.asked.append(cursor)
        self.before(len(self.asked))
        return super().sync_transactions(credential, cursor)


def row(
    id: str,
    amount: str = "-10.10",
    day: int | None = 10,
    account: str = "checking",
    currency: str = "USD",
    replaces: str | None = None,
) -> ProviderTransaction:
    """A day of None is pending."""
    return ProviderTransaction(
        id=id,
        account_id=account,
        amount=Money(Decimal(amount), currency),
        description=id.upper(),
        authorized_on=date(2026, 11, 9),
        posted_on=date(2026, 11, day) if day else None,
        pending_id=replaces,
        category="shopping",
    )


def connect(
    engine: Engine,
    scenario: Scenario,
    provider: MockProvider,
    owner: UUID = DEMO,
    accounts: dict[str, UUID | None] | None = None,
) -> tuple[UUID, Secret]:
    link = provider.complete_link(provider.public_token(scenario))
    with owner_transaction(engine, owner) as conn:
        for account in ACCOUNTS.values():
            add_account(conn, owner, account.int, kind="checking", source="mock")
        connection = add_connection(conn, owner, "mock", link.connection.id)
        for source_id, target in (ACCOUNTS if accounts is None else accounts).items():
            link_account(conn, owner, connection, source_id, target)
    return connection, link.credential


def ledger(engine: Engine, owner: UUID = DEMO) -> dict[str, Transaction]:
    """The owner's current rows by the provider's ID, without the seeded year."""
    with owner_transaction(engine, owner) as conn:
        names = {
            r.id: r.source_id
            for r in conn.execute(select(TransactionRow.id, TransactionRow.source_id))
        }
        rows, _ = load_ledger(conn, owner)
        mine = [r for r in rows if r.account_id in ACCOUNTS.values()]
    found = {names[r.id]: r for r in mine}
    assert len(found) == len(mine), "A transaction counts twice"
    return found


def totals(engine: Engine) -> CashFlow:
    with owner_transaction(engine, DEMO) as conn:
        rows, decisions = load_ledger(conn, DEMO)
        return cash_flow(
            DEMO, accounts_on(conn, DEMO, date(2026, 12, 1)), rows, decisions
        )


def gaps(engine: Engine, owner: UUID = DEMO) -> dict[str, tuple[str, date | None]]:
    with owner_transaction(engine, owner) as conn:
        return {
            r.source_id: (r.source_account_id, r.posted_on)
            for r in conn.execute(select(UnreadableRow.__table__))
        }


def cursor_of(engine: Engine, connection: UUID, owner: UUID = DEMO) -> str | None:
    with owner_transaction(engine, owner) as conn:
        return load_cursor(conn, owner, connection)


def stored(engine: Engine) -> dict[str, list[tuple[object, ...]]]:
    """Everything stored, apart from the time at which a row was withdrawn."""
    with engine.connect() as conn:
        return {
            t.name: sorted(
                (
                    tuple(
                        value is not None if key == "removed_at" else value
                        for key, value in r._mapping.items()
                    )
                    for r in conn.execute(select(t))
                ),
                key=repr,
            )
            for t in Base.metadata.tables.values()
        }


def import_row(batch: UUID, source_id: str) -> sa.Insert:
    return sa.insert(TransactionRow).values(
        owner_id=DEMO,
        id=uuid4(),
        account_id=CHECKING,
        source_id=source_id,
        currency="USD",
        amount=Decimal(-1),
        posted_on=date(2026, 11, 15),
        pending=False,
        import_id=batch,
    )


def add_import(engine: Engine) -> UUID:
    """Put a row from a CSV file into the checking account."""
    batch = uuid4()
    with owner_transaction(engine, DEMO) as conn:
        conn.execute(
            sa.insert(ImportRecord).values(
                owner_id=DEMO,
                id=batch,
                account_id=CHECKING,
                file_name="synthetic.csv",
                skipped_lines=[],
            )
        )
        conn.execute(import_row(batch, "imported"))
    return batch


def assert_nothing_to_delete(engine: Engine, *models: type[Base]) -> None:
    """The worker may only delete rows of an owner who asked for it. See ADR 0022."""
    with owner_transaction(engine, DEMO) as conn:
        for model in models:
            assert conn.scalar(select(sa.func.count()).select_from(model))
            assert conn.execute(sa.delete(model)).rowcount == 0


def rewind(engine: Engine, connection: UUID, cursor: str | None) -> None:
    with engine.begin() as conn:
        conn.execute(
            sa.update(ProviderConnection)
            .where(ProviderConnection.id == connection)
            .values(cursor=cursor)
        )


def test_each_sync_and_its_replay(
    admin: Engine,  # noqa: F811
    runtime: Engine,  # noqa: F811
    worker: Engine,
) -> None:
    provider = MockProvider()
    connection, credential = connect(runtime, EVERYDAY, provider)

    def sync() -> None:
        assert sync_connection(worker, provider, DEMO, connection, credential) is None

    starts: list[str | None] = [None]
    expected: list[dict[str, str]] = [
        {
            "payroll": "2400.00",
            "grocery": "-75.00",
            "coffee-pending": "-4.75",
            "fuel-hold": "-100.00",
        },
        {
            "payroll": "2400.00",
            "grocery": "-75.00",
            "coffee-posted": "-5.25",
            "fuel-hold": "-100.00",
        },
        {"payroll": "2400.00", "grocery": "-74.30", "coffee-posted": "-5.25"},
    ]
    for step, amounts in enumerate(expected):
        sync()
        rows = ledger(runtime)
        assert {k: r.amount.amount for k, r in rows.items()} == {
            k: Decimal(v) for k, v in amounts.items()
        }
        assert gaps(runtime) == {"token-reward": ("savings", date(2026, 11, 4))}
        if step == 0:
            with owner_transaction(runtime, DEMO) as conn:
                pending = rows["coffee-pending"]
                assert pending.pending and pending.posted_on == date(2026, 11, 5)
                assert set_category(conn, DEMO, pending.id, Category.DINING)
                assert set_left_out(conn, DEMO, pending.id, True)
        else:
            # The owner's answers moved to the posted charge.
            assert rows["coffee-posted"].user_category == Category.DINING
            assert [k for k, r in rows.items() if r.left_out] == ["coffee-posted"]
        # A batch that is delivered again changes nothing at all.
        before, flow = stored(admin), totals(runtime)
        rewind(admin, connection, starts[-1])
        sync()
        assert (stored(admin), totals(runtime)) == (before, flow)
        starts.append(cursor_of(runtime, connection))
    assert len(set(starts)) == len(starts)
    # Replaying the first two syncs in a row ends in the same place too.
    rewind(admin, connection, starts[1])
    sync()
    sync()
    assert stored(admin) == before
    # With nothing new, the cursor and the ledger stay as they are.
    sync()
    assert stored(admin) == before
    assert rows["payroll"].merchant == "PAYROLL"
    assert rows["payroll"].provider_category == Category.INCOME
    assert rows["grocery"].merchant == "Corner Grocery"
    assert rows["grocery"].provider_category is None


def test_a_long_history_is_saved_in_batches(
    admin: Engine,  # noqa: F811
    runtime: Engine,  # noqa: F811
    worker: Engine,
) -> None:
    def pages(amount: str) -> list[Delta]:
        """Purchases that posted, most with an older version that can be listed."""
        rows = [
            row(f"r{i}", amount, day=1 + i % 28, replaces=f"p{i}" if i % 3 else None)
            for i in range(1500)
        ]
        euros = [row(f"e{i}", currency="EUR") for i in range(500)]
        rows += euros + [row(f"p{i}", amount, day=1) for i in range(500) if i % 3]
        return [Delta(added=tuple(rows[i : i + 500])) for i in range(0, 2500, 500)]

    bank = Bank(pages("-1"))
    connection, credential = connect(runtime, bank.scenario, bank)
    statements: list[str] = []
    sa.event.listen(
        worker,
        "before_cursor_execute",
        lambda _conn, _cursor, statement, *_: statements.append(statement),
    )

    def sync() -> int:
        statements.clear()
        sync_connection(worker, bank, DEMO, connection, credential)
        return len(statements)

    assert sync() < 40
    rows = ledger(runtime)
    assert len(rows) == 1500 and len(gaps(runtime)) == 500
    with owner_transaction(runtime, DEMO) as conn:
        for i in range(100):
            assert set_category(conn, DEMO, rows[f"r{i}"].id, Category.DINING)
    # Fetching everything again is just as quick, and changes nothing.
    before = stored(admin)
    rewind(admin, connection, None)
    assert sync() < 40
    assert stored(admin) == before
    # So is a history that has lost most of its rows.
    kept = pages("-1")[0].added[:100]
    bank._scenarios = Bank([Delta(added=kept)])._scenarios
    rewind(admin, connection, None)
    assert sync() < 40
    assert ledger(runtime).keys() == {f"r{i}" for i in range(100)}
    assert not gaps(runtime)


@pytest.mark.parametrize("first", [True, False])
def test_a_change_during_paging_restarts_from_the_saved_cursor(
    runtime: Engine,  # noqa: F811
    worker: Engine,
    first: bool,
) -> None:
    history = () if first else ((Delta(added=(row("old"),)),),)
    before = Bank(*history, (Delta(added=(row("withdrawn"),)), Delta()))
    after = Bank(*history, (Delta(added=(row("kept"),)), Delta(added=(row("second"),))))
    connection, credential = connect(runtime, before.scenario, before)
    if not first:
        sync_connection(worker, before, DEMO, connection, credential)
        before.asked.clear()
    start = cursor_of(runtime, connection)
    assert (start is None) == first

    def mutate(call: int) -> None:
        if call == 2:
            before._scenarios = after._scenarios
            raise SyncRestartRequired

    before.before = mutate
    sync_connection(worker, before, DEMO, connection, credential)
    assert before.asked[0] == before.asked[2] == start
    assert before.asked[1] == before.asked[3] != start
    assert ledger(runtime).keys() == {"kept", "second"} | (set() if first else {"old"})


def test_endless_changes_store_nothing(
    admin: Engine,  # noqa: F811
    runtime: Engine,  # noqa: F811
    worker: Engine,
) -> None:
    bank = Bank((Delta(added=(row("a"),)), Delta(added=(row("b"),))))
    connection, credential = connect(runtime, bank.scenario, bank)
    before = stored(admin)

    def mutate(call: int) -> None:
        if call % 2 == 0:
            raise SyncRestartRequired

    bank.before = mutate
    with pytest.raises(SyncRestartRequired):
        sync_connection(worker, bank, DEMO, connection, credential)
    assert len(bank.asked) == 6 and stored(admin) == before


def test_a_failure_stores_neither_rows_nor_cursor(
    admin: Engine,  # noqa: F811
    runtime: Engine,  # noqa: F811
    worker: Engine,
) -> None:
    # The second ID is too long to store, after the first row has been written.
    bank = Bank((Delta(added=(row("a"), row("x" * 256))),))
    connection, credential = connect(runtime, bank.scenario, bank)
    before = stored(admin)
    with pytest.raises(sa.exc.IntegrityError):
        sync_connection(worker, bank, DEMO, connection, credential)
    assert stored(admin) == before
    # The same holds for an outage between two pages.
    bank = Bank((Delta(added=(row("a"),)), Delta(added=(row("b"),))))

    def fail(call: int) -> None:
        if call == 2:
            raise ProviderUnavailable

    bank.before = fail
    with pytest.raises(ProviderUnavailable):
        sync_connection(worker, bank, DEMO, connection, credential)
    assert stored(admin) == before
    # The next attempt loses nothing.
    sync_connection(worker, bank, DEMO, connection, credential)
    assert ledger(runtime).keys() == {"a", "b"}


def test_overlapping_syncs_cannot_undo_each_other(
    runtime: Engine,  # noqa: F811
    worker: Engine,
) -> None:
    hold = row("hold", day=None)
    slow = Bank(
        (Delta(added=(hold,)),), (Delta(removed=("hold",)),), (Delta(),), name="same"
    )
    connection, credential = connect(runtime, slow.scenario, slow)
    fast = Bank(*(slow.scenario.syncs or ()), name="same")

    def overtake(call: int) -> None:
        # Two whole syncs commit while the first page is on its way.
        if call == 1:
            for _ in range(2):
                sync_connection(worker, fast, DEMO, connection, credential)
            assert not ledger(runtime)

    slow.before = overtake
    sync_connection(worker, slow, DEMO, connection, credential)
    # The late page is dropped, and the sync goes on from the newer cursor.
    assert not ledger(runtime)
    assert slow.asked == [None, "mock-cursor:same:1:2"]


def test_order_of_changes_within_one_sync(
    runtime: Engine,  # noqa: F811
    worker: Engine,
) -> None:
    def unreadable(id: str) -> UnreadableTransaction:
        return UnreadableTransaction(id, "checking", date(2026, 11, 10))

    bank = Bank(
        (
            Delta(
                added=(
                    row("gone"),
                    row("broken"),
                    row("back"),
                    row("lost"),
                    row("to-euro"),
                    row("euro-again"),
                ),
                unreadable=(unreadable("fixed"), unreadable("dropped")),
            ),
        ),
        (
            Delta(
                added=(row("brief"),),
                modified=(
                    row("fixed"),
                    row("gone", "-11"),
                    row("broken", "-13"),
                    row("to-euro", "-14"),
                ),
                removed=("back", "lost", "euro-again", "never-seen"),
            ),
            Delta(
                added=(row("back", "-12"), row("euro-again", currency="EUR")),
                modified=(row("to-euro", currency="EUR"),),
                removed=("gone", "brief", "dropped"),
                unreadable=(unreadable("broken"), unreadable("lost")),
            ),
        ),
    )
    connection, credential = connect(runtime, bank.scenario, bank)
    sync_connection(worker, bank, DEMO, connection, credential)
    assert gaps(runtime).keys() == {"fixed", "dropped"}
    sync_connection(worker, bank, DEMO, connection, credential)
    # An unreadable change keeps the version that could still be read.
    assert {k: str(r.amount.amount) for k, r in ledger(runtime).items()} == {
        "fixed": "-10.10",
        "broken": "-13",
        "back": "-12",
        "to-euro": "-14",
    }
    assert gaps(runtime).keys() == {"broken", "lost", "to-euro", "euro-again"}


@pytest.mark.parametrize("removed", [(), ("hold",)])
def test_a_later_page_that_leaves_out_the_pending_row(
    runtime: Engine,  # noqa: F811
    worker: Engine,
    removed: tuple[str, ...],
) -> None:
    bank = Bank(
        (Delta(added=(row("hold", day=None),)),),
        (
            Delta(added=(row("posted", replaces="hold"),)),
            Delta(modified=(row("posted", "-11"),), removed=removed),
        ),
    )
    connection, credential = connect(runtime, bank.scenario, bank)
    sync_connection(worker, bank, DEMO, connection, credential)
    hold = ledger(runtime)["hold"]
    with owner_transaction(runtime, DEMO) as conn:
        assert set_category(conn, DEMO, hold.id, Category.DINING)
    sync_connection(worker, bank, DEMO, connection, credential)
    rows = ledger(runtime)
    assert rows.keys() == {"posted"}
    assert rows["posted"].amount.amount == -11
    assert rows["posted"].user_category == Category.DINING


def test_recovery_from_a_rejected_cursor(
    admin: Engine,  # noqa: F811
    runtime: Engine,  # noqa: F811
    worker: Engine,
) -> None:
    def unreadable(id: str, day: int | None) -> UnreadableTransaction:
        posted_on = date(2026, 11, day) if day else None
        return UnreadableTransaction(id, "checking", posted_on)

    bank = Bank(
        (
            Delta(
                added=(
                    row("ancient", day=1),
                    row("missing", day=12),
                    row("kept", day=12),
                    row("hold", day=None),
                    row("early-hold", day=None, account="savings"),
                    row("tip", day=None),
                    row("now-broken", day=12),
                    row("quiet", day=20, account="savings"),
                    row("same-day", day=5),
                    row("torn", day=1),
                    row("card-old", day=9, account="card"),
                    row("card-missing", day=20, account="card"),
                ),
                unreadable=(
                    unreadable("ancient-gap", 2),
                    unreadable("missing-gap", 12),
                    unreadable("undated-gap", None),
                    unreadable("fixed-gap", 12),
                ),
            ),
            Delta(unreadable=(unreadable("torn", None),)),
        ),
    )
    connection, credential = connect(runtime, bank.scenario, bank)
    # An imported file in the same account did not come from this connection.
    add_import(runtime)
    sync_connection(worker, bank, DEMO, connection, credential)
    tip = ledger(runtime)["tip"]
    with owner_transaction(runtime, DEMO) as conn:
        assert set_category(conn, DEMO, tip.id, Category.DINING)
    history = Delta(
        added=(
            row("oldest", day=5),
            row("kept", "-13", day=12),
            row("tip-posted", "-12", day=12, replaces="tip"),
            row("fixed-gap", day=12),
            row("card-hold", day=None, account="card"),
        ),
        unreadable=(
            unreadable("now-broken", 12),
            unreadable("new-gap", 13),
            # A gap also shows how far back the card's history goes.
            UnreadableTransaction("card-gap", "card", date(2026, 11, 10)),
        ),
    )
    # Its cursors start again, so the saved one is unknown to it.
    later = Bank((history,), name="bank")
    rewind(admin, connection, "mock-cursor:expired")
    before = stored(admin)

    def fail(call: int) -> None:
        if call == 2:
            raise ProviderUnavailable

    later.before = fail
    with pytest.raises(ProviderUnavailable):
        sync_connection(worker, later, DEMO, connection, credential)
    assert stored(admin) == before
    later.asked.clear()
    later.before = lambda call: None
    for _ in range(2):
        sync_connection(worker, later, DEMO, connection, credential)
        assert later.asked[:2] == ["mock-cursor:expired", None]
        rows = ledger(runtime)
        assert rows.keys() == {
            "ancient",  # Older than the history that came back.
            "oldest",
            "kept",
            "tip-posted",
            "fixed-gap",
            "now-broken",
            "torn",
            "quiet",  # Nothing came back for its account.
            "card-old",
            "card-hold",
            "imported",
        }
        assert rows["kept"].amount.amount == -13
        assert rows["tip-posted"].user_category == Category.DINING
        assert gaps(runtime).keys() == {
            "ancient-gap",
            "torn",  # Its stored version stayed, so its gap did too.
            "now-broken",
            "new-gap",
            "card-gap",
        }
        rewind(admin, connection, "mock-cursor:expired")
        later.asked.clear()


@pytest.mark.parametrize("day", [10, None])
def test_only_the_newest_version_shows_how_far_back_a_history_goes(
    admin: Engine,  # noqa: F811
    runtime: Engine,  # noqa: F811
    worker: Engine,
    day: int | None,
) -> None:
    bank = Bank((Delta(added=(row("older", day=5), row("missing", day=12))),))
    connection, credential = connect(runtime, bank.scenario, bank)
    sync_connection(worker, bank, DEMO, connection, credential)
    newest = UnreadableTransaction(
        "changed", "checking", date(2026, 11, day) if day else None
    )
    later = Bank(
        (Delta(added=(row("changed", day=1),)), Delta(unreadable=(newest,))),
    )
    rewind(admin, connection, "mock-cursor:expired")
    sync_connection(worker, later, DEMO, connection, credential)
    # Without a date, nothing shows how far back the history goes.
    kept = {"older", "changed"} if day else {"older", "changed", "missing"}
    assert ledger(runtime).keys() == kept


def test_a_bank_without_any_transaction(
    admin: Engine,  # noqa: F811
    runtime: Engine,  # noqa: F811
    worker: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = Bank((Delta(added=(row("first"), row("hold", day=None))),))
    connection, credential = connect(runtime, bank.scenario, bank)

    def cursor() -> str | None:
        with owner_transaction(runtime, DEMO) as conn:
            return load_cursor(conn, DEMO, connection)

    def nothing(*args: object) -> TransactionPage:
        return TransactionPage((), (), (), next_cursor=None, has_more=False)

    with monkeypatch.context() as empty:
        empty.setattr(bank, "sync_transactions", nothing)
        for _ in range(2):
            sync_connection(worker, bank, DEMO, connection, credential)
            assert ledger(runtime) == {} and cursor() is None
    # The first transactions come later.
    sync_connection(worker, bank, DEMO, connection, credential)
    assert ledger(runtime).keys() == {"first", "hold"} and cursor() is not None

    # The whole history is fetched again, and nothing comes back. As with any account
    # that has no posted row in it, only the pending ones go.
    rewind(admin, connection, None)
    monkeypatch.setattr(bank, "sync_transactions", nothing)
    sync_connection(worker, bank, DEMO, connection, credential)
    assert ledger(runtime).keys() == {"first"}


def test_a_first_sync_that_is_rejected_does_not_loop(
    runtime: Engine,  # noqa: F811
    worker: Engine,
) -> None:
    bank = Bank(())
    connection, credential = connect(runtime, bank.scenario, bank)

    def reject(call: int) -> None:
        raise CursorRejected

    bank.before = reject
    with pytest.raises(CursorRejected):
        sync_connection(worker, bank, DEMO, connection, credential)
    assert bank.asked == [None]


def test_accounts_that_the_ledger_cannot_hold(
    admin: Engine,  # noqa: F811
    runtime: Engine,  # noqa: F811
    worker: Engine,
) -> None:
    bank = Bank(
        (
            Delta(
                added=(
                    row("card", account="card"),
                    row("euro", currency="EUR"),
                    row("euro-hold", currency="EUR", day=None),
                    row("a"),
                )
            ),
        ),
        (Delta(added=(row("b"), row("new", account="savings"))),),
    )
    connection, credential = connect(
        runtime, bank.scenario, bank, accounts={"checking": CHECKING, "card": None}
    )
    sync_connection(worker, bank, DEMO, connection, credential)
    assert ledger(runtime).keys() == {"a"}
    known = {
        "euro": ("checking", date(2026, 11, 10)),
        "euro-hold": ("checking", None),
    }
    assert gaps(runtime) == known | {"card": ("card", date(2026, 11, 10))}
    # An account that nobody has linked yet stops the sync before it moves on.
    before = stored(admin)
    with pytest.raises(UnknownAccount):
        sync_connection(worker, bank, DEMO, connection, credential)
    assert stored(admin) == before
    # The same holds if only a gap names it, or if a caller goes on to commit.
    gap = Gap("g", "savings", None)
    unknown = SyncChanges("next", False, [SourcePage([], [gap], [])])
    with owner_transaction(worker, DEMO) as conn:
        start = load_cursor(conn, DEMO, connection)
        with pytest.raises(UnknownAccount):
            save_sync(conn, DEMO, connection, start, unknown)
    assert stored(admin) == before
    with owner_transaction(runtime, DEMO) as conn:
        link_account(conn, DEMO, connection, "savings", SAVINGS)
    sync_connection(worker, bank, DEMO, connection, credential)
    assert ledger(runtime).keys() == {"a", "b", "new"}
    # Once the card has an account, its history is fetched again.
    with owner_transaction(runtime, DEMO) as conn:
        link_account(conn, DEMO, connection, "card", CARD)
        link_account(conn, DEMO, connection, "savings", SAVINGS)
        assert load_cursor(conn, DEMO, connection) is None
    for _ in range(2):
        sync_connection(worker, bank, DEMO, connection, credential)
    assert ledger(runtime).keys() == {"a", "b", "new", "card"}
    assert gaps(runtime) == known
    # A link never moves to another account, which would leave its rows behind.
    for wrong in (SAVINGS, None):
        with (
            pytest.raises(ValueError, match="already linked"),
            owner_transaction(runtime, DEMO) as conn,
        ):
            link_account(conn, DEMO, connection, "card", wrong)


def test_a_row_that_moves_between_accounts_counts_once(
    runtime: Engine,  # noqa: F811
    worker: Engine,
) -> None:
    bank = Bank(
        (Delta(added=(row("a"),)),), (Delta(modified=(row("a", account="card"),)),)
    )
    connection, credential = connect(runtime, bank.scenario, bank)
    for account in (CHECKING, CARD):
        sync_connection(worker, bank, DEMO, connection, credential)
        rows = ledger(runtime)
        assert {k: r.account_id for k, r in rows.items()} == {"a": account}
        if account == CHECKING:
            with owner_transaction(runtime, DEMO) as conn:
                assert set_category(conn, DEMO, rows["a"].id, Category.DINING)
                assert set_left_out(conn, DEMO, rows["a"].id, True)
    # The owner's answers follow the provider's ID.
    assert rows["a"].user_category == Category.DINING and rows["a"].left_out


def test_answers_return_with_rows_that_moved_and_were_withdrawn(
    runtime: Engine,  # noqa: F811
    worker: Engine,
) -> None:
    # Row IDs are random. Several rows make both orders of the two copies appear.
    ids = [f"row-{n}" for n in range(10)]
    here = tuple(row(id) for id in ids)
    there = tuple(row(id, account="card") for id in ids)
    bank = Bank(
        (Delta(added=here),),
        (Delta(modified=there), Delta(removed=tuple(ids))),
        (Delta(added=here),),
    )
    connection, credential = connect(runtime, bank.scenario, bank)
    sync_connection(worker, bank, DEMO, connection, credential)
    with owner_transaction(runtime, DEMO) as conn:
        for stored_row in load_ledger(conn, DEMO)[0]:
            if stored_row.account_id == CHECKING:
                assert set_category(conn, DEMO, stored_row.id, Category.DINING)
    sync_connection(worker, bank, DEMO, connection, credential)
    assert not ledger(runtime)
    sync_connection(worker, bank, DEMO, connection, credential)
    rows = ledger(runtime)
    assert rows.keys() == set(ids)
    assert {r.account_id for r in rows.values()} == {CHECKING}
    assert {r.user_category for r in rows.values()} == {Category.DINING}


MOVED = row("hold", day=None, account="card")
POSTED = row("posted", account="card", replaces="hold")


@pytest.mark.parametrize(
    "later",
    [
        [(Delta(added=(POSTED,), modified=(MOVED,)),)],
        [(Delta(added=(POSTED,), modified=(MOVED,)), Delta(removed=("hold",)))],
        [(Delta(modified=(MOVED,)), Delta(added=(POSTED,), removed=("hold",)))],
        # Withdrawn first, in the same sync and in an earlier one.
        [(Delta(removed=("hold",)), Delta(added=(MOVED,)), Delta(added=(POSTED,)))],
        [(Delta(removed=("hold",)),), (Delta(added=(MOVED, POSTED)),)],
    ],
)
def test_a_pending_row_that_moves_and_posts(
    runtime: Engine,  # noqa: F811
    worker: Engine,
    later: list[tuple[Delta, ...]],
) -> None:
    bank = Bank(
        (
            Delta(
                added=(row("hold", day=None), row("back", "10.10", account="savings"))
            ),
        ),
        *later,
    )
    connection, credential = connect(runtime, bank.scenario, bank)
    sync_connection(worker, bank, DEMO, connection, credential)
    rows = ledger(runtime)
    with owner_transaction(runtime, DEMO) as conn:
        assert set_category(conn, DEMO, rows["hold"].id, Category.DINING)
        assert set_left_out(conn, DEMO, rows["hold"].id, True)
        pair = TransferPair(rows["hold"].id, rows["back"].id)
        assert answer_transfer(conn, DEMO, pair, False)
    for _ in later:
        sync_connection(worker, bank, DEMO, connection, credential)
    rows = ledger(runtime)
    assert rows.keys() == {"posted", "back"}
    assert rows["posted"].user_category == Category.DINING and rows["posted"].left_out
    with owner_transaction(runtime, DEMO) as conn:
        [decision] = load_ledger(conn, DEMO)[1]
    moved = TransferPair(rows["posted"].id, rows["back"].id)
    assert decision == TransferDecision(moved, False)


def test_connections_without_transactions_or_access(
    admin: Engine,  # noqa: F811
    runtime: Engine,  # noqa: F811
    worker: Engine,
) -> None:
    provider = MockProvider()
    connection, credential = connect(runtime, BROKERAGE, provider, accounts={})
    before = stored(admin)
    result = sync_connection(worker, provider, DEMO, connection, credential)
    assert isinstance(result, Unsupported)
    provider.expire_login(credential)
    with pytest.raises(ReauthRequired):
        sync_connection(worker, provider, DEMO, connection, credential)
    provider.disconnect(credential)
    with pytest.raises(ConnectionClosed):
        sync_connection(worker, provider, DEMO, connection, credential)
    assert stored(admin) == before


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (ConnectionStatus.REAUTH_REQUIRED, ReauthRequired),
        (ConnectionStatus.DISCONNECTED, ConnectionClosed),
    ],
)
def test_a_provider_that_still_answers_after_access_ended(
    admin: Engine,  # noqa: F811
    runtime: Engine,  # noqa: F811
    worker: Engine,
    monkeypatch: pytest.MonkeyPatch,
    status: ConnectionStatus,
    error: type[ProviderError],
) -> None:
    bank = Bank((Delta(added=(row("a"),)),))
    connection, credential = connect(runtime, bank.scenario, bank)
    before = stored(admin)
    monkeypatch.setattr(bank, "fetch_access", lambda credential: Access(status))
    # The mock's own fetches would refuse, so check that none was tried.
    with pytest.raises(error):
        sync_connection(worker, bank, DEMO, connection, credential)
    assert not bank.asked and stored(admin) == before


def test_a_worker_cannot_touch_imported_rows(
    runtime: Engine,  # noqa: F811
    worker: Engine,
) -> None:
    provider = MockProvider()
    connection, credential = connect(runtime, EVERYDAY, provider)
    # Its own rows cannot change their account either. See ADR 0021.
    sync_connection(worker, provider, DEMO, connection, credential)
    batch = add_import(runtime)
    with owner_transaction(worker, DEMO) as conn:
        for change in ({"amount": 0}, {"current": False}, {"account_id": CARD}):
            mine = sa.update(TransactionRow).where(TransactionRow.import_id == batch)
            assert conn.execute(mine.values(**change)).rowcount == 0
    for forbidden in (
        sa.update(TransactionRow).values(import_id=None),
        sa.update(TransactionRow).values(account_id=CARD),
        import_row(batch, "another"),
    ):
        with (
            pytest.raises(sa.exc.ProgrammingError, match="denied|row-level security"),
            owner_transaction(worker, DEMO) as conn,
        ):
            conn.execute(forbidden)
    assert_nothing_to_delete(worker, TransactionRow)


def test_a_provider_that_repeats_a_cursor_does_not_loop(
    runtime: Engine,  # noqa: F811
    worker: Engine,
) -> None:
    class Stuck(Bank):
        def sync_transactions(
            self, credential: Secret, cursor: str | None
        ) -> TransactionPage | Unsupported:
            assert len(self.asked) < 5
            self.asked.append(cursor)
            return TransactionPage((), (), (), "same", has_more=True)

    bank = Stuck(())
    connection, credential = connect(runtime, bank.scenario, bank)
    with pytest.raises(ProviderError):
        sync_connection(worker, bank, DEMO, connection, credential)


def test_two_owners_never_share_a_connection(
    admin: Engine,  # noqa: F811
    runtime: Engine,  # noqa: F811
    worker: Engine,
) -> None:
    # Both owners have the same account IDs and the same provider IDs.
    provider = MockProvider()
    connections = {
        owner: connect(runtime, EVERYDAY, provider, owner) for owner in (DEMO, SECOND)
    }
    connection, credential = connections[DEMO]
    sync_connection(worker, provider, DEMO, connection, credential)
    assert not ledger(runtime, SECOND) and not gaps(runtime, SECOND)
    assert cursor_of(runtime, connections[SECOND][0], SECOND) is None
    before = stored(admin)
    # Another owner's connection does not exist, whatever its ID.
    with pytest.raises(sa.exc.NoResultFound):
        sync_connection(worker, provider, SECOND, connection, credential)
    with (
        pytest.raises(sa.exc.IntegrityError),
        owner_transaction(runtime, SECOND) as conn,
    ):
        link_account(conn, SECOND, connection, "checking", None)
    models = (ProviderConnection, ProviderAccountRow, UnreadableRow)
    with owner_transaction(runtime, SECOND) as conn:
        for model in models:
            assert DEMO not in set(conn.scalars(select(model.owner_id)))
            deleted = sa.delete(model).where(model.owner_id == DEMO)
            assert not conn.execute(deleted).rowcount
    with runtime.connect() as conn:
        assert not any(conn.execute(select(m.owner_id)).all() for m in models)
    assert stored(admin) == before


def test_linking_the_same_connection_twice(runtime: Engine) -> None:  # noqa: F811
    provider = MockProvider()
    connection, _ = connect(runtime, EVERYDAY, provider)
    with owner_transaction(runtime, DEMO) as conn:
        assert add_connection(conn, DEMO, "mock", "everyday:1") == connection
        other = add_connection(conn, DEMO, "mock", "everyday:2")
        assert other != connection
    # One account cannot collect the rows of two connections.
    with (
        pytest.raises(sa.exc.IntegrityError),
        owner_transaction(runtime, DEMO) as conn,
    ):
        link_account(conn, DEMO, other, "checking", CHECKING)


def test_rollback_keeps_stored_connections(
    admin: Engine,  # noqa: F811
    runtime: Engine,  # noqa: F811
    worker: Engine,
) -> None:
    connect(runtime, EVERYDAY, MockProvider())
    with pytest.raises(sa.exc.IntegrityError):
        command.downgrade(CONFIG, "0006")
    with admin.begin() as conn:
        assert conn.scalar(select(sa.func.count()).select_from(ProviderConnection)) == 1
        conn.execute(sa.delete(ProviderAccountRow))
        conn.execute(sa.delete(ProviderConnection))
    command.downgrade(CONFIG, "0006")
    assert "provider_connections" not in sa.inspect(admin).get_table_names()
    # The worker's limits are gone, so it must not be able to write either.
    with (
        pytest.raises(sa.exc.ProgrammingError, match="permission denied"),
        owner_transaction(worker, DEMO) as conn,
    ):
        conn.execute(sa.update(TransactionRow).values(current=False))
    command.downgrade(CONFIG, "0005")
    command.upgrade(CONFIG, "head")
    command.check(CONFIG)
