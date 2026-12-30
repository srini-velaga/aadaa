"""Disconnecting a bank, exporting and deleting an owner. Run by make check-database.

Every service uses the login that it would have when hosted, and two synthetic owners
have a row in every table that belongs to one.
"""

import csv
import io
import os
import time
import tracemalloc
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from secrets import token_bytes, token_hex
from typing import Any
from uuid import UUID, uuid4
from zipfile import ZipFile

import pytest
import sqlalchemy as sa
from alembic import command
from fastapi.testclient import TestClient
from finance_api import app
from finance_api.export import write_zip
from finance_worker.bank import stored_access
from financial_core.accounts import Money
from financial_core.activity import Page
from financial_core.cash_ahead import PlannedPayment
from financial_core.cash_flow import TransferPair
from financial_core.connections import RETRY_DELAYS
from financial_core.goals import Goal, Progress
from financial_core.investments import HoldingsSnapshot, Position, Security
from financial_core.jobs import JobCause
from financial_core.ledger import Category
from financial_core.monthly_plan import Checked
from financial_core.own_categories import CountsAs
from financial_core.paydays import Calendar, Payday, PayRhythm
from financial_core.privacy import Action
from financial_core.rhythms import Rhythm
from financial_core.schedules import Schedule
from postgres import admin, runtime  # noqa: F401
from postgres_jobs import Killed, System, running_system
from postgres_ledger import add_long_history, record, state
from postgres_overview import BROKERAGE, owners  # noqa: F401
from postgres_sync import CARD, CHECKING, CONFIG, worker  # noqa: F401
from providers.contracts import KeysRejected, ProviderUnavailable, Secret
from sqlalchemy import Engine, select, text

from database.alerts import mark_read
from database.balances import record_balance
from database.bill_schedules import save_schedule
from database.category_rules import save_rule
from database.connection import owner_transaction, service_engine
from database.credentials import KeyRing, store_credential
from database.erasure import (
    UNTIL_REVOKED,
    erase_again,
    erase_requested,
    withdraw_again,
)
from database.export import (
    FILES,
    LEFT_OUT_COLUMNS,
    LEFT_OUT_TABLES,
    columns_of,
    load_export,
)
from database.goals import save_goal, save_progress
from database.holdings import record_holdings
from database.imports import save_preview
from database.jobs import add_job, owners_with_work
from database.ledger import answer_transfer, set_category, set_left_out
from database.linking import record_consent, use_consent
from database.models import (
    AccountRow,
    AddedCardRate,
    BankConsent,
    Base,
    BillSchedule,
    CardProduct,
    CategoryRule,
    Confirmation,
    ConnectionCredential,
    Erasure,
    Identity,
    ImportRecord,
    MonthlyPlanRow,
    NotPayday,
    NotRecurring,
    OwnCategory,
    Owner,
    Passkey,
    PasskeySession,
    PaydayRow,
    PickedCard,
    PlannedPaymentRow,
    PossibleCopy,
    ProviderConnection,
    SavingsGoal,
    SyncJob,
    TransactionRow,
    UnreadableRow,
    WatchRow,
)
from database.monthly_plan import save_plan
from database.own_categories import add_category
from database.paydays import dismiss_deposit, save_payday
from database.planned_payments import save_planned
from database.privacy import ask_to_confirm, request_erasure
from database.private import private_engine
from database.provision_private import provision_private
from database.provision_worker import WORKER, provision_worker
from database.recurring import drop_payment
from database.refresh import record_revoked, resume_connection
from database.usage import record_page
from database.watches import save_watch

LOGINS_AGAIN = """
GRANT finance_worker, finance_webhooks, finance_private TO postgres;
DROP SCHEMA finance_sync, finance_auth CASCADE;
DROP OWNED BY finance_worker, finance_webhooks, finance_private;
DROP ROLE finance_worker, finance_webhooks, finance_private;
"""
SHOP = '=HYPERLINK("https://example.test","Refund")'


@dataclass
class Owners:
    """Owner 1 has a linked bank and both services. Owner 2 must never be touched."""

    system: System
    client: TestClient
    token: Callable[..., str]
    ids: dict[int, UUID]

    @property
    def admin(self) -> Engine:
        return self.system.admin

    def call(
        self,
        user: int,
        method: str,
        path: str,
        status: int,
        code_at: float | None = None,
        **options: Any,
    ) -> Any:
        """Send a request, with the time of the session's last code if there is one."""
        first = options.pop("signed_in_by", "otp")
        methods: list[dict[str, object]] = [{"method": first, "timestamp": 1}]
        if code_at is not None:
            methods.append({"method": "totp", "timestamp": int(code_at)})
        session = options.pop("session", 100 + user)
        bearer = self.token(user, amr=methods, session_id=str(UUID(int=session)))
        response = self.client.request(
            method, path, headers={"Authorization": f"Bearer {bearer}"}, **options
        )
        assert response.status_code == status, response.text
        assert "no-store" in response.headers["cache-control"]
        kind = response.headers.get("content-type", "")
        return response.json() if "json" in kind else response.content

    def ask(self, user: int, action: str, connection: UUID | None = None) -> str:
        body = {"action": action}
        if connection:
            body["connection_id"] = str(connection)
        answer = self.call(user, "POST", "/v1/me/confirmations", 201, json=body)
        return str(answer["id"])

    def confirm(self, user: int, action: str, connection: UUID | None = None) -> Any:
        """Ask, enter a new code, and return what a request needs to prove it."""
        found = self.ask(user, action, connection)
        # One code for each second is enough for Supabase, but not for a fast test.
        self.last_code = max(getattr(self, "last_code", 0) + 1, int(time.time()))
        return {"code_at": self.last_code, "id": found}

    def disconnect(self, status: int = 202, user: int = 1) -> Any:
        proof = self.confirm(user, "disconnect", self.system.connection)
        return self.call(
            user,
            "DELETE",
            f"/v1/connections/{self.system.connection}",
            status,
            code_at=proof["code_at"],
            params={"confirmation_id": proof["id"]},
        )

    def delete(self, user: int = 1) -> None:
        proof = self.confirm(user, "delete")
        self.call(
            user,
            "DELETE",
            "/v1/me",
            202,
            code_at=proof["code_at"],
            params={"confirmation_id": proof["id"]},
        )

    def export(self, user: int = 1) -> dict[str, list[dict[str, str]]]:
        proof = self.confirm(user, "export")
        content = self.call(
            user,
            "POST",
            "/v1/me/export",
            200,
            code_at=proof["code_at"],
            json={"confirmation_id": proof["id"]},
        )
        with ZipFile(io.BytesIO(content)) as archive:
            names = [n for n in archive.namelist() if n.endswith(".csv")]
            return {
                name.removesuffix(".csv"): list(
                    csv.DictReader(
                        io.StringIO(archive.read(name).decode("utf-8-sig"), newline="")
                    )
                )
                for name in names
            }

    def work(self) -> None:
        """Let the worker sweep, run what it sent, and sweep again."""
        self.system.sweep()
        self.system.deliver()
        self.system.sweep()

    def connection(self, user: int = 1) -> dict[str, Any]:
        [found] = self.call(user, "GET", "/v1/connections", 200)
        assert isinstance(found, dict)
        return found

    def due(self) -> None:
        """Let the wait until the next attempt pass."""
        with self.admin.begin() as conn:
            conn.execute(
                sa.update(ProviderConnection)
                .where(ProviderConnection.next_attempt_at.is_not(None))
                .values(next_attempt_at=sa.func.clock_timestamp())
            )


# These tables hold totals without any person, and a public list of cards.
OF_NOBODY = {"page_totals", "cost_months", "deleted_account_costs"}
OF_NOBODY |= {"card_products", "card_rates", "card_list_refresh"}


def owned(engine: Engine, owner: UUID) -> dict[str, int]:
    """Count an owner's rows in every table, and their sign-in."""
    with engine.connect() as conn:
        found = {
            t.name: conn.scalar(
                select(sa.func.count())
                .select_from(t)
                .where(t.c["id" if t.name == "owners" else "owner_id"] == owner)
            )
            or 0
            for t in Base.metadata.tables.values()
            if t.name not in OF_NOBODY
        }
        users = text("SELECT count(*) FROM auth.users WHERE id = :id")
        found["auth.users"] = conn.scalar(users, {"id": UUID(int=owner.int - 10)}) or 0
    return found


def left(two: Owners, owner: UUID) -> set[str]:
    """The tables that still hold something about the owner."""
    return {name for name, count in owned(two.admin, owner).items() if count}


def rows_of(engine: Engine, owner: UUID) -> dict[str, list[str]]:
    with engine.connect() as conn:
        return {
            t.name: sorted(
                repr(tuple(r))
                for r in conn.execute(
                    select(t).where(
                        t.c["id" if t.name == "owners" else "owner_id"] == owner
                    )
                )
            )
            for t in Base.metadata.tables.values()
            if t.name not in OF_NOBODY
        }


def fill(engine: Engine, owner: UUID, connection: UUID) -> None:
    """Put at least one row of the owner into every table but the erasures."""
    with owner_transaction(engine, owner) as conn:
        out = record(conn, owner, "out", merchant=SHOP, account_id=CHECKING)
        # The login here can't read the list, so this doesn't go through pick_card.
        card = {"owner_id": owner, "account_id": CARD}
        conn.execute(sa.insert(PickedCard).values(card_id="us-harbor", **card))
        kinds = ["dining", "gas"]
        conn.execute(
            sa.insert(AddedCardRate).values(
                id=UUID(int=903), rate=5, categories=kinds, **card
            )
        )
        back = record(conn, owner, "back", "75", account_id=CARD)
        trips = add_category(conn, owner, "Synthetic trips", CountsAs.SPENDING)
        assert set_category(conn, owner, out, trips.id)
        save_watch(
            conn,
            owner,
            uuid4(),
            "Trips",
            Decimal(40),
            ["Synthetic shop"],
            [trips.id],
            seen=None,
        )
        assert set_left_out(conn, owner, out, True)
        drop_payment(conn, owner, out)
        day = date(2026, 3, 1)
        chosen = frozenset({out})
        bill = Schedule(UUID(int=904), Rhythm.MONTHLY, day, False, chosen)
        save_schedule(conn, owner, bill)
        calendar = Calendar(PayRhythm.MONTHLY, day, (1,))
        save_payday(conn, owner, Payday(UUID(int=905), calendar, False, chosen))
        dismiss_deposit(conn, owner, out)
        plan = PlannedPayment(
            UUID(int=906), Money(Decimal(5), "USD"), day, CHECKING, CARD, day
        )
        save_planned(conn, owner, plan)
        five = Money(Decimal(5), "USD")
        first = day.replace(day=1)
        save_goal(conn, owner, Goal(UUID(int=907), "Synthetic", five, five, first))
        step = Progress(UUID(int=908), five, day)
        save_progress(conn, owner, UUID(int=907), step)
        save_plan(conn, owner, Checked(day))
        assert save_rule(conn, owner, out, Category.HEALTH, SHOP, None)
        assert answer_transfer(conn, owner, TransferPair(out, back), True)
        security = Security(UUID(int=901), "Synthetic fund", "SYN")
        record_page(conn, owner, Page.OVERVIEW)
        mark_read(conn, owner, "above_usual:dining:2026-03", ())
        conn.execute(sa.insert(Passkey).values(owner_id=owner, id=UUID(int=902)))
        opened = {"session_id": uuid4(), "passkey_id": UUID(int=902)}
        proof = token_bytes(32)
        conn.execute(
            sa.insert(PasskeySession).values(owner_id=owner, proof=proof, **opened)
        )
        record_holdings(
            conn,
            HoldingsSnapshot(
                owner,
                BROKERAGE,
                datetime(2026, 3, 1, tzinfo=UTC),
                "USD",
                (Position(security, Decimal("1.5"), Money(Decimal(2), "USD")),),
                None,
                True,
            ),
        )
        save_preview(conn, owner, CHECKING, "waiting.csv", b"synthetic", {})
        batch = uuid4()
        conn.execute(
            sa.insert(ImportRecord).values(
                owner_id=owner,
                id=batch,
                account_id=CHECKING,
                file_name="=1+1.csv",
                skipped_lines=[2, 5],
            )
        )
        conn.execute(
            sa.insert(TransactionRow).values(
                owner_id=owner,
                id=uuid4(),
                account_id=CHECKING,
                source_id="imported",
                currency="USD",
                amount=Decimal("-1.10"),
                posted_on=date(2026, 3, 2),
                pending=False,
                import_id=batch,
            )
        )
        conn.execute(
            sa.insert(UnreadableRow).values(
                owner_id=owner,
                connection_id=connection,
                source_id="reward",
                source_account_id="checking",
            )
        )
        conn.execute(
            sa.insert(PossibleCopy).values(
                owner_id=owner,
                id=uuid4(),
                connection_id=connection,
                source_id="savings",
                kind="savings",
                currency="USD",
                may_be=[CHECKING],
            )
        )
        ask_to_confirm(conn, owner, UUID(int=999), Action.EXPORT)
        scopes = ["accounts", "transactions"]
        consent = record_consent(conn, owner, "plaid", "synthetic", scopes)
        use_consent(conn, owner, consent, connection)


@pytest.fixture
def two(
    admin: Engine,  # noqa: F811
    runtime: Engine,  # noqa: F811
    worker: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    token: Callable[..., str],
) -> Iterator[Owners]:
    with (
        running_system(admin, runtime, worker, owners[2]) as other,
        running_system(admin, runtime, worker, owners[1]) as system,
        TestClient(app) as client,
    ):
        # Without this, the events for owner 1 would also reach owner 2.
        with admin.begin() as conn:
            conn.execute(
                sa.insert(CardProduct).values(
                    id="us-harbor",
                    name="Harbor",
                    issuer="Harbor Bank",
                    annual_fee=95,
                    unit="points",
                    listed=True,
                )
            )
            conn.execute(
                sa.update(ProviderConnection)
                .where(ProviderConnection.owner_id == owners[2])
                .values(source_id="bank:2")
            )
        keys = KeyRing({"one": token_bytes(32)}, "one")
        for user, linked in ((1, system), (2, other)):
            with owner_transaction(runtime, owners[user]) as conn:
                secret = linked.credential.reveal()
                store_credential(conn, keys, owners[user], linked.connection, secret)
            linked.access = stored_access(worker, linked.bank, keys)
        for user, linked in ((1, system), (2, other)):
            linked.plan(timedelta(0))
            linked.sweep()
            assert set(linked.deliver()) == {204}
            fill(runtime, owners[user], linked.connection)
            missing = {k for k, n in owned(admin, owners[user]).items() if not n}
            assert missing == {"erasures"}, "Add a row of the new table to fill()"
        yield Owners(system, client, token, owners)


def test_disconnecting_ends_access_and_keeps_history(two: Owners) -> None:
    system = two.system
    before = two.call(1, "GET", "/v1/transactions", 200)
    path = f"/v1/accounts/{CHECKING}/archive"
    two.call(1, "POST", path, 409)
    # A sync is already queued.
    assert system.webhook(item="bank:1") == 204
    synced = len(system.bank.asked)

    answer = two.disconnect()
    assert (answer["state"], answer["revocation"]) == ("disconnecting", "pending")
    assert answer["withdrawn_at"] and not answer["last_update_failed"]
    assert answer["action"] is None
    with owner_transaction(system.worker_engine, two.ids[1]) as conn:
        assert not resume_connection(conn, two.ids[1], system.connection)
    two.work()
    assert len(system.bank.asked) == synced, "A sync ran without consent"
    assert system.bank.fetch_access(system.credential).status == "disconnected"
    assert owned(two.admin, two.ids[1])["connection_credentials"] == 0
    done = two.connection()
    assert (done["state"], done["revocation"]) == ("disconnected", "confirmed")
    assert done["next_attempt_at"] is None and not done["last_update_failed"]
    # Late events find a connection that has ended.
    system.webhook()
    system.webhook("LOGIN_REPAIRED", "ITEM")
    two.work()
    assert two.connection() == done
    assert len(system.bank.asked) == synced

    # Repeating the request needs no code and changes nothing.
    again = two.call(
        1,
        "DELETE",
        f"/v1/connections/{system.connection}",
        202,
        params={"confirmation_id": str(uuid4())},
    )
    assert again == done
    assert two.call(1, "GET", "/v1/transactions", 200) == before
    # The owner decides whether the last balance still counts.
    assert two.call(1, "POST", path, 200)["archived_at"]
    assert two.connection(2)["state"] == "active"


def test_a_failed_revocation_is_repeated_and_then_reported(two: Owners) -> None:
    calls = 0

    def outage(credential: Secret) -> None:
        nonlocal calls
        calls += 1
        raise ProviderUnavailable

    two.system.bank.disconnect = outage  # type: ignore[method-assign]
    two.disconnect()
    for failures in range(1, len(RETRY_DELAYS) + 1):
        two.work()
        assert calls == failures
        assert owned(two.admin, two.ids[1])["connection_credentials"] == 1
        waiting = two.connection()
        assert (waiting["state"], waiting["revocation"]) == ("disconnecting", "pending")
        two.due()
    assert two.system.jobs()[-1][1:3] == ("failed", "provider")
    two.work()
    assert two.system.jobs()[-1][1:3] == ("exhausted", "provider")
    ended = two.connection()
    assert (ended["state"], ended["revocation"]) == ("disconnected", "unconfirmed")
    assert owned(two.admin, two.ids[1])["connection_credentials"] == 0
    two.due()
    two.work()
    assert calls == len(RETRY_DELAYS) + 1


def test_our_own_wrong_keys_never_cost_the_way_to_end_access(two: Owners) -> None:
    remove = two.system.bank.disconnect

    def refuse(credential: Secret) -> None:
        raise KeysRejected

    two.system.bank.disconnect = refuse  # type: ignore[method-assign]
    two.disconnect()
    for _ in range(len(RETRY_DELAYS) + 2):
        two.work()
        two.due()
    assert two.connection()["state"] == "disconnecting"
    assert owned(two.admin, two.ids[1])["connection_credentials"] == 1
    two.system.bank.disconnect = remove  # type: ignore[method-assign]
    two.work()
    ended = two.connection()
    assert (ended["state"], ended["revocation"]) == ("disconnected", "confirmed")


def test_a_revocation_that_is_always_killed_ends_too(two: Owners) -> None:
    """The worker never gets to record a result."""

    def die(credential: Secret) -> None:
        raise Killed

    two.system.bank.disconnect = die  # type: ignore[method-assign]
    two.disconnect()
    for _ in range(3):
        two.system.sweep()
        assert two.system.deliver() == [500]
        two.system.later()
    two.system.sweep()
    assert two.system.jobs()[-1][1:3] == ("exhausted", "no_result")
    with two.admin.connect() as conn:
        row = conn.execute(
            select(ProviderConnection.state, ProviderConnection.failures).where(
                ProviderConnection.owner_id == two.ids[1]
            )
        ).one()
    assert tuple(row) == ("disconnecting", 1)


@pytest.mark.parametrize("request_", ["disconnect", "delete"])
@pytest.mark.parametrize("moment", ["balances", "transactions"])
def test_a_sync_that_is_running_stores_nothing_after_the_request(
    two: Owners, request_: str, moment: str
) -> None:
    system = two.system
    before: dict[str, list[str]] = {}

    def meanwhile(call: int = 0) -> None:
        if not before:
            getattr(two, request_)()
            before.update(rows_of(two.admin, two.ids[1]))

    system.bank._scenarios = {"bank": system.bank.scenario}
    with two.admin.begin() as conn:
        conn.execute(
            sa.update(ProviderConnection)
            .where(ProviderConnection.owner_id == two.ids[1])
            .values(cursor=None)
        )
        conn.execute(
            sa.delete(TransactionRow).where(
                TransactionRow.owner_id == two.ids[1], TransactionRow.source_id == "a"
            )
        )
    read = system.bank.fetch_balances
    system.bank.report(datetime.now(UTC), checking="999", savings="999", card="999")

    def fetch_balances(credential: Secret) -> Any:
        if moment == "balances":
            meanwhile()
        return read(credential)

    system.bank.fetch_balances = fetch_balances  # type: ignore[method-assign]
    system.bank.before = meanwhile
    system.webhook()
    system.sweep()
    assert system.deliver() == [204]
    after = rows_of(two.admin, two.ids[1])
    for table in ("transactions", "balance_observations", "balance_snapshots"):
        assert before[table] == after[table]
    saved = "Decimal('999" in "".join(after["balance_observations"])
    assert saved == (moment != "balances")
    assert system.jobs()[-1][1:3] == ("blocked", "disconnected")
    two.work()
    assert system.bank.fetch_access(system.credential).status == "disconnected"


def test_an_action_needs_its_own_new_code(two: Owners) -> None:
    export, delete = "/v1/me/export", "/v1/me"
    now = time.time()

    def refused(confirmation: str, code_at: float | None, **options: Any) -> None:
        body = {"confirmation_id": confirmation}
        answer = two.call(1, "POST", export, 403, code_at, json=body, **options)
        assert "code" in answer["detail"]

    asked = two.ask(1, "export")
    refused(asked, None)
    # The code from signing in was entered before the request.
    refused(asked, now - 60)
    refused(str(uuid4()), now + 1)
    refused(two.ask(1, "delete"), now + 1)
    refused(two.ask(2, "export"), now + 1)
    # Another session of the same person cannot use it.
    with two.admin.begin() as conn:
        conn.execute(
            text("INSERT INTO auth.sessions VALUES (:sid, :id, NULL, now(), :f)"),
            {"sid": UUID(int=150), "id": UUID(int=1), "f": UUID(int=201)},
        )
    refused(asked, now + 1, session=150)
    # It works once, and so does the code.
    body = {"confirmation_id": asked}
    two.call(1, "POST", export, 200, now + 1, json=body)
    refused(asked, now + 1)
    refused(asked, now + 2)
    refused(two.ask(1, "export"), now + 1)
    # A code for the deletion does not disconnect a bank or the other way around.
    other = two.ask(1, "disconnect", two.system.connection)
    two.call(1, "DELETE", delete, 403, now + 3, params={"confirmation_id": other})
    link = f"/v1/connections/{two.system.connection}"
    wrong = two.ask(1, "delete")
    two.call(1, "DELETE", link, 403, now + 3, params={"confirmation_id": wrong})
    # Too late.
    late = two.ask(1, "export")
    with two.admin.begin() as conn:
        conn.execute(
            sa.update(Confirmation)
            .where(Confirmation.id == UUID(late))
            .values(created_at=Confirmation.created_at - timedelta(minutes=5))
        )
    refused(late, now + 4)
    assert two.connection()["state"] == "active"
    assert owned(two.admin, two.ids[1])["erasures"] == 0


def test_a_stolen_session_cannot_add_its_own_authenticator(two: Owners) -> None:
    """Supabase lets any full session add one, and then accepts its codes."""
    added, mine = UUID(int=299), UUID(int=201)

    def use(factor: UUID | None) -> None:
        with two.admin.begin() as conn:
            conn.execute(
                text("UPDATE auth.sessions SET factor_id = :f WHERE user_id = :id"),
                {"f": factor, "id": UUID(int=1)},
            )

    with two.admin.begin() as conn:
        conn.execute(
            text("INSERT INTO auth.mfa_factors VALUES (:f, :id, clock_timestamp())"),
            {"f": added, "id": UUID(int=1)},
        )
    # The second is another person's, and the last one was removed.
    for factor in (added, UUID(int=202), UUID(int=298), None):
        use(factor)
        proof = two.confirm(1, "delete")
        params = {"confirmation_id": proof["id"]}
        answer = two.call(1, "DELETE", "/v1/me", 403, proof["code_at"], params=params)
        assert "Sign in again" in answer["detail"]
    use(mine)
    # It could also set a password, and use that for a session younger than its app.
    proof = two.confirm(1, "delete")
    params = {"confirmation_id": proof["id"]}
    for method in ("password", "recovery", "oauth"):
        refused = {"signed_in_by": method, "params": params}
        two.call(1, "DELETE", "/v1/me", 401, proof["code_at"], **refused)
    two.export()
    assert owned(two.admin, two.ids[1])["erasures"] == 0


def test_only_the_owners_own_connection(two: Owners) -> None:
    theirs = two.connection(2)["id"]
    body = {"action": "disconnect", "connection_id": theirs}
    two.call(1, "POST", "/v1/me/confirmations", 404, json=body)
    params = {"confirmation_id": str(uuid4())}
    two.call(1, "DELETE", f"/v1/connections/{theirs}", 404, time.time(), params=params)
    for wrong in (
        {"action": "disconnect"},
        {"action": "export", "connection_id": theirs},
        {"action": "other"},
    ):
        two.call(1, "POST", "/v1/me/confirmations", 422, json=wrong)


def test_the_export_holds_everything_of_one_owner(two: Owners) -> None:
    tables = {t.name for t in Base.metadata.tables.values()}
    assert set(FILES.values()) | LEFT_OUT_TABLES.keys() == tables
    assert not set(FILES.values()) & LEFT_OUT_TABLES.keys()
    for table, column in LEFT_OUT_COLUMNS:
        assert column in Base.metadata.tables[table].columns

    files = two.export()
    assert files.keys() == FILES.keys()
    counts = owned(two.admin, two.ids[1])
    for name, table in FILES.items():
        assert len(files[name]) == counts[table] > 0, name
        assert list(files[name][0]) == columns_of(table)
    rows = {r["source_id"]: r for r in files["transactions"]}
    assert rows["out"]["merchant"] == "'" + SHOP
    assert rows["out"]["amount"] == "-75"
    assert rows["imported"]["amount"] == "-1.10"
    assert rows["imported"]["merchant"] == ""
    assert files["csv_imports"][0]["file_name"] == "'=1+1.csv"
    assert files["csv_imports"][0]["skipped_lines"] == "[2, 5]"
    used = [r for r in files["confirmed_actions"] if r["used_at"]]
    assert [r["action"] for r in used] == ["export"]
    assert "mask" in files["bank_accounts"][0]
    # Nothing in it reaches the bank or belongs to somebody else.
    content = repr(files)
    with two.admin.connect() as conn:
        cursors = conn.scalars(select(ProviderConnection.cursor)).all()
        theirs = conn.scalars(
            select(TransactionRow.id).where(TransactionRow.owner_id == two.ids[2])
        ).all()
    secrets = [two.system.credential.reveal(), *cursors, *theirs, two.ids[2]]
    assert len(secrets) > 4
    assert not [s for s in secrets if str(s) in content]


def test_a_very_long_history_is_exported_in_little_memory(
    two: Owners,
    runtime: Engine,  # noqa: F811
) -> None:
    """Holding all rows at once would stop the hosted API, which has 512 MiB."""
    with two.admin.begin() as conn:
        add_long_history(conn, two.ids[1])
    tracemalloc.start()
    try:
        with owner_transaction(runtime, two.ids[1]) as conn:
            write_zip(load_export(conn, two.ids[1]))
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < 15_000_000

    rows = two.export()["transactions"]
    assert len(rows) == owned(two.admin, two.ids[1])["transactions"]
    long = [r for r in rows if r["merchant"] == "Synthetic long history"]
    assert {r["source_id"] for r in long} == {f"long-{n}" for n in range(20_000)}
    assert sum(Decimal(r["amount"]) for r in long) == -200


def test_deleting_an_owner_leaves_only_the_record(
    two: Owners, caplog: pytest.LogCaptureFixture
) -> None:
    one, other = two.ids[1], two.ids[2]
    before = rows_of(two.admin, other)
    asked = datetime.now(UTC)
    two.delete()
    # Access ends at once, also for a session that is still valid at Supabase.
    two.call(1, "GET", "/v1/accounts", 401)
    two.call(1, "POST", "/v1/me/confirmations", 401, json={"action": "export"})

    two.system.sweep()
    assert left(two, one) == UNTIL_REVOKED | {"owners", "erasures"}
    assert f"Erased owner {one}" in caplog.text
    two.system.deliver()
    two.system.sweep()
    assert two.system.bank.fetch_access(two.system.credential).status == "disconnected"
    assert left(two, one) == {"erasures"}
    assert caplog.text.count("Erased") == 1 and "still be open" not in caplog.text
    with two.admin.connect() as conn:
        [record_] = conn.execute(select(Erasure.__table__)).all()
    assert asked <= record_.requested_at <= record_.erased_at <= record_.completed_at
    assert set(record_._mapping) == {
        "owner_id",
        "requested_at",
        "erased_at",
        "completed_at",
    }
    # The other owner's rows are the same, and they can still sign in.
    assert rows_of(two.admin, other) == before
    assert two.call(2, "GET", "/v1/accounts", 200)
    before = rows_of(two.admin, other)
    two.call(1, "GET", "/v1/accounts", 401)
    # Nothing is left to do, and late events find nothing.
    caplog.clear()
    two.system.webhook()
    two.work()
    assert rows_of(two.admin, other) == before
    assert "Erased" not in caplog.text


def test_an_owner_without_a_bank_is_gone_after_one_sweep(two: Owners) -> None:
    with two.admin.begin() as conn:
        conn.execute(sa.insert(Owner).values(id=UUID(int=13)))
        conn.execute(
            sa.insert(Identity).values(
                issuer=conn.scalar(select(Identity.issuer).limit(1)),
                subject=UUID(int=3),
                owner_id=UUID(int=13),
            )
        )
        conn.execute(
            text("INSERT INTO auth.users VALUES (:id, now())"), {"id": UUID(int=3)}
        )
        conn.execute(
            text("INSERT INTO auth.mfa_factors VALUES (:id, :id, '2026-01-01')"),
            {"id": UUID(int=3)},
        )
        conn.execute(
            text("INSERT INTO auth.sessions VALUES (:sid, :id, NULL, now(), :id)"),
            {"sid": UUID(int=103), "id": UUID(int=3)},
        )
    body = {
        "request_id": str(uuid4()),
        "name": "Cash",
        "kind": "cash",
        "currency": "USD",
        "opening_balance": {"amount": "5", "as_of": "2026-03-01"},
    }
    two.call(3, "POST", "/v1/accounts", 201, json=body)
    two.delete(3)
    two.system.sweep()
    assert left(two, UUID(int=13)) == {"erasures"}


def test_data_goes_first_when_the_bank_is_down(two: Owners) -> None:
    one = two.ids[1]

    def outage(credential: Secret) -> None:
        raise ProviderUnavailable

    works = two.system.bank.disconnect
    two.system.bank.disconnect = outage  # type: ignore[method-assign]
    two.delete()
    two.work()
    assert left(two, one) == UNTIL_REVOKED | {"owners", "erasures"}
    with two.admin.connect() as conn:
        [found] = conn.execute(select(Erasure.erased_at, Erasure.completed_at)).all()
    assert found.erased_at and not found.completed_at
    two.system.bank.disconnect = works  # type: ignore[method-assign]
    two.due()
    two.work()
    assert left(two, one) == {"erasures"}


def test_deletion_ends_even_if_the_bank_never_answers(
    two: Owners, caplog: pytest.LogCaptureFixture
) -> None:
    def outage(credential: Secret) -> None:
        raise ProviderUnavailable

    two.system.bank.disconnect = outage  # type: ignore[method-assign]
    two.delete()
    for _ in range(len(RETRY_DELAYS) + 1):
        two.work()
        two.due()
    assert left(two, two.ids[1]) == {"erasures"}
    # An administrator can still end it at Plaid.
    assert "Item bank:1 may still be open" in caplog.text


def test_a_job_that_runs_is_not_deleted_under_it(two: Owners) -> None:
    """The bank has confirmed, and the worker is about to record the result."""
    revoke = two.system.bank.disconnect

    def disconnect(credential: Secret) -> None:
        revoke(credential)
        with owner_transaction(two.system.worker_engine, two.ids[1]) as conn:
            record_revoked(conn, two.ids[1], two.system.connection)
        two.system.sweep()
        assert "sync_jobs" in left(two, two.ids[1])

    two.system.bank.disconnect = disconnect  # type: ignore[method-assign]
    two.delete()
    two.system.sweep()
    assert two.system.deliver() == [204]
    two.system.sweep()
    assert left(two, two.ids[1]) == {"erasures"}


def test_deletions_do_not_wait_for_the_queue_or_for_each_other(two: Owners) -> None:
    two.system.google.down = True
    two.delete(1)
    two.delete(2)
    assert two.system.sweep() == 503
    for owner in (two.ids[1], two.ids[2]):
        assert left(two, owner) == UNTIL_REVOKED | {"owners", "erasures"}
    two.system.google.down = False


def test_access_ends_even_if_the_data_cannot_be_deleted(two: Owners) -> None:
    two.delete()
    erase = "EXECUTE ON FUNCTION finance_sync.erase_login(uuid)"
    with two.admin.begin() as conn:
        conn.exec_driver_sql(f"REVOKE {erase} FROM finance_worker")
    assert two.system.sweep() == 503
    assert two.system.deliver() == [204]
    assert two.system.bank.fetch_access(two.system.credential).status == "disconnected"
    with two.admin.begin() as conn:
        conn.exec_driver_sql(f"GRANT {erase} TO finance_worker")
    two.system.sweep()
    assert left(two, two.ids[1]) == {"erasures"}


def test_a_deletion_that_fails_midway_starts_again(
    two: Owners, monkeypatch: pytest.MonkeyPatch
) -> None:
    two.delete()

    def data() -> dict[str, list[str]]:
        # The end of the bank's access is planned all the same.
        found = rows_of(two.admin, two.ids[1])
        return {name: r for name, r in found.items() if name not in UNTIL_REVOKED}

    before = data()
    with two.admin.begin() as conn:
        conn.exec_driver_sql("REVOKE DELETE ON accounts FROM finance_worker")
    assert two.system.sweep() == 503
    assert data() == before
    with two.admin.begin() as conn:
        conn.exec_driver_sql("GRANT DELETE ON accounts TO finance_worker")
    two.work()
    assert left(two, two.ids[1]) == {"erasures"}


def test_nobody_is_deleted_without_asking(two: Owners) -> None:
    one, other = two.ids[1], two.ids[2]
    before = rows_of(two.admin, other)
    engine = two.system.worker_engine
    with owner_transaction(engine, other) as conn:
        assert not erase_requested(conn, other)
        for table in (
            AccountRow,
            TransactionRow,
            ProviderConnection,
            ConnectionCredential,
            BankConsent,
            SyncJob,
        ):
            assert conn.execute(sa.delete(table)).rowcount == 0
    for engine_, statement, code in (
        # The worker can neither ask for a deletion nor delete a sign-in without one.
        (engine, sa.insert(Erasure).values(owner_id=other), "42501"),
        (engine, text("SELECT finance_sync.erase_login(:o)"), "P0001"),
        # The API can ask, and not delete, look at the queue or undo a withdrawal.
        (private_engine(), sa.delete(AccountRow), "42501"),
        (private_engine(), sa.delete(Confirmation), "42501"),
        (private_engine(), sa.delete(ConnectionCredential), "42501"),
        (private_engine(), sa.update(Erasure).values(completed_at=None), "42501"),
        (private_engine(), text("SELECT finance_sync.erase_login(:o)"), "42501"),
        (private_engine(), sa.insert(Erasure).values(owner_id=one), "42501"),
    ):
        with (
            pytest.raises(sa.exc.DBAPIError) as error_,
            owner_transaction(engine_, other) as conn,
        ):
            named = isinstance(statement, sa.TextClause)
            conn.execute(statement, {"o": other} if named else {})
        assert state(error_) == code, statement
    # Asking for one owner does not open the others.
    two.delete()
    two.work()
    assert rows_of(two.admin, other) == before


def test_the_api_cannot_undo_a_withdrawal(two: Owners) -> None:
    two.disconnect()
    with owner_transaction(private_engine(), two.ids[1]) as conn:
        undone = conn.execute(
            sa.update(ProviderConnection).values(state="active", withdrawn_at=None)
        )
        assert undone.rowcount == 0
        undone = conn.execute(sa.update(BankConsent).values(withdrawn_at=None))
        assert undone.rowcount == 0


def test_a_restored_backup_is_erased_again(two: Owners) -> None:
    one = two.ids[1]
    two.delete()
    two.work()
    with two.admin.begin() as conn:
        # The backup is older than the request, so it holds the owner and no record.
        conn.execute(sa.delete(Erasure))
        conn.execute(sa.insert(Owner).values(id=one))
        record_balance_for(conn, one)
    with pytest.raises(PermissionError):
        erase_again(two.system.worker_engine, [one])
    assert erase_again(two.admin, [one, uuid4()]) == 1
    two.work()
    assert left(two, one) == {"erasures"}
    assert two.call(2, "GET", "/v1/accounts", 200)
    # With nothing to repeat it asks for nobody.
    assert erase_again(two.admin, [one]) == 0


def test_a_restored_backup_does_not_undo_a_disconnect(
    two: Owners, caplog: pytest.LogCaptureFixture
) -> None:
    connection = two.system.connection
    with two.admin.connect() as conn:
        [saved] = conn.execute(
            select(ConnectionCredential.__table__).where(
                ConnectionCredential.connection_id == connection
            )
        ).all()
    two.disconnect()
    two.work()
    assert f"Consent withdrawn for connection {connection}" in caplog.text
    # The backup is older than the request.
    with two.admin.begin() as conn:
        conn.execute(
            sa.update(ProviderConnection)
            .where(ProviderConnection.id == connection)
            .values(
                state="active",
                withdrawn_at=None,
                revoked_at=None,
                next_attempt_at=sa.func.clock_timestamp(),
            )
        )
        conn.execute(sa.insert(ConnectionCredential).values(**saved._mapping))
    synced = len(two.system.bank.asked)
    with pytest.raises(PermissionError):
        withdraw_again(two.system.worker_engine, [connection])
    assert withdraw_again(two.admin, [connection, uuid4()]) == 1
    two.work()
    ended = two.connection()
    assert (ended["state"], ended["revocation"]) == ("disconnected", "confirmed")
    assert len(two.system.bank.asked) == synced
    assert owned(two.admin, two.ids[1])["connection_credentials"] == 0
    assert two.connection(2)["state"] == "active"


def record_balance_for(conn: sa.Connection, owner: UUID) -> None:
    conn.execute(
        sa.insert(AccountRow).values(
            owner_id=owner,
            id=CHECKING,
            name="Restored",
            kind="checking",
            currency="USD",
            source="manual",
        )
    )
    record_balance(conn, owner, CHECKING, "USD", Decimal(1), date(2026, 3, 1))


def test_rollback_and_upgrade(two: Owners) -> None:
    # These stop the rollback as well, see their own tests.
    with two.admin.begin() as conn:
        conn.execute(sa.delete(CategoryRule))
        conn.execute(sa.delete(OwnCategory))
        conn.execute(sa.delete(NotRecurring))
        conn.execute(sa.delete(BillSchedule))
        conn.execute(sa.delete(PaydayRow))
        conn.execute(sa.delete(NotPayday))
        conn.execute(sa.delete(PlannedPaymentRow))
        conn.execute(sa.delete(SavingsGoal))
        conn.execute(sa.delete(MonthlyPlanRow))
        conn.execute(sa.delete(PickedCard))
        conn.execute(sa.delete(WatchRow))
    two.disconnect()
    before = rows_of(two.admin, two.ids[1])
    with pytest.raises(sa.exc.IntegrityError):
        command.downgrade(CONFIG, "0011")
    assert rows_of(two.admin, two.ids[1]) == before
    two.work()
    command.downgrade(CONFIG, "0011")
    tables = sa.inspect(two.admin).get_table_names()
    assert not {"confirmations", "erasures"} & set(tables)
    with (
        pytest.raises(sa.exc.ProgrammingError, match="permission denied"),
        owner_transaction(two.system.worker_engine, two.ids[1]) as conn,
    ):
        conn.execute(sa.delete(AccountRow))
    # The older worker keeps finding its work, and other owners can sync.
    assert two.ids[2] not in owners_with_work(two.system.worker_engine)
    two.due()
    assert two.ids[2] in owners_with_work(two.system.worker_engine)
    command.upgrade(CONFIG, "head")
    command.check(CONFIG)
    # As ADR 0022 says, both logins are created again.
    with two.admin.begin() as conn:
        conn.exec_driver_sql(LOGINS_AGAIN)
    provision_worker()
    provision_private()
    private_engine().dispose()
    with owner_transaction(private_engine(), two.ids[2]) as conn:
        request_erasure(conn, two.ids[2])
    engine = service_engine(WORKER, os.environ["WORKER_DB_PASSWORD"])
    with owner_transaction(engine, two.ids[2]) as conn:
        assert erase_requested(conn, two.ids[2])
    engine.dispose()
    with two.admin.begin() as conn:
        conn.execute(sa.delete(Erasure))
    # A deletion that did not finish cannot be forgotten.
    with two.admin.begin() as conn:
        conn.execute(sa.insert(Erasure).values(owner_id=two.ids[1]))
    with pytest.raises(sa.exc.IntegrityError):
        command.downgrade(CONFIG, "0011")


def test_the_demo_works_without_this_revision(
    admin: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from database.demo import reader_engine
    from database.provision_demo import provision
    from database.seed import seed

    command.upgrade(CONFIG, "0011")
    seed(admin)
    monkeypatch.setenv("DEMO_DB_PASSWORD", token_hex(16))
    provision()
    with TestClient(app) as client:
        for path in ("accounts", "overview", "transactions", "cash-flow"):
            result = client.get(f"/v1/demo/{path}")
            assert result.status_code == 200, result.text
    reader_engine().dispose()


def test_a_job_added_during_the_deletion_does_not_stop_it(two: Owners) -> None:
    two.delete()
    with owner_transaction(two.system.receiver_engine, two.ids[1]) as conn:
        add_job(conn, two.ids[1], two.system.connection, JobCause.EVENT)
    two.work()
    assert left(two, two.ids[1]) == {"erasures"}
