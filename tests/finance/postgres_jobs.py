"""From a signed webhook to a refreshed account. Run by make check-database.

A stand-in plays Google's side of the Cloud Tasks API, and the mock provider plays
the bank. Every service uses the login that it would have when hosted.
"""

import hashlib
import json
import logging
import os
import time
from base64 import b64decode
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from secrets import token_hex
from threading import Barrier, Thread
from typing import Any
from uuid import UUID, uuid4

import httpx
import jwt
import pytest
import sqlalchemy as sa
from alembic import command
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from finance_api import app
from finance_api.webhooks import create_receiver
from finance_worker.cloud_tasks import CloudTasks
from finance_worker.service import create_worker
from financial_core.connections import RETRY_DELAYS, ConnectionState
from financial_core.jobs import TASK_LIMIT, JobCause
from postgres import admin, runtime  # noqa: F401
from postgres_refresh import Branch, health
from postgres_sync import (
    CONFIG,
    assert_nothing_to_delete,
    connect,
    cursor_of,
    ledger,
    stored,
    worker,  # noqa: F401
)
from providers.contracts import (
    Provider,
    ProviderError,
    ProviderUnavailable,
    Secret,
)
from providers.plaid import WebhookKey
from sqlalchemy import Engine, select

from database.connection import owner_transaction, service_engine
from database.demo import DEMO, reader_engine
from database.history import seed_history
from database.jobs import add_job, owners_with_work, plan_tasks
from database.models import (
    AccountRow,
    ImportPreviewRow,
    OutboxTask,
    ProviderConnection,
    SyncJob,
    TransactionRow,
)
from database.provision_demo import provision
from database.provision_worker import RECEIVER, provision_worker
from database.refresh import record_ended, resume_connection, withdraw_consent
from database.seed import SECOND, seed
from database.sync import save_sync

QUEUE = "projects/synthetic/locations/us-east5/queues/refresh"


class Killed(BaseException):
    """The process ends here. The services' own error handling does not see it."""


class Google:
    """Accepts each task name once, and delivers when the test says so."""

    def __init__(self) -> None:
        self.tasks: dict[str, bytes] = {}
        self.waiting: list[str] = []
        self.calls = 0
        self.down = False
        self.before_accepting: Callable[[], None] = lambda: None
        self.after_accepting: Callable[[], None] = lambda: None

    def answer(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "metadata.google.internal":
            return httpx.Response(200, json={"access_token": "synthetic"})
        self.calls += 1
        if self.down:
            return httpx.Response(503)
        self.before_accepting()
        task = json.loads(request.content)["task"]
        if task["name"] in self.tasks:
            return httpx.Response(409)
        self.tasks[task["name"]] = b64decode(task["httpRequest"]["body"])
        self.waiting.append(task["name"])
        self.after_accepting()
        return httpx.Response(200, json={})


@dataclass
class System:
    """The two services, the queue between them and one linked bank."""

    admin: Engine
    receiver_engine: Engine
    worker_engine: Engine
    google: Google
    bank: Branch
    connection: UUID
    credential: Secret
    receiver: TestClient
    worker: TestClient
    key: ec.EllipticCurvePrivateKey
    # Replaces the lookup of the credential.
    access: Callable[[UUID, UUID], tuple[Provider, Secret]]

    def webhook(
        self,
        code: str = "SYNC_UPDATES_AVAILABLE",
        kind: str = "TRANSACTIONS",
        item: str = "bank:1",
        age: int = 0,
        signed: bool = True,
    ) -> int:
        body = json.dumps(
            {"webhook_type": kind, "webhook_code": code, "item_id": item}
        ).encode()
        claims = {
            "iat": int(time.time()) - age,
            "request_body_sha256": hashlib.sha256(body).hexdigest(),
        }
        key = self.key if signed else ec.generate_private_key(ec.SECP256R1())
        token = jwt.encode(claims, key, algorithm="ES256", headers={"kid": "key"})
        status: int = self.receiver.post(
            "/webhooks/plaid", content=body, headers={"Plaid-Verification": token}
        ).status_code
        return status

    def sweep(self) -> int:
        status: int = self.worker.post("/tasks/sweep").status_code
        return status

    def deliver(self) -> list[int]:
        """Hand every waiting task to the worker."""
        names, self.google.waiting = self.google.waiting, []
        return [self.post(self.google.tasks[name]) for name in names]

    def post(self, body: bytes) -> int:
        headers = {"Content-Type": "application/json"}
        status: int = self.worker.post(
            "/tasks/refresh", content=body, headers=headers
        ).status_code
        return status

    def jobs(self) -> list[tuple[str, str, str | None, int]]:
        with self.admin.connect() as conn:
            rows = conn.execute(select(SyncJob.__table__).order_by(SyncJob.created_at))
            return [(r.cause, r.state, r.reason, r.attempt) for r in rows]

    def outbox(self) -> list[tuple[int, bool]]:
        query = select(OutboxTask.number, OutboxTask.dispatched_at.is_not(None))
        with self.admin.connect() as conn:
            rows = conn.execute(query.order_by(OutboxTask.created_at))
            return [(number, sent) for number, sent in rows]

    def later(self) -> None:
        """Act as if every open job's time is up."""
        with self.admin.begin() as conn:
            conn.execute(
                sa.update(SyncJob)
                .where(SyncJob.expected_by.is_not(None))
                .values(expected_by=sa.func.clock_timestamp())
            )

    def plan(self, wait: timedelta) -> None:
        """Move the connection's next attempt."""
        with self.admin.begin() as conn:
            conn.execute(
                sa.update(ProviderConnection)
                .where(ProviderConnection.state == "active")
                .values(next_attempt_at=sa.func.clock_timestamp() + wait)
            )


@pytest.fixture
def system(admin: Engine, runtime: Engine, worker: Engine) -> Iterator[System]:  # noqa: F811
    with running_system(admin, runtime, worker, DEMO) as found:
        yield found


@contextmanager
def running_system(
    admin: Engine,  # noqa: F811
    runtime: Engine,  # noqa: F811
    worker: Engine,  # noqa: F811
    owner: UUID,
) -> Iterator[System]:
    """Start both services for one owner with a linked bank."""
    bank = Branch()
    connection, credential = connect(runtime, bank.scenario, bank, owner)
    with admin.begin() as conn:
        conn.execute(sa.update(ProviderConnection).values(provider="plaid"))
    google = Google()
    receiver_engine = service_engine(RECEIVER, os.environ["WEBHOOK_DB_PASSWORD"])
    key = ec.generate_private_key(ec.SECP256R1())
    jwk = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(key.public_key()))
    queue = CloudTasks(
        QUEUE,
        "https://worker.example",
        "invoker@example",
        httpx.Client(transport=httpx.MockTransport(google.answer)),
    )

    def access(owner_id: UUID, connection_id: UUID) -> tuple[Provider, Secret]:
        return found.access(owner_id, connection_id)

    found = System(
        admin=admin,
        receiver_engine=receiver_engine,
        worker_engine=worker,
        google=google,
        bank=bank,
        connection=connection,
        credential=credential,
        receiver=TestClient(
            create_receiver(receiver_engine, lambda key_id: WebhookKey(jwk, None))
        ),
        worker=TestClient(
            create_worker(worker, queue, access), raise_server_exceptions=False
        ),
        key=key,
        access=lambda owner_id, connection_id: (bank, credential),
    )
    # Only events cause work, until a test plans an attempt.
    found.plan(timedelta(hours=1))
    yield found
    receiver_engine.dispose()


def test_a_webhook_refreshes_its_connection(
    system: System,
    runtime: Engine,  # noqa: F811
) -> None:
    assert system.webhook() == 204
    assert system.jobs() == [("event", "queued", None, 0)]
    assert system.outbox() == [(1, False)]
    assert not ledger(runtime), "The receiver must leave the work to the worker"
    assert system.sweep() == 204
    assert system.outbox() == [(1, True)]
    assert system.deliver() == [204]
    assert system.jobs() == [("event", "succeeded", None, 1)]
    assert ledger(runtime).keys() == {"a"}
    assert system.sweep() == 204
    assert not system.google.waiting


def test_invalid_stale_or_unknown_events_trigger_no_work(system: System) -> None:
    assert system.webhook(signed=False) == 401
    assert system.webhook(age=310) == 401
    # Verified, but for a connection that we do not have or an event we do not use.
    assert system.webhook(item="other") == 204
    assert system.webhook("DEFAULT_UPDATE") == 204
    assert system.sweep() == 204
    assert not system.jobs() and not system.outbox() and not system.google.calls


@pytest.mark.parametrize("accepted", [False, True], ids=["before", "after"])
def test_the_next_sweep_recovers_from_a_dispatcher_crash(
    system: System,
    runtime: Engine,  # noqa: F811
    accepted: bool,
) -> None:
    """The dispatcher dies just before or just after the queue has the task."""
    system.webhook()

    def die() -> None:
        raise Killed

    if accepted:
        system.google.after_accepting = die
    else:
        system.google.before_accepting = die
    assert system.sweep() == 500
    assert system.outbox() == [(1, False)]
    assert len(system.google.tasks) == (1 if accepted else 0)

    system.google.before_accepting = system.google.after_accepting = lambda: None
    assert system.sweep() == 204
    assert system.outbox() == [(1, True)]
    assert len(system.google.tasks) == 1, "The queue must hold one task"
    assert system.deliver() == [204]
    assert system.jobs() == [("event", "succeeded", None, 1)]
    assert ledger(runtime).keys() == {"a"}


def test_a_queue_outage_uses_up_no_tasks(system: System) -> None:
    system.webhook()
    system.google.down = True
    for _ in range(TASK_LIMIT + 2):
        system.later()
        assert system.sweep() == 503
    assert system.outbox() == [(1, False)]
    system.google.down = False
    assert system.sweep() == 204
    # It has just been sent, so it is not late yet.
    assert system.sweep() == 204
    assert system.outbox() == [(1, True)]
    assert system.deliver() == [204]
    assert system.jobs() == [("event", "succeeded", None, 1)]


def test_duplicate_tasks_run_once(system: System) -> None:
    system.webhook()
    system.sweep()
    [body] = system.google.tasks.values()
    assert [system.post(body) for _ in range(3)] == [204] * 3
    assert system.jobs() == [("event", "succeeded", None, 1)]
    assert len(system.bank.asked) == 1


def test_a_duplicate_during_a_run_does_not_start_another(system: System) -> None:
    system.webhook()
    system.sweep()
    [body] = system.google.tasks.values()
    during: list[object] = []

    def again(call: int) -> None:
        if call == 1:
            during.append((system.post(body), system.jobs()))

    system.bank.before = again
    assert system.deliver() == [204]
    assert during == [(204, [("event", "running", None, 1)])]
    assert system.jobs() == [("event", "succeeded", None, 1)]
    assert len(system.bank.asked) == 1


def test_events_share_a_job_until_it_starts(system: System) -> None:
    for _ in range(3):
        assert system.webhook() == 204
    assert system.jobs() == [("event", "queued", None, 0)]
    system.sweep()

    # The run may have read the bank's data already, so this one needs its own job.
    def another(call: int) -> None:
        if call == 1:
            assert system.webhook() == 204

    system.bank.before = another
    system.deliver()
    assert system.jobs() == [
        ("event", "succeeded", None, 1),
        ("event", "queued", None, 0),
    ]


def test_events_at_the_same_time_share_a_job(system: System) -> None:
    start = Barrier(4)
    failures: list[BaseException] = []

    def add() -> None:
        try:
            with owner_transaction(system.receiver_engine, DEMO) as conn:
                start.wait(10)
                add_job(conn, DEMO, system.connection, JobCause.EVENT)
        except BaseException as error:
            failures.append(error)

    threads = [Thread(target=add) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not failures
    assert system.jobs() == [("event", "queued", None, 0)]
    assert system.outbox() == [(1, False)]


def test_a_killed_run_is_tried_again(system: System) -> None:
    system.webhook()
    system.sweep()

    def die(call: int) -> None:
        raise Killed

    system.bank.before = die
    assert system.deliver() == [500]
    assert system.jobs() == [("event", "running", None, 1)]
    # Google repeats the task at once, but the first run could still be alive.
    [first] = system.google.tasks.values()
    assert system.post(first) == 204
    system.sweep()
    assert not system.google.waiting

    system.bank.before = lambda call: None
    system.later()
    system.sweep()
    assert system.outbox() == [(1, True), (2, True)]
    assert system.deliver() == [204]
    assert system.jobs() == [("event", "succeeded", None, 2)]


def test_a_slow_run_cannot_end_a_job_that_another_task_took_over(
    system: System,
) -> None:
    system.webhook()
    system.sweep()

    def overtaken(call: int) -> None:
        if call == 1:
            system.later()
            system.sweep()
            with owner_transaction(system.worker_engine, DEMO) as conn:
                conn.execute(sa.update(SyncJob).values(attempt=2))

    system.bank.before = overtaken
    [name] = system.google.waiting
    assert system.post(system.google.tasks[name]) == 204
    assert system.jobs() == [("event", "running", None, 2)]


def test_a_task_that_never_arrives_is_sent_again(system: System) -> None:
    system.webhook()
    for number in range(1, TASK_LIMIT + 1):
        system.sweep()
        assert system.outbox() == [(n, True) for n in range(1, number + 1)]
        system.google.waiting.clear()
        system.later()
    system.deliver()
    system.sweep()
    assert system.jobs() == [("event", "exhausted", "no_result", 0)]
    # The last one arrives after all. It is too late to count.
    assert [system.post(body) for body in system.google.tasks.values()] == [204] * 3
    assert system.jobs() == [("event", "exhausted", "no_result", 0)]
    assert not system.bank.asked


def test_runs_that_are_always_killed_stop(
    system: System,
    runtime: Engine,  # noqa: F811
) -> None:
    """Each job has its tasks, and each used-up job is one failure of the connection."""

    def die(call: int) -> None:
        raise Killed

    system.bank.before = die
    system.plan(timedelta(0))
    for number in range(1, len(RETRY_DELAYS) + 2):
        for _ in range(TASK_LIMIT):
            assert system.sweep() == 204
            assert system.deliver() == [500]
            system.later()
        assert system.sweep() == 204
        assert not system.google.waiting
        assert system.jobs()[-1] == ("scheduled", "exhausted", "no_result", 3)
        assert health(runtime, system.connection).failures == number
        system.plan(timedelta(0))
    assert health(runtime, system.connection).state == ConnectionState.PAUSED
    assert len(system.bank.asked) == (len(RETRY_DELAYS) + 1) * TASK_LIMIT
    before = system.jobs()
    system.sweep()
    assert system.jobs() == before and not system.google.waiting


def alarms(log: pytest.LogCaptureFixture) -> list[str]:
    """The lines that send an email when hosted. See ADR 0027."""
    return [r.getMessage() for r in log.records if r.levelno >= logging.ERROR]


def test_an_outage_uses_up_its_budget_and_leaves_a_record(
    system: System,
    runtime: Engine,  # noqa: F811
    caplog: pytest.LogCaptureFixture,
) -> None:
    for number in range(1, len(RETRY_DELAYS) + 2):
        # The sweep finds a due connection by itself, without any webhook.
        system.plan(timedelta(0))
        system.bank.fail_next(system.credential, ProviderUnavailable())
        assert system.sweep() == 204
        assert system.deliver() == [204]
        assert health(runtime, system.connection).failures == number
        # The connection waits now, so there is nothing to do.
        system.sweep()
        assert not system.google.waiting
        # Short outages are normal. The fifth failure in a row comes after 17 hours,
        # a day before the first balance is shown as out of date.
        assert len(alarms(caplog)) == max(0, number - 4)
    failed = [("scheduled", "failed", "provider", 1)] * len(RETRY_DELAYS)
    assert system.jobs() == [*failed, ("scheduled", "exhausted", "provider", 1)]
    assert health(runtime, system.connection).state == ConnectionState.PAUSED
    # An event does not start a paused connection again. Only its owner does.
    assert system.webhook() == 204
    system.sweep()
    system.deliver()
    assert system.jobs()[-1] == ("event", "blocked", "paused", 1)


def test_an_alarm_says_what_failed_and_nothing_from_the_bank(
    system: System, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, "finance_worker")
    system.webhook()
    system.sweep()
    system.deliver()
    assert not alarms(caplog)
    with system.admin.begin() as conn:
        conn.execute(sa.update(ProviderConnection).values(failures=4))
    system.plan(timedelta(0))
    system.bank.fail_next(system.credential, ProviderUnavailable())
    system.sweep()
    system.deliver()
    (alarm,) = alarms(caplog)
    assert str(system.connection) in alarm
    assert "failed, provider" in alarm and "5 failures in a row" in alarm
    assert f"last success {time.strftime('%Y-%m-%d', time.gmtime())}" in alarm
    for private in ("100.10", "20.05", "-10.10", "checking", "bank:1", str(DEMO)):
        assert private not in caplog.text, private


def test_the_log_says_why_a_bank_did_not_answer(
    system: System,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caplog.set_level(logging.INFO, "finance_worker")
    system.plan(timedelta(0))

    def not_ready(*args: object) -> None:
        error = ProviderUnavailable()
        error.provider_code = "PRODUCT_NOT_READY"
        raise error

    monkeypatch.setattr(system.bank, "sync_transactions", not_ready)
    system.sweep()
    system.deliver()
    assert not alarms(caplog)
    assert "ProviderUnavailable, PRODUCT_NOT_READY\n" in caplog.text
    # The place tells which request it was.
    assert "in not_ready" in caplog.text


@pytest.mark.parametrize("disconnecting", [False, True])
def test_a_refused_request_raises_the_alarm_at_once(
    system: System,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    disconnecting: bool,
) -> None:
    """Such as wrong keys for Plaid. Waiting for the bank would not help."""
    if disconnecting:
        with system.admin.begin() as conn:
            withdraw_consent(conn, DEMO, system.connection)
    system.plan(timedelta(0))

    def refuse(*args: object) -> None:
        raise ProviderError

    monkeypatch.setattr(system.bank, "fetch_balances", refuse)
    monkeypatch.setattr(system.bank, "disconnect", refuse)
    system.sweep()
    system.deliver()
    (alarm,) = alarms(caplog)
    assert str(system.connection) in alarm
    assert "ProviderError" in alarm and "in refuse" in alarm


def test_a_failed_sync_can_be_run_again_after_every_retry_is_used_up(
    system: System,
    runtime: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Our own bug stops each run after it saved, until it is fixed."""

    def crash_after_saving(*args: Any) -> None:
        assert save_sync(*args)
        raise RuntimeError("synthetic")

    with monkeypatch.context() as broken:
        broken.setattr("finance_worker.sync.save_sync", crash_after_saving)
        for _ in range(len(RETRY_DELAYS) + 1):
            system.plan(timedelta(0))
            system.sweep()
            system.deliver()
    assert health(runtime, system.connection).state == ConnectionState.PAUSED
    # Nothing of the failed runs was kept, so a replay starts where they did.
    assert ledger(runtime) == {}
    assert cursor_of(runtime, system.connection) is None

    # What POST /v1/connections/{id}/resume stores, from two impatient clicks.
    for _ in range(2):
        with owner_transaction(runtime, DEMO) as conn:
            add_job(conn, DEMO, system.connection, JobCause.OWNER)
            assert resume_connection(conn, DEMO, system.connection)
    for _ in range(2):
        system.sweep()
        system.deliver()
    assert system.jobs()[-1] == ("owner", "succeeded", None, 1)
    done = health(runtime, system.connection)
    assert (done.state, done.failures) == (ConnectionState.ACTIVE, 0)
    # Running every task again, in any order, changes nothing.
    after = stored(system.admin)
    assert ledger(runtime).keys() == {"a"}
    for body in reversed(system.google.tasks.values()):
        assert system.post(body) == 204
    assert stored(system.admin) == after


def test_an_expired_sign_in_and_its_repair_elsewhere(
    system: System,
    runtime: Engine,  # noqa: F811
) -> None:
    system.bank.expire_login(system.credential)
    system.webhook("ERROR", "ITEM")
    system.sweep()
    system.deliver()
    assert system.jobs() == [("event", "blocked", "reauth_required", 1)]
    system.webhook()
    system.bank.finish_relink(system.bank.start_link(DEMO, system.credential))
    system.webhook("LOGIN_REPAIRED", "ITEM")
    system.sweep()
    system.deliver()
    assert sorted(system.jobs()[1:])[-1] == ("repaired", "succeeded", None, 1)
    assert health(runtime, system.connection).state == ConnectionState.ACTIVE


def test_a_repair_cannot_reopen_a_connection_that_ended(
    system: System,
    runtime: Engine,  # noqa: F811
) -> None:
    system.bank.disconnect(system.credential)
    system.webhook("USER_PERMISSION_REVOKED", "ITEM")
    system.sweep()
    system.deliver()
    system.webhook("LOGIN_REPAIRED", "ITEM")
    system.sweep()
    system.deliver()
    assert system.jobs() == [
        ("event", "blocked", "disconnected", 1),
        ("repaired", "blocked", "disconnected", 1),
    ]


@pytest.mark.parametrize("where", ["access", "refresh"])
def test_our_own_errors_count_and_stay_out_of_the_log(
    system: System,
    runtime: Engine,  # noqa: F811
    caplog: pytest.LogCaptureFixture,
    where: str,
) -> None:
    def crash(*args: object) -> Any:
        raise RuntimeError("private details")

    if where == "access":
        system.access = crash
    else:
        system.bank.before = crash
    system.webhook()
    system.sweep()
    with caplog.at_level(logging.DEBUG):
        assert system.deliver() == [204]
    assert system.jobs() == [("event", "failed", "error", 1)]
    assert health(runtime, system.connection).failures == 1
    assert "RuntimeError" in caplog.text and "private details" not in caplog.text
    assert "postgres_jobs.py:" in caplog.text and "in crash" in caplog.text


def test_an_error_that_was_not_recorded_still_counts(
    system: System,
    runtime: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def crash(*args: object) -> None:
        raise RuntimeError("synthetic")

    monkeypatch.setattr("finance_worker.refresh.record_success", crash)
    system.plan(timedelta(0))
    for _ in range(3):
        assert system.sweep() == 204
        system.deliver()
    assert system.jobs() == [("scheduled", "failed", "error", 1)]
    assert health(runtime, system.connection).failures == 1


def test_a_job_stays_open_while_its_failure_cannot_be_recorded(
    system: System,
) -> None:
    with system.admin.begin() as conn:
        conn.exec_driver_sql(
            "REVOKE UPDATE (failures) ON provider_connections FROM finance_worker"
        )
    system.plan(timedelta(0))
    for _ in range(3):
        system.sweep()
        assert system.deliver() in ([500], [])
    assert system.jobs() == [("scheduled", "running", None, 1)]
    assert len(system.bank.asked) == 1


def test_a_repair_survives_a_run_that_saw_the_old_sign_in(
    system: System,
    runtime: Engine,  # noqa: F811
) -> None:
    # A slow run was told that the sign-in expired, and has not stored that yet.
    seen = health(runtime, system.connection)
    system.webhook("LOGIN_REPAIRED", "ITEM")
    system.sweep()

    def after_the_slow_run(*args: object) -> tuple[Provider, Secret]:
        with owner_transaction(system.worker_engine, DEMO) as conn:
            state = ConnectionState.REAUTH_REQUIRED
            record_ended(conn, DEMO, system.connection, seen, state)
        return system.bank, system.credential

    system.access = after_the_slow_run
    system.deliver()
    assert system.jobs() == [("repaired", "succeeded", None, 1)]
    assert health(runtime, system.connection).state == ConnectionState.ACTIVE


def test_a_job_without_a_task_gets_one(system: System) -> None:
    # Only a receiver that was taken over could store this.
    with owner_transaction(system.receiver_engine, DEMO) as conn:
        conn.execute(
            sa.insert(SyncJob)
            .values(
                owner_id=DEMO,
                id=UUID(int=1),
                connection_id=system.connection,
                cause="event",
            )
            .inline()
        )
    assert system.sweep() == 204
    assert system.deliver() == [204]
    assert system.jobs() == [("event", "succeeded", None, 1)]
    with (
        pytest.raises(sa.exc.IntegrityError, match="task_number"),
        owner_transaction(system.receiver_engine, DEMO) as conn,
    ):
        conn.execute(
            sa.insert(OutboxTask).values(owner_id=DEMO, job_id=UUID(int=1), number=11)
        )


def test_one_owners_trouble_does_not_hold_up_the_others(
    system: System,
    runtime: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connect(runtime, system.bank.scenario, system.bank, SECOND)
    with system.admin.begin() as conn:
        conn.execute(sa.update(ProviderConnection).values(provider="plaid"))
    system.plan(timedelta(hours=1))
    # Both owners have a connection with this ID, so each gets a job.
    system.webhook()
    assert len(system.jobs()) == 2
    calls = 0

    def plan(conn: sa.Connection, owner_id: UUID) -> Any:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("private details")
        return plan_tasks(conn, owner_id)

    with monkeypatch.context() as patch:
        patch.setattr("finance_worker.jobs.plan_tasks", plan)
        assert system.sweep() == 503
    assert len(system.google.waiting) == 1
    assert system.sweep() == 204
    assert len(system.google.waiting) == 2


def test_a_sweep_deletes_only_expired_files(
    system: System, caplog: pytest.LogCaptureFixture
) -> None:
    """For every owner, also one without a bank."""
    now = datetime.now(UTC)
    kept = set()
    with system.admin.begin() as conn:
        for owner in (DEMO, SECOND):
            query = select(AccountRow.id).where(AccountRow.owner_id == owner)
            for expired, account in enumerate(conn.scalars(query.limit(2)).all()):
                file = uuid4()
                row = {
                    "owner_id": owner,
                    "id": file,
                    "account_id": account,
                    "file_name": "synthetic.csv",
                    "content": b"coffee",
                    "mapping": {},
                    "expires_at": now + timedelta(minutes=-1 if expired else 1),
                }
                conn.execute(sa.insert(ImportPreviewRow).values(row))
                if not expired:
                    kept.add(file)

    def files() -> set[UUID]:
        with system.admin.connect() as conn:
            return set(conn.scalars(select(ImportPreviewRow.id)))

    assert len(kept) == 2 and len(files()) == 4
    # The login itself can neither read a file nor delete one.
    with owner_transaction(system.worker_engine, DEMO) as conn:
        assert not conn.execute(sa.delete(ImportPreviewRow)).rowcount
    with (
        pytest.raises(sa.exc.ProgrammingError, match="permission denied"),
        owner_transaction(system.worker_engine, DEMO) as conn,
    ):
        conn.execute(select(ImportPreviewRow.content))
    assert system.sweep() == 204
    assert files() == kept

    # A failure is reported and holds nothing up.
    with system.admin.begin() as conn:
        conn.execute(sa.text("DROP FUNCTION finance_sync.expire_imports()"))
    system.webhook()
    assert system.sweep() == 503
    assert system.outbox() == [(1, True)]
    assert "Could not delete expired files: ProgrammingError" in caplog.text


def test_owners_cannot_reach_each_others_jobs(
    system: System,
    runtime: Engine,  # noqa: F811
) -> None:
    system.webhook()
    system.sweep()
    [body] = system.google.tasks.values()
    before = system.jobs()
    # The right job under the wrong owner does not exist.
    assert (
        system.post(json.dumps(json.loads(body) | {"owner_id": str(SECOND)}).encode())
        == 204
    )
    assert system.jobs() == before and not system.bank.asked
    for engine in (runtime, system.worker_engine):
        with owner_transaction(engine, SECOND) as conn:
            assert not conn.execute(select(SyncJob.id)).all()
            assert not conn.execute(select(OutboxTask.job_id)).all()
        with engine.connect() as conn:
            assert not conn.execute(select(SyncJob.id)).all()
    with (
        pytest.raises(sa.exc.ProgrammingError, match="row-level security"),
        owner_transaction(system.receiver_engine, SECOND) as conn,
    ):
        add_job(conn, DEMO, system.connection, JobCause.EVENT)


def test_a_dropped_idle_connection_fails_nothing(system: System) -> None:
    assert system.webhook() == 204
    with system.admin.begin() as conn:
        ended = conn.scalars(
            sa.text(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
                " WHERE usename = :login"
            ),
            {"login": RECEIVER},
        ).all()
    assert ended and all(ended)
    assert system.webhook() == 204


def test_the_receiver_can_only_add_jobs(system: System) -> None:
    system.webhook()
    forbidden: list[sa.Executable] = [
        select(AccountRow.id),
        select(TransactionRow.id),
        select(ProviderConnection.id),
        select(SyncJob.id),
        select(OutboxTask.job_id),
        sa.update(SyncJob).values(state="succeeded"),
        sa.delete(SyncJob),
        sa.text("SELECT * FROM finance_sync.owners_with_work()"),
        sa.text("SELECT finance_sync.expire_imports()"),
    ]
    for statement in forbidden:
        with (
            pytest.raises(sa.exc.ProgrammingError, match="permission denied"),
            owner_transaction(system.receiver_engine, DEMO) as conn,
        ):
            conn.execute(statement)


def test_the_worker_cannot_remove_or_rewrite_the_record(system: System) -> None:
    system.webhook()
    forbidden: list[sa.Executable] = [
        sa.update(SyncJob).values(created_at=sa.func.now()),
        sa.update(SyncJob).values(cause="scheduled"),
        sa.text("SELECT * FROM finance_sync.route('plaid', 'bank:1')"),
    ]
    for statement in forbidden:
        with (
            pytest.raises(sa.exc.ProgrammingError, match="permission denied"),
            owner_transaction(system.worker_engine, DEMO) as conn,
        ):
            conn.execute(statement)
    assert_nothing_to_delete(system.worker_engine, OutboxTask, SyncJob)


def test_no_other_login_can_use_the_lookups(
    system: System,
    runtime: Engine,  # noqa: F811
) -> None:
    for call in ("route('plaid', 'bank:1')", "owners_with_work()", "expire_imports()"):
        with (
            pytest.raises(sa.exc.ProgrammingError, match="permission denied"),
            runtime.connect() as conn,
        ):
            conn.execute(sa.text(f"SELECT * FROM finance_sync.{call}"))


def test_only_owners_with_work_are_listed(system: System) -> None:
    assert not owners_with_work(system.worker_engine)
    system.plan(timedelta(0))
    assert owners_with_work(system.worker_engine) == [DEMO]
    system.sweep()
    assert not owners_with_work(system.worker_engine)
    system.later()
    assert owners_with_work(system.worker_engine) == [DEMO]


def test_provisioning_needs_an_administrator_that_sees_every_owner(
    admin: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    command.upgrade(CONFIG, "head")
    password = token_hex(16)
    monkeypatch.setenv("WORKER_DB_PASSWORD", password)
    monkeypatch.setenv("WEBHOOK_DB_PASSWORD", password)
    with pytest.raises(ValueError, match="own password"):
        provision_worker()
    monkeypatch.setenv("WEBHOOK_DB_PASSWORD", token_hex(16))
    with admin.begin() as conn:
        conn.exec_driver_sql(
            f"CREATE ROLE limited LOGIN CREATEROLE PASSWORD '{password}'"
        )
    monkeypatch.setenv("POSTGRES_USER", "limited")
    monkeypatch.setenv("POSTGRES_PASSWORD", password)
    monkeypatch.setenv("WORKER_DB_PASSWORD", token_hex(16))
    with pytest.raises(PermissionError, match="row security"):
        provision_worker()


def test_rollback_and_upgrade(system: System, admin: Engine) -> None:  # noqa: F811
    system.webhook()
    command.downgrade(CONFIG, "0008")
    tables = sa.inspect(admin).get_table_names()
    assert "sync_jobs" not in tables and "job_outbox" not in tables
    command.upgrade(CONFIG, "head")
    command.check(CONFIG)
    assert not system.jobs()


def test_the_demo_works_without_this_revision(
    admin: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    command.upgrade(CONFIG, "0008")
    seed(admin)
    seed_history(admin)
    monkeypatch.setenv("DEMO_DB_PASSWORD", token_hex(16))
    provision()
    with TestClient(app) as client:
        for path in ("accounts", "overview", "transactions", "cash-flow"):
            result = client.get(f"/v1/demo/{path}")
            assert result.status_code == 200, result.text
        assert client.post("/webhooks/plaid").status_code == 404
    reader_engine().dispose()
