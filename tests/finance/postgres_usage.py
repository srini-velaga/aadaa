"""Which pages people open, and the numbers. Run by make check-database."""

import os
import re
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from secrets import token_hex
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from finance_api import app
from financial_core.activity import NOT_BY_THE_PERSON, Activity, Page
from postgres import admin  # noqa: F401
from postgres_activity import Person, Worker, person  # noqa: F401
from postgres_linking import (  # noqa: F401
    CHECKING,
    FakePlaid,
    agree,
    bank,
    deliver,
    keys,
    link,
    plaid,
    rows,
)
from postgres_overview import owners  # noqa: F401
from postgres_sync import ADRS
from sqlalchemy import Engine, text

from database import usage
from database.connection import owner_transaction, runtime_url, service_engine
from database.models import (
    ActivityEvent,
    Base,
    CostMonth,
    DeletedAccountCost,
    Owner,
    PageOpening,
    PageTotal,
)
from database.private import private_engine
from database.provision_usage import provision_usage
from database.provision_worker import WORKER
from database.usage import LOGIN, Usage, Used, load_usage

COST_TABLES = (CostMonth, DeletedAccountCost)
TODAY = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
DAY = timedelta(days=1)
MONTH = (TODAY.date() - 29 * DAY, TODAY.date())


@pytest.fixture
def counts(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[..., Usage]:
    """What the login of the command counts."""
    monkeypatch.setenv("USAGE_DB_PASSWORD", token_hex(16))
    provision_usage()

    def load(first: date = MONTH[0], last: date = MONTH[1]) -> Usage:
        engine = service_engine(LOGIN, os.environ["USAGE_DB_PASSWORD"])
        with engine.connect() as conn:
            found = load_usage(conn, first, last)
        engine.dispose()
        return found

    return load


def add(engine: Engine, owner: UUID, page: Page, at: datetime, times: int = 1) -> None:
    with engine.begin() as conn:
        for _ in range(times):
            conn.execute(
                sa.insert(PageOpening).values(owner_id=owner, page=page, opened_at=at)
            )


def event(
    engine: Engine, owner: UUID, action: Activity, at: datetime, by: str = "app"
) -> None:
    with engine.begin() as conn:
        conn.execute(
            sa.insert(ActivityEvent).values(
                owner_id=owner,
                id=uuid4(),
                action=action,
                happened_at=at,
                written_by=by,
            )
        )


def test_an_opening_holds_the_page_the_time_and_the_person(
    admin: Engine,  # noqa: F811
    person: Person,  # noqa: F811
    token: Callable[..., str],
) -> None:
    before = datetime.now(UTC)
    for page in Page:
        person.does(
            "POST",
            "/v1/page-openings",
            204,
            {"page": page},
            *([(Activity.SIGNED_IN, None)] if page == Page.OVERVIEW else []),
        )
    found = rows(admin, PageOpening)
    assert {row.owner_id for row in found} == {person.owner}
    assert {row.page for row in found} == set(Page)
    assert all(before <= row.opened_at <= datetime.now(UTC) for row in found)
    assert list(PageOpening.__table__.columns.keys()) == [
        "owner_id",
        "id",
        "opened_at",
        "page",
    ]
    # A session that ended records nothing.
    ended = {"Authorization": f"Bearer {token(1, session_id=str(uuid4()))}"}
    client = TestClient(app, raise_server_exceptions=False)
    answer = client.post("/v1/page-openings", json={"page": "overview"}, headers=ended)
    assert answer.status_code == 401
    assert len(rows(admin, PageOpening)) == len(Page)


@pytest.mark.parametrize(
    "value",
    [
        "4.50",
        "$61",
        "Zanzibar Lantern Shop",
        "statement.csv",
        "alex.mercer@example.test",
        "192.0.2.7",
        "/transactions?search=coffee",
        "x" * 41,
        "",
    ],
)
def test_the_database_refuses_anything_that_is_no_name(
    owners: dict[int, UUID],  # noqa: F811
    value: str,
) -> None:
    with (
        pytest.raises(sa.exc.IntegrityError, match="page_name"),
        owner_transaction(private_engine(), owners[1]) as conn,
    ):
        conn.execute(sa.insert(PageOpening).values(owner_id=owners[1], page=value))


def test_the_app_can_only_add_openings_of_its_own_owner(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
) -> None:
    for owner in owners.values():
        add(admin, owner, Page.OVERVIEW, TODAY)
    with owner_transaction(private_engine(), owners[1]) as conn:
        [seen] = conn.execute(sa.select(PageOpening.owner_id)).all()
        assert seen.owner_id == owners[1]
    other = {"owner": owners[2]}
    for statement in (
        "INSERT INTO page_openings (owner_id, page) VALUES (:owner, 'overview')",
        "INSERT INTO page_openings (owner_id, page, opened_at) "
        "VALUES (current_setting('finance.owner_id')::uuid, 'overview', now())",
        "UPDATE page_openings SET page = 'settings'",
        "DELETE FROM page_openings",
        "SELECT * FROM page_totals",
        "UPDATE owners SET counted = false",
    ):
        with (
            pytest.raises(sa.exc.ProgrammingError, match="permission|row-level"),
            owner_transaction(private_engine(), owners[1]) as conn,
        ):
            conn.execute(text(statement), other)


def test_openings_become_totals_of_a_whole_day_after_90_days(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    deliver: Worker,  # noqa: F811
) -> None:
    one, two = owners[1], owners[2]
    old = TODAY - 90 * DAY
    end = timedelta(hours=23, minutes=59)
    add(admin, one, Page.OVERVIEW, old, 3)
    add(admin, two, Page.OVERVIEW, old + end)
    add(admin, one, Page.SETTINGS, old + end)
    add(admin, one, Page.OVERVIEW, old - 40 * DAY)
    add(admin, one, Page.ACCOUNTS, old + DAY)
    add(admin, two, Page.ACCOUNTS, TODAY)
    with admin.begin() as conn:
        # Days are in UTC, whatever the server is set to.
        conn.exec_driver_sql(f"ALTER ROLE {WORKER} SET timezone = 'Pacific/Kiritimati'")
    for _ in range(2):
        deliver()
        kept = sorted(row.opened_at for row in rows(admin, PageOpening))
        assert kept == [old + DAY, TODAY]
        totals = {(r.day, r.page, r.openings, r.people) for r in rows(admin, PageTotal)}
        assert totals == {
            (old.date(), "overview", 4, 2),
            (old.date(), "settings", 1, 1),
            (old.date() - 40 * DAY, "overview", 1, 1),
        }


def test_our_own_accounts_are_not_counted(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    counts: Callable[..., Usage],
    deliver: Worker,  # noqa: F811
) -> None:
    for owner in owners.values():
        add(admin, owner, Page.OVERVIEW, TODAY)
        add(admin, owner, Page.OVERVIEW, TODAY - 91 * DAY)
        event(admin, owner, Activity.BANK_LINK_STARTED, TODAY)
    with admin.begin() as conn:
        conn.execute(
            sa.update(Owner).where(Owner.id == owners[1]).values(counted=False)
        )
    deliver()
    [total] = rows(admin, PageTotal)
    assert (total.openings, total.people) == (1, 1)
    found = counts()
    assert found.active == found.started_linking == 1
    assert found.pages[Page.OVERVIEW] == Used(1, 1)
    assert found.actions[Activity.BANK_LINK_STARTED] == Used(1, 1)


def test_the_numbers_of_a_period(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    counts: Callable[..., Usage],
) -> None:
    three = UUID(int=30)
    with admin.begin() as conn:
        conn.execute(sa.insert(Owner).values(id=three))
    one, two = owners[1], owners[2]
    first, last = TODAY - 10 * DAY, TODAY - 5 * DAY
    just_after = last + DAY
    add(admin, one, Page.OVERVIEW, first, 2)
    add(admin, two, Page.OVERVIEW, just_after - timedelta(seconds=1))
    add(admin, one, Page.IMPORT, first - timedelta(seconds=1))
    add(admin, one, Page.IMPORT, just_after)
    event(admin, one, Activity.CATEGORY_CHOSEN, first)
    event(admin, one, Activity.CATEGORY_CHOSEN, last)
    event(admin, one, Activity.CATEGORY_CHOSEN, just_after)
    # What happened by itself says nothing about what people use.
    event(admin, three, Activity.BANK_RESUMED, last, "worker")
    event(admin, three, Activity.BANK_NEEDS_SIGN_IN, last)
    # One finished after the period, one only before starting again, one not at all.
    event(admin, one, Activity.BANK_LINK_STARTED, first)
    event(admin, one, Activity.BANK_LINK_STARTED, last)
    event(admin, one, Activity.BANK_LINKED, just_after)
    event(admin, two, Activity.BANK_LINKED, first)
    event(admin, two, Activity.BANK_LINK_STARTED, last)

    found = counts(first.date(), last.date())
    assert (found.active, found.started_linking, found.finished_linking) == (2, 2, 1)
    assert found.pages == dict.fromkeys(Page, Used(0, 0)) | {Page.OVERVIEW: Used(2, 3)}
    person_did = dict.fromkeys(set(Activity) - NOT_BY_THE_PERSON, Used(0, 0))
    assert found.actions == person_did | {
        Activity.CATEGORY_CHOSEN: Used(1, 2),
        Activity.BANK_LINK_STARTED: Used(2, 3),
        Activity.BANK_LINKED: Used(1, 1),
    }
    assert not found.only_totals
    # Of a day that is only left as a total, the people can't be added up.
    with admin.begin() as conn:
        conn.execute(
            sa.insert(PageTotal).values(
                day=first.date(), page="overview", openings=5, people=4
            )
        )
    found = counts(first.date(), last.date())
    assert found.only_totals and found.pages[Page.OVERVIEW] == Used(2, 8)
    assert not counts(last.date(), last.date()).only_totals


def test_the_command_prints_no_person(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    counts: Callable[..., Usage],
    capsys: pytest.CaptureFixture[str],
) -> None:
    add(admin, owners[1], Page.OVERVIEW, TODAY, 2)
    add(admin, owners[2], Page.OVERVIEW, TODAY)
    event(admin, owners[2], Activity.TRANSACTION_LEFT_OUT, TODAY)
    usage.main([])
    printed = capsys.readouterr().out
    assert printed.startswith(f"{MONTH[0]} to {MONTH[1]}, in UTC")
    assert "People who used aadaa: 2" in printed
    assert re.search(r"^overview +2 +3$", printed, re.M)
    assert re.search(r"^transaction left out +1 +1$", printed, re.M)
    assert not re.search(r"[0-9a-f]{8}-", printed)
    assert "year ago" not in printed
    # Of the oldest day that is kept, a part is gone already.
    usage.main([str((TODAY - 365 * DAY).date()), str(TODAY.date())])
    assert "year ago" in capsys.readouterr().out
    usage.main(["2025-01-01", "2025-01-02"])
    printed = capsys.readouterr().out
    assert "People who used aadaa: 0" in printed
    assert "more than a year ago" in printed
    with pytest.raises(SystemExit):
        usage.main(["2026-01-02", "2026-01-01"])


def test_the_login_of_the_numbers_reads_nothing_else(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    counts: Callable[..., Usage],
) -> None:
    engine = sa.create_engine(runtime_url(LOGIN, os.environ["USAGE_DB_PASSWORD"]))
    with admin.connect() as conn:
        readable = {
            tuple(row)
            for row in conn.execute(
                text("""
                SELECT c.relname, a.attname FROM pg_class c
                JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0
                WHERE c.relnamespace IN ('public'::regnamespace, 'auth'::regnamespace,
                        'finance_costs'::regnamespace)
                    AND c.relkind IN ('r', 'v')
                    AND NOT a.attisdropped
                    AND has_column_privilege('finance_usage', c.oid, a.attnum, 'SELECT')
                """)
            )
        }
    assert readable == {
        ("owners", "id"),
        ("owners", "counted"),
        ("activity_events", "owner_id"),
        ("activity_events", "happened_at"),
        ("activity_events", "action"),
        ("activity_events", "written_by"),
        ("page_openings", "owner_id"),
        ("page_openings", "opened_at"),
        ("page_openings", "page"),
        *(("page_totals", name) for name in ("day", "page", "openings", "people")),
        # What each person costs, ADR 0033.
        *(("banks", n) for n in ("owner_id", "linked_at", "ended_at", "unconfirmed")),
        ("banks", "investments_at"),
        *(("bank_months", n) for n in ("owner_id", "month", "investments")),
        ("bank_months", "unconfirmed"),
        *(("update_months", n) for n in ("owner_id", "month", "updates")),
        *((t.__tablename__, c.name) for t in COST_TABLES for c in t.__table__.columns),
    }
    for table in Base.metadata.tables:
        with pytest.raises(sa.exc.DBAPIError), engine.begin() as conn:
            conn.exec_driver_sql("SET TRANSACTION READ WRITE")
            conn.exec_driver_sql(f'DELETE FROM "{table}"')
    engine.dispose()


def test_a_deleted_owner_leaves_no_opening(
    admin: Engine,  # noqa: F811
    person: Person,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    deliver: Worker,  # noqa: F811
) -> None:
    add(admin, owners[2], Page.OVERVIEW, TODAY)
    person.request("POST", "/v1/page-openings", 204, {"page": "settings"})
    add(admin, person.owner, Page.OVERVIEW, TODAY - 90 * DAY)
    proof = person.confirm("delete")
    person.request("DELETE", "/v1/me", 202, with_code=True, confirmation_id=proof)
    deliver()
    [left] = rows(admin, PageOpening)
    assert left.owner_id == owners[2]
    # Their day ended on the same day on which they asked for it.
    assert rows(admin, PageTotal) == []


def test_the_login_can_be_dropped_as_the_guide_says(
    admin: Engine,  # noqa: F811
    counts: Callable[..., Usage],
) -> None:
    *_, drop = re.findall(
        r"```sql\n(.*?)```", (ADRS / "0032-usage.md").read_text(), re.S
    )
    with admin.begin() as conn:
        conn.exec_driver_sql(drop)
    provision_usage()
    assert counts().active == 0
