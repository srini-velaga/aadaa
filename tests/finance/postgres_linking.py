"""Linking and repairing a bank through the API, with a stand-in for Plaid's side.

Requests pass through the real adapter and HTTP client. Run by make check-database.
"""

import json
import logging
import os
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import timedelta
from importlib import import_module
from itertools import count
from os import dup
from secrets import token_bytes, token_hex
from socket import SHUT_RDWR, socket
from threading import Thread, Timer
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
import sqlalchemy as sa
from alembic import command
from fake_kms import KEY, FakeKms
from fastapi.testclient import TestClient
from finance_api import app
from finance_api.linking import PROVIDER, Bank, configured_bank
from finance_worker.bank import stored_access
from finance_worker.cloud_tasks import CloudTasks
from finance_worker.service import create_worker
from financial_core.connections import RETRY_DELAYS, UNUSED_SIGN_INS
from postgres import admin  # noqa: F401
from postgres_jobs import QUEUE, Google
from postgres_overview import owners  # noqa: F401
from postgres_sync import CONFIG
from providers.plaid import PlaidProvider
from providers.plaid_http import SANDBOX, HttpTransport
from sqlalchemy import Engine, select, text

from database.connection import owner_transaction, service_engine
from database.credentials import KeyRing, TokenKeys, store_credential
from database.ledger import lock_ledger
from database.models import (
    AccountRow,
    BankConsent,
    Base,
    ConnectionCredential,
    OutboxTask,
    Owner,
    ProviderAccountRow,
    ProviderConnection,
    SyncJob,
    TransactionRow,
)
from database.privacy import request_erasure
from database.private import private_engine
from database.provision_worker import WORKER, provision_worker
from database.refresh import withdraw_consent

linking = import_module("finance_api.linking")
CONNECTIONS = "/v1/connections"
HOLDINGS = "/investments/holdings/get"
SECRET = "synthetic-plaid-secret"
WEBHOOK = "https://hooks.example/webhooks/plaid"
CHECKING = {"account_id": "chk", "name": "Everyday Checking", "mask": "0001"}
CARD = {
    "account_id": "card",
    "name": "Rewards Card",
    "mask": "0003",
    "type": "credit",
    "subtype": "credit card",
}
BROKERAGE = {
    "account_id": "ira",
    "name": "Synthetic IRA",
    "mask": "0007",
    "type": "investment",
    "subtype": "ira",
}
SECURITIES = [
    {
        "security_id": id,
        "name": name,
        "ticker_symbol": ticker,
        "type": kind,
        "iso_currency_code": "USD",
    }
    for id, name, ticker, kind in (
        ("fund", "Synthetic Index Fund", "SYNX", "etf"),
        ("usd", "US Dollar", None, "cash"),
    )
]
WALLET = {"account_id": "wallet", "name": "Wallet", "mask": None, "type": "other"}


def account(shape: dict[str, Any]) -> dict[str, Any]:
    balances = {"current": 10.5, "available": None, "iso_currency_code": "USD"}
    return {"type": "depository", "subtype": "checking", "balances": balances} | shape


def purchase(**changes: Any) -> dict[str, Any]:
    return {
        "transaction_id": "purchase",
        "account_id": "chk",
        "amount": 12.34,
        "iso_currency_code": "USD",
        "name": "Corner Grocery",
        "date": "2026-12-19",
        "pending": False,
    } | changes


@dataclass
class Item:
    id: str
    institution: str
    accounts: list[dict[str, Any]]
    error: str | None = None
    consented: set[str] = field(default_factory=lambda: {"transactions"})
    products: set[str] = field(default_factory=lambda: {"transactions"})
    holdings: list[dict[str, Any]] = field(default_factory=list)
    # When the bank's permission runs out, if it does.
    expires: str | None = None


@dataclass
class FakePlaid:
    """Answers over HTTP with the shapes at https://plaid.com/docs/api/."""

    items: dict[str, Item] = field(default_factory=dict)
    # Sign-ins that the owner finished and nobody has exchanged yet.
    waiting: dict[str, Item] = field(default_factory=dict)
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    # Whether a public token can be exchanged again, for the same Item.
    reusable: bool = False
    # Every transaction there is.
    history: list[dict[str, Any]] = field(default_factory=lambda: [purchase()])
    link_token: str = "link-sandbox-new"
    # What the next sync with a cursor finds.
    added: list[dict[str, Any]] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    # When the banks last told Plaid something.
    updated: str = "2026-12-20T12:00:00Z"
    # Endpoints that are down.
    down: set[str] = field(default_factory=set)
    before: Callable[[str], None] = lambda path: None
    numbers: Iterator[int] = field(default_factory=lambda: count(1))

    def sign_in(
        self, *shapes: dict[str, Any], institution: str = "ins_000001"
    ) -> dict[str, Any]:
        """Act as an owner finishing Link. Return what its callback hands the page."""
        number = next(self.numbers)
        item = Item(f"item-{number}", institution, [account(s) for s in shapes])
        self.waiting[f"public-sandbox-{number}"] = item
        return {
            "public_token": f"public-sandbox-{number}",
            "institution_id": institution,
            "accounts": [{"name": s["name"], "mask": s["mask"]} for s in shapes],
        }

    def item(self) -> Item:
        [item] = self.items.values()
        return item

    def paths(self) -> list[str]:
        return [path for path, _ in self.calls]

    def answer(self, request: httpx.Request) -> httpx.Response:
        assert request.url.host == "sandbox.plaid.com"
        assert request.headers["PLAID-SECRET"] == SECRET
        path, body = request.url.path, json.loads(request.content)
        self.calls.append((path, body))
        self.before(path)
        if path in self.down:
            return httpx.Response(503)
        if path == "/item/public_token/exchange":
            item = self.waiting.get(body["public_token"])
            if item is None:
                return self.refuse("INVALID_PUBLIC_TOKEN")
            if not self.reusable:
                del self.waiting[body["public_token"]]
            token = f"access-sandbox-{item.id}"
            self.items[token] = item
            return self.reply(access_token=token, item_id=item.id)
        if path == "/link/token/create" and "access_token" not in body:
            return self.reply(link_token=self.link_token)
        item = self.items.get(body["access_token"])
        if item is None:
            return self.refuse("ITEM_NOT_FOUND")
        if path == "/link/token/create":
            return self.reply(link_token="link-sandbox-update")
        if path == "/item/remove":
            del self.items[body["access_token"]]
            return self.reply()
        if path == "/item/get":
            error = item.error and {"error_code": item.error, "error_type": "ITEM"}
            updated = {"last_successful_update": self.updated}
            return self.reply(
                item={
                    "item_id": item.id,
                    "institution_id": item.institution,
                    "institution_name": "Synthetic Harbor Bank",
                    "products": sorted(item.products),
                    "consent_expiration_time": item.expires,
                    "error": error,
                },
                status=dict.fromkeys(item.products, updated),
            )
        if item.error:
            return self.refuse(item.error)
        if path == "/accounts/get":
            return self.reply(accounts=item.accounts)
        if path == HOLDINGS:
            if "investments" not in item.consented:
                return self.refuse("ADDITIONAL_CONSENT_REQUIRED")
            item.products.add("investments")
            return self.reply(
                accounts=[a for a in item.accounts if a["type"] == "investment"],
                holdings=item.holdings,
                securities=SECURITIES,
            )
        assert path == "/transactions/sync"
        added, removed = self.history, []
        if body.get("cursor"):
            added, removed = self.added, self.removed
            self.added, self.removed = [], []
        return self.reply(
            added=added,
            modified=[],
            removed=[{"transaction_id": id_} for id_ in removed],
            next_cursor="cursor-1",
            has_more=False,
        )

    def reply(self, **payload: object) -> httpx.Response:
        return httpx.Response(200, json=payload | {"request_id": "synthetic"})

    def refuse(self, code: str) -> httpx.Response:
        return httpx.Response(400, json={"error_code": code, "error_type": "ITEM"})


def holding(security: str, quantity: float, price: float) -> dict[str, Any]:
    return {
        "account_id": "ira",
        "security_id": security,
        "quantity": quantity,
        "institution_price": price,
        "institution_price_as_of": "2026-12-19",
        "institution_value": quantity * price,
        "iso_currency_code": "USD",
    }


type Send = Callable[..., Any]


@pytest.fixture
def kms() -> FakeKms:
    """Ask for this to keep the key at Google, for the API and for the worker."""
    return FakeKms()


@pytest.fixture
def keys(request: pytest.FixtureRequest) -> TokenKeys:
    if "kms" in request.fixturenames:
        fake: FakeKms = request.getfixturevalue("kms")
        return fake.key()
    return KeyRing({"one": token_bytes(32)}, "one")


@pytest.fixture
def plaid() -> FakePlaid:
    return FakePlaid()


@pytest.fixture
def bank(plaid: FakePlaid, keys: TokenKeys) -> Iterator[Bank]:
    client = httpx.Client(transport=httpx.MockTransport(plaid.answer))
    transport = HttpTransport(SANDBOX, "synthetic-client", SECRET, client, pauses=(0,))
    bank = Bank(PlaidProvider(transport, WEBHOOK), keys)
    app.dependency_overrides[configured_bank] = lambda: bank
    yield bank
    del app.dependency_overrides[configured_bank]


@pytest.fixture
def send(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    bank: Bank,
    token: Callable[..., str],
) -> Send:
    with admin.begin() as conn:
        # As if nobody had typed them in, or the owner would be asked about each one.
        conn.execute(sa.update(AccountRow).values(source="synthetic"))
    client = TestClient(app, raise_server_exceptions=False)

    def request(
        user: int, method: str, path: str, status: int, body: object = None
    ) -> Any:
        headers = {"Authorization": "Bearer " + token(user)}
        result = client.request(method, path, headers=headers, json=body)
        # Never show an answer that may hold a token. The Sandbox check uses this too.
        shown = result.text if result.status_code >= 400 else "(answer not shown)"
        assert result.status_code == status, shown
        assert "no-store" in result.headers["cache-control"]
        leaked = "access-sandbox" in result.text
        assert not leaked
        return result.json() if result.content else None

    return request


def agree(send: Send, user: int = 1) -> str:
    """Agree to the terms that the API states, and return the consent's ID."""
    terms = send(user, "GET", f"{CONNECTIONS}/consent", 200)
    body = {"consent_version": terms["version"]}
    started = send(user, "POST", f"{CONNECTIONS}/link-token", 201, body)
    assert started["link_token"] == "link-sandbox-new"
    return str(started["consent_id"])


def link(
    send: Send,
    plaid: FakePlaid,
    *shapes: dict[str, Any],
    user: int = 1,
    institution: str = "ins_000001",
) -> Any:
    body = plaid.sign_in(*shapes or (CHECKING, CARD), institution=institution) | {
        "consent_id": agree(send, user)
    }
    return send(user, "POST", CONNECTIONS, 201, body)


def ask_to_share(
    send: Send, connection: str, token: str | None = "link-sandbox-update"
) -> str:
    """Agree to share investments, and return the consent's ID."""
    terms = send(1, "GET", f"{CONNECTIONS}/consent/investments", 200)
    assert terms["scopes"] == ["investments"]
    url = f"{CONNECTIONS}/{connection}/investments/link-token"
    started = send(1, "POST", url, 201, {"consent_version": terms["version"]})
    assert token is None or started["link_token"] == token
    return str(started["consent_id"])


def rows(engine: Engine, model: type[Base]) -> list[Any]:
    with engine.connect() as conn:
        return list(conn.execute(select(model.__table__)))


def wait_for_locks(engine: Engine, count: int) -> None:
    """Wait until this many requests stand in line for a lock."""
    waiting = text("SELECT count(*) FROM pg_locks WHERE NOT granted")
    for _ in range(100):
        with engine.connect() as conn:
            if conn.scalar(waiting) == count:
                return
        time.sleep(0.05)
    pytest.fail("Nothing waits for the lock")


def shut(descriptor: int) -> None:
    """Break a connection to the database from this side."""
    with socket(fileno=dup(descriptor)) as broken:
        broken.shutdown(SHUT_RDWR)


def set_state(engine: Engine, state: str) -> None:
    due = sa.func.clock_timestamp() if state == "active" else None
    with engine.begin() as conn:
        conn.execute(
            sa.update(ProviderConnection).values(state=state, next_attempt_at=due)
        )


def test_a_finished_sign_in_queues_the_first_sync(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    send: Send,
    plaid: FakePlaid,
) -> None:
    before = {row.id for row in rows(admin, AccountRow)}
    connection = link(send, plaid, CHECKING, CARD, WALLET)
    assert connection["institution_name"] == "Synthetic Harbor Bank"
    assert (connection["state"], connection["action"]) == ("active", None)
    assert len(connection["accounts"]) == 2

    # The history length and the address for events are fixed at the first sign-in.
    _, asked = plaid.calls[0]
    assert (asked["products"], asked["webhook"]) == (["transactions"], WEBHOOK)

    [job] = rows(admin, SyncJob)
    assert (str(job.connection_id), job.cause, job.state) == (
        connection["id"],
        "owner",
        "queued",
    )
    [task] = rows(admin, OutboxTask)
    assert (task.job_id, task.number, task.dispatched_at) == (job.id, 1, None)

    added = [row for row in rows(admin, AccountRow) if row.id not in before]
    assert {
        (r.owner_id, r.name, r.kind, r.source, r.institution_name) for r in added
    } == {
        (owners[1], name, kind, PROVIDER, "Synthetic Harbor Bank")
        for name, kind in (
            ("Everyday Checking", "checking"),
            ("Rewards Card", "credit_card"),
        )
    }
    # An account that could be a debt or an asset is known, but never counted.
    [unsupported] = [r for r in rows(admin, ProviderAccountRow) if not r.account_id]
    assert unsupported.source_id == "wallet"

    [consent] = rows(admin, BankConsent)
    assert (consent.owner_id, str(consent.connection_id)) == (
        owners[1],
        connection["id"],
    )
    assert consent.scopes == ["accounts", "balances", "transactions"]
    assert consent.granted_at is not None and consent.version


def test_nothing_is_exchanged_without_the_owners_own_consent(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
) -> None:
    send(1, "POST", f"{CONNECTIONS}/link-token", 422, {"consent_version": "other"})
    send(1, "POST", f"{CONNECTIONS}/link-token", 422, {})
    assert not plaid.calls and not rows(admin, BankConsent)
    theirs = agree(send, 2)
    for consent in (theirs, str(uuid4())):
        body = plaid.sign_in(CHECKING) | {"consent_id": consent}
        send(1, "POST", CONNECTIONS, 404, body)
    assert "/item/public_token/exchange" not in plaid.paths()
    assert not rows(admin, ProviderConnection)


def test_a_repeated_or_overlapping_request_links_once(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
) -> None:
    body = plaid.sign_in(CHECKING) | {"consent_id": agree(send)}

    def overlap(path: str) -> None:
        if path == "/item/public_token/exchange":
            plaid.before = lambda path: None
            # It neither exchanges the token nor waits for the first request.
            refused = send(1, "POST", CONNECTIONS, 409, body)
            assert (refused["connection_id"], refused["start_again"]) == (None, False)
            # Nothing is locked meanwhile, for this owner or another.
            with private_engine().connect():
                assert private_engine().pool.checkedout() == 1  # type: ignore[attr-defined]

    plaid.before = overlap
    first = send(1, "POST", CONNECTIONS, 201, body)
    assert first == send(1, "POST", CONNECTIONS, 201, body)
    assert plaid.paths().count("/item/public_token/exchange") == 1
    assert len(rows(admin, ProviderConnection)) == len(rows(admin, SyncJob)) == 1


def test_a_link_that_was_cut_off_needs_a_new_sign_in(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
) -> None:
    body = plaid.sign_in(CHECKING) | {"consent_id": agree(send)}

    def claimed(minutes: int) -> None:
        since = sa.func.clock_timestamp() - timedelta(minutes=minutes)
        with admin.begin() as conn:
            conn.execute(sa.update(BankConsent).values(claimed_at=since))

    claimed(1)
    assert not send(1, "POST", CONNECTIONS, 409, body)["start_again"]
    claimed(10)
    # Plaid may have finished it, so it counts and can't be tried again.
    assert send(1, "POST", CONNECTIONS, 409, body)["start_again"]
    assert exchanges(plaid) == 0
    send(1, "POST", CONNECTIONS, 201, body | {"consent_id": agree(send)})


def test_two_sign_ins_at_one_bank_that_finish_together_still_warn(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
) -> None:
    one, two = (plaid.sign_in(CHECKING) | {"consent_id": agree(send)} for _ in range(2))
    finished: list[Any] = []

    def overlap(path: str) -> None:
        if path == "/accounts/get":
            plaid.before = lambda path: None
            finished.append(send(1, "POST", CONNECTIONS, 201, two))

    plaid.before = overlap
    warning = send(1, "POST", CONNECTIONS, 409, one)
    assert warning["connection_id"] == finished[0]["id"]
    assert len(rows(admin, ProviderConnection)) == len(plaid.items) == 1


def test_two_sign_ins_that_save_at_the_same_time_still_warn(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
    owners: dict[int, UUID],  # noqa: F811
    token: Callable[..., str],
) -> None:
    bodies = [plaid.sign_in(CHECKING) | {"consent_id": agree(send)} for _ in range(2)]
    headers = {"Authorization": "Bearer " + token()}
    client = TestClient(app)

    def finish(body: dict[str, Any]) -> Any:
        return client.post(CONNECTIONS, headers=headers, json=body)

    with ThreadPoolExecutor() as pool:
        with admin.begin() as saving:
            lock_ledger(saving, owners[1])
            both = [pool.submit(finish, body) for body in bodies]
            wait_for_locks(admin, 2)
        answers = sorted((f.result() for f in both), key=lambda r: r.status_code)
    linked, warned = answers
    assert (linked.status_code, warned.status_code) == (201, 409)
    assert warned.json()["connection_id"] == linked.json()["id"]
    assert warned.json()["start_again"]
    assert len(rows(admin, ProviderConnection)) == len(plaid.items) == 1


def test_terms_that_changed_must_be_agreed_to_again(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
) -> None:
    body = plaid.sign_in(CHECKING) | {"consent_id": agree(send)}
    with admin.begin() as conn:
        conn.execute(sa.update(BankConsent).values(version="2020-01-01"))
    send(1, "POST", CONNECTIONS, 422, body)
    assert "/item/public_token/exchange" not in plaid.paths()


def test_linking_the_same_bank_again_warns_first(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
) -> None:
    first = link(send, plaid)
    exchanged = plaid.paths().count("/item/public_token/exchange")
    again = plaid.sign_in(CHECKING) | {"consent_id": agree(send)}
    warning = send(1, "POST", CONNECTIONS, 409, again)
    assert warning["connection_id"] == first["id"]
    assert "Synthetic Harbor Bank" in warning["detail"]
    assert plaid.paths().count("/item/public_token/exchange") == exchanged
    assert len(rows(admin, ProviderConnection)) == 1

    # Another login, bank or owner is not a duplicate. Four banks are over the limit.
    with admin.begin() as conn:
        conn.execute(sa.update(Owner).values(extra_bank_links=1))
    link(send, plaid, CHECKING, user=2)
    link(send, plaid, CHECKING | {"mask": "0009"})
    other_bank = plaid.sign_in(CHECKING, institution="ins_000002")
    send(1, "POST", CONNECTIONS, 201, other_bank | {"consent_id": agree(send)})

    # The owner may still go ahead with the same sign-in.
    assert warning["start_again"] is False
    second = send(1, "POST", CONNECTIONS, 201, again | {"link_duplicate": True})
    assert second["id"] != first["id"]


def test_a_missing_name_or_mask_still_warns(send: Send, plaid: FakePlaid) -> None:
    first = link(send, plaid, CHECKING)
    for unknown in ({"mask": None}, {"name": None}, {"name": None, "mask": None}):
        body = plaid.sign_in(CHECKING | unknown) | {"consent_id": agree(send)}
        assert send(1, "POST", CONNECTIONS, 409, body)["connection_id"] == first["id"]


def test_a_duplicate_that_the_page_did_not_report_is_removed(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
) -> None:
    first = link(send, plaid)
    before = dict(plaid.items)
    body = plaid.sign_in(CHECKING) | {"consent_id": agree(send)}
    wrong = {"accounts": [{"name": "Something else", "mask": "9999"}]}
    warning = send(1, "POST", CONNECTIONS, 409, body | wrong)
    # The sign-in is used up, so the page has to start a new one.
    assert (warning["connection_id"], warning["start_again"]) == (first["id"], True)
    assert plaid.items == before, "The new Item must not stay at Plaid"
    assert len(rows(admin, ConnectionCredential)) == 1


# What a page can report in place of the account that Plaid knows.
WRONG = {"accounts": [{"name": "Something else", "mask": "9999"}]}


def exchanges(plaid: FakePlaid) -> int:
    return plaid.paths().count("/item/public_token/exchange")


def test_sign_ins_that_lead_to_no_link_are_limited(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
) -> None:
    link(send, plaid)
    # Agreed to before the limit is reached, to be used after it.
    consents = [agree(send) for _ in range(UNUSED_SIGN_INS + 1)]
    bodies = [plaid.sign_in(CHECKING) | WRONG | {"consent_id": c} for c in consents]
    for body in bodies[:-1]:
        assert send(1, "POST", CONNECTIONS, 409, body)["connection_id"]
        # A second try does not reach Plaid.
        again = plaid.sign_in(CHECKING) | WRONG | {"consent_id": body["consent_id"]}
        assert send(1, "POST", CONNECTIONS, 409, again)["start_again"]
    assert exchanges(plaid) == 1 + UNUSED_SIGN_INS

    refused = send(1, "POST", CONNECTIONS, 409, bodies[-1])
    assert not refused["limit_reached"] and "Too many" in refused["detail"]
    terms = {"consent_version": linking.TERMS.version}
    refused = send(1, "POST", f"{CONNECTIONS}/link-token", 409, terms)
    assert not refused["limit_reached"] and "Too many" in refused["detail"]
    assert exchanges(plaid) == 1 + UNUSED_SIGN_INS
    # Someone else is not affected, and one more link allows one more sign-in.
    agree(send, 2)
    with admin.begin() as conn:
        conn.execute(sa.update(Owner).values(extra_bank_links=1))
    agree(send)


def test_a_finished_sign_in_that_cannot_be_read_is_counted(
    send: Send,
    plaid: FakePlaid,
) -> None:
    consents = [agree(send) for _ in range(UNUSED_SIGN_INS + 1)]
    bodies = [plaid.sign_in(CHECKING) | {"consent_id": c} for c in consents]
    plaid.down = {"/item/get"}
    for body in bodies[:-1]:
        assert "later" in send(1, "POST", CONNECTIONS, 409, body)["detail"]
        again = plaid.sign_in(CHECKING) | {"consent_id": body["consent_id"]}
        assert send(1, "POST", CONNECTIONS, 409, again)["start_again"]
    assert "Too many" in send(1, "POST", CONNECTIONS, 409, bodies[-1])["detail"]
    assert exchanges(plaid) == UNUSED_SIGN_INS and not plaid.items


def test_a_sign_in_that_plaid_did_not_finish_is_not_counted(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
) -> None:
    body = plaid.sign_in(CHECKING) | {"consent_id": agree(send)}
    plaid.down = {"/item/public_token/exchange"}
    for _ in range(UNUSED_SIGN_INS + 1):
        send(1, "POST", CONNECTIONS, 503, body)
    plaid.down = set()
    send(1, "POST", CONNECTIONS, 201, body)


def test_a_sign_in_counts_while_it_is_at_work_and_after_signing_out(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
) -> None:
    link(send, plaid)
    body = plaid.sign_in(CHECKING) | WRONG | {"consent_id": agree(send)}
    others = [agree(send) for _ in range(UNUSED_SIGN_INS - 1)]
    with admin.begin() as conn:
        now = sa.func.clock_timestamp()
        one = sa.update(BankConsent).values(claimed_at=now)
        conn.execute(one.where(BankConsent.id.in_(others)))
    late = plaid.sign_in(CHECKING) | WRONG | {"consent_id": agree(send)}

    def overlap(path: str) -> None:
        if path == "/accounts/get":
            plaid.before = lambda _: None
            assert "Too many" in send(1, "POST", CONNECTIONS, 409, late)["detail"]
            with admin.begin() as conn:
                conn.execute(text("DELETE FROM auth.sessions"))

    plaid.before = overlap
    send(1, "POST", CONNECTIONS, 401, body)
    with admin.connect() as conn:
        ended = sa.select(BankConsent.id).where(BankConsent.withdrawn_at.is_not(None))
        assert [str(x) for x in conn.scalars(ended)] == [body["consent_id"]]


@pytest.mark.parametrize("removal_fails", [False, True])
def test_a_sign_in_that_cannot_be_saved_is_removed(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
    caplog: pytest.LogCaptureFixture,
    removal_fails: bool,
) -> None:
    body = plaid.sign_in(CHECKING) | {"consent_id": agree(send)}
    with admin.begin() as conn:
        conn.exec_driver_sql("REVOKE INSERT ON job_outbox FROM finance_private")
        conn.exec_driver_sql(
            "REVOKE INSERT (owner_id, job_id, number) ON job_outbox "
            "FROM finance_private"
        )
    if removal_fails:
        plaid.down = {"/item/remove"}
    send(1, "POST", CONNECTIONS, 503, body)
    assert not rows(admin, ProviderConnection) and not rows(admin, SyncJob)
    assert not rows(admin, ConnectionCredential)
    assert bool(plaid.items) == removal_fails
    # Without a stored token, the Item's ID is the only way to find it again.
    assert ("item-1" in caplog.text) == removal_fails
    assert "access-sandbox" not in caplog.text


@pytest.mark.parametrize("failure", [403, 503])
def test_a_token_that_google_cannot_seal_ends_its_access(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
    kms: FakeKms,
    caplog: pytest.LogCaptureFixture,
    failure: int,
) -> None:
    body = plaid.sign_in(CHECKING) | {"consent_id": agree(send)}

    def fail(path: str) -> None:
        if path == "/item/public_token/exchange":
            kms.failures = [failure, failure]

    plaid.before = fail
    send(1, "POST", CONNECTIONS, 503, body)
    assert not rows(admin, ProviderConnection) and not plaid.items
    assert exchanges(plaid) == 1
    plaid.before = lambda _: None
    assert "access-sandbox" not in caplog.text
    # Plaid finished that sign-in, so it counts. The next one needs a new agreement.
    kms.failures = []
    again = plaid.sign_in(CHECKING) | {"consent_id": body["consent_id"]}
    assert send(1, "POST", CONNECTIONS, 409, again)["start_again"]
    send(1, "POST", CONNECTIONS, 201, again | {"consent_id": agree(send)})


def test_a_key_that_is_down_costs_no_sign_in(
    send: Send,
    plaid: FakePlaid,
    kms: FakeKms,
) -> None:
    body = plaid.sign_in(CHECKING) | {"consent_id": agree(send)}
    for _ in range(UNUSED_SIGN_INS + 1):
        kms.failures = [503, 503]
        send(1, "POST", CONNECTIONS, 503, body)
    assert exchanges(plaid) == 0
    send(1, "POST", CONNECTIONS, 201, body)


def test_a_lost_database_connection_leaves_no_item_behind(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
) -> None:
    body = plaid.sign_in(CHECKING) | {"consent_id": agree(send)}

    def cut(_: Any) -> None:
        with admin.begin() as conn:
            conn.exec_driver_sql(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE usename = 'finance_private'"
            )

    def watch(path: str) -> None:
        # An idle connection would be replaced, so wait until it is in use.
        if path == "/accounts/get":
            sa.event.listen(private_engine(), "begin", cut, once=True)

    plaid.before = watch
    send(1, "POST", CONNECTIONS, 503, body)
    assert not plaid.items and not rows(admin, ProviderConnection)


def test_an_item_is_kept_while_its_commit_is_still_running(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
) -> None:
    """The API can lose its connection while the server goes on and commits."""
    with admin.begin() as conn:
        conn.exec_driver_sql("""
            CREATE FUNCTION slow() RETURNS trigger LANGUAGE plpgsql AS
                $$ BEGIN PERFORM pg_sleep(1.5); RETURN NULL; END $$;
            CREATE CONSTRAINT TRIGGER slow AFTER INSERT ON job_outbox
                DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION slow()
        """)
    body = plaid.sign_in(CHECKING) | {"consent_id": agree(send)}

    def cut(conn: Any) -> None:
        raw = conn.connection.driver_connection
        Timer(0.5, lambda: shut(raw.fileno())).start()

    def watch(path: str) -> None:
        if path == "/accounts/get":
            sa.event.listen(private_engine(), "commit", cut, once=True)

    plaid.before = watch
    send(1, "POST", CONNECTIONS, 503, body)
    [stored] = rows(admin, ProviderConnection)
    assert stored.source_id == plaid.item().id


def test_an_item_that_may_be_stored_is_kept(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
    caplog: pytest.LogCaptureFixture,
) -> None:
    body = plaid.sign_in(CHECKING) | {"consent_id": agree(send)}

    def cut(path: str) -> None:
        if path == "/accounts/get":
            with admin.begin() as conn:
                conn.exec_driver_sql("ALTER ROLE finance_private NOLOGIN")
                conn.exec_driver_sql(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE usename = 'finance_private'"
                )

    plaid.before = cut
    send(1, "POST", CONNECTIONS, 503, body)
    assert plaid.items and "item-1" in caplog.text


@pytest.mark.parametrize("fails", [False, True])
def test_requests_with_the_same_public_token_share_one_connection(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
    fails: bool,
) -> None:
    """Plaid does not say whether it exchanges a token twice, so assume that it can."""
    plaid.reusable = True
    first = plaid.sign_in(CHECKING) | {"consent_id": agree(send)}
    second = first | {"consent_id": agree(send)}
    finished: list[Any] = []

    def overlap(path: str) -> None:
        if path == "/accounts/get":
            plaid.before = lambda path: None
            finished.append(send(1, "POST", CONNECTIONS, 201, second))
            if fails:
                plaid.down = {"/accounts/get"}

    plaid.before = overlap
    answer = send(1, "POST", CONNECTIONS, 503 if fails else 201, first)
    assert fails or answer == finished[0]
    [stored] = rows(admin, ProviderConnection)
    assert stored.source_id == plaid.item().id


def test_a_very_slow_request_still_links(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
) -> None:
    body = plaid.sign_in(CHECKING) | {"consent_id": agree(send)}

    def overlap(path: str) -> None:
        if path == "/accounts/get":
            plaid.before = lambda path: None
            late = sa.func.clock_timestamp() - timedelta(minutes=10)
            with admin.begin() as conn:
                conn.execute(sa.update(BankConsent).values(claimed_at=late))
            # Nobody can tell a slow request from one that was cut off.
            assert send(1, "POST", CONNECTIONS, 409, body)["start_again"]

    plaid.before = overlap
    linked = send(1, "POST", CONNECTIONS, 201, body)
    assert send(1, "POST", CONNECTIONS, 201, body)["id"] == linked["id"]
    assert exchanges(plaid) == len(plaid.items) == 1


def test_signing_out_does_not_remove_what_another_request_stored(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
) -> None:
    plaid.reusable = True
    first = plaid.sign_in(CHECKING) | {"consent_id": agree(send)}
    second = first | {"consent_id": agree(send)}

    def overlap(path: str) -> None:
        if path == "/accounts/get":
            plaid.before = lambda path: None
            send(1, "POST", CONNECTIONS, 201, second)
            with admin.begin() as conn:
                conn.execute(text("DELETE FROM auth.sessions"))

    plaid.before = overlap
    send(1, "POST", CONNECTIONS, 401, first)
    [stored] = rows(admin, ProviderConnection)
    assert stored.source_id == plaid.item().id


def test_only_its_own_claim_is_released(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
) -> None:
    body = plaid.sign_in(CHECKING) | {"consent_id": agree(send)}

    def take_over(path: str) -> None:
        with admin.begin() as conn:
            now = sa.func.clock_timestamp()
            conn.execute(sa.update(BankConsent).values(claimed_at=now))

    plaid.before = take_over
    plaid.down = {"/item/public_token/exchange"}
    send(1, "POST", CONNECTIONS, 503, body)
    [consent] = rows(admin, BankConsent)
    assert consent.claimed_at is not None


def test_a_bank_that_asks_again_at_once_needs_a_new_sign_in(
    send: Send, plaid: FakePlaid
) -> None:
    body = plaid.sign_in(CHECKING) | {"consent_id": agree(send)}

    def expire(path: str) -> None:
        if path == "/accounts/get":
            plaid.item().error = "ITEM_LOGIN_REQUIRED"

    plaid.before = expire
    refused = send(1, "POST", CONNECTIONS, 409, body)
    assert (refused["connection_id"], refused["start_again"]) == (None, True)
    assert not plaid.items


def test_resuming_waits_for_a_sync_that_is_saving(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
    owners: dict[int, UUID],  # noqa: F811
) -> None:
    """Both take the owner's ledger first and the connection second."""
    connection = link(send, plaid)
    results: list[Any] = []
    url = f"{CONNECTIONS}/{connection['id']}/resume"
    resuming = Thread(target=lambda: results.append(send(1, "POST", url, 200)))
    with admin.begin() as saving:
        lock_ledger(saving, owners[1])
        resuming.start()
        wait_for_locks(admin, 1)
        saving.execute(sa.update(ProviderConnection).values(cursor="synthetic"))
    resuming.join()
    assert results


def test_failures_at_plaid_are_explained(
    send: Send, plaid: FakePlaid, caplog: pytest.LogCaptureFixture
) -> None:
    body = plaid.sign_in(CHECKING) | {"consent_id": agree(send)}
    send(1, "POST", CONNECTIONS, 422, body | {"public_token": "public-sandbox-old"})
    refused = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert not refused
    plaid.down = {"/item/public_token/exchange"}
    send(1, "POST", CONNECTIONS, 503, body)
    assert "service is unavailable: ProviderUnavailable" in caplog.text
    plaid.down = set()
    send(1, "POST", CONNECTIONS, 201, body)


def test_reconnecting_keeps_every_local_id(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
) -> None:
    connection = link(send, plaid)
    url = f"{CONNECTIONS}/{connection['id']}"
    accounts = rows(admin, AccountRow)
    links = rows(admin, ProviderAccountRow)
    tokens = rows(admin, ConnectionCredential)
    plaid.item().error = "ITEM_LOGIN_REQUIRED"
    set_state(admin, "reauth_required")
    with admin.begin() as conn:
        conn.execute(sa.delete(OutboxTask))
        conn.execute(sa.delete(SyncJob))

    started = send(1, "POST", f"{url}/link-token", 200)
    assert started == {"link_token": "link-sandbox-update"}
    path, asked = plaid.calls[-1]
    assert path == "/link/token/create" and asked["access_token"] in plaid.items
    assert "products" not in asked and "transactions" not in asked

    # The page may say that it worked, but only Plaid knows.
    send(1, "POST", f"{url}/resume", 409)
    [stored] = rows(admin, ProviderConnection)
    assert stored.state == "reauth_required" and not rows(admin, SyncJob)

    plaid.item().error = None
    resumed = send(1, "POST", f"{url}/resume", 200)
    assert (resumed["id"], resumed["state"]) == (connection["id"], "active")
    assert rows(admin, AccountRow) == accounts
    assert rows(admin, ProviderAccountRow) == links
    assert rows(admin, ConnectionCredential) == tokens
    assert [job.cause for job in rows(admin, SyncJob)] == ["owner"]
    # Pressing the button again changes nothing more.
    send(1, "POST", f"{url}/resume", 200)
    assert len(rows(admin, SyncJob)) == len(rows(admin, OutboxTask)) == 1


def test_a_paused_connection_can_turn_out_to_need_a_sign_in(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
) -> None:
    connection = link(send, plaid)
    set_state(admin, "paused")
    plaid.item().error = "ITEM_LOGIN_REQUIRED"
    send(1, "POST", f"{CONNECTIONS}/{connection['id']}/resume", 409)
    [listed] = send(1, "GET", CONNECTIONS, 200)
    assert (listed["state"], listed["action"]) == ("reauth_required", "reconnect")


def test_a_late_answer_does_not_undo_a_repair(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
) -> None:
    connection = link(send, plaid)
    set_state(admin, "reauth_required")
    plaid.item().error = "ITEM_LOGIN_REQUIRED"
    plaid.before = lambda path: set_state(admin, "active")
    send(1, "POST", f"{CONNECTIONS}/{connection['id']}/resume", 409)
    assert state(admin) == "active"


def test_an_account_shared_later_is_linked_on_resume(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
) -> None:
    connection = link(send, plaid, CHECKING)
    before = rows(admin, AccountRow)
    plaid.item().accounts.append(account(CARD))
    set_state(admin, "paused")
    resumed = send(1, "POST", f"{CONNECTIONS}/{connection['id']}/resume", 200)
    assert len(resumed["accounts"]) == 2
    after = rows(admin, AccountRow)
    [new] = [row for row in after if row not in before]
    assert new.name == "Rewards Card" and len(after) == len(before) + 1


def test_a_connection_that_ended_must_be_linked_as_new(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
) -> None:
    connection = link(send, plaid)
    url = f"{CONNECTIONS}/{connection['id']}"
    set_state(admin, "reauth_required")
    plaid.items.clear()
    send(1, "POST", f"{url}/link-token", 409)
    [listed] = send(1, "GET", CONNECTIONS, 200)
    assert (listed["state"], listed["action"]) == ("disconnected", None)
    asked = len(plaid.calls)
    for action in ("link-token", "resume"):
        send(1, "POST", f"{url}/{action}", 409)
    assert len(plaid.calls) == asked


def test_owners_cannot_reach_each_others_connections(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
) -> None:
    connection = link(send, plaid)
    asked = len(plaid.calls)
    for action in ("link-token", "resume"):
        send(2, "POST", f"{CONNECTIONS}/{connection['id']}/{action}", 404)
    assert send(2, "GET", CONNECTIONS, 200) == [] and len(plaid.calls) == asked


def test_tokens_stay_out_of_storage_logs_and_answers(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The send fixture checks every answer."""
    caplog.set_level(logging.DEBUG)
    connection = link(send, plaid)
    send(1, "POST", f"{CONNECTIONS}/{connection['id']}/link-token", 200)
    send(1, "POST", f"{CONNECTIONS}/{connection['id']}/resume", 200)
    plaid.down = {"/accounts/get"}
    send(1, "POST", f"{CONNECTIONS}/{connection['id']}/resume", 503)
    [token] = plaid.items
    everything = repr([rows(admin, m) for m in Base.__subclasses__()])
    [stored] = rows(admin, ConnectionCredential)
    assert token.encode() not in stored.sealed
    for secret in (token, "public-sandbox-", SECRET):
        assert secret not in everything and secret not in caplog.text


def test_an_account_shows_its_last_digits_only(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    link(send, plaid, CHECKING | {"mask": "998877665544"}, CARD | {"mask": None})
    request = str(UUID(int=77))
    cash = {"request_id": request, "name": "Cash", "kind": "cash", "currency": "USD"}
    for _ in range(2):
        assert send(1, "POST", "/v1/accounts", 201, cash)["mask"] is None
    found = {a["name"]: a for a in send(1, "GET", "/v1/accounts", 200)}
    assert found["Everyday Checking"]["mask"] == "5544"
    assert found["Rewards Card"]["mask"] is None
    # The owner's accounts from before are manual.
    assert {a["mask"] for a in found.values() if a["source"] == "manual"} == {None}
    one = found["Everyday Checking"]
    assert send(1, "GET", f"/v1/accounts/{one['id']}", 200) == one
    send(2, "GET", f"/v1/accounts/{one['id']}", 404)
    set_state(admin, "disconnected")
    archived = send(1, "POST", f"/v1/accounts/{one['id']}/archive", 200)
    assert archived["mask"] == "5544"
    everything = repr([rows(admin, m) for m in Base.__subclasses__()])
    assert "98877" not in everything
    assert "5544" in everything and "5544" not in caplog.text


@pytest.fixture
def deliver(
    admin: Engine,  # noqa: F811
    bank: Bank,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Callable[[], None]]:
    """A function that does all of the queued work."""
    monkeypatch.setenv("WORKER_DB_PASSWORD", token_hex(16))
    monkeypatch.setenv("WEBHOOK_DB_PASSWORD", token_hex(16))
    provision_worker()
    engine = service_engine(WORKER, os.environ["WORKER_DB_PASSWORD"])
    google = Google()
    client = httpx.Client(transport=httpx.MockTransport(google.answer))
    queue = CloudTasks(QUEUE, "https://worker.example", "invoker@example", client)
    worker = TestClient(
        create_worker(engine, queue, stored_access(engine, bank.provider, bank.keys))
    )
    kind = {"Content-Type": "application/json"}

    def run() -> None:
        assert worker.post("/tasks/sweep").status_code == 204
        for name in google.waiting:
            task = google.tasks[name]
            done = worker.post("/tasks/refresh", content=task, headers=kind)
            assert done.status_code == 204
        google.waiting.clear()

    yield run
    engine.dispose()


def state(engine: Engine) -> str:
    [connection] = rows(engine, ProviderConnection)
    return str(connection.state)


def make_due(engine: Engine) -> None:
    """Bring every planned update forward. Ended connections have none."""
    planned = ProviderConnection.next_attempt_at
    now = sa.func.clock_timestamp()
    with engine.begin() as conn:
        conn.execute(
            sa.update(ProviderConnection)
            .where(planned.is_not(None))
            .values(next_attempt_at=now)
        )


def test_a_key_at_google_opens_tokens_for_both_services(
    admin: Engine,  # noqa: F811
    kms: FakeKms,
    send: Send,
    plaid: FakePlaid,
    deliver: Callable[[], None],
) -> None:
    connection = link(send, plaid)
    [stored] = rows(admin, ConnectionCredential)
    assert stored.key_id == KEY and b"access-sandbox" not in stored.sealed
    # While Google does not answer, nothing changes and the update is tried again.
    kms.failures = [503, 503]
    deliver()
    assert state(admin) == "active" and not rows(admin, TransactionRow)
    make_due(admin)
    deliver()
    assert rows(admin, TransactionRow)
    kms.failures = [503, 503]
    send(1, "POST", f"{CONNECTIONS}/{connection['id']}/resume", 503)
    send(1, "POST", f"{CONNECTIONS}/{connection['id']}/resume", 200)
    disconnect(admin, connection["id"])
    deliver()
    assert not plaid.items and not rows(admin, ConnectionCredential)


@pytest.mark.parametrize("failure, alerts", [(503, False), (400, True), (403, True)])
def test_a_token_is_kept_until_its_key_works_again(
    admin: Engine,  # noqa: F811
    kms: FakeKms,
    send: Send,
    plaid: FakePlaid,
    deliver: Callable[[], None],
    caplog: pytest.LogCaptureFixture,
    failure: int,
    alerts: bool,
) -> None:
    """A lost role or a disabled version must not cost the way to end the access."""
    connection = link(send, plaid)
    disconnect(admin, connection["id"])
    caplog.set_level(logging.INFO)
    # More often than a bank that does not answer would be asked.
    for _ in range(len(RETRY_DELAYS) + 2):
        kms.failures = [failure] * (1 if alerts else 2)
        make_due(admin)
        deliver()
        assert not kms.failures
        assert state(admin) == "disconnecting" and plaid.items
    found = [r for r in caplog.records if "bank token key" in r.getMessage()]
    assert (found[0].levelno == logging.ERROR) == alerts
    assert f"HTTP {failure}" in found[0].getMessage()
    # Nor does the bank's first failure after that end it.
    plaid.down = {"/item/remove"}
    make_due(admin)
    deliver()
    assert state(admin) == "disconnecting" and plaid.items
    plaid.down = set()
    make_due(admin)
    deliver()
    assert state(admin) == "disconnected" and not plaid.items


def test_the_worker_uses_the_stored_token(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
    deliver: Callable[[], None],
) -> None:
    """From a finished sign-in to stored transactions, through an expired sign-in."""
    connection = link(send, plaid)
    deliver()
    assert state(admin) == "active"
    [saved] = [r for r in rows(admin, TransactionRow) if r.source_id == "purchase"]
    assert str(saved.amount) == "-12.34"

    plaid.item().error = "ITEM_LOGIN_REQUIRED"
    make_due(admin)
    deliver()
    assert state(admin) == "reauth_required"
    [listed] = send(1, "GET", CONNECTIONS, 200)
    assert listed["action"] == "reconnect"
    plaid.item().error = None
    send(1, "POST", f"{CONNECTIONS}/{connection['id']}/resume", 200)
    deliver()
    assert state(admin) == "active"
    assert [j.state for j in rows(admin, SyncJob)].count("succeeded") == 2
    stored = [r.source_id for r in rows(admin, TransactionRow)]
    assert stored.count("purchase") == 1


def disconnect(engine: Engine, connection_id: str) -> None:
    """Withdraw consent as the API does once a new code is entered. See ADR 0022."""
    [found] = [
        r for r in rows(engine, ProviderConnection) if r.id == UUID(connection_id)
    ]
    with owner_transaction(private_engine(), found.owner_id) as conn:
        withdraw_consent(conn, found.owner_id, found.id)


@pytest.mark.parametrize("error", ["ITEM_LOGIN_REQUIRED", "ITEM_NOT_FOUND"])
@pytest.mark.parametrize("state_", ["paused", "reauth_required"])
def test_a_late_answer_does_not_undo_a_disconnect(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
    error: str,
    state_: str,
) -> None:
    connection = link(send, plaid)
    set_state(admin, state_)
    plaid.item().error = error

    def leave(path: str) -> None:
        plaid.before = lambda path: None
        disconnect(admin, connection["id"])

    plaid.before = leave
    send(1, "POST", f"{CONNECTIONS}/{connection['id']}/resume", 409)
    [stored] = rows(admin, ProviderConnection)
    assert stored.state == "disconnecting" and stored.next_attempt_at


def test_a_slow_repeat_does_not_join_a_disconnected_bank(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
) -> None:
    plaid.reusable = True
    first = plaid.sign_in(CHECKING) | {"consent_id": agree(send)}
    second = first | {"consent_id": agree(send)}

    def overtake(path: str) -> None:
        if path == "/accounts/get":
            plaid.before = lambda path: None
            disconnect(admin, send(1, "POST", CONNECTIONS, 201, second)["id"])

    plaid.before = overtake
    assert send(1, "POST", CONNECTIONS, 409, first)["start_again"]
    consents = {str(c.id): c for c in rows(admin, BankConsent)}
    assert consents[second["consent_id"]].withdrawn_at
    assert consents[first["consent_id"]].connection_id is None
    assert plaid.items and state(admin) == "disconnecting"


def test_a_disconnected_bank_loses_its_token_and_can_be_linked_again(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
    deliver: Callable[[], None],
) -> None:
    # The wallet has a type that no account here can have, so it cannot be archived.
    first = link(send, plaid, CHECKING, WALLET)
    other = link(send, plaid, CARD, user=2)
    deliver()
    disconnect(admin, first["id"])
    asked = len(plaid.calls)
    for action in ("link-token", "resume"):
        send(1, "POST", f"{CONNECTIONS}/{first['id']}/{action}", 409)
    assert len(plaid.calls) == asked
    consents = {str(c.connection_id): c.withdrawn_at for c in rows(admin, BankConsent)}
    assert consents[first["id"]] and consents[other["id"]] is None

    plaid.down = {"/item/remove"}
    deliver()
    assert len(plaid.items) == len(rows(admin, ConnectionCredential)) == 2
    plaid.down = set()
    make_due(admin)
    deliver()
    [kept] = rows(admin, ConnectionCredential)
    assert str(kept.connection_id) == other["id"] and len(plaid.items) == 1

    # Its last balance still counts, so linking it again would count it twice.
    again = plaid.sign_in(CHECKING, WALLET) | {"consent_id": agree(send)}
    assert send(1, "POST", CONNECTIONS, 409, again)["connection_id"] == first["id"]
    [account_] = first["accounts"]
    send(1, "POST", f"/v1/accounts/{account_['account_id']}/archive", 200)
    assert send(1, "POST", CONNECTIONS, 201, again)["id"] != first["id"]


@pytest.mark.parametrize("leaving", ["delete", "sign out"])
@pytest.mark.parametrize("moment", ["/item/public_token/exchange", "/accounts/get"])
def test_a_sign_in_that_outlives_the_session_is_closed(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
    owners: dict[int, UUID],  # noqa: F811
    leaving: str,
    moment: str,
) -> None:
    """Nobody can store it any more, so its access must not stay open."""

    def meanwhile(path: str) -> None:
        if path != moment:
            return
        if leaving == "delete":
            with owner_transaction(private_engine(), owners[1]) as conn:
                request_erasure(conn, owners[1])
        else:
            with admin.begin() as conn:
                conn.execute(text("DELETE FROM auth.sessions"))

    body = plaid.sign_in(CHECKING) | {"consent_id": agree(send)}
    plaid.before = meanwhile
    send(1, "POST", CONNECTIONS, 401, body)
    assert "/item/remove" in plaid.paths() and not plaid.items
    assert not rows(admin, ProviderConnection)


def test_a_link_that_is_being_stored_is_found_by_a_deletion(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
    owners: dict[int, UUID],  # noqa: F811
    deliver: Callable[[], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The deletion waits for it, and then ends its access like any other."""
    deleting: list[Thread] = []

    def delete() -> None:
        with owner_transaction(private_engine(), owners[1]) as conn:
            request_erasure(conn, owners[1])

    def store(*args: Any) -> None:
        store_credential(*args)
        deleting.append(Thread(target=delete))
        deleting[0].start()
        deleting[0].join(0.5)
        assert deleting[0].is_alive()

    monkeypatch.setattr(linking, "store_credential", store)
    link(send, plaid)
    deleting[0].join()
    [added] = rows(admin, ProviderConnection)
    assert added.state == "disconnecting" and added.withdrawn_at
    deliver()
    deliver()
    assert not plaid.items
    for model in (ConnectionCredential, BankConsent, ProviderConnection):
        assert not rows(admin, model)


def test_rollback_stops_while_a_token_or_consent_is_stored(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
) -> None:
    link(send, plaid)
    with pytest.raises(sa.exc.IntegrityError):
        command.downgrade(CONFIG, "0010")
    with admin.begin() as conn:
        conn.execute(sa.delete(ConnectionCredential))
    with pytest.raises(sa.exc.IntegrityError):
        command.downgrade(CONFIG, "0010")
    with admin.begin() as conn:
        conn.execute(sa.delete(BankConsent))
    # The jobs that only 0011 knows go. Connections stay.
    command.downgrade(CONFIG, "0010")
    command.upgrade(CONFIG, "head")
    assert not rows(admin, SyncJob) and len(rows(admin, ProviderConnection)) == 1


def test_an_existing_connection_gains_investments(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
    deliver: Callable[[], None],
) -> None:
    linked = link(send, plaid, BROKERAGE, CHECKING)
    account_id = next(
        str(r.account_id) for r in rows(admin, ProviderAccountRow) if r.mask == "0007"
    )
    item = plaid.item()
    # The two holdings add up to the account's 10.5.
    item.holdings = [holding("fund", 2.0, 4.0), holding("usd", 2.5, 1.0)]
    deliver()
    [listed] = send(1, "GET", CONNECTIONS, 200)
    assert (listed["holdings"], listed["holdings_updated_at"]) == ("not_shared", None)
    assert HOLDINGS not in plaid.paths()
    kept = [rows(admin, m) for m in (AccountRow, ProviderAccountRow)]
    assets = send(1, "GET", "/v1/overview", 200)["assets"]

    consent = ask_to_share(send, linked["id"])
    path, asked = plaid.calls[-1]
    assert path == "/link/token/create" and "products" not in asked
    assert asked["additional_consented_products"] == ["investments"]
    # Agreeing is not enough. The owner still has to finish at the bank.
    make_due(admin)
    deliver()
    assert HOLDINGS not in plaid.paths()
    item.consented.add("investments")
    url = f"{CONNECTIONS}/{linked['id']}/investments"
    shared = send(1, "POST", url, 200, {"consent_id": consent})
    assert (shared["id"], shared["holdings"]) == (linked["id"], "waiting")
    make_due(admin)
    deliver()
    calls = len(plaid.calls)
    again = send(1, "POST", url, 200, {"consent_id": consent})
    assert again["holdings"] == "updated" and again["holdings_updated_at"]
    assert len(plaid.calls) == calls

    # It is the same connection with the same accounts.
    assert [rows(admin, m) for m in (AccountRow, ProviderAccountRow)] == kept
    assert len(rows(admin, ProviderConnection)) == len(plaid.items) == 1
    report = send(1, "GET", f"/v1/accounts/{account_id}/holdings", 200)
    assert report["account_value"]["amount"] == "10.5"
    held = report["holdings"]
    assert (held["valued"], held["coverage"]) == ("10.50", "1.000000")
    assert held["cash"]["amount"] == "2.5"
    [fund] = held["positions"]
    assert (fund["name"], fund["quantity"]) == ("Synthetic Index Fund", "2.0")
    # Positions explain the account's value. They are never added to it.
    assert send(1, "GET", "/v1/overview", 200)["assets"] == assets


def test_investments_that_the_bank_was_not_asked_for_are_reported(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
    deliver: Callable[[], None],
) -> None:
    """Robinhood refuses a product that nobody approved there."""
    linked = link(send, plaid, BROKERAGE, CHECKING)
    consent = ask_to_share(send, linked["id"])
    url = f"{CONNECTIONS}/{linked['id']}/investments"
    send(1, "POST", url, 200, {"consent_id": consent})
    make_due(admin)
    deliver()
    assert HOLDINGS in plaid.paths()
    [listed] = send(1, "GET", CONNECTIONS, 200)
    assert (listed["state"], listed["last_update_failed"]) == ("active", False)
    assert listed["holdings"] == "unsupported" and listed["last_success_at"]
    # Approving it later works.
    plaid.item().consented.add("investments")
    consent = ask_to_share(send, linked["id"])
    # The last answer was to the approval before this one.
    shared = send(1, "POST", url, 200, {"consent_id": consent})
    assert shared["holdings"] == "waiting"
    make_due(admin)
    deliver()
    [listed] = send(1, "GET", CONNECTIONS, 200)
    # The account has a value and the bank lists nothing in it.
    assert listed["holdings"] == "unsupported"
    plaid.item().holdings = [holding("usd", 10.5, 1.0)]
    make_due(admin)
    deliver()
    [listed] = send(1, "GET", CONNECTIONS, 200)
    assert listed["holdings"] == "updated"


def test_sharing_investments_needs_the_right_consent(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
) -> None:
    first = link(send, plaid, BROKERAGE)
    second = link(send, plaid, CHECKING)
    asked = len(plaid.calls)
    url = f"{CONNECTIONS}/{first['id']}/investments"
    general = send(1, "GET", f"{CONNECTIONS}/consent", 200)["version"]
    stated = send(1, "GET", f"{CONNECTIONS}/consent/investments", 200)["version"]
    assert general != stated
    send(1, "POST", f"{url}/link-token", 422, {"consent_version": general})
    send(1, "POST", f"{CONNECTIONS}/link-token", 422, {"consent_version": stated})
    # Another owner finds neither the connection nor the consent.
    send(2, "POST", f"{url}/link-token", 404, {"consent_version": stated})
    assert len(plaid.calls) == asked
    consent = ask_to_share(send, first["id"])
    send(2, "POST", url, 404, {"consent_id": consent})
    theirs = link(send, plaid, CHECKING, user=2)
    their_url = f"{CONNECTIONS}/{theirs['id']}/investments"
    send(2, "POST", their_url, 404, {"consent_id": consent})
    send(1, "POST", url, 404, {"consent_id": str(uuid4())})
    send(1, "POST", url, 422, {"consent_id": agree(send)})
    # It links nothing new, and it counts for one connection only.
    body = plaid.sign_in(CARD) | {"consent_id": consent}
    send(1, "POST", CONNECTIONS, 422, body)
    send(1, "POST", url, 200, {"consent_id": consent})
    other = f"{CONNECTIONS}/{second['id']}/investments"
    send(1, "POST", other, 409, {"consent_id": consent})
    listed = {c["id"]: c["holdings"] for c in send(1, "GET", CONNECTIONS, 200)}
    assert listed == {first["id"]: "waiting", second["id"]: "not_shared"}


def test_investments_wait_for_a_sign_in_that_the_bank_still_wants(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
) -> None:
    linked = link(send, plaid, BROKERAGE)
    consent = ask_to_share(send, linked["id"])
    url = f"{CONNECTIONS}/{linked['id']}/investments"
    plaid.item().error = "ITEM_LOGIN_REQUIRED"
    set_state(admin, "reauth_required")
    send(1, "POST", url, 409, {"consent_id": consent})
    [listed] = send(1, "GET", CONNECTIONS, 200)
    assert (listed["state"], listed["holdings"]) == ("reauth_required", "not_shared")
    plaid.item().error = None
    shared = send(1, "POST", url, 200, {"consent_id": consent})
    assert (shared["state"], shared["holdings"]) == ("active", "waiting")
    disconnect(admin, linked["id"])
    [listed] = send(1, "GET", CONNECTIONS, 200)
    assert listed["holdings"] == "not_shared"
    version = send(1, "GET", f"{CONNECTIONS}/consent/investments", 200)["version"]
    send(1, "POST", f"{url}/link-token", 409, {"consent_version": version})


def test_an_older_update_does_not_hide_a_newer_one(
    admin: Engine,  # noqa: F811
    send: Send,
    plaid: FakePlaid,
    deliver: Callable[[], None],
) -> None:
    linked = link(send, plaid, BROKERAGE, CHECKING)
    url = f"{CONNECTIONS}/{linked['id']}/investments"
    item = plaid.item()
    item.consented.add("investments")
    item.holdings = [holding("usd", 10.5, 1.0)]
    plaid.down = {HOLDINGS}
    send(1, "POST", url, 200, {"consent_id": ask_to_share(send, linked["id"])})
    make_due(admin)
    deliver()
    assert send(1, "GET", CONNECTIONS, 200)[0]["holdings"] == "failed"
    seen: list[str] = []

    def overtake(path: str) -> None:
        """The owner agrees again, and a whole update passes the one at work."""
        if path == HOLDINGS and not seen:
            consent = ask_to_share(send, linked["id"])
            shared = send(1, "POST", url, 200, {"consent_id": consent})
            seen.append(shared["holdings"])
            plaid.down = set()
            deliver()
            seen.append(send(1, "GET", CONNECTIONS, 200)[0]["holdings"])
            plaid.down = {HOLDINGS}

    plaid.before = overtake
    make_due(admin)
    deliver()
    assert seen == ["waiting", "updated"]
    [stored] = rows(admin, ProviderConnection)
    assert (stored.holdings_state, stored.holdings_failures) == ("updated", 0)
