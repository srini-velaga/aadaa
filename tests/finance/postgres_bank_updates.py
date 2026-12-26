"""Try scripts/check_bank_updates.py against the real services on this computer.

Supabase's own sign-in server, the API, the worker and the receiver are real. Plaid,
Cloud Tasks and Cloud Scheduler are stand-ins. Run by make check-database.
"""

import hashlib
import io
import json
import os
import re
import signal
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import timedelta
from secrets import token_bytes, token_hex
from threading import Event, Lock, Thread
from typing import Any
from uuid import uuid4

import httpx
import jwt
import pytest
import sqlalchemy as sa
import uvicorn
from alembic import command
from alembic.config import Config
from cryptography.hazmat.primitives.asymmetric import ec
from fake_kms import FakeKms
from fastapi.testclient import TestClient
from finance_api import app
from finance_api.linking import Bank, configured_bank
from finance_api.webhooks import create_receiver
from finance_worker.bank import stored_access
from finance_worker.cloud_tasks import CloudTasks
from finance_worker.service import create_worker
from postgres import ISSUER, admin, runtime  # noqa: F401
from postgres_jobs import QUEUE, Google
from postgres_linking import SECRET, WEBHOOK, FakePlaid, Item, account
from postgres_private_environment import (  # noqa: F401
    PUBLISHABLE,
    counts,
    hosted,
    sign_in_server,
)
from postgres_private_environment import SECRET as SUPABASE_SECRET
from providers.plaid import PlaidProvider, WebhookKey
from providers.plaid_http import SANDBOX, HttpTransport
from sqlalchemy import Engine

from database.connection import owner_transaction, service_engine
from database.credentials import KeyRing, TokenKeys, Unreadable
from database.demo import DEMO
from database.invite import give_access
from database.ledger import lock_ledger
from database.models import Erasure, Owner, ProviderConnection
from database.private import private_engine
from database.provision_private import provision_private
from database.provision_worker import RECEIVER, WORKER, provision_worker
from database.refresh import withdraw_consent
from database.seed import SECOND
from scripts import check_bank_updates, check_private, try_devices

LINK_TOKEN = "link-sandbox-new"


@dataclass
class PretendSandbox(FakePlaid):
    """Adds Plaid's Sandbox endpoints, which act as the bank and its customer."""

    saved: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    send: Callable[[str, str, str], None] = lambda item_id, kind, code: None
    link_webhook: str = WEBHOOK

    def answer(self, request: httpx.Request) -> httpx.Response:
        path, body = request.url.path, json.loads(request.content)
        if path == "/link/token/get":
            assert body["link_token"] == LINK_TOKEN
            return self.reply(metadata={"webhook": self.link_webhook})
        if path == "/sandbox/public_token/create":
            return self._sign_in(body)
        item = self.items.get(body.get("access_token", ""))
        if item is None or not path.startswith(("/sandbox/", "/transactions/")):
            return super().answer(request)
        if path == "/sandbox/item/fire_webhook":
            if item.error:
                return self.refuse(item.error)
            assert body["webhook_code"] == "SYNC_UPDATES_AVAILABLE"
            self.send(item.id, "TRANSACTIONS", "SYNC_UPDATES_AVAILABLE")
        elif path == "/sandbox/item/reset_login":
            item.error = "ITEM_LOGIN_REQUIRED"
            self.send(item.id, "ITEM", "ERROR")
        elif path == "/sandbox/transactions/create":
            self._add(item, body["transactions"])
        elif item.error:
            return self.refuse(item.error)
        else:
            rows, start = self.saved[item.id], int(body.get("cursor") or 0)
            return self.reply(
                added=rows[start:],
                modified=[],
                removed=[],
                next_cursor=str(len(rows)),
                has_more=False,
            )
        return self.reply()

    def _sign_in(self, body: dict[str, Any]) -> httpx.Response:
        assert body["options"]["webhook"] == WEBHOOK
        number = next(self.numbers)
        shape = {"account_id": f"chk-{number}", "name": f"Bank {number}", "mask": "1"}
        item = Item(f"item-{number}", body["institution_id"], [account(shape)])
        self.waiting[f"public-sandbox-{number}"] = item
        self.saved[item.id] = []
        if password := body["options"].get("override_password"):
            assert body["options"]["override_username"] == "user_custom"
            assert len(password) < 55_000, "Plaid refuses larger settings"
            [described] = json.loads(password)["override_accounts"]
            self._add(item, described["transactions"])
        return self.reply(public_token=f"public-sandbox-{number}")

    def _add(self, item: Item, transactions: list[dict[str, Any]]) -> None:
        rows = self.saved[item.id]
        for added in transactions:
            rows.append(
                {
                    "transaction_id": f"{item.id}-{len(rows)}",
                    "account_id": item.accounts[0]["account_id"],
                    "amount": added["amount"],
                    "iso_currency_code": "USD",
                    "name": added["description"],
                    "date": added["date_posted"],
                    "pending": False,
                }
            )


@contextmanager
def serving() -> Iterator[str]:
    """The API on a real port, inside this process, so that it can use the stand-in."""
    server = uvicorn.Server(uvicorn.Config(app, port=0, log_level="warning"))
    thread = Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=10)


@dataclass
class Hosting:
    """Everything that would run in Google Cloud and at Plaid."""

    env: check_private.Environment
    plaid: PretendSandbox
    keys: TokenKeys
    # The schedule, and a lock that it holds during each run.
    running: Event
    turn: Lock

    def pause(self) -> None:
        """Turn the schedule off, once a run that has started is finished."""
        with self.turn:
            self.running.clear()

    def sandbox(self) -> check_bank_updates.Sandbox:
        client = httpx.Client(transport=httpx.MockTransport(self.plaid.answer))
        transport = HttpTransport(SANDBOX, "synthetic", SECRET, client, pauses=())
        return check_bank_updates.Sandbox(transport)

    def repair(self, token: str) -> None:
        assert token == "link-sandbox-update"
        [broken] = [item for item in self.plaid.items.values() if item.error]
        broken.error = None


@pytest.fixture
def kms() -> FakeKms:
    """Ask for this to keep the key at Google."""
    return FakeKms()


@pytest.fixture
def hosting(
    hosted: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> Iterator[Hosting]:
    for name in ("WORKER_DB_PASSWORD", "WEBHOOK_DB_PASSWORD"):
        monkeypatch.setenv(name, token_hex(16))
    keys: TokenKeys = KeyRing({"one": token_bytes(32)}, "one")
    if "kms" in request.fixturenames:
        keys = request.getfixturevalue("kms").key()
    plaid = PretendSandbox()
    client = httpx.Client(transport=httpx.MockTransport(plaid.answer))
    provider = PlaidProvider(
        HttpTransport(SANDBOX, "synthetic", SECRET, client, pauses=()), WEBHOOK
    )
    with sign_in_server(monkeypatch, sign_ups=False) as auth:
        command.upgrade(Config("database/alembic.ini"), "head")
        provision_private()
        provision_worker()
        engine = service_engine(WORKER, os.environ["WORKER_DB_PASSWORD"])
        hooks = service_engine(RECEIVER, os.environ["WEBHOOK_DB_PASSWORD"])
        google = Google()
        queue = CloudTasks(
            QUEUE,
            "https://worker.example",
            "invoker@example",
            httpx.Client(transport=httpx.MockTransport(google.answer)),
        )
        worker = TestClient(
            create_worker(engine, queue, stored_access(engine, provider, keys)),
            raise_server_exceptions=False,
        )
        key = ec.generate_private_key(ec.SECP256R1())
        jwk = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(key.public_key()))
        receiver = TestClient(create_receiver(hooks, lambda _: WebhookKey(jwk, None)))

        def send(item_id: str, kind: str, code: str) -> None:
            event = {"webhook_type": kind, "webhook_code": code, "item_id": item_id}
            body = json.dumps(event).encode()
            digest = hashlib.sha256(body).hexdigest()
            claims = {"iat": int(time.time()), "request_body_sha256": digest}
            signed = jwt.encode(claims, key, "ES256", {"kid": "key"})
            answer = receiver.post(
                "/webhooks/plaid", content=body, headers={"Plaid-Verification": signed}
            )
            assert answer.status_code == 204

        plaid.send = send
        running, stop, turn = Event(), Event(), Lock()
        running.set()

        def run_once() -> None:
            worker.post("/tasks/sweep")
            names, google.waiting = google.waiting, []
            for name in names:
                # The headers that CloudTasks asks Google to send.
                worker.post(
                    "/tasks/refresh",
                    content=google.tasks[name],
                    headers={"Content-Type": "application/json"},
                )

        def schedule() -> None:
            while not stop.wait(0.2):
                with turn:
                    if running.is_set():
                        run_once()

        clock = Thread(target=schedule, daemon=True)
        clock.start()
        app.dependency_overrides[configured_bank] = lambda: Bank(provider, keys)
        private_engine.cache_clear()
        try:
            with serving() as url:
                env = check_private.Environment(auth, url, PUBLISHABLE, SUPABASE_SECRET)
                yield Hosting(env, plaid, keys, running, turn)
        finally:
            stop.set()
            clock.join(timeout=30)
            del app.dependency_overrides[configured_bank]
            private_engine().dispose()
            private_engine.cache_clear()
            engine.dispose()
            hooks.dispose()


def run(
    hosting: Hosting,
    admin: Engine,  # noqa: F811
    sandbox: check_bank_updates.Sandbox | None = None,
) -> None:
    check_bank_updates.run(
        hosting.env,
        admin,
        ISSUER,
        sandbox or hosting.sandbox(),
        hosting.keys,
        hosting.repair,
        pause=0.1,
    )


def without_records(engine: Engine) -> dict[str, int]:
    """The number of rows, without what a deletion leaves on purpose."""
    left = {"erasures", "deleted_account_costs"}
    return {k: v for k, v in counts(engine).items() if k not in left}


def test_the_whole_check_passes_and_leaves_nothing(
    hosting: Hosting,
    hosted: Engine,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
) -> None:
    before = without_records(hosted)
    run(hosting, hosted)
    shown = capsys.readouterr().out
    for step in (
        "A real Plaid event brings a new purchase",
        "The owner is asked to reconnect",
        "The repaired bank is updated again",
        "The worker deletes the test user",
        "Plaid has ended the access",
    ):
        assert step in shown
    assert "access-sandbox" not in shown
    assert f"{check_bank_updates.MANY} transactions. The longest update took" in shown
    assert re.search(r"locked the ledger (for about \d|too briefly)", shown)
    assert not hosting.plaid.items
    assert without_records(hosted) == before


def test_a_worker_that_is_off_fails_the_check(
    hosting: Hosting,
    hosted: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    hosting.pause()
    before = without_records(hosted)
    # Someone else is still being deleted. Their record must stay as it is.
    other = uuid4()
    record = sa.select(Erasure.__table__).where(Erasure.owner_id == other)
    with hosted.begin() as conn:
        conn.execute(sa.insert(Owner).values(id=other))
        conn.execute(sa.insert(Erasure).values(owner_id=other, erased_at=sa.func.now()))
        theirs = conn.execute(record).one()
    monkeypatch.setattr(check_bank_updates, "LIMIT", timedelta(seconds=1))
    with pytest.raises(AssertionError, match="The worker saves both banks"):
        run(hosting, hosted)
    assert "the next time it runs" in capsys.readouterr().out
    assert not hosting.plaid.items, "The access at Plaid ends without the worker"

    with hosted.connect() as conn:
        assert conn.execute(record).one() == theirs

    # Once it runs, nothing is left.
    hosting.running.set()
    ends = time.monotonic() + 30
    while time.monotonic() < ends and without_records(hosted) != before:
        time.sleep(0.2)
    assert without_records(hosted) == before
    with hosted.connect() as conn:
        assert not conn.scalars(sa.select(Owner.id)).all()


def test_links_without_an_address_for_updates_fail_the_check(
    hosting: Hosting,
    hosted: Engine,  # noqa: F811
) -> None:
    hosting.plaid.link_webhook = ""
    with pytest.raises(AssertionError, match="where to send updates"):
        run(hosting, hosted)


def test_a_wrong_key_or_a_refused_link_leaves_no_access_behind(
    hosting: Hosting,
    hosted: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    theirs = hosting.keys
    hosting.keys = KeyRing({"one": token_bytes(32)}, "one")
    with pytest.raises(Unreadable):
        run(hosting, hosted)
    hosting.keys = theirs
    # Only the worker can open the token, so it ends the access.
    ends = time.monotonic() + 30
    while time.monotonic() < ends and hosting.plaid.items:
        time.sleep(0.2)
    assert not hosting.plaid.items

    # The API answers before it has exchanged the sign-in.
    consent = check_bank_updates.Trial.api

    def refuse(self: Any, method: str, path: str, *args: Any) -> Any:
        if (method, path) == ("POST", check_bank_updates.CONNECTIONS):
            raise AssertionError("refused")
        return consent(self, method, path, *args)

    monkeypatch.setattr(check_bank_updates.Trial, "api", refuse)
    with pytest.raises(AssertionError, match="refused"):
        run(hosting, hosted)
    assert not hosting.plaid.items and not hosting.plaid.waiting


def lose_the_database(*_: Any) -> None:
    raise sa.exc.OperationalError("synthetic", None, Exception("synthetic"))


def test_the_clean_up_says_when_bank_access_is_still_open(
    hosting: Hosting,
    hosted: Engine,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The worker deletes the sign-in before the banks have answered."""
    owner = uuid4()
    with hosted.begin() as conn:
        conn.execute(sa.insert(Owner).values(id=owner))
        conn.execute(
            sa.insert(ProviderConnection).values(
                owner_id=owner, id=uuid4(), provider="plaid", source_id="synthetic"
            )
        )
    address = check_bank_updates.TEST_USER.format("gone")
    person = check_private.Person(uuid4(), address, owner)
    check_bank_updates.clean_up(hosting.env, hosted, None, person)
    assert f"still ending bank access (owner {owner})" in capsys.readouterr().out


def try_by_hand(
    hosting: Hosting,
    admin: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    banks: int = 1,
) -> None:
    """Asks for codes, signs in with them, links banks and types done."""
    people: list[check_private.Person] = []
    show = try_devices.show_codes

    failures = [httpx.ConnectError("synthetic")]

    def remember(env: check_private.Environment, person: check_private.Person) -> None:
        if failures:
            raise failures.pop()
        show(env, person)
        people.append(person)

    def person_at_the_keyboard(prompt: str) -> str:
        if not people:
            return ""
        person = people[0]
        assert person.owner
        sandbox = hosting.sandbox()
        trial = check_bank_updates.Trial(
            hosting.env,
            admin,
            sandbox,
            hosting.keys,
            person,
            person.owner,
            hosting.repair,
        )
        linked = [trial.link(f"ins_{number}")[0] for number in range(banks)]
        if banks > 1:
            # One that was a mistake must not count as a problem.
            with admin.begin() as conn:
                withdraw_consent(conn, person.owner, linked[0])
        sa.event.listen(admin, "before_cursor_execute", lose_the_database, once=True)
        return " Done "

    monkeypatch.setattr(try_devices, "TYPING", 0)
    monkeypatch.setattr(try_devices, "show_codes", remember)
    try_devices.run(hosting.env, admin, ISSUER, person_at_the_keyboard, pause=0.02)


def test_a_test_user_can_try_banks_by_hand(
    kms: FakeKms,
    hosting: Hosting,
    hosted: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    before = without_records(hosted)
    try_by_hand(hosting, hosted, monkeypatch, banks=2)
    shown = capsys.readouterr().out
    assert re.search(r"Email code: +\S+\n  Authenticator code: \d{6}\n", shown)
    assert "No codes: ConnectError" in shown
    assert "Banks linked: 1" in shown and "access-sandbox" not in shown
    assert kms.requests
    assert not hosting.plaid.items and without_records(hosted) == before


@pytest.mark.parametrize(
    "banks, problem", [(0, "Banks linked: 0"), (1, "key at Google")]
)
def test_trying_banks_by_hand_cleans_up_after_a_failure(
    hosting: Hosting,
    hosted: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    banks: int,
    problem: str,
) -> None:
    """The second one has a key in the settings, like a service that was not updated."""
    before = without_records(hosted)
    with pytest.raises(AssertionError, match=problem):
        try_by_hand(hosting, hosted, monkeypatch, banks)
    ends = time.monotonic() + 30
    while time.monotonic() < ends and without_records(hosted) != before:
        time.sleep(0.2)
    assert not hosting.plaid.items and without_records(hosted) == before


def test_trying_by_hand_is_refused_with_real_banks(
    hosting: Hosting,
    hosted: Engine,  # noqa: F811
) -> None:
    before = without_records(hosted)
    hosting.plaid.link_token = "link-production-synthetic"

    def nobody(prompt: str) -> str:
        raise AssertionError("asked")

    with pytest.raises(AssertionError, match="pretend banks only"):
        try_devices.run(hosting.env, hosted, ISSUER, nobody, pause=0.02)
    ends = time.monotonic() + 30
    while time.monotonic() < ends and without_records(hosted) != before:
        time.sleep(0.2)
    assert without_records(hosted) == before


@pytest.fixture
def signals() -> Iterator[None]:
    """Put back what the check changes for its whole process."""
    before = [(s, signal.getsignal(s)) for s in check_bank_updates.SIGNALS]
    yield
    for number, handler in before:
        signal.signal(number, handler)


class ClosedWindow(io.StringIO):
    """A terminal that is gone. It still notes what it was asked to show."""

    def __init__(self) -> None:
        super().__init__()
        self.lines: list[str] = []

    def write(self, line: str) -> int:
        self.lines.append(line)
        raise OSError("Input/output error")


@pytest.mark.usefixtures("signals")
def test_nothing_stops_the_clean_up_after_a_failure(
    hosting: Hosting,
    hosted: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Plaid goes down, and somebody presses Ctrl-C and closes the window."""
    window = ClosedWindow()
    asked: list[int] = []

    def fail(trial: check_bank_updates.Trial) -> None:
        trial.sandbox.sign_in("ins_1", WEBHOOK)
        monkeypatch.setattr(sys, "stdout", window)
        raise AssertionError("the first failure")

    def outage(request: httpx.Request) -> httpx.Response:
        if request.url.path != "/item/public_token/exchange":
            return hosting.plaid.answer(request)
        with hosted.connect() as conn:
            asked.append(len(conn.scalars(sa.select(Erasure.owner_id)).all()))
        signal.raise_signal(signal.SIGINT)
        signal.raise_signal(signal.SIGHUP)
        return httpx.Response(503, text="<html>")

    monkeypatch.setattr(check_bank_updates, "check_first_sync", fail)
    check_bank_updates.stop_cleanly()
    client = httpx.Client(transport=httpx.MockTransport(outage))
    down = HttpTransport(SANDBOX, "synthetic", SECRET, client, pauses=())
    with pytest.raises(AssertionError, match="the first failure"):
        run(hosting, hosted, check_bank_updates.Sandbox(down))
    assert asked and set(asked) == {1}, "The deletion comes before Plaid"
    assert "Plaid did not answer" in window.lines[-1]
    with pytest.raises(SystemExit):
        signal.raise_signal(signal.SIGTERM)


def test_a_user_without_an_account_is_deleted_at_once(
    hosting: Hosting,
    hosted: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(*_: object) -> None:
        raise AssertionError("no account")

    monkeypatch.setattr(check_bank_updates, "give_access", fail)
    users = sa.text("SELECT count(*) FROM auth.users WHERE email LIKE 'delivered+%'")
    with pytest.raises(AssertionError, match="no account"):
        run(hosting, hosted)
    with hosted.connect() as conn:
        assert conn.scalar(users) == 0

    # The computer went off right after the user was created.
    email = check_bank_updates.TEST_USER.format("0b")
    hosting.env.administer("POST", "users", {"email": email, "email_confirm": True})
    check_bank_updates.delete_leftovers(hosting.env, hosted)
    with hosted.connect() as conn:
        assert conn.scalar(users) == 0
        assert not conn.scalars(sa.select(Erasure.owner_id)).all()


def test_a_user_that_the_worker_has_deleted_is_not_left_over(
    hosting: Hosting,
    hosted: Engine,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
) -> None:
    gone = check_private.Person(uuid4(), check_bank_updates.TEST_USER.format("0c"))
    check_bank_updates.clean_up(hosting.env, hosted, hosting.sandbox(), gone)
    shown = capsys.readouterr().out
    assert "The test user is deleted" in shown and "left over" not in shown


def test_an_interrupted_run_is_cleaned_up_by_the_next_one(
    hosting: Hosting,
    hosted: Engine,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
) -> None:
    hosting.pause()
    subjects = uuid4(), uuid4()
    emails = check_bank_updates.TEST_USER.format("0a"), "person@example.test"
    with hosted.begin() as conn:
        for subject, email in zip(subjects, emails, strict=True):
            conn.execute(
                sa.text("INSERT INTO auth.users (id, email) VALUES (:id, :email)"),
                {"id": subject, "email": email},
            )
        left, real = (give_access(conn, ISSUER, subject) for subject in subjects)
    check_bank_updates.delete_leftovers(hosting.env, hosted)
    assert "Deleting 1 test users" in capsys.readouterr().out
    with hosted.connect() as conn:
        assert conn.scalars(sa.select(Erasure.owner_id)).all() == [left]
        assert real in conn.scalars(sa.select(Owner.id)).all()


@pytest.mark.usefixtures("signals")
def test_closing_the_window_still_cleans_up() -> None:
    check_bank_updates.stop_cleanly()
    cleaned = False
    with pytest.raises(SystemExit):
        try:
            signal.raise_signal(signal.SIGHUP)
        finally:
            signal.raise_signal(signal.SIGINT)
            cleaned = True
    assert cleaned


def test_the_ledger_lock_is_measured(runtime: Engine, admin: Engine) -> None:  # noqa: F811
    with (
        check_bank_updates.LockWatch(admin, DEMO) as lock,
        owner_transaction(runtime, DEMO) as conn,
    ):
        lock_ledger(conn, DEMO)
        time.sleep(1)
    assert lock.complete and 0.5 < lock.longest < 1.5

    with check_bank_updates.LockWatch(admin, DEMO) as other:
        with owner_transaction(runtime, SECOND) as conn:
            lock_ledger(conn, SECOND)
            time.sleep(0.3)
    assert other.complete and other.longest == 0


def test_the_repair_page_waits_for_the_sign_in(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    pages: list[str] = []

    def browse(address: str) -> None:
        def visit() -> None:
            pages.append(httpx.get(address).text)
            httpx.post(f"{address}/done")

        Thread(target=visit, daemon=True).start()

    monkeypatch.setattr("webbrowser.open", browse)
    check_bank_updates.open_link("link-sandbox-update")
    assert 'token: "link-sandbox-update"' in pages[0]
    assert "link-sandbox-update" not in capsys.readouterr().out
