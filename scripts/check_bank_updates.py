"""Try the hosted bank updates with pretend banks from Plaid's Sandbox.

Links two banks for a test user, waits for the hosted worker, sends a real Plaid event,
breaks and repairs the sign-in, and has the worker delete everything again. Real
accounts are never read or changed. See docs/bank-updates.md.
"""

import json
import os
import signal
import sys
import time
import webbrowser
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from getpass import getpass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from secrets import token_hex
from threading import Event, Thread
from typing import Any
from uuid import UUID

import httpx
import sqlalchemy as sa
from providers.plaid import Reply
from providers.plaid_http import SANDBOX, HttpTransport, plaid_from_env
from sqlalchemy import Engine, func, select, text

from database.connection import maintenance_url
from database.credentials import (
    KeyUnavailable,
    TokenKeys,
    Unreadable,
    load_credential,
)
from database.invite import give_access, hosted_issuer
from database.kms import KmsKey
from database.models import (
    Erasure,
    ProviderConnection,
    SyncJob,
    TransactionRow,
)
from database.privacy import request_erasure
from scripts.check_private import Environment, Person, check

# Two pretend banks. The second one has a user with as many transactions as Plaid allows
# in a pretend account, all within the 90 days that it returns at least.
BANK, BUSY_BANK = "ins_109508", "ins_109509"
MANY = 240
# No other pretend transaction has this amount.
PURCHASE = Decimal("12.34")
CONNECTIONS = "connections"
# Resend accepts and discards mail for these addresses, so nobody real has one.
TEST_USER = "delivered+aadaa-{}@resend.dev"
# The schedule runs every 5 minutes, and Plaid needs a while for the first history.
LIMIT = timedelta(minutes=30)
HOOK = "/webhooks/plaid"

LINK_PAGE = """<!doctype html><meta charset="utf-8"><title>Repair a pretend bank</title>
<p>Sign in with user_good and pass_good.</p>
<script src="https://cdn.plaid.com/link/v2/stable/link-initialize.js"></script>
<script>
Plaid.create({token: TOKEN, onSuccess: async () => {
  await fetch("/done", {method: "POST"});
  document.body.textContent = "Repaired. You can close this page.";
}}).open();
</script>"""


@dataclass
class Sandbox:
    """Plaid's side: what a bank, or an owner at their bank, would do."""

    transport: HttpTransport
    tokens: list[str] = field(default_factory=list, repr=False)
    # Sign-ins that the API has not taken over yet.
    unused: list[str] = field(default_factory=list, repr=False)

    def ask(self, path: str, **body: object) -> Any:
        reply = self.transport.post(path, body)
        if reply.status >= 500:
            # This may not be JSON.
            raise AssertionError(f"Plaid answered {path}: {reply.status}")
        answer = json.loads(reply.body)
        if reply.status != 200:
            # The code only. A body can hold a token.
            raise AssertionError(f"Plaid answered {path}: {answer.get('error_code')}")
        return answer

    def sign_in(self, bank: str, webhook: str, **options: object) -> str:
        """Finish a sign-in without a browser."""
        made = self.ask(
            "/sandbox/public_token/create",
            institution_id=bank,
            initial_products=["transactions"],
            options={"webhook": webhook, **options},
        )
        self.unused.append(made["public_token"])
        return str(made["public_token"])

    def remove_all(self) -> bool:
        """End every access that Plaid still knows, and say whether it answered."""
        exchanged = [
            self._end("/item/public_token/exchange", public_token=token)
            for token in self.unused
        ]
        for reply in exchanged:
            # Plaid refuses the ones that the API has taken over.
            if reply is not None and reply.status == 200:
                self.tokens.append(json.loads(reply.body)["access_token"])
        removed = [self._end("/item/remove", access_token=t) for t in self.tokens]
        return None not in exchanged + removed

    def _end(self, path: str, **body: object) -> Reply | None:
        with suppress(OSError):
            reply = self.transport.post(path, body)
            return reply if reply.status < 500 else None
        return None

    def send_event(self, token: str) -> None:
        self.ask(
            "/sandbox/item/fire_webhook",
            access_token=token,
            webhook_type="TRANSACTIONS",
            webhook_code="SYNC_UPDATES_AVAILABLE",
        )


def busy_user() -> dict[str, str]:
    today = datetime.now(UTC).date()
    rows = [
        {
            "date_transacted": str(today - timedelta(days=2 + i % 80)),
            "date_posted": str(today - timedelta(days=1 + i % 80)),
            "currency": "USD",
            "amount": round(1 + i / 100, 2),
            "description": f"Shop {i}",
        }
        for i in range(MANY)
    ]
    account = {"type": "depository", "subtype": "checking", "transactions": rows}
    config = json.dumps({"override_accounts": [account]}, separators=(",", ":"))
    return {"override_username": "user_custom", "override_password": config}


class LockWatch:
    """Measure how long one transaction keeps an owner's ledger locked."""

    HOLDER = text("""
        SELECT l.pid || ' ' || l.virtualtransaction FROM pg_locks l,
            (SELECT hashtextextended('finance.ledger/' || :owner, 0) AS key) k
        WHERE l.locktype = 'advisory' AND l.granted AND l.objsubid = 1
            AND l.classid::bigint = (k.key >> 32) & 4294967295
            AND l.objid::bigint = k.key & 4294967295
    """)

    def __init__(self, admin: Engine, owner: UUID) -> None:
        self.admin, self.owner = admin, owner
        self.longest = 0.0
        self.complete = False
        self._stop = Event()
        self._thread = Thread(target=self._run, daemon=True)

    def __enter__(self) -> LockWatch:
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        self._thread.join(timeout=10)

    def _run(self) -> None:
        holder, since = None, 0.0
        # A lost connection ends the measurement, not the check. It then says so.
        with (
            suppress(sa.exc.SQLAlchemyError),
            self.admin.connect().execution_options(
                isolation_level="AUTOCOMMIT"
            ) as conn,
        ):
            while not self._stop.wait(0.01):
                now = time.monotonic()
                found = conn.scalar(self.HOLDER, {"owner": str(self.owner)})
                if found != holder:
                    holder, since = found, now
                elif holder is not None:
                    self.longest = max(self.longest, now - since)
            self.complete = True


@dataclass
class Trial:
    env: Environment
    admin: Engine
    sandbox: Sandbox
    keys: TokenKeys = field(repr=False)
    person: Person
    owner: UUID
    # Lets a person finish Plaid's sign-in for this token.
    repair: Callable[[str], None]
    pause: float = 5

    def api(self, method: str, path: str, status: int, body: object = None) -> Any:
        answer = self.env.private(self.person, method, path, body)
        what = f"{method} /v1/{path.split('/')[0]} answers {status}"
        if answer.status_code != status:
            raise AssertionError(f"{what}, not {answer.status_code}")
        return answer.json()

    def wait(self, what: str, happened: Callable[[], bool]) -> None:
        started = time.monotonic()
        print(f"  Waiting: {what.lower()}", flush=True)
        while not happened():
            if time.monotonic() - started > LIMIT.total_seconds():
                raise AssertionError(f"Not after {LIMIT}: {what}. {self.jobs()}")
            time.sleep(self.pause)
        check(True, f"{what}, after {time.monotonic() - started:.0f} seconds")

    def jobs(self) -> str:
        """What became of each job, for finding out why a step did not happen."""
        query = select(SyncJob.cause, SyncJob.state, SyncJob.reason)
        with self.admin.connect() as conn:
            found = conn.execute(
                query.where(SyncJob.owner_id == self.owner).order_by(SyncJob.created_at)
            ).all()
        listed = [f"{j.cause} {j.state} {j.reason or ''}".strip() for j in found]
        return f"Jobs: {', '.join(listed) or 'none'}"

    def connection(self, connection_id: UUID) -> sa.Row[Any]:
        """Read as the administrator, because a session can end during a long wait."""
        with self.admin.connect() as conn:
            return conn.execute(
                select(
                    ProviderConnection.state,
                    ProviderConnection.last_success_at,
                    func.clock_timestamp().label("now"),
                ).where(ProviderConnection.id == connection_id)
            ).one()

    def updated_since(self, connection_id: UUID, moment: datetime) -> bool:
        last = self.connection(connection_id).last_success_at
        return last is not None and last > moment

    def longest_update(self, connection_id: UUID) -> timedelta | None:
        with self.admin.connect() as conn:
            jobs = conn.execute(
                select(SyncJob.started_at, SyncJob.finished_at).where(
                    SyncJob.connection_id == connection_id,
                    SyncJob.finished_at.is_not(None),
                )
            ).all()
        return max((job.finished_at - job.started_at for job in jobs), default=None)

    def transactions(self, *only: sa.ColumnElement[bool]) -> int:
        with self.admin.connect() as conn:
            query = select(func.count()).select_from(TransactionRow)
            mine = query.where(TransactionRow.owner_id == self.owner, *only)
            return conn.scalar(mine) or 0

    def has_purchase(self) -> bool:
        return self.transactions(func.abs(TransactionRow.amount) == PURCHASE) > 0

    def link(self, bank: str, **options: object) -> tuple[UUID, str]:
        """Return our ID for the connection, and its token at Plaid."""
        terms = self.api("GET", f"{CONNECTIONS}/consent", 200)
        agreed = {"consent_version": terms["version"]}
        started = self.api("POST", f"{CONNECTIONS}/link-token", 201, agreed)
        asked = self.sandbox.ask("/link/token/get", link_token=started["link_token"])
        webhook = str(asked["metadata"]["webhook"])
        check(webhook.endswith(HOOK), "New links tell Plaid where to send updates")
        body = {
            "consent_id": started["consent_id"],
            "public_token": self.sandbox.sign_in(bank, webhook, **options),
            "institution_id": bank,
            "accounts": [{"name": f"Pretend {bank}", "mask": None}],
        }
        connection_id = UUID(self.api("POST", CONNECTIONS, 201, body)["id"])
        with self.admin.connect() as conn:
            token = load_credential(conn, self.keys, self.owner, connection_id)
        self.sandbox.unused.remove(body["public_token"])
        self.sandbox.tokens.append(token)
        return connection_id, token


def check_first_sync(trial: Trial) -> tuple[UUID, str]:
    with LockWatch(trial.admin, trial.owner) as lock:
        first, token = trial.link(BANK)
        busy, _ = trial.link(BUSY_BANK, **busy_user())
        never = datetime.min.replace(tzinfo=UTC)
        trial.wait(
            "The worker saves both banks",
            lambda: (
                trial.updated_since(first, never)
                and trial.updated_since(busy, never)
                and trial.transactions() >= MANY
                # The result is saved a moment before the job is finished.
                and trial.longest_update(busy) is not None
            ),
        )
    ran = trial.longest_update(busy)
    assert ran is not None
    note = f"The longest update took {ran.total_seconds():.1f} seconds"
    if lock.complete:
        # Shorter locks can fall between two looks at the database.
        held = "too briefly to measure"
        if lock.longest >= 0.1:
            held = f"for about {lock.longest:.1f}"
        note += f" and locked the ledger {held}. Write this into ADR 0018."
    else:
        note += ". The connection was lost, so the lock could not be measured."
    print(f"  Note: {trial.transactions()} transactions. {note}")
    return first, token


def check_event(trial: Trial, connection_id: UUID, token: str) -> None:
    sent = trial.connection(connection_id).now
    yesterday = str(datetime.now(UTC).date() - timedelta(days=1))
    purchase = {
        "date_transacted": yesterday,
        "date_posted": yesterday,
        "amount": float(PURCHASE),
        "description": "Synthetic purchase",
    }
    trial.sandbox.ask(
        "/sandbox/transactions/create", access_token=token, transactions=[purchase]
    )
    trial.sandbox.send_event(token)

    def handled() -> bool:
        with trial.admin.connect() as conn:
            job = conn.scalar(
                select(SyncJob.id)
                .where(
                    SyncJob.owner_id == trial.owner,
                    SyncJob.connection_id == connection_id,
                    SyncJob.cause == "event",
                    SyncJob.state == "succeeded",
                    SyncJob.started_at > sent,
                )
                .limit(1)
            )
        return job is not None and trial.has_purchase()

    trial.wait("A real Plaid event brings a new purchase", handled)


def check_repair(trial: Trial, connection_id: UUID, token: str) -> None:
    # Plaid sends its own event about this, and refuses to send another one meanwhile.
    trial.sandbox.ask("/sandbox/item/reset_login", access_token=token)
    trial.wait(
        "A sign-in that ended is noticed",
        lambda: trial.connection(connection_id).state == "reauth_required",
    )
    listed = {c["id"]: c for c in trial.api("GET", CONNECTIONS, 200)}
    asked = listed[str(connection_id)]["action"]
    check(asked == "reconnect", "The owner is asked to reconnect")
    check(trial.has_purchase(), "The saved transactions are still there")
    url = f"{CONNECTIONS}/{connection_id}"
    trial.api("POST", f"{url}/resume", 409)
    check(True, "It cannot go on before the repair")

    trial.repair(trial.api("POST", f"{url}/link-token", 200)["link_token"])
    repaired = trial.connection(connection_id).now
    trial.api("POST", f"{url}/resume", 200)
    trial.wait(
        "The repaired bank is updated again",
        lambda: trial.updated_since(connection_id, repaired),
    )


def check_deletion(trial: Trial) -> None:
    """Have the hosted worker do what it does for a person who leaves."""
    with trial.admin.begin() as conn:
        request_erasure(conn, trial.owner)

    def gone() -> bool:
        with trial.admin.connect() as conn:
            query = select(Erasure.completed_at).where(Erasure.owner_id == trial.owner)
            return conn.scalar(query) is not None

    trial.wait("The worker deletes the test user and their data", gone)
    left = select(func.count()).select_from(text("auth.users"))
    with trial.admin.connect() as conn:
        users = conn.scalar(left.where(text("id = :id")), {"id": trial.person.id})
    check(not users, "Their sign-in is deleted too")
    for token in trial.sandbox.tokens:
        reply = trial.sandbox.transport.post("/item/get", {"access_token": token})
        check(reply.status == 400, "Plaid has ended the access")


def open_link(token: str) -> None:
    """Show Plaid's sign-in on a page that only this computer can open."""
    page = LINK_PAGE.replace("TOKEN", json.dumps(token)).encode()
    done = Event()

    class Page(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(page)

        def do_POST(self) -> None:
            self.send_response(204)
            self.end_headers()
            done.set()

        def log_message(self, format: str, *args: object) -> None:
            pass

    # A browser can keep a connection open without asking for anything.
    server = ThreadingHTTPServer(("127.0.0.1", 0), Page)
    server.timeout = 1
    address = f"http://127.0.0.1:{server.server_port}"
    print(f"\n  YOUR TURN: sign in at {address}")
    print(
        "  User user_good, password pass_good. Any phone number step can be skipped.\n"
    )
    webbrowser.open(address)
    ends = time.monotonic() + LIMIT.total_seconds()
    with server:
        while not done.is_set():
            if time.monotonic() > ends:
                raise AssertionError("Nobody finished the sign-in")
            server.handle_request()
    check(True, "Plaid accepted the new sign-in")


def run(
    env: Environment,
    admin: Engine,
    issuer: str,
    sandbox: Sandbox,
    keys: TokenKeys,
    repair: Callable[[str], None] = open_link,
    pause: float = 5,
) -> None:
    delete_leftovers(env, admin)
    email = TEST_USER.format(token_hex(6))
    user = env.administer("POST", "users", {"email": email, "email_confirm": True})
    person = Person(UUID(user["id"]), email)
    finished = False
    try:
        env.first_sign_in(person)
        with admin.begin() as conn:
            person.owner = give_access(conn, issuer, person.id)
        trial = Trial(env, admin, sandbox, keys, person, person.owner, repair, pause)
        first, token = check_first_sync(trial)
        check_event(trial, first, token)
        check_repair(trial, first, token)
        check_deletion(trial)
        finished = True
    finally:
        if not finished:
            with undisturbed():
                clean_up(env, admin, sandbox, person)


def delete_user(env: Environment, user: UUID) -> None:
    try:
        env.administer("DELETE", f"users/{user}")
    except httpx.HTTPStatusError as error:
        # The worker may have deleted it already.
        if error.response.status_code != 404:
            raise


def delete_leftovers(env: Environment, admin: Engine) -> None:
    """Delete the test users that an interrupted run left."""
    with admin.begin() as conn:
        found = conn.execute(
            text(
                "SELECT u.id, i.owner_id FROM auth.users u LEFT JOIN identities i"
                " ON i.subject = u.id WHERE u.email LIKE :address"
            ),
            {"address": TEST_USER.format("%")},
        ).all()
        for _, owner in found:
            if owner is not None:
                request_erasure(conn, owner)
    for user, owner in found:
        if owner is None:
            delete_user(env, user)
    if found:
        print(f"  Deleting {len(found)} test users of an earlier run.")


def clean_up(
    env: Environment, admin: Engine, sandbox: Sandbox | None, person: Person
) -> None:
    """After a failure, ask for the deletion without waiting for it."""

    def say(line: str) -> None:
        # The window can be closed.
        with suppress(OSError):
            print(line, flush=True)

    say(f"  Cleaning up after {person.email}")
    try:
        with admin.begin() as conn:
            owner = conn.scalar(
                text("SELECT owner_id FROM identities WHERE subject = :id"),
                {"id": person.id},
            )
            if owner is not None:
                request_erasure(conn, owner)
            # The sign-in goes first, and the banks stay until their access has ended.
            open_banks = conn.scalar(
                text("SELECT count(*) FROM provider_connections WHERE owner_id = :id"),
                {"id": person.owner},
            )
        if owner is None:
            delete_user(env, person.id)
            say("  The test user is deleted.")
            if open_banks:
                say(f"✗ The worker is still ending bank access (owner {person.owner}).")
        else:
            say(f"  The worker deletes it the next time it runs (owner {owner}).")
    except (sa.exc.SQLAlchemyError, httpx.HTTPError) as error:
        say(f"✗ {person.email} is left over: {type(error).__name__}")
    # Last, because it can take long in an outage.
    if sandbox is not None and not sandbox.remove_all():
        say("✗ Plaid did not answer, so access to a pretend bank may be left there")


SIGNALS = signal.SIGHUP, signal.SIGINT, signal.SIGTERM


def stop_cleanly() -> None:
    """Delete the test user also when the window is closed or the process is stopped."""

    def stop(*_: object) -> None:
        # Another one must not interrupt the deletion.
        for each in SIGNALS:
            signal.signal(each, signal.SIG_IGN)
        sys.exit("✗ Stopped")

    for each in SIGNALS:
        signal.signal(each, stop)


@contextmanager
def undisturbed() -> Iterator[None]:
    """Finish this even if the window is closed meanwhile."""
    before = [(each, signal.signal(each, signal.SIG_IGN)) for each in SIGNALS]
    try:
        yield
    finally:
        for each, handler in before:
            signal.signal(each, handler)


def main() -> None:
    issuer = hosted_issuer()
    plaid_from_env()  # Refuses anything but complete Sandbox settings here.
    client_id, secret = os.environ["PLAID_CLIENT_ID"], os.environ["PLAID_SECRET"]
    env = Environment(
        issuer,
        os.environ["API_BASE_URL"],
        os.environ["SUPABASE_PUBLISHABLE_KEY"],
        os.environ["SUPABASE_SECRET_KEY"],
    )
    # Opens the test user's tokens. This sign-in ends after an hour and is in no file.
    print("In Cloud Shell, run: gcloud auth print-access-token")
    google = getpass("Paste what it printed: ").strip()
    keys = KmsKey(os.environ["BANK_TOKEN_KMS_KEY"], sign_in=lambda _: google)
    admin = sa.create_engine(maintenance_url(), hide_parameters=True)
    stop_cleanly()
    run(env, admin, issuer, Sandbox(HttpTransport(SANDBOX, client_id, secret)), keys)
    print("Everything worked, and nothing is left over.")


if __name__ == "__main__":
    try:
        main()
    except (AssertionError, ValueError) as failed:
        sys.exit(f"✗ {failed}")
    except Unreadable:
        sys.exit("✗ BANK_TOKEN_KMS_KEY is not the key that the hosted API uses")
    except KeyUnavailable as error:
        sys.exit(f"✗ The key could not be used: {error}. For 401, sign in again")
    except sa.exc.SQLAlchemyError as error:
        sys.exit(f"✗ The database could not be used: {type(error).__name__}")
    except httpx.HTTPStatusError as error:
        # The address and status only. A body can hold a code or a token.
        sys.exit(f"✗ {error.request.url.path} answered {error.response.status_code}")
    except (httpx.TransportError, OSError) as error:
        sys.exit(f"✗ A service could not be reached: {type(error).__name__}")
