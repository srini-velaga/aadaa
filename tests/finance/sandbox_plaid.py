"""Link a pretend bank in Plaid's free Sandbox. Run by make check-plaid-sandbox.

Everything but Plaid runs locally, and every Item that this creates is removed again.
Keys, tokens and account data are never printed. See docs/adr/0021-linking-a-bank.md.
"""

import json
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import suppress
from dataclasses import dataclass, field
from secrets import token_bytes
from typing import Any
from uuid import UUID

import pytest
from finance_api import app
from finance_api.linking import PROVIDER, Bank, configured_bank
from postgres import admin  # noqa: F401
from postgres_linking import (  # noqa: F401
    CONNECTIONS,
    Send,
    deliver,
    make_due,
    rows,
    send,
    state,
)
from postgres_overview import owners  # noqa: F401
from providers.contracts import (
    ProviderError,
    ProviderUnavailable,
    Secret,
)
from providers.plaid import Reply, Transport
from providers.plaid_http import plaid_from_env
from sqlalchemy import Engine

from database.credentials import KeyRing, load_credential
from database.models import AccountRow, ProviderConnection, TransactionRow

# First Platypus Bank, which exists only in the Sandbox.
BANK = "ins_109508"
READY_WITHIN = 120


@dataclass
class Recorder:
    """Pass requests on, and remember which Items exist and what was refused."""

    transport: Transport = field(repr=False)
    tokens: list[str] = field(default_factory=list, repr=False)
    items: frozenset[str] = frozenset()
    removed: set[str] = field(default_factory=set, repr=False)
    unused: set[str] = field(default_factory=set, repr=False)

    def post(self, path: str, body: Mapping[str, object]) -> Reply:
        reply = self.transport.post(path, body)
        try:
            payload = json.loads(reply.body)
        except ValueError:
            payload = {}
        if reply.status != 200:
            code = payload.get("error_code")
            print(f"    Plaid answered {path} with {reply.status} {code}")
        elif path == "/sandbox/public_token/create":
            self.unused.add(payload["public_token"])
        elif path == "/item/public_token/exchange":
            self.unused.discard(str(body["public_token"]))
            self.tokens.append(payload["access_token"])
            self.items |= {payload["item_id"]}
        elif path == "/item/remove":
            self.removed.add(str(body["access_token"]))
        return reply

    def ask(self, path: str, **body: object) -> Any:
        reply = self.post(path, body)
        if reply.status != 200:
            pytest.fail(f"{path} failed. Plaid's code is above.", pytrace=False)
        return json.loads(reply.body)

    def sign_in(self) -> str:
        """Finish a sign-in without a browser. Link itself is not part of this test."""
        made = self.ask(
            "/sandbox/public_token/create",
            institution_id=BANK,
            initial_products=["transactions"],
        )
        return str(made["public_token"])

    def clean_up(self) -> None:
        for public_token in list(self.unused):
            self._try("/item/public_token/exchange", {"public_token": public_token})
        for token in set(self.tokens) - self.removed:
            self._try("/item/remove", {"access_token": token})
        left = len(self.unused) + len(set(self.tokens) - self.removed)
        if left:
            print(f"  {left} could not be removed. They hold pretend data only.")

    def _try(self, path: str, body: Mapping[str, object]) -> None:
        with suppress(OSError):
            self.post(path, body)


@dataclass
class Report:
    failed: list[str] = field(default_factory=list)

    def check(self, what: str, passed: bool) -> None:
        """Go on after a surprise, so that one run shows all of them."""
        print(f"  {'ok      ' if passed else 'NOT OK  '} {what}")
        if not passed:
            self.failed.append(what)

    def note(self, what: str) -> None:
        print(f"  note     {what}")


@pytest.fixture
def plaid() -> Iterator[Recorder]:
    try:
        provider = plaid_from_env()
    except ValueError as error:
        pytest.fail(f"Check .env.plaid. {error}", pytrace=False)
    recorder = Recorder(provider._transport)
    yield recorder
    print("  Removing the pretend Items")
    recorder.clean_up()


@pytest.fixture
def bank(plaid: Recorder) -> Iterator[Bank]:
    provider = plaid_from_env()
    provider._transport = plaid
    bank = Bank(provider, KeyRing({"test": token_bytes(32)}, "test"))
    app.dependency_overrides[configured_bank] = lambda: bank
    yield bank
    del app.dependency_overrides[configured_bank]


def finished(send: Send, public_token: str, **changes: object) -> dict[str, object]:  # noqa: F811
    """Agree, open a new link token, and return the request that finishes it."""
    terms = send(1, "GET", f"{CONNECTIONS}/consent", 200)
    agreed = {"consent_version": terms["version"]}
    started = send(1, "POST", f"{CONNECTIONS}/link-token", 201, agreed)
    return {
        "consent_id": started["consent_id"],
        "public_token": public_token,
        "institution_id": BANK,
        # Link reports these to the page. Without a page they are not known.
        "accounts": [{"name": None, "mask": None}],
    } | changes


def refusal(call: Callable[[], object]) -> str:
    try:
        call()
    except ProviderError as error:
        return type(error).__name__
    return "no error"


def wait_for_transactions(bank: Bank, credential: Secret) -> float:
    started = time.monotonic()
    while True:
        try:
            bank.provider.sync_transactions(credential, None)
            return time.monotonic() - started
        except ProviderUnavailable:
            if time.monotonic() - started > READY_WITHIN:
                pytest.fail(
                    f"No transactions after {READY_WITHIN} seconds", pytrace=False
                )
            time.sleep(3)


def test_plaid_sandbox(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    plaid: Recorder,
    bank: Bank,
    send: Send,  # noqa: F811
    deliver: Callable[[], None],  # noqa: F811
) -> None:
    report = Report()

    print("\nLinking")
    public_token = plaid.sign_in()
    report.check("Plaid accepts the Sandbox keys", True)
    body = finished(send, public_token)
    connection = send(1, "POST", CONNECTIONS, 201, body)
    report.check("A link token opens, and the sign-in is exchanged", True)
    url = f"{CONNECTIONS}/{connection['id']}"
    again = send(1, "POST", CONNECTIONS, 201, body)
    report.check("A repeated request returns the same bank", again == connection)
    report.note(f"{len(connection['accounts'])} accounts can be counted")
    items = plaid.items
    reply = plaid.post("/item/public_token/exchange", {"public_token": public_token})
    same_item = reply.status == 200 and plaid.items == items
    found = "gives the same Item" if same_item else f"answers {reply.status}"
    report.note(f"Exchanging a public token twice {found}")

    print("Reading the account data")
    with admin.connect() as conn:
        opened = load_credential(conn, bank.keys, owners[1], UUID(connection["id"]))
    credential = Secret(opened)
    waited = wait_for_transactions(bank, credential)
    report.note(f"The first transactions were ready after {waited:.0f} seconds")
    make_due(admin)
    deliver()
    [listed] = send(1, "GET", CONNECTIONS, 200)
    [stored] = rows(admin, ProviderConnection)
    report.check("The queued job saves balances and transactions", bool(stored.cursor))
    report.check("Nothing failed on the way", stored.failures == 0)
    linked = {r.id for r in rows(admin, AccountRow) if r.source == PROVIDER}
    saved = [r for r in rows(admin, TransactionRow) if r.account_id in linked]
    unknown = sum(row.provider_category is None for row in saved)
    report.check("There are transactions", len(saved) > 0)
    report.note(f"{len(saved)} transactions, {unknown} of them without a category")

    print("Linking the same bank again")
    second = plaid.sign_in()
    warned = send(1, "POST", CONNECTIONS, 409, finished(send, second))
    same = warned["connection_id"] == connection["id"]
    report.check("The warning names the first connection", same)
    report.check("It comes before the exchange", second in plaid.unused)
    wrong = [{"name": "Not the real name", "mask": "0"}]
    warned = send(1, "POST", CONNECTIONS, 409, finished(send, second, accounts=wrong))
    same = warned["connection_id"] == connection["id"]
    again_needed = same and warned["start_again"]
    report.check("Plaid's own account names are compared as well", again_needed)
    gone = bank.provider.connection_status(Secret(plaid.tokens[-1]))
    report.check("The unwanted second Item is removed", gone == "disconnected")

    print("An expired sign-in")
    found = refusal(lambda: bank.provider.sync_transactions(credential, "not-a-cursor"))
    report.check(f"A bad cursor is recognized ({found})", found == "CursorRejected")
    plaid.ask("/sandbox/item/reset_login", access_token=opened)
    found = refusal(lambda: bank.provider.sync_transactions(credential, stored.cursor))
    report.note(f"A sync alone, after the sign-in expired, gives {found}")
    accounts = rows(admin, AccountRow)
    make_due(admin)
    deliver()
    [listed] = send(1, "GET", CONNECTIONS, 200)
    asked = (listed["state"], listed["action"])
    report.check(f"The owner is asked to reconnect {asked}", asked[1] == "reconnect")
    send(1, "POST", f"{url}/link-token", 200)
    report.check("A link token opens to repair it", True)
    send(1, "POST", f"{url}/resume", 409)
    report.check("It cannot resume before the repair", state(admin) == asked[0])
    report.check("The accounts are unchanged", rows(admin, AccountRow) == accounts)

    print("Access that ended")
    bank.provider.disconnect(credential)
    send(1, "POST", f"{url}/link-token", 409)
    report.check("It is shown as disconnected", state(admin) == "disconnected")

    if report.failed:
        pytest.fail("Not as expected: " + "; ".join(report.failed), pytrace=False)
