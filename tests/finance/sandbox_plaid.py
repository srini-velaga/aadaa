"""Link a pretend bank in Plaid's free Sandbox. Run by make check-plaid-sandbox.

Everything but Plaid runs locally, and every Item that this creates is removed again.
Keys and tokens are never printed. See docs/adr/0021-linking-a-bank.md.
"""

import json
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from secrets import token_bytes
from traceback import extract_tb
from typing import Any
from uuid import UUID

import pytest
from finance_api import app
from finance_api.linking import (
    INVESTMENT_TERMS,
    PROVIDER,
    Bank,
    configured_bank,
)
from postgres import admin  # noqa: F401
from postgres_linking import (  # noqa: F401
    CONNECTIONS,
    HOLDINGS,
    Send,
    ask_to_share,
    deliver,
    make_due,
    rows,
    send,
    state,
)
from postgres_overview import owners  # noqa: F401
from providers.contracts import (
    Capability,
    ProviderError,
    ProviderUnavailable,
    Secret,
)
from providers.plaid import Reply, Transport
from providers.plaid_http import plaid_from_env
from sqlalchemy import Engine

from database.connection import owner_transaction
from database.credentials import KeyRing, load_credential
from database.linking import record_consent
from database.models import (
    AccountRow,
    HoldingRow,
    ProviderConnection,
    SecurityRow,
    TransactionRow,
)
from database.private import private_engine

# First Platypus Bank, which exists only in the Sandbox.
BANK = "ins_109508"
# The real one refuses products that nobody approved. The pretend copy may not.
ROBINHOOD = "ins_54"
NAME, VALUE = "Synthetic Brokerage", Decimal("10000")
READY_WITHIN = 120


@dataclass
class Recorder:
    """Pass requests on, and remember which Items exist and what was refused."""

    transport: Transport = field(repr=False)
    tokens: list[str] = field(default_factory=list, repr=False)
    items: frozenset[str] = frozenset()
    removed: set[str] = field(default_factory=set, repr=False)
    unused: set[str] = field(default_factory=set, repr=False)
    paths: list[str] = field(default_factory=list)

    def post(self, path: str, body: Mapping[str, object]) -> Reply:
        self.paths.append(path)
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

    def sign_in(self, *products: str, **options: object) -> str:
        """Finish a sign-in without a browser. Link itself is not part of this test."""
        made = self.ask(
            "/sandbox/public_token/create",
            institution_id=BANK,
            initial_products=["transactions", *products],
            **({"options": options} if options else {}),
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

    def attempt(self, step: Callable[[], None]) -> None:
        """Go on after a step that stops early, too."""
        try:
            step()
        except (Exception, pytest.fail.Exception) as error:
            frames = extract_tb(error.__traceback__)
            here = [f.lineno for f in frames if f.filename == __file__]
            # Only these are our own words. A database error quotes the whole row.
            ours = isinstance(error, AssertionError | pytest.fail.Exception)
            name = type(error).__name__
            why = (str(error).splitlines() or [name])[0] if ours else name
            self.check(f"It stopped at line {here[-1]}: {why}", False)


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


def pretend_brokerage() -> str:
    """A brokerage account whose holdings and cash add up to its value.

    The shape is at https://plaid.com/docs/sandbox/user-custom/.
    """
    today = date.today().isoformat()
    holdings = [
        {
            "institution_price": price,
            "institution_price_as_of": today,
            "quantity": quantity,
            "currency": "USD",
            "security": {"name": name, "ticker_symbol": ticker, "currency": "USD"},
        }
        for name, ticker, quantity, price in (
            ("Synthetic Index Fund", "AADAAX", 20, 250),
            ("Synthetic Works", "AADAAW", 40, 100),
            ("Synthetic Bond Fund", "AADAAB", 10, 50),
            ("U S Dollar", "CUR:USD", 500, 1),
        )
    ]
    brokerage = {
        "type": "investment",
        "subtype": "brokerage",
        "starting_balance": int(VALUE),
        "meta": {"name": NAME},
        "holdings": holdings,
    }
    # Plaid wants an account for each product, and an investment account has no
    # transactions of the kind that we ask for.
    checking = {
        "type": "depository",
        "subtype": "checking",
        "starting_balance": 100,
        "meta": {"name": "Synthetic Checking"},
        "transactions": [
            {
                "date_transacted": today,
                "date_posted": today,
                "amount": 1.5,
                "description": "Synthetic Grocery",
                "currency": "USD",
            }
        ],
    }
    return json.dumps({"override_accounts": [checking, brokerage]})


def check_brokerage(
    admin: Engine,  # noqa: F811
    owner: UUID,
    plaid: Recorder,
    bank: Bank,
    send: Send,  # noqa: F811
    deliver: Callable[[], None],  # noqa: F811
    report: Report,
) -> None:
    """Take a pretend brokerage through the whole path."""
    earlier = plaid.paths.count(HOLDINGS)
    public_token = plaid.sign_in(
        "investments",
        override_username="user_custom",
        override_password=pretend_brokerage(),
    )
    # The bank is the one above, whose accounts still count.
    body = finished(send, public_token, link_duplicate=True)
    connection = send(1, "POST", CONNECTIONS, 201, body)
    connection_id = UUID(connection["id"])
    with admin.connect() as conn:
        opened = load_credential(conn, bank.keys, owner, connection_id)
    credential = Secret(opened)
    wait_for_transactions(bank, credential)

    def update() -> Any:
        make_due(admin)
        deliver()
        listed = send(1, "GET", CONNECTIONS, 200)
        return next(c for c in listed if c["id"] == connection["id"])

    found = update()
    report.check("The brokerage is linked and updated", not found["last_update_failed"])
    asked = plaid.paths.count(HOLDINGS) - earlier
    unasked = found["holdings"] == "not_shared" and not asked
    report.check("Holdings are not asked for before the owner agrees", unasked)
    # Its investments were set up with the sign-in, as Plaid's pretend data requires,
    # so there is nothing to approve in Link.
    with owner_transaction(private_engine(), owner) as conn:
        consent = record_consent(
            conn,
            owner,
            PROVIDER,
            INVESTMENT_TERMS.version,
            INVESTMENT_TERMS.scopes,
        )
    url = f"{CONNECTIONS}/{connection['id']}/investments"
    send(1, "POST", url, 200, {"consent_id": str(consent)})
    # Plaid may still be preparing them.
    for _ in range(5):
        saved = update()["holdings"]
        if saved == "updated":
            break
        time.sleep(10)
    report.check(f"Holdings are saved ({saved})", saved == "updated")
    if saved != "updated":
        found = answer(lambda: bank.provider.fetch_positions(credential))
        report.note(f"Asking Plaid for them directly gives {found}")
        status = plaid.ask("/item/get", access_token=opened).get("status") or {}
        report.note(f"Plaid's last updates of them: {status.get('investments')}")
    accounts = [r.id for r in rows(admin, AccountRow) if r.name == NAME]
    report.check("Its account keeps the name we gave it", len(accounts) == 1)
    for account_id in accounts:
        shown = send(1, "GET", f"/v1/accounts/{account_id}/holdings", 200)
        value, held = shown["account_value"], shown["holdings"]
        amount = value and value["amount"]
        report.check(f"The account's value is {amount}", Decimal(amount or 0) == VALUE)
        if held is None:
            report.check("The account shows its holdings", False)
            continue
        for position in held["positions"]:
            cost = position["price"] and position["price"]["amount"]
            report.note(f"{position['quantity']} of {position['name']} at {cost}")
        report.note(f"Cash {held['cash'] and held['cash']['amount']}")
        full = Decimal(held["valued"] or 0) == VALUE
        report.check(f"Positions and cash add up to {held['valued']}", full)
        report.check(f"Coverage is {held['coverage']}", held["coverage"] == "1.000000")
    securities, stored = set(rows(admin, SecurityRow)), len(rows(admin, HoldingRow))
    again = update()["holdings"] == "updated"
    same = set(rows(admin, SecurityRow)) == securities
    report.check("A second update keeps the securities", again and same)
    report.note(f"It added {len(rows(admin, HoldingRow)) - stored} holdings")


def check_robinhood(plaid: Recorder, bank: Bank, report: Report) -> None:
    """See what the pretend Robinhood says to a product that nobody approved."""
    made = plaid.post(
        "/sandbox/public_token/create",
        {"institution_id": ROBINHOOD, "initial_products": ["transactions"]},
    )
    if made.status != 200:
        report.note("Plaid has no pretend Robinhood for this. Check with a real one")
        return
    token = json.loads(made.body)["public_token"]
    link = bank.provider.complete_link(Secret(token))
    wait_for_transactions(bank, link.credential)
    found = answer(lambda: bank.provider.fetch_positions(link.credential))
    report.note(f"Without approval, Robinhood's holdings give {found}")
    bank.provider.start_link(UUID(int=1), link.credential, Capability.POSITIONS)
    report.check("A link token opens to add investments at Robinhood", True)


def answer(call: Callable[[], object]) -> str:
    """Name what the adapter returned or raised, without any data."""
    try:
        return type(call()).__name__
    except ProviderError as error:
        return type(error).__name__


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
    gone = bank.provider.fetch_access(Secret(plaid.tokens[-1])).status
    report.check("The unwanted second Item is removed", gone == "disconnected")

    print("Sharing investments")
    ask_to_share(send, connection["id"], token=None)
    report.check("A link token opens to add investments", True)
    found = answer(lambda: bank.provider.fetch_positions(credential))
    report.note(f"Asking for them before they are approved gives {found}")

    print("An expired sign-in")
    found = answer(lambda: bank.provider.sync_transactions(credential, "not-a-cursor"))
    report.check(f"A bad cursor is recognized ({found})", found == "CursorRejected")
    plaid.ask("/sandbox/item/reset_login", access_token=opened)
    found = answer(lambda: bank.provider.sync_transactions(credential, stored.cursor))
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

    print("A pretend brokerage")
    report.attempt(
        lambda: check_brokerage(admin, owners[1], plaid, bank, send, deliver, report)
    )
    print("A pretend Robinhood")
    report.attempt(lambda: check_robinhood(plaid, bank, report))

    if report.failed:
        pytest.fail("Not as expected: " + "; ".join(report.failed), pytrace=False)
