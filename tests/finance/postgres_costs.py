"""What each person costs a month. Run by make check-database. Made-up numbers only."""

import os
import re
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from functools import partial
from pathlib import Path
from secrets import token_hex
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from financial_core.activity import Activity, Page
from postgres import admin  # noqa: F401
from postgres_activity import Person, Worker, person  # noqa: F401
from postgres_linking import (  # noqa: F401
    BROKERAGE,
    CHECKING,
    FakePlaid,
    ask_to_share,
    bank,
    deliver,
    keys,
    link,
    plaid,
    rows,
)
from postgres_overview import owners  # noqa: F401
from postgres_usage import add, event
from sqlalchemy import Connection, Engine

from database import costs
from database.connection import runtime_url
from database.costs import Counts, load_costs, load_unused, save_costs
from database.erasure import erase_again, erase_requested
from database.models import (
    BankConsent,
    CostMonth,
    DeletedAccountCost,
    Erasure,
    ProviderConnection,
    SyncJob,
)
from database.provision_usage import provision_usage
from database.refresh import end_connection, record_revoked, withdraw_consent
from database.usage import LOGIN

DOCS = Path(__file__).parents[2] / "docs"

type Load = Callable[..., costs.Costs]

NOW = datetime.now(UTC)
THIS = NOW.date().replace(day=1)
OCTOBER, NOVEMBER, DECEMBER = (date(2025, month, 1) for month in (10, 11, 12))


def at(day: str) -> datetime:
    return datetime.fromisoformat(day).replace(tzinfo=UTC)


@pytest.fixture
def reader(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> Engine:
    """The login of the command, without any price set."""
    for name in (costs.BANK_PRICE, costs.INVESTMENTS_PRICE, *costs.PLANS.values()):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("USAGE_DB_PASSWORD", token_hex(16))
    provision_usage()
    # Its login may only have two connections.
    password = os.environ["USAGE_DB_PASSWORD"]
    return sa.create_engine(runtime_url(LOGIN, password), poolclass=sa.NullPool)


@pytest.fixture
def load(reader: Engine) -> Load:
    def costs_of(month: date, **bills: Decimal) -> costs.Costs:
        with reader.connect() as conn:
            return load_costs(conn, month, **bills)

    return costs_of


def linked(
    engine: Engine,
    owner: UUID,
    since: str,
    state: str = "active",
    ended: str | None = None,
    revoked: str | None = None,
    withdrawn: str | None = None,
    investments: str | None = None,
    updates: tuple[str, ...] = (),
) -> UUID:
    """A bank with a job for its link and for each later update."""
    connection = uuid4()
    due = sa.func.now() if state in ("active", "disconnecting") else None
    with engine.begin() as conn:
        conn.execute(
            sa.insert(ProviderConnection).values(
                owner_id=owner,
                id=connection,
                provider="plaid",
                source_id=str(connection),
                state=state,
                next_attempt_at=due,
                access_ended_at=ended and at(ended),
                revoked_at=revoked and at(revoked),
                withdrawn_at=withdrawn and at(withdrawn),
            )
        )
        agreed = [(since, ["accounts", "balances", "transactions"])]
        agreed += [(investments, ["investments"])] if investments else []
        for day, scopes in agreed:
            conn.execute(
                sa.insert(BankConsent).values(
                    owner_id=owner,
                    id=uuid4(),
                    connection_id=connection,
                    provider="plaid",
                    version="made-up",
                    scopes=scopes,
                    granted_at=at(day),
                )
            )
        for day in (since, *updates):
            conn.execute(
                sa.insert(SyncJob).values(
                    owner_id=owner,
                    id=uuid4(),
                    connection_id=connection,
                    cause="owner",
                    state="succeeded",
                    created_at=at(day),
                    finished_at=at(day),
                    expected_by=None,
                )
            )
    return connection


def banks_in(load: Load, owner: UUID, *months: date) -> list[tuple[int, int]]:
    found = [load(month).people.get(owner, Counts()) for month in months]
    return [(counts.banks, counts.investments) for counts in found]


def test_a_bank_counts_in_every_month_that_it_touches(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    load: Load,
) -> None:
    owner = owners[1]
    last_second = "2025-11-30T23:59:59"
    months = (OCTOBER, NOVEMBER, DECEMBER, THIS)
    linked(admin, owner, last_second)
    assert banks_in(load, owner, *months) == [(0, 0), (1, 0), (1, 0), (1, 0)]
    # Broken and paused ones cost the same.
    linked(admin, owner, last_second, state="reauth_required")
    linked(admin, owner, last_second, state="paused")
    assert banks_in(load, owner, *months) == [(0, 0), (3, 0), (3, 0), (3, 0)]
    # It is billed for the month in which it ends, and not after that.
    gone = partial(linked, state="disconnected", withdrawn="2025-11-01")
    gone(admin, owner, "2025-10-31", revoked="2025-11-01T00:00:00")
    assert banks_in(load, owner, *months) == [(1, 0), (4, 0), (3, 0), (3, 0)]
    # The bank ended this one, and later the person disconnected it too.
    gone(admin, owner, "2025-10-02", ended="2025-11-05", revoked="2025-12-24")
    assert banks_in(load, owner, *months) == [(2, 0), (5, 0), (3, 0), (3, 0)]
    # Nobody confirmed the end of this one, so it may still cost money.
    gone(admin, owner, "2025-10-02")
    assert banks_in(load, owner, *months) == [(3, 0), (6, 0), (4, 0), (4, 0)]
    # Refused here and ended at once.
    event(admin, owner, Activity.BANK_LINK_NOT_KEPT, at("2025-12-31T23:59:59"))
    assert banks_in(load, owner, *months) == [(3, 0), (6, 0), (5, 0), (4, 0)]
    # Months are the same wherever the command runs.
    with admin.begin() as conn:
        conn.exec_driver_sql(f"ALTER ROLE {LOGIN} SET timezone = 'America/New_York'")
    assert banks_in(load, owner, *months) == [(3, 0), (6, 0), (5, 0), (4, 0)]
    assert load(NOVEMBER).total.banks == 6
    assert owners[2] not in load(NOVEMBER).people


def test_investments_count_from_the_month_of_the_consent(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    load: Load,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = owners[1]
    linked(
        admin,
        owner,
        "2025-10-10",
        investments="2025-11-30T23:59:59",
        state="disconnected",
        withdrawn="2025-12-01",
        revoked="2025-12-01",
    )
    months = (OCTOBER, NOVEMBER, DECEMBER, date(2026, 1, 1))
    assert banks_in(load, owner, *months) == [(1, 0), (1, 1), (1, 1), (0, 0)]
    found = load(NOVEMBER)
    assert found.estimated and found.plaid(found.total) == Decimal("0.60")
    monkeypatch.setenv(costs.BANK_PRICE, "1.25")
    # One price alone still leaves an estimate.
    assert load(NOVEMBER).estimated
    monkeypatch.setenv(costs.INVESTMENTS_PRICE, "0")
    found = load(NOVEMBER)
    assert not found.estimated and found.plaid(found.total) == Decimal("1.25")


def test_googles_bill_is_divided_by_updates(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    load: Load,
) -> None:
    linked(admin, owners[1], "2025-11-01", updates=("2025-11-02", "2025-11-30T23:59"))
    linked(admin, owners[2], "2025-10-31T23:59", updates=("2025-11-03", "2025-12-01"))
    found = load(NOVEMBER, google=Decimal("1.00"))
    shares = [found.google_share(found.people[owners[i]]) for i in (1, 2)]
    assert shares == [Decimal("0.75"), Decimal("0.25")]
    empty = load(date(2025, 1, 1), google=Decimal("1.00"))
    assert empty.google_share(empty.total) == 0


def test_a_saved_month_does_not_change(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    reader: Engine,
    load: Load,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for owner in owners.values():
        linked(admin, owner, "2025-11-05")
    monkeypatch.setenv(costs.PLANS["vercel"], "20")
    monkeypatch.setenv(costs.BANK_PRICE, "0.35")
    monkeypatch.setenv(costs.INVESTMENTS_PRICE, "0")
    bills = {"google": Decimal("0.42"), "plaid_bill": Decimal("0.70")}
    first = load(NOVEMBER, **bills)
    with reader.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ WRITE")
        save_costs(conn, first)
    monkeypatch.setenv(costs.BANK_PRICE, "9")
    monkeypatch.setenv(costs.PLANS["vercel"], "99")
    saved = load(NOVEMBER)
    assert saved.saved and not first.saved
    for name in ("total", "bank_price", "estimated", "google", "plans", "plaid_bill"):
        assert getattr(saved, name) == getattr(first, name), name
    assert load(DECEMBER).bank_price == 9
    with (
        pytest.raises(sa.exc.IntegrityError),
        reader.begin() as conn,
    ):
        conn.exec_driver_sql("SET TRANSACTION READ WRITE")
        save_costs(conn, first)
    # Whoever leaves later is still in the total.
    with admin.begin() as conn:
        for table in ("sync_jobs", "bank_consents", "provider_connections"):
            conn.execute(
                sa.text(f"DELETE FROM {table} WHERE owner_id = :owner"),
                {"owner": owners[1]},
            )
    left = load(NOVEMBER)
    assert left.total == Counts(2, 0, 2) and left.people.keys() == {owners[2]}
    assert left.deleted == Counts(1, 0, 1)


def test_an_account_that_is_deleted_meanwhile_counts_once(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    deliver: Worker,  # noqa: F811
    reader: Engine,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    linked(admin, owners[1], "2025-10-05")
    load_people = costs.load_people

    def then_deleted(conn: Connection, month: date) -> dict[UUID, Counts]:
        found = load_people(conn, month)
        with admin.begin() as other:
            other.execute(sa.insert(Erasure).values(owner_id=owners[1]))
            assert erase_requested(other, owners[1])
        return found

    monkeypatch.setattr(costs, "load_people", then_deleted)
    costs.main(["2025-11"])
    assert re.search(r"^Total +1 +0 ", capsys.readouterr().out, re.M)
    [kept] = [r for r in rows(admin, DeletedAccountCost) if r.month == NOVEMBER]
    assert kept.banks == 1


def test_a_deleted_account_leaves_only_numbers(
    admin: Engine,  # noqa: F811
    person: Person,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    plaid: FakePlaid,  # noqa: F811
    bank: object,  # noqa: F811
    deliver: Worker,  # noqa: F811
    reader: Engine,
    load: Load,
) -> None:
    connection = link(person, plaid, CHECKING, BROKERAGE)["id"]
    ask = {"consent_id": ask_to_share(person, connection)}
    plaid.item().consented.add("investments")
    person.request("POST", f"/v1/connections/{connection}/investments", 200, ask)
    deliver()
    # It was linked in an earlier month, and somebody else left before.
    with admin.begin() as conn:
        for change in ("sync_jobs SET created_at", "bank_consents SET granted_at"):
            conn.execute(
                sa.text(f"UPDATE {change} = :day"),
                {"day": NOW.replace(day=1) - timedelta(days=1)},
            )
        conn.execute(
            sa.insert(DeletedAccountCost).values(
                month=THIS, banks=2, investments=0, updates=5
            )
        )
    last_month = (THIS - timedelta(days=1)).replace(day=1)
    before = {month: load(month).total for month in (last_month, THIS)}
    assert before[last_month].banks == before[last_month].investments == 1
    assert before[THIS] == Counts(3, 1, 5)

    def same() -> None:
        for month, total in before.items():
            found = load(month)
            counts = (found.total.banks, found.total.investments)
            assert counts == (total.banks, total.investments)
            assert not found.people and found.deleted == found.total

    # The first try to end the access fails, so the deletion takes more than one run.
    plaid.down = {"/item/remove"}
    proof = person.confirm("delete")
    person.request("DELETE", "/v1/me", 202, with_code=True, confirmation_id=proof)
    deliver()
    deliver()
    assert rows(admin, ProviderConnection)
    same()
    with reader.connect() as conn:
        assert not load_unused(conn)
    # A backup from this moment brings the numbers back too.
    with admin.begin() as conn:
        conn.exec_driver_sql("UPDATE erasures SET completed_at = now()")
    assert erase_again(admin, []) == 1
    deliver()
    same()
    plaid.down = set()
    with admin.begin() as conn:
        conn.exec_driver_sql(
            "UPDATE provider_connections SET next_attempt_at = now() "
            "WHERE next_attempt_at IS NOT NULL"
        )
    for _ in range(2):
        deliver()
    assert not rows(admin, ProviderConnection)
    same()


@pytest.mark.parametrize("noticed", ["active", "paused", "reauth_required"])
def test_the_end_that_was_noticed_first_stays(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    load: Load,
    noticed: str,
) -> None:
    owner = owners[1]
    connection = linked(admin, owner, "2025-10-02", state=noticed)

    def ended() -> datetime | None:
        found: list[datetime | None] = [
            row.access_ended_at for row in rows(admin, ProviderConnection)
        ]
        return found[0]

    with admin.begin() as conn:
        end_connection(conn, owner, connection)
    first = ended()
    assert first is not None and banks_in(load, owner, THIS) == [(1, 0)]
    with admin.begin() as conn:
        withdraw_consent(conn, owner, connection)
        record_revoked(conn, owner, connection)
    assert ended() == first


def test_a_bank_that_the_person_disconnects_has_no_end_without_a_confirmation(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    load: Load,
) -> None:
    connection = linked(admin, owners[1], "2025-10-02")
    with admin.begin() as conn:
        withdraw_consent(conn, owners[1], connection)
        conn.exec_driver_sql(
            "UPDATE provider_connections "
            "SET state = 'disconnected', next_attempt_at = NULL"
        )
    assert banks_in(load, owners[1], DECEMBER, THIS) == [(1, 0), (1, 0)]
    # What docs/alerts.md says to do once Plaid's support has ended it.
    with admin.begin() as conn:
        steps = (DOCS / "alerts.md").read_text()
        note = re.search("UPDATE provider_connections SET revoked_at.*?;", steps, re.S)
        assert note
        source = conn.scalar(sa.select(ProviderConnection.source_id))
        conn.exec_driver_sql(note[0].replace("'ITEM'", f"'{source}'"))
        noted = "revoked_at = '2025-11-30Z' WHERE revoked_at IS NOT NULL"
        conn.exec_driver_sql(f"UPDATE provider_connections SET {noted}")
    assert banks_in(load, owners[1], NOVEMBER, DECEMBER) == [(1, 0), (0, 0)]


def test_only_a_deletion_keeps_numbers(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    deliver: Worker,  # noqa: F811
) -> None:
    linked(admin, owners[1], "2025-10-02")
    with admin.begin() as conn:
        conn.execute(
            sa.text("SELECT finance_sync.keep_costs(:owner)"), {"owner": owners[1]}
        )
    assert not rows(admin, DeletedAccountCost)


def test_people_who_cost_money_without_using_aadaa(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    reader: Engine,
) -> None:
    def unused() -> dict[UUID, date | None]:
        with reader.connect() as conn:
            return load_unused(conn)

    one, two = owners[1], owners[2]
    linked(admin, one, "2025-10-02")
    linked(admin, two, "2025-10-02", state="disconnected", ended="2025-12-01")
    assert unused() == {one: None}
    old = NOW - timedelta(days=31)
    event(admin, one, Activity.SIGNED_IN, old)
    # What the worker did is no use by the person.
    event(admin, one, Activity.BANK_PAUSED, NOW, "worker")
    assert unused() == {one: old.date()}
    add(admin, one, Page.OVERVIEW, NOW)
    assert unused() == {}


def test_the_command(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    reader: Engine,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    linked(admin, owners[1], "2025-11-05", investments="2025-11-06")
    linked(admin, owners[2], "2025-10-05", state="disconnected", withdrawn="2025-10-06")

    def printed(*args: str) -> str:
        costs.main(args)
        return capsys.readouterr().out

    out = printed()
    assert out.startswith(f"{THIS:%Y-%m}, so far, in USD\nPlaid's prices are estimates")
    out = printed("2025-11", "--google-bill", "1", "--plaid-bill", "1.40")
    assert out.startswith("2025-11, not saved, in USD")
    assert re.search(rf"^{owners[1]} +1 +1 +\$0\.60 +\$1\.00$", out, re.M)
    assert re.search(r"^Total +2 +1 +\$0\.90 +\$1\.00$", out, re.M)
    assert "Added by people (Plaid): $0.90\n" in out
    assert "Paid anyway: $1.00 (Google $1.00, Supabase $0.00, Vercel" in out
    assert "Together: $1.90\n" in out
    assert "Plaid's bill: $1.40, which is $0.50 more than counted here" in out
    assert "1 disconnected banks may still cost money" in out
    assert f"{owners[1]}  last use is not recorded" in out
    assert re.search(r"^Supabase database: [\d.]+ of 500 MB \(\d+%\)$", out, re.M)
    assert "Gmail emails: up to 500 on one day, see https://mail.google.com" in out
    out = printed("2025-11", "--used", "supabase-traffic=1.5", "--plaid-bill", "0.9")
    assert "Supabase traffic: 1.5 of 5 GB a month (30%)" in out
    assert "Plaid's bill: $0.90, which is the same" in out

    save = ("2025-11", "--google-bill", "1", "--plaid-bill", "0", "--save")
    monkeypatch.setenv(costs.BANK_PRICE, "0.30")
    with pytest.raises(SystemExit):
        costs.main(save)
    assert not rows(admin, CostMonth)
    monkeypatch.setenv(costs.INVESTMENTS_PRICE, "0.30")
    assert printed(*save).startswith("2025-11, saved, in USD\n\n")
    monkeypatch.setenv(costs.BANK_PRICE, "9")
    assert "Together: $1.90\n" in printed("2025-11")
    for wrong in (
        (f"{THIS:%Y-%m}", *save[1:]),
        (f"{THIS + timedelta(days=32):%Y-%m}",),
        ("2025-12", "--google-bill", "1", "--save"),
        ("2025-12", "--plaid-bill", "1", "--save"),
        save,
        ("2025-11", "--google-bill", "2"),
        ("2025-12", "--google-bill", "-1"),
        ("2025-12", "--google-bill", "nan"),
        ("2025-12", "--used", "coffee=1"),
        ("2025-13",),
    ):
        with pytest.raises(SystemExit):
            costs.main(wrong)
    assert len(rows(admin, CostMonth)) == 1


def test_the_login_learns_no_bank_and_changes_no_month(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    reader: Engine,
    deliver: Worker,  # noqa: F811
) -> None:
    linked(admin, owners[1], "2025-11-05")
    for statement in (
        "SELECT * FROM provider_connections",
        "SELECT * FROM bank_consents",
        "SELECT * FROM sync_jobs",
        "UPDATE cost_months SET google = 0",
        "DELETE FROM cost_months",
        "DELETE FROM deleted_account_costs",
        "INSERT INTO deleted_account_costs VALUES (now(), 1, 1, 1)",
        "SELECT finance_sync.keep_costs(gen_random_uuid())",
    ):
        with (
            pytest.raises(sa.exc.ProgrammingError, match="permission denied"),
            reader.begin() as conn,
        ):
            conn.exec_driver_sql("SET TRANSACTION READ WRITE")
            conn.exec_driver_sql(statement)
