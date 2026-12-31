"""Holdings storage against a fresh PostgreSQL container. Run by make check-database."""

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from secrets import token_hex
from typing import Any
from uuid import UUID

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from financial_core.accounts import Money
from financial_core.investments import HoldingsSnapshot, Position, Security
from postgres import add_account, admin, invite_two_owners, runtime  # noqa: F401
from sqlalchemy import Connection, Engine, select

from database.balances import record_balance
from database.connection import owner_transaction
from database.demo import DEMO, reader_engine
from database.holdings import load_holdings, record_holdings
from database.models import (
    AccountRow,
    Base,
    HoldingRow,
    HoldingSnapshotRow,
    SecurityRow,
)
from database.portfolio import BROKERAGE, SOLD, UNPRICED, seed_portfolio, snapshots
from database.provision_demo import provision
from database.seed import SECOND, seed

TABLES = (HoldingRow, HoldingSnapshotRow, SecurityRow)
ACCOUNT = UUID(int=801)
NOON = datetime(2026, 3, 1, 12, tzinfo=UTC)
FUND = Security(UUID(int=1), "Synthetic fund", "SYNF")
STOCK = Security(UUID(int=2), "Synthetic stock", "SYNS")
BOND = Security(UUID(int=3), "Synthetic bond", None)
ABROAD = Security(UUID(int=4), "Synthetic abroad", "SYNA")
CONFIG = Config("database/alembic.ini")


def held(
    security: Security, quantity: str, price: str | None, currency: str = "USD"
) -> Position:
    money = None if price is None else Money(Decimal(price), currency)
    return Position(security, Decimal(quantity), money)


# The example in ADR 0008: 300, 50 and 50 of a reported 500, and an unpriced bond.
EXAMPLE = (held(FUND, "3", "100"), held(STOCK, "2", "25"), held(BOND, "4", None))


def snapshot(
    owner: UUID,
    positions: tuple[Position, ...] = EXAMPLE,
    as_of: datetime = NOON,
    cash: str | None = "50",
    complete: bool = True,
) -> HoldingsSnapshot:
    money = None if cash is None else Money(Decimal(cash), "USD")
    return HoldingsSnapshot(owner, ACCOUNT, as_of, "USD", positions, money, complete)


def add_brokerage(conn: Connection, owner: UUID) -> None:
    add_account(conn, owner, ACCOUNT.int, kind="investment")


def state(error: pytest.ExceptionInfo[sa.exc.DBAPIError]) -> str | None:
    return getattr(error.value.orig, "sqlstate", None)


def test_two_owners_never_share_holdings(runtime: Engine) -> None:  # noqa: F811
    # Both owners use the same account, security and time.
    saved = {
        DEMO: snapshot(DEMO),
        SECOND: snapshot(SECOND, (held(FUND, "-7", "1.23456789123456789"),), cash=None),
    }
    for owner, holdings in saved.items():
        with owner_transaction(runtime, owner) as conn:
            add_brokerage(conn, owner)
            assert load_holdings(conn, owner, ACCOUNT) is None
            record_holdings(conn, holdings)
    for owner, other in ((DEMO, SECOND), (SECOND, DEMO)):
        with owner_transaction(runtime, owner) as conn:
            loaded = load_holdings(conn, owner, ACCOUNT)
            assert loaded is not None
            assert set(loaded.positions) == set(saved[owner].positions)
            assert (loaded.cash, loaded.as_of) == (saved[owner].cash, NOON)
            assert load_holdings(conn, other, ACCOUNT) is None
            for model in TABLES:
                assert set(conn.scalars(select(model.owner_id))) == {owner}
                assert not conn.execute(
                    sa.delete(model)
                    .where(model.owner_id == other)
                    .returning(model.owner_id)
                ).all()
        with (
            pytest.raises(sa.exc.DBAPIError) as error,
            owner_transaction(runtime, owner) as conn,
        ):
            conn.execute(
                sa.insert(SecurityRow).values(owner_id=other, id=UUID(int=9), name="x")
            )
        assert state(error) == "42501"
    # The demo owner's bond is not a security that the second owner can hold.
    with (
        pytest.raises(sa.exc.IntegrityError) as missing,
        owner_transaction(runtime, SECOND) as conn,
    ):
        conn.execute(
            sa.insert(HoldingRow).values(
                owner_id=SECOND,
                account_id=ACCOUNT,
                as_of=NOON,
                security_id=BOND.id,
                quantity=1,
            )
        )
    assert state(missing) == "23503"
    with runtime.connect() as conn:
        assert not any(conn.execute(select(model)).all() for model in TABLES)


def test_storage_rejects_invalid_rows(runtime: Engine) -> None:  # noqa: F811
    with owner_transaction(runtime, DEMO) as conn:
        add_brokerage(conn, DEMO)
        record_holdings(conn, snapshot(DEMO))
        conn.execute(
            sa.insert(SecurityRow).values(owner_id=DEMO, id=UUID(int=9), name="Other")
        )
    taken = dict(owner_id=DEMO, account_id=ACCOUNT, as_of=NOON)
    head = taken | {"as_of": NOON + timedelta(days=1), "currency": "USD"}
    row = taken | {"security_id": UUID(int=9), "quantity": Decimal(1)}
    priced = row | {"price": Decimal(1), "price_currency": "USD"}
    invalid: list[tuple[type[Base], dict[str, Any], str]] = [
        (HoldingSnapshotRow, head | {"as_of": NOON}, "23505"),
        (HoldingSnapshotRow, head | {"currency": "EUR"}, "23503"),
        (HoldingSnapshotRow, head | {"account_id": UUID(int=899)}, "23503"),
        (HoldingSnapshotRow, head | {"cash": Decimal("NaN")}, "23514"),
        (HoldingRow, row | {"security_id": FUND.id}, "23505"),
        (HoldingRow, row | {"security_id": UUID(int=8)}, "23503"),
        (HoldingRow, row | {"as_of": head["as_of"]}, "23503"),
        (HoldingRow, row | {"quantity": None}, "23502"),
        (HoldingRow, row | {"quantity": 0}, "23514"),
        (HoldingRow, row | {"quantity": Decimal("NaN")}, "23514"),
        (HoldingRow, row | {"quantity": Decimal("-Infinity")}, "23514"),
        (HoldingRow, row | {"price": Decimal(1)}, "23514"),
        (HoldingRow, row | {"price_currency": "USD"}, "23514"),
        (HoldingRow, priced | {"price": Decimal(-1)}, "23514"),
        (HoldingRow, priced | {"price": Decimal("NaN")}, "23514"),
        (HoldingRow, priced | {"price": Decimal("Infinity")}, "23514"),
        (HoldingRow, priced | {"price_currency": "ZZZ"}, "23514"),
    ]
    for model, values, expected in invalid:
        with (
            pytest.raises(sa.exc.DBAPIError) as error,
            owner_transaction(runtime, DEMO) as conn,
        ):
            conn.execute(sa.insert(model).values(**values))
        assert state(error) == expected, values


def test_syncs_follow_the_snapshot_rules(runtime: Engine) -> None:  # noqa: F811
    day = timedelta(days=1)
    kept = held(FUND, "3", "110")
    with owner_transaction(runtime, DEMO) as conn:
        add_brokerage(conn, DEMO)

        def shown() -> tuple[datetime, set[Position]]:
            found = load_holdings(conn, DEMO, ACCOUNT)
            assert found is not None
            return found.as_of, set(found.positions)

        # A failed page leaves the holdings unknown, not empty.
        record_holdings(conn, snapshot(DEMO, (), complete=False))
        assert load_holdings(conn, DEMO, ACCOUNT) is None
        record_holdings(conn, snapshot(DEMO))
        # The next complete snapshot closes the positions it leaves out.
        record_holdings(conn, snapshot(DEMO, (kept,), NOON + day))
        assert shown() == (NOON + day, {kept})
        # Replayed, late and incomplete ones change nothing that is shown.
        renamed = Security(FUND.id, "Old name", "OLD")
        for repeated in (
            snapshot(DEMO, (kept,), NOON + day),
            snapshot(DEMO, EXAMPLE[::-1]),
            snapshot(DEMO, (held(renamed, "9", "1"),), NOON - day),
            snapshot(DEMO, (), NOON + 2 * day, complete=False),
        ):
            record_holdings(conn, repeated)
            assert shown() == (NOON + day, {kept})
        count = select(sa.func.count()).select_from(HoldingSnapshotRow)
        assert conn.scalar(count) == 3
        # Different contents for one instant are refused, now or in the past.
        for changed in (
            snapshot(DEMO, (held(FUND, "4", "110"),), NOON + day),
            snapshot(DEMO, (kept,), NOON + day, cash=None),
            snapshot(DEMO, EXAMPLE[:2]),
        ):
            with pytest.raises(ValueError, match="Conflicting"):
                record_holdings(conn, changed)
        # The newest snapshot may rename a security, and one may hold nothing.
        renamed = Security(FUND.id, "New name", "NEW")
        record_holdings(
            conn, snapshot(DEMO, (held(renamed, "3", "110"),), NOON + 2 * day)
        )
        assert shown()[1] == {held(renamed, "3", "110")}
        record_holdings(conn, snapshot(DEMO, (), NOON + 3 * day))
        assert shown() == (NOON + 3 * day, set())
        # A debt's balance is what is owed, so it cannot be an account value.
        add_account(conn, DEMO, 802, kind="credit_card")
        card = HoldingsSnapshot(DEMO, UUID(int=802), NOON, "USD", (), None, True)
        with pytest.raises(ValueError, match="investment account"):
            record_holdings(conn, card)


def test_accounts_share_the_newest_security_labels(
    runtime: Engine,  # noqa: F811
) -> None:
    other = UUID(int=806)
    with owner_transaction(runtime, DEMO) as conn:
        add_brokerage(conn, DEMO)
        add_account(conn, DEMO, other.int, kind="investment")

        def sync(account: UUID, name: str, days: int) -> None:
            position = held(Security(FUND.id, name, name[:3]), "1", "100")
            as_of = NOON + timedelta(days=days)
            record_holdings(
                conn, replace(snapshot(DEMO, (position,), as_of), account_id=account)
            )

        def shown(account: UUID) -> str:
            found = load_holdings(conn, DEMO, account)
            assert found is not None
            return found.positions[0].security.name

        sync(ACCOUNT, "New name", 0)
        # The first snapshot of a second account can be older than that.
        sync(other, "Old name", -20)
        assert shown(ACCOUNT) == shown(other) == "New name"
        # It can also be the newest, without being the newest for every account.
        sync(other, "Newest name", 5)
        sync(ACCOUNT, "Late name", 3)
        assert shown(ACCOUNT) == shown(other) == "Newest name"


def test_the_same_sync_twice_at_once(runtime: Engine) -> None:  # noqa: F811
    from concurrent.futures import ThreadPoolExecutor

    with owner_transaction(runtime, DEMO) as conn:
        add_brokerage(conn, DEMO)
    engine = sa.create_engine(runtime.url, poolclass=sa.NullPool)

    def sync(_: int) -> None:
        with owner_transaction(engine, DEMO) as conn:
            record_holdings(conn, snapshot(DEMO))

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(sync, range(4)))
    with owner_transaction(runtime, DEMO) as conn:
        assert len(conn.execute(select(HoldingRow)).all()) == 3


def test_portfolio_seeds_once(admin: Engine) -> None:  # noqa: F811
    command.upgrade(CONFIG, "head")
    seed(admin)

    def everything() -> dict[str, list[tuple[object, ...]]]:
        with admin.connect() as conn:
            return {
                t.name: sorted((tuple(r) for r in conn.execute(select(t))), key=repr)
                for t in Base.metadata.tables.values()
            }

    seed_portfolio(admin)
    before = everything()
    with admin.connect() as conn:
        latest = load_holdings(conn, DEMO, BROKERAGE)
        assert latest is not None
        assert latest.as_of == snapshots()[-1].as_of
        assert set(latest.positions) == set(snapshots()[-1].positions)
        names = {p.security.id: p for p in latest.positions}
        assert names[UNPRICED.id].price is None and SOLD.id not in names
        assert conn.scalar(
            select(sa.func.count())
            .select_from(HoldingRow)
            .where(HoldingRow.security_id == SOLD.id)
        )
    for _ in range(2):
        seed(admin)
        seed_portfolio(admin)
        assert everything() == before
    # The brokerage account uses a type added in 0003, which stops at 0003.
    command.downgrade(CONFIG, "0003")
    with pytest.raises(sa.exc.IntegrityError):
        command.downgrade(CONFIG, "0002")
    with admin.begin() as conn:
        for table in ("balance_observations", "accounts"):
            conn.exec_driver_sql(f"DELETE FROM {table}")
    command.downgrade(CONFIG, "base")
    assert sa.inspect(admin).get_table_names() == ["alembic_version"]


def test_holdings_migration(admin: Engine) -> None:  # noqa: F811
    command.upgrade(CONFIG, "0004")
    tables = set(sa.inspect(admin).get_table_names())
    seed(admin)
    with admin.connect() as conn:
        before = conn.execute(select(AccountRow)).all()
    command.upgrade(CONFIG, "0005")
    added = {model.__tablename__ for model in TABLES}
    assert set(sa.inspect(admin).get_table_names()) == tables | added
    with admin.connect() as conn:
        # Forced, so that a login that owns the tables is restricted as well.
        forced = "SELECT relforcerowsecurity FROM pg_class WHERE oid = to_regclass(:t)"
        for name in added:
            assert conn.scalar(sa.text(forced), {"t": name}) is True
    command.downgrade(CONFIG, "0004")
    assert set(sa.inspect(admin).get_table_names()) == tables
    with admin.connect() as conn:
        assert conn.execute(select(AccountRow)).all() == before


def test_holdings_api(
    admin: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    token: Callable[..., str],
) -> None:
    from fastapi.testclient import TestClient
    from finance_api import app

    from database.private import private_engine
    from database.provision_private import provision_private

    command.upgrade(CONFIG, "head")
    seed(admin)
    seed_portfolio(admin)
    empty, card, single = UUID(int=803), UUID(int=804), UUID(int=805)
    with admin.begin() as conn:
        owners = invite_two_owners(conn)
        for owner in owners.values():
            add_brokerage(conn, owner)
        mine = owners[1]
        add_account(conn, mine, empty.int, kind="investment")
        add_account(conn, mine, card.int, kind="credit_card")
        # Only owner 1 has this account.
        add_account(conn, mine, single.int, kind="investment")
        abroad = (*EXAMPLE, held(ABROAD, "10", "8.5", "EUR"))
        record_holdings(conn, snapshot(mine, abroad))
        record_balance(conn, mine, ACCOUNT, "USD", Decimal(490), date(2026, 3, 1))
        record_balance(conn, mine, ACCOUNT, "USD", Decimal(500), date(2026, 3, 2))
        # A short sale and margin debt keep their signs.
        short = (held(FUND, "3", "100"), held(STOCK, "-2", "25"))
        record_holdings(conn, snapshot(owners[2], short, cash="-50"))
        record_balance(conn, owners[2], ACCOUNT, "USD", None, date(2026, 3, 1))
    monkeypatch.setenv("PRIVATE_DB_PASSWORD", token_hex(16))
    monkeypatch.setenv("DEMO_DB_PASSWORD", token_hex(16))
    provision_private()
    provision()
    private_engine.cache_clear()

    with TestClient(app) as client:

        def read(user: int, account: UUID, status: int = 200) -> Any:
            response = client.get(
                f"/v1/accounts/{account}/holdings",
                params={"owner_id": str(owners[3 - user])},
                headers={"Authorization": "Bearer " + token(user)},
            )
            assert response.status_code == status, response.text
            assert "no-store" in response.headers["cache-control"]
            return response.json()

        body = read(1, ACCOUNT)
        assert body["account_id"] == str(ACCOUNT) and body["currency"] == "USD"
        # The latest reported value as it is. The positions are not added to it.
        value = body["account_value"]
        assert (value["amount"], value["as_of"]) == ("500", "2026-03-02")
        holdings = body["holdings"]
        assert holdings["as_of"] == "2026-03-01T12:00:00Z"
        assert holdings["cash"] == {"amount": "50", "share": "0.125000"}
        assert holdings["valued"] == "400" and holdings["coverage"] == "0.800000"
        assert holdings["positions"] == [
            {
                "security_id": str(security.id),
                "name": security.name,
                "symbol": security.symbol,
                "quantity": quantity,
                "price": price and {"amount": price, "currency": currency},
                "value": worth and {"amount": worth, "currency": currency},
                "share": share,
                "status": status,
            }
            for security, quantity, price, worth, currency, share, status in (
                (ABROAD, "10", "8.5", "85.0", "EUR", None, "unsupported"),
                (BOND, "4", None, None, None, None, "unpriced"),
                (FUND, "3", "100", "300", "USD", "0.750000", "valued"),
                (STOCK, "2", "25", "50", "USD", "0.125000", "valued"),
            )
        ]

        body = read(2, ACCOUNT)
        # A missing account value stays missing instead of becoming 200.
        assert body["account_value"]["amount"] is None
        assert body["holdings"]["valued"] == "200"
        assert body["holdings"]["coverage"] is None
        assert body["holdings"]["cash"] == {"amount": "-50", "share": "-0.250000"}
        shares = [p["share"] for p in body["holdings"]["positions"]]
        assert shares == ["1.500000", "-0.250000"]

        # Never reported is unknown, which is not the same as holding nothing.
        body = read(1, empty)
        assert body["account_value"] is None and body["holdings"] is None
        read(1, single)
        # Another owner's account, one that is not an investment, and no account.
        for user, account in ((2, single), (2, BROKERAGE), (1, card), (1, UUID(int=1))):
            read(user, account, 404)
        path = f"/v1/accounts/{ACCOUNT}/holdings"
        assert client.get(path).status_code == 401

        # The demo shows only its own account, whoever asks.
        demo = "/v1/demo/accounts/{}/holdings"
        signed_in = {"Authorization": "Bearer " + token(1)}
        response = client.get(demo.format(BROKERAGE), headers=signed_in)
        assert response.status_code == 200
        assert "no-store" in response.headers["cache-control"]
        assert response.json()["account_value"]["as_of"] == "2026-01-01"
        assert response.json()["holdings"]["as_of"] == "2025-12-31T21:00:00Z"
        assert client.get(demo.format(ACCOUNT), headers=signed_in).status_code == 404
        assert client.post(demo.format(BROKERAGE)).status_code == 405
        with admin.begin() as conn:
            conn.exec_driver_sql("REVOKE SELECT ON holdings FROM finance_demo_reader")
        assert client.get(demo.format(BROKERAGE)).status_code == 503
        with admin.begin() as conn:
            conn.exec_driver_sql("GRANT SELECT ON holdings TO finance_demo_reader")

    # Neither login can change what the source reported.
    private, reader = private_engine(), reader_engine()
    with owner_transaction(reader, DEMO) as conn:
        assert load_holdings(conn, DEMO, BROKERAGE) is not None
    for engine, owner in ((private, mine), (reader, DEMO)):
        for statement in (
            *(sa.delete(model) for model in TABLES),
            sa.update(HoldingRow).values(quantity=1),
            sa.update(HoldingSnapshotRow).values(cash=1),
            sa.insert(SecurityRow).values(owner_id=owner, id=UUID(int=9), name="x"),
        ):
            with (
                pytest.raises(sa.exc.ProgrammingError, match="permission denied"),
                owner_transaction(engine, owner) as conn,
            ):
                conn.execute(statement)
    private.dispose()
    private_engine.cache_clear()


def test_portfolio_api(
    admin: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    token: Callable[..., str],
) -> None:
    from fastapi.testclient import TestClient
    from finance_api import app

    from database.private import private_engine
    from database.provision_private import provision_private

    command.upgrade(CONFIG, "head")
    seed(admin)
    seed_portfolio(admin)
    retirement, old, abroad, card = (UUID(int=i) for i in (806, 807, 808, 809))
    monday, tuesday = NOON, NOON + timedelta(days=1)
    with admin.begin() as conn:
        owners = invite_two_owners(conn)
        mine, theirs = owners[1], owners[2]
        add_brokerage(conn, mine)
        add_brokerage(conn, theirs)
        for account in (retirement, old):
            add_account(conn, mine, account.int, kind="investment")
        add_account(conn, mine, abroad.int, kind="investment", currency="EUR")
        add_account(conn, mine, card.int, kind="credit_card")

        def save(owner: UUID, account: UUID, worth: str, currency: str = "USD") -> None:
            day = date(2026, 3, 1)
            record_balance(conn, owner, account, currency, Decimal(worth), day)

        save(mine, ACCOUNT, "12000.00")
        save(mine, retirement, "21000.00")
        save(mine, old, "5000")
        save(mine, abroad, "700", "EUR")
        save(mine, card, "900")
        save(theirs, ACCOUNT, "77")
        first = (held(BOND, "30", "60"), held(FUND, "15", None))
        record_holdings(conn, snapshot(mine, first, cash="600"))
        second = replace(
            snapshot(mine, (held(BOND, "40", "60"),), tuesday, "600.00"),
            account_id=retirement,
        )
        record_holdings(conn, second)
        gone = (held(BOND, "9", "60"),)
        record_holdings(conn, replace(snapshot(mine, gone), account_id=old))
        record_holdings(conn, snapshot(theirs, (held(BOND, "1", "77"),), cash=None))
        conn.execute(
            sa.update(AccountRow)
            .where(AccountRow.owner_id == mine, AccountRow.id == old)
            .values(archived_at=tuesday)
        )
    monkeypatch.setenv("PRIVATE_DB_PASSWORD", token_hex(16))
    monkeypatch.setenv("DEMO_DB_PASSWORD", token_hex(16))
    provision_private()
    provision()
    private_engine.cache_clear()

    with TestClient(app) as client:

        def read(user: int) -> Any:
            response = client.get(
                "/v1/portfolio",
                params={"owner_id": str(owners[3 - user])},
                headers={"Authorization": "Bearer " + token(user)},
            )
            assert response.status_code == 200, response.text
            assert "no-store" in response.headers["cache-control"]
            return response.json()

        body = read(1)
        assert (body["value"], body["currency"]) == ("33000.00", "USD")
        assert [
            (a["account_id"], a["status"], a["holdings_as_of"])
            for a in body["accounts"]
        ] == [
            (str(ACCOUNT), "counted", "2026-03-01T12:00:00Z"),
            (str(retirement), "counted", "2026-03-02T12:00:00Z"),
            (str(abroad), "unsupported", None),
        ]
        bonds, fund = body["positions"]
        assert (bonds["quantity"], bonds["value"]["amount"]) == ("70", "4200")
        assert bonds["price"] == {"amount": "60", "currency": "USD"}
        assert (bonds["status"], bonds["share"]) == ("valued", "0.777778")
        assert [
            (part["account_id"], part["as_of"], part["quantity"], part["value"])
            for part in bonds["parts"]
        ] == [
            (
                str(account),
                f"{day:%Y-%m-%dT%H:%M:%SZ}",
                units,
                {"amount": worth, "currency": "USD"},
            )
            for account, day, units, worth in (
                (ACCOUNT, monday, "30", "1800"),
                (retirement, tuesday, "40", "2400"),
            )
        ]
        assert (fund["status"], fund["value"], fund["share"]) == (
            "unpriced",
            None,
            None,
        )
        cash = body["cash"]
        assert (cash["amount"], cash["share"]) == ("1200.00", "0.222222")
        assert [part["amount"] for part in cash["parts"]] == ["600", "600.00"]
        assert (body["valued"], body["coverage"]) == ("5400.00", "0.163636")

        body = read(2)
        assert (body["value"], len(body["accounts"])) == ("77", 1)
        assert [p["quantity"] for p in body["positions"]] == ["1"]
        assert body["cash"] is None
        assert body["cash_unavailable"] == [str(ACCOUNT)]

        assert client.get("/v1/portfolio").status_code == 401
        demo = client.get("/v1/demo/portfolio").json()
        assert [a["account_id"] for a in demo["accounts"]] == [str(BROKERAGE)]
        single = client.get(f"/v1/demo/accounts/{BROKERAGE}/holdings").json()
        assert demo["value"] == single["account_value"]["amount"]
        assert demo["coverage"] == single["holdings"]["coverage"]
