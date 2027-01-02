"""The activity log. Run by make check-database.

One owner does everything that the API offers. A new endpoint that changes something
must be added to EXPECTED and to the story, or a test here fails.
"""

import os
import re
import time
from base64 import b64encode
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from typing import Any
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from fastapi.testclient import TestClient
from finance_api import app
from financial_core.activity import Activity
from financial_core.connections import RETRY_DELAYS, ConnectionState
from financial_core.jobs import JobCause
from postgres import ISSUER, admin  # noqa: F401
from postgres_changed_accounts import food
from postgres_ledger import CARD as CARD_ID
from postgres_ledger import record
from postgres_linking import (  # noqa: F401
    BROKERAGE,
    CARD,
    CHECKING,
    CONNECTIONS,
    FakePlaid,
    account,
    agree,
    ask_to_share,
    bank,
    deliver,
    disconnect,
    keys,
    link,
    make_due,
    plaid,
    rows,
    send,
    set_state,
)
from postgres_overview import owners  # noqa: F401
from postgres_sync import CONFIG, upgrade_with_log
from sqlalchemy import Engine, select, text

from database import erasure
from database.activity import events_of, record_activity
from database.connection import owner_transaction, service_engine
from database.jobs import add_job
from database.models import (
    AccountRow,
    ActivityEvent,
    Base,
    CardProduct,
    Erasure,
    ProviderConnection,
)
from database.private import private_engine, verified_transaction
from database.provision_worker import WORKER
from database.refresh import load_health, record_ended, resume_connection

# Each endpoint that is not a GET, with the events that it writes in these tests, or the
# reason why it writes none. Sharing investments also resumes the bank, so it can write
# what that writes.
EXPECTED: dict[str, set[Activity] | str] = {
    "POST /v1/browser-errors": "Records an error, not a change.",
    "POST /v1/auth/sign-out": "Supabase ends the session. Nothing is stored here.",
    "POST /v1/page-openings": "Opening a page changes nothing. It has its own record.",
    "POST /v1/alerts/read": "Reading an alert changes nothing in the data.",
    "POST /v1/alerts/reset": "Shows every alert again, and changes nothing else.",
    "POST /v1/me/confirmations": "Only asks for a code. The action writes the event.",
    "POST /v1/auth/passkey": "Part of signing in, which has its own event.",
    "POST /v1/me/passkeys": {Activity.PASSKEY_ADDED},
    "DELETE /v1/me/passkeys/{passkey_id}": {Activity.PASSKEY_REMOVED},
    # They only open the bank's page, but may notice that access has ended.
    "POST /v1/connections/{connection_id}/link-token": {Activity.BANK_ACCESS_ENDED},
    "POST /v1/accounts": {Activity.ACCOUNT_ADDED},
    "PUT /v1/accounts/{account_id}/nickname": {Activity.ACCOUNT_RENAMED},
    "PATCH /v1/accounts/{account_id}": {Activity.ACCOUNT_RENAMED},
    "POST /v1/accounts/{account_id}/archive": {Activity.ACCOUNT_ARCHIVED},
    "POST /v1/accounts/{account_id}/restore": {Activity.ACCOUNT_RESTORED},
    "POST /v1/accounts/{account_id}/balances": {Activity.BALANCE_ADDED},
    "POST /v1/imports/preview": {Activity.FILE_UPLOADED},
    "POST /v1/imports/{import_id}/confirm": {Activity.IMPORT_CONFIRMED},
    "DELETE /v1/imports/{import_id}": {
        Activity.UPLOAD_CANCELLED,
        Activity.IMPORT_UNDONE,
    },
    "PUT /v1/transactions/{transaction_id}/category": {
        Activity.CATEGORY_CHOSEN,
        Activity.CATEGORY_REMOVED,
    },
    "PUT /v1/transactions/categories": {Activity.CATEGORY_CHOSEN},
    "POST /v1/transactions/categories/preview": (
        "Only says what would change. A list of IDs is too long for an address."
    ),
    # The transaction that it starts from can also get the category as its own.
    "PUT /v1/transactions/{transaction_id}/category-rule": {
        Activity.CATEGORY_RULE_SET,
        Activity.CATEGORY_CHOSEN,
    },
    "POST /v1/transactions/{transaction_id}/category-rule/preview": (
        "Only counts what a rule would change. Its keyword must not be in an address."
    ),
    # An answer about a card that isn't linked is a rule too.
    "PUT /v1/transactions/{transaction_id}/unlinked-card": {
        Activity.CATEGORY_RULE_SET,
        Activity.CATEGORY_RULE_REMOVED,
    },
    "PUT /v1/category-rules/{rule_id}": {Activity.CATEGORY_RULE_SET},
    "DELETE /v1/category-rules/{rule_id}": {Activity.CATEGORY_RULE_REMOVED},
    "POST /v1/categories": {Activity.OWN_CATEGORY_ADDED},
    "PUT /v1/categories/{category_id}": {Activity.OWN_CATEGORY_CHANGED},
    "DELETE /v1/categories/{category_id}": {Activity.OWN_CATEGORY_REMOVED},
    "POST /v1/watches": {Activity.WATCH_ADDED},
    "PUT /v1/watches/{watch_id}": {Activity.WATCH_CHANGED},
    "DELETE /v1/watches/{watch_id}": {Activity.WATCH_REMOVED},
    "PUT /v1/transactions/{transaction_id}/left-out": {
        Activity.TRANSACTION_LEFT_OUT,
        Activity.TRANSACTION_BROUGHT_BACK,
    },
    "PUT /v1/recurring-payments/{payment_id}": {
        Activity.NOT_RECURRING_CHOSEN,
        Activity.NOT_RECURRING_REMOVED,
    },
    "PUT /v1/bill-schedules/{schedule_id}": {Activity.BILL_SCHEDULE_SAVED},
    "DELETE /v1/bill-schedules/{schedule_id}": {Activity.BILL_SCHEDULE_REMOVED},
    "POST /v1/bill-schedules/preview": (
        "Only shows what a schedule would do. It has too many IDs for an address."
    ),
    "PUT /v1/paydays/{payday_id}": {Activity.PAYDAY_SAVED},
    "DELETE /v1/paydays/{payday_id}": {Activity.PAYDAY_REMOVED},
    "POST /v1/paydays/preview": (
        "Only shows what a payday would do. It has too many IDs for an address."
    ),
    "PUT /v1/planned-payments/{plan_id}": {Activity.PLANNED_PAYMENT_SAVED},
    "DELETE /v1/planned-payments/{plan_id}": {Activity.PLANNED_PAYMENT_REMOVED},
    "PUT /v1/savings-goals/{goal_id}": {Activity.SAVINGS_GOAL_SAVED},
    "DELETE /v1/savings-goals/{goal_id}": {Activity.SAVINGS_GOAL_REMOVED},
    "PUT /v1/savings-goals/{goal_id}/progress/{progress_id}": {
        Activity.GOAL_PROGRESS_SAVED
    },
    "DELETE /v1/savings-goals/{goal_id}/progress/{progress_id}": {
        Activity.GOAL_PROGRESS_REMOVED
    },
    "PUT /v1/monthly-plan": {Activity.MONTHLY_PLAN_CHECKED},
    "DELETE /v1/monthly-plan": {Activity.MONTHLY_PLAN_REMOVED},
    "PUT /v1/payday-suggestions/{deposit_id}": {
        Activity.PAYDAY_DISMISSED,
        Activity.PAYDAY_DISMISSAL_REMOVED,
    },
    "PUT /v1/accounts/{account_id}/card": {Activity.CARD_PICKED},
    "DELETE /v1/accounts/{account_id}/card": {Activity.CARD_PICK_REMOVED},
    "POST /v1/accounts/{account_id}/card/rates": {Activity.CARD_RATE_ADDED},
    "DELETE /v1/accounts/{account_id}/card/rates/{rate_id}": {
        Activity.CARD_RATE_REMOVED
    },
    "PUT /v1/transfers/{outflow_id}/{inflow_id}": {
        Activity.TRANSFER_ANSWERED,
        Activity.TRANSFER_ANSWER_REMOVED,
    },
    "POST /v1/connections/link-token": {Activity.BANK_LINK_STARTED},
    "POST /v1/connections": {Activity.BANK_LINKED, Activity.BANK_LINK_NOT_KEPT},
    "POST /v1/connections/{connection_id}/resume": {
        Activity.BANK_RESUMED,
        Activity.BANK_ACCOUNTS_ADDED,
        Activity.BANK_NEEDS_SIGN_IN,
        Activity.BANK_ACCESS_ENDED,
        Activity.COPY_CHANGE_DROPPED,
    },
    "POST /v1/connections/{connection_id}/investments/link-token": {
        Activity.INVESTMENTS_STARTED,
        Activity.BANK_ACCESS_ENDED,
    },
    "POST /v1/connections/{connection_id}/investments": {
        Activity.INVESTMENTS_SHARED,
        Activity.BANK_ACCESS_ENDED,
    },
    "POST /v1/connections/{connection_id}/possible-copies/{copy_id}": {
        Activity.COPY_ANSWERED,
        Activity.COPY_SETTLED,
    },
    "PUT /v1/connections/{connection_id}/possible-copies/{copy_id}": {
        Activity.COPY_ANSWER_CHANGED
    },
    "DELETE /v1/connections/{connection_id}": {Activity.BANK_DISCONNECTED},
    "POST /v1/me/export": {Activity.DATA_DOWNLOADED},
    "POST /v1/transactions/download": {Activity.TRANSACTIONS_DOWNLOADED},
    "DELETE /v1/me": {Activity.DELETION_REQUESTED},
}
# What only the background worker writes.
OF_WORKER = {
    Activity.BANK_PAUSED,
    Activity.BANK_END_UNCONFIRMED,
    Activity.COPY_CHANGE_DONE,
}

PASSKEYS = "/v1/me/passkeys"
SHOP = "Zanzibar Lantern Shop"
NAMES = (SHOP, "Orchid Reserve", "Kestrel Fund", "quartz-export", "Juniper note")


def changing_endpoints() -> set[str]:
    return {
        f"{method.upper()} {path}"
        for path, methods in app.openapi()["paths"].items()
        for method in methods
        if method != "get"
    }


def test_every_endpoint_that_changes_something_has_an_event() -> None:
    assert changing_endpoints() == set(EXPECTED), (
        "Write an event with record_activity in the same transaction, then add the "
        "endpoint to EXPECTED and to the story below. See ADR 0031."
    )
    listed = [found for found in EXPECTED.values() if isinstance(found, set)]
    assert set().union(*listed) | OF_WORKER | {Activity.SIGNED_IN} == set(Activity)


class Person:
    """Owner 1 with their own requests, and what each one left in the log."""

    def __init__(self, engine: Engine, token: Callable[..., str], owner: UUID) -> None:
        self.engine, self.token, self.owner = engine, token, owner
        self.client = TestClient(app, raise_server_exceptions=False)
        self.session = UUID(int=101)
        self.last_code = 0
        self.seen: dict[str, set[Activity]] = defaultdict(set)

    def log(self) -> list[Any]:
        with self.engine.connect() as conn:
            return list(events_of(conn, self.owner))

    def __call__(
        self, user: int, method: str, path: str, status: int, body: object = None
    ) -> Any:
        """Act as the tests of linking expect, without looking at the log."""
        assert user == 1
        return self.request(method, path, status, body)

    def request(
        self,
        method: str,
        path: str,
        status: int,
        body: object = None,
        with_code: bool = False,
        **params: str,
    ) -> Any:
        methods: list[dict[str, object]] = [{"method": "otp", "timestamp": 1}]
        if with_code:
            methods.append({"method": "totp", "timestamp": self.last_code})
        bearer = self.token(1, amr=methods, session_id=str(self.session))
        before = {event.id for event in self.log()}
        result = self.client.request(
            method,
            path,
            headers={"Authorization": f"Bearer {bearer}"},
            json=body,
            params=params,
        )
        assert result.status_code == status, result.text
        if method != "GET":
            [endpoint] = [
                name
                for name in EXPECTED
                if name.startswith(f"{method} ")
                and re.fullmatch(
                    re.sub(r"\{\w+\}", "[0-9a-f-]{36}", name), f"{method} {path}"
                )
            ]
            self.seen[endpoint] |= {
                Activity(event.action) for event in self.log() if event.id not in before
            } - {Activity.SIGNED_IN}
        kind = result.headers.get("content-type", "")
        return result.json() if "json" in kind and result.content else result.content

    def does(
        self,
        method: str,
        path: str,
        status: int,
        body: object = None,
        *expected: tuple[Activity, UUID | str | None],
        **options: Any,
    ) -> Any:
        """Send a request and expect exactly these new events, each with its record."""
        before = {event.id for event in self.log()}
        answer = self.request(method, path, status, body, **options)
        new = [event for event in self.log() if event.id not in before]
        assert [(e.action, str(e.record_id)) for e in new] == [
            (action.value, str(record)) for action, record in expected
        ]
        assert all(event.written_by == "app" for event in new)
        return answer

    def once(
        self,
        method: str,
        path: str,
        status: int,
        body: object,
        action: Activity,
        record: UUID | str | None,
    ) -> Any:
        """Send it twice. Only the first one changes something."""
        first = self.does(method, path, status, body, (action, record))
        self.does(method, path, status, body)
        return first

    def confirm(self, action: str, connection: str | None = None) -> str:
        body = {"action": action}
        if connection:
            body["connection_id"] = connection
        found = self.does("POST", "/v1/me/confirmations", 201, body)
        self.last_code = max(self.last_code + 1, int(time.time()))
        return str(found["id"])


type Worker = Callable[[], None]


@pytest.fixture
def person(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    token: Callable[..., str],
) -> Person:
    with admin.begin() as conn:
        # As if nobody had typed them in, or the owner would be asked about each one.
        conn.execute(sa.update(AccountRow).values(source="synthetic"))
    return Person(admin, token, owners[1])


def by_worker(person: Person, work: Worker) -> list[str]:
    """Let the worker run, and return what it wrote."""
    before = {event.id for event in person.log()}
    work()
    new = [event for event in person.log() if event.id not in before]
    assert all(event.written_by == "worker" for event in new)
    return [event.action for event in new]


def encoded(*lines: str) -> str:
    return b64encode("\n".join(["Date,Amount,Name", *lines]).encode()).decode()


def own_accounts(person: Person) -> str:
    """Accounts, balances, uploads and answers. Return the account's ID."""
    account_id = str(uuid4())
    new = {
        "request_id": account_id,
        "name": "Orchid Reserve",
        # Another type and name than the bank's, or the owner would be asked about it.
        "kind": "savings",
        "currency": "USD",
        "institution_name": "Orchid Reserve Bank",
        "opening_balance": {"amount": "731.55", "as_of": "2026-12-01"},
    }
    person.once("POST", "/v1/accounts", 201, new, Activity.ACCOUNT_ADDED, account_id)
    url = f"/v1/accounts/{account_id}"
    name = {"name": "Orchid Reserve two"}
    person.once("PATCH", url, 200, name, Activity.ACCOUNT_RENAMED, account_id)
    person.once(
        "PUT",
        f"{url}/nickname",
        200,
        {"nickname": "Spare"},
        Activity.ACCOUNT_RENAMED,
        account_id,
    )
    entry = str(uuid4())
    balance = {
        "request_id": entry,
        "currency": "USD",
        "amount": "845.21",
        "as_of": "2026-12-02",
        "note": "Juniper note",
    }
    added = Activity.BALANCE_ADDED
    person.once("POST", f"{url}/balances", 201, balance, added, entry)
    # What is refused leaves nothing.
    person.does("POST", f"{url}/balances", 409, balance | {"amount": "1"})
    person.does("PATCH", f"/v1/accounts/{uuid4()}", 404, name)

    lines = [f"2026-12-03,-61.27,{SHOP}", f"2026-12-04,61.27,{SHOP}"]
    upload = {
        "account_id": account_id,
        "file_name": "quartz-export.csv",
        "content": encoded(*lines),
        "date_column": "Date",
        "date_format": "YYYY-MM-DD",
        "amount_column": "Amount",
        "positive_amounts": "money_in",
        "merchant_column": "Name",
    }
    before = len(person.log())
    waiting = person.request("POST", "/v1/imports/preview", 201, upload)["id"]
    assert [(e.action, str(e.record_id)) for e in person.log()[before:]] == [
        ("file_uploaded", waiting)
    ]
    cancelled = (Activity.UPLOAD_CANCELLED, waiting)
    person.does("DELETE", f"/v1/imports/{waiting}", 204, None, cancelled)
    person.does("DELETE", f"/v1/imports/{waiting}", 404)
    upload_id = person.request("POST", "/v1/imports/preview", 201, upload)["id"]
    confirm = f"/v1/imports/{upload_id}/confirm"
    person.once("POST", confirm, 200, {}, Activity.IMPORT_CONFIRMED, upload_id)

    # The other side of a transfer, in an account of its own.
    other = str(uuid4())
    del new["opening_balance"]
    person.request("POST", "/v1/accounts", 201, new | {"request_id": other})
    second = person.request(
        "POST",
        "/v1/imports/preview",
        201,
        upload | {"account_id": other, "content": encoded(*lines[1:])},
    )["id"]
    person.request("POST", f"/v1/imports/{second}/confirm", 200, {})
    found = person.request("GET", "/v1/transactions", 200)["items"]
    [out] = [r["id"] for r in found if r["amount"] == "-61.27"]
    [same, back] = [
        r["id"]
        for account in (account_id, other)
        for r in found
        if r["amount"] == "61.27" and r["account_id"] == account
    ]
    url_out = f"/v1/transactions/{out}"
    for choice, action in (
        ("shopping", Activity.CATEGORY_CHOSEN),
        ("dining", Activity.CATEGORY_CHOSEN),
        (None, Activity.CATEGORY_REMOVED),
    ):
        body = {"category": choice}
        person.once("PUT", f"{url_out}/category", 200, body, action, out)
    of_shop, saved = f"{url_out}/category-rule", Activity.CATEGORY_RULE_SET
    question: dict[str, Any] = {"category": "dining"}
    preview = person.does("POST", f"{of_shop}/preview", 200, question)
    always = question | {"keyword": preview["keyword"], "agreed_changes": None}
    # Only for new ones, so this one gets the category as its own.
    rule = person.request("PUT", of_shop, 200, always)["id"]
    [first, second_event] = person.log()[-2:]
    assert (first.action, str(first.record_id)) == (saved, rule)
    own = (Activity.CATEGORY_CHOSEN, out)
    assert (second_event.action, str(second_event.record_id)) == own
    person.does("PUT", of_shop, 200, always)
    person.does("PUT", of_shop, 409, always | {"category": "health"})
    person.once(
        "PUT",
        f"{url_out}/category",
        200,
        {"category": None},
        Activity.CATEGORY_REMOVED,
        out,
    )
    # Those from before are agreed to as well.
    preview = person.does("POST", f"{of_shop}/preview", 200, {"category": "shopping"})
    always |= {"category": "shopping", "agreed_changes": preview["changes"]}
    person.once("PUT", of_shop, 200, always, saved, rule)
    [stored] = person.request("GET", "/v1/category-rules", 200)
    path, count = f"/v1/category-rules/{rule}", stored["transactions"]
    always = {"category": "travel", "agreed_changes": count}
    person.once("PUT", path, 200, always, saved, rule)
    removed = (Activity.CATEGORY_RULE_REMOVED, rule)
    person.does("DELETE", path, 204, None, removed, agreed_changes=str(count))
    person.does("DELETE", path, 204, None, agreed_changes="0")
    name = {"name": "Orchid Reserve", "counts_as": "income"}
    added = person.request("POST", "/v1/categories", 201, name)["id"]
    event = person.log()[-1]
    assert (event.action, str(event.record_id)) == ("own_category_added", added)
    path, changed = f"/v1/categories/{added}", Activity.OWN_CATEGORY_CHANGED
    person.once("PUT", path, 200, name | {"name": "Juniper note"}, changed, added)
    removed = (Activity.OWN_CATEGORY_REMOVED, added)
    person.does("DELETE", path, 204, None, removed, agreed_changes="0")
    person.does("DELETE", path, 204, None, agreed_changes="0")
    watch = {"name": "Orchid spending", "merchants": ["Juniper note"]}
    new = watch | {"request_id": str(uuid4())}
    answer = person.request("POST", "/v1/watches", 201, new)
    added, seen = answer["id"], {"version": answer["version"]}
    event = person.log()[-1]
    assert (event.action, str(event.record_id)) == ("watch_added", added)
    path, target = f"/v1/watches/{added}", {"target": "40"}
    person.once("PUT", path, 200, watch | target | seen, Activity.WATCH_CHANGED, added)
    person.does("DELETE", path, 204, None, (Activity.WATCH_REMOVED, added))
    person.does("DELETE", path, 204, None)
    for left_out, action in (
        (True, Activity.TRANSACTION_LEFT_OUT),
        (False, Activity.TRANSACTION_BROUGHT_BACK),
    ):
        answer = {"left_out": left_out}
        person.once("PUT", f"{url_out}/left-out", 200, answer, action, out)
    with person.engine.begin() as conn:
        paid = record(
            conn,
            person.owner,
            "card",
            account_id=UUID(account_id),
            merchant=SHOP,
            provider_category="card_payment",
        )
    of_card = f"/v1/transactions/{paid}/unlinked-card"
    asked = {"counted": True, "agreed_payments": 1}
    person.request("PUT", of_card, 200, asked)
    [stored] = person.request("GET", "/v1/category-rules", 200)
    event = person.log()[-1]
    assert (event.action, str(event.record_id)) == (saved, stored["id"])
    person.does("PUT", of_card, 200, asked)
    asked["counted"], removed = False, (Activity.CATEGORY_RULE_REMOVED, stored["id"])
    person.does("PUT", of_card, 200, asked, removed)
    person.does("PUT", of_card, 200, asked)
    with person.engine.begin() as conn:
        first, *_ = (
            record(
                conn,
                person.owner,
                f"again {weeks}",
                account_id=UUID(account_id),
                merchant=SHOP,
                posted_on=datetime.now(UTC).date() - timedelta(weeks=weeks),
            )
            for weeks in (3, 2, 1)
        )
    for dropped, action in (
        (True, Activity.NOT_RECURRING_CHOSEN),
        (False, Activity.NOT_RECURRING_REMOVED),
    ):
        path, answer = f"/v1/recurring-payments/{first}", {"dropped": dropped}
        person.once("PUT", path, 200, answer, action, first)
    together = {
        "category": "travel",
        "transactions": [{"id": str(first), "category": "shopping"}],
    }
    path, chosen = "/v1/transactions/categories", Activity.CATEGORY_CHOSEN
    person.once("PUT", path, 200, together, chosen, str(first))
    several = {"category": "travel", "transaction_ids": [str(first)]}
    person.does("POST", f"{path}/preview", 200, several)
    bill, tomorrow = uuid4(), datetime.now(UTC).date() + timedelta(days=1)
    schedule = {
        "payments": [str(first)],
        "not_payments": [],
        "rhythm": "weekly",
        "next_on": str(tomorrow),
        "varies": False,
        "amount": None,
        "stopped_on": None,
    }
    path = f"/v1/bill-schedules/{bill}"
    set_up = Activity.BILL_SCHEDULE_SAVED
    person.once("PUT", path, 200, schedule, set_up, bill)
    person.does("PUT", path, 409, schedule | {"next_on": "2020-01-01"})
    person.once("DELETE", path, 200, None, Activity.BILL_SCHEDULE_REMOVED, bill)
    with person.engine.begin() as conn:
        paid = record(
            conn,
            person.owner,
            "paid",
            "900",
            account_id=UUID(account_id),
            merchant=SHOP,
            posted_on=datetime.now(UTC).date() - timedelta(days=1),
            provider_category="income",
        )
    payday = {
        "deposits": [str(paid)],
        "not_deposits": [],
        "rhythm": "weekly",
        "next_on": str(tomorrow),
        "month_days": [],
        "varies": False,
        "amount": None,
        "paused_on": None,
        "skipped": [],
    }
    path = f"/v1/paydays/{bill}"
    person.once("PUT", path, 200, payday, Activity.PAYDAY_SAVED, bill)
    person.does("PUT", path, 409, payday | {"next_on": "2020-01-01"})
    person.once("DELETE", path, 200, None, Activity.PAYDAY_REMOVED, bill)
    for dismissed, action in (
        (True, Activity.PAYDAY_DISMISSED),
        (False, Activity.PAYDAY_DISMISSAL_REMOVED),
    ):
        path = f"/v1/payday-suggestions/{paid}"
        person.once("PUT", path, 200, {"dismissed": dismissed}, action, paid)
    plan = {
        "from_account_id": account_id,
        "to_account_id": None,
        "amount": "25",
        "due_on": str(tomorrow),
    }
    path = f"/v1/planned-payments/{bill}"
    person.once("PUT", path, 200, plan, Activity.PLANNED_PAYMENT_SAVED, bill)
    person.does("PUT", path, 409, plan | {"due_on": "2020-01-01"})
    person.once("DELETE", path, 200, None, Activity.PLANNED_PAYMENT_REMOVED, bill)
    goal = {
        "name": "Synthetic goal",
        "target": "100",
        "start_amount": "0",
        "starts_on": str(tomorrow),
        "due_on": None,
        "monthly": None,
        "paused": False,
        "is_new": True,
    }
    path = f"/v1/savings-goals/{bill}"
    step = f"{path}/progress/{uuid4()}"
    more = {"amount": "5", "made_on": str(tomorrow - timedelta(days=1))}
    person.does("PUT", step, 404, more)
    person.once("PUT", path, 200, goal, Activity.SAVINGS_GOAL_SAVED, bill)
    person.does("PUT", path, 409, goal | {"due_on": "2020-01-01"})
    person.once("PUT", step, 200, more, Activity.GOAL_PROGRESS_SAVED, bill)
    person.once("DELETE", step, 200, None, Activity.GOAL_PROGRESS_REMOVED, bill)
    person.once("DELETE", path, 200, None, Activity.SAVINGS_GOAL_REMOVED, bill)
    path, none = "/v1/monthly-plan", {"no_income": True}
    person.once("PUT", path, 200, none, Activity.MONTHLY_PLAN_CHECKED, None)
    person.once("DELETE", path, 200, None, Activity.MONTHLY_PLAN_REMOVED, None)
    pair = f"/v1/transfers/{out}/{back}"
    for accepted, action in (
        (False, Activity.TRANSFER_ANSWERED),
        (None, Activity.TRANSFER_ANSWER_REMOVED),
    ):
        person.once("PUT", pair, 200, {"accepted": accepted}, action, out)
    # The answer is stored first and taken back, and so is its event.
    person.does("PUT", f"/v1/transfers/{out}/{same}", 409, {"accepted": True})

    undone = Activity.IMPORT_UNDONE
    person.once("DELETE", f"/v1/imports/{upload_id}", 204, None, undone, upload_id)
    archived = Activity.ACCOUNT_ARCHIVED
    person.once("POST", f"{url}/archive", 200, None, archived, account_id)
    restored = Activity.ACCOUNT_RESTORED
    person.once("POST", f"{url}/restore", 200, None, restored, account_id)
    return account_id


def a_card(person: Person) -> None:
    with person.engine.begin() as conn:
        conn.execute(
            sa.insert(CardProduct).values(
                id="us-harbor",
                name="Orchid Reserve",
                issuer="Orchid Reserve Bank",
                unit="percent",
                listed=True,
            )
        )
    url, card = f"/v1/accounts/{CARD_ID}/card", {"card_id": "us-harbor"}
    person.once("PUT", url, 200, card, Activity.CARD_PICKED, CARD_ID)
    rate: dict[str, Any] = {
        "request_id": str(uuid4()),
        "rate": "5",
        "categories": ["dining"],
    }
    entry, added = rate["request_id"], Activity.CARD_RATE_ADDED
    person.once("POST", f"{url}/rates", 201, rate, added, str(entry))
    person.does("POST", f"{url}/rates", 409, rate | {"rate": "4"})
    removed = Activity.CARD_RATE_REMOVED
    person.once("DELETE", f"{url}/rates/{entry}", 204, None, removed, str(entry))
    person.once("DELETE", url, 204, None, Activity.CARD_PICK_REMOVED, CARD_ID)


def a_passkey(person: Person) -> None:
    passkey = str(uuid4())
    with person.engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO auth.webauthn_credentials VALUES (:id, :user, '\\x01', '')"
            ),
            {"id": passkey, "user": UUID(int=1)},
        )
    for expected in ([(Activity.PASSKEY_ADDED, passkey)], []):
        proof = person.confirm("add_passkey")
        body = {"passkey_id": passkey, "confirmation_id": proof}
        person.does("POST", PASSKEYS, 204, body, *expected, with_code=True)
    removed = (Activity.PASSKEY_REMOVED, passkey)
    person.does("DELETE", f"{PASSKEYS}/{passkey}", 204, None, removed)
    person.does("DELETE", f"{PASSKEYS}/{passkey}", 404)


def banks(
    person: Person,
    plaid: FakePlaid,  # noqa: F811
    work: Worker,
) -> str:
    """Link a bank, then everything that can happen to it. Return the connection."""
    plaid.history = [food(name=SHOP)]
    before = len(person.log())
    connection = link(
        person, plaid, CHECKING | {"name": "Orchid Reserve four"}, BROKERAGE
    )["id"]
    started, linked = person.log()[before:]
    assert (started.action, linked.action) == ("bank_link_started", "bank_linked")
    assert str(linked.record_id) == connection
    # Sending the same consent again finds the same connection.
    again = plaid.sign_in(CHECKING) | {"consent_id": str(started.record_id)}
    person.does("POST", CONNECTIONS, 201, again)
    url = f"{CONNECTIONS}/{connection}"
    assert by_worker(person, work) == []

    before = len(person.log())
    consent = {"consent_id": ask_to_share(person, connection)}
    [asked] = person.log()[before:]
    assert asked.action == "investments_started"
    plaid.item().consented.add("investments")
    shared = Activity.INVESTMENTS_SHARED
    person.once("POST", f"{url}/investments", 200, consent, shared, connection)
    assert by_worker(person, work) == []

    # The bank gives the account a new ID, so the owner is asked about it.
    renamed = account(CHECKING | {"account_id": "chk-2", "name": "Kestrel Fund"})
    plaid.item().accounts[0] = renamed
    # The bank worked all the time, so nothing was resumed.
    answer = person.does("POST", f"{url}/resume", 200)
    [copy] = answer["possible_copies"]
    question = f"{url}/possible-copies/{copy['id']}"
    [old] = copy["may_be"]
    answered = (Activity.COPY_ANSWERED, copy["id"])
    person.does("POST", question, 200, {"same_as": old}, answered)
    person.does("POST", question, 404, {"same_as": old})
    assert by_worker(person, work) == []
    changed = Activity.COPY_ANSWER_CHANGED
    person.once("PUT", question, 200, {"same_as": None}, changed, copy["id"])
    # Back to the answer that it has, so there is nothing to carry out.
    person.once("PUT", question, 200, {"same_as": old}, changed, copy["id"])
    assert by_worker(person, work) == []
    person.once("PUT", question, 200, {"same_as": None}, changed, copy["id"])
    assert by_worker(person, work) == ["copy_change_done"]
    assert by_worker(person, work) == []

    resumed = Activity.BANK_RESUMED
    # The bank wants a new sign-in. The worker notices, and so does a try to resume.
    plaid.item().error = "ITEM_LOGIN_REQUIRED"
    make_due(person.engine)
    assert by_worker(person, work) == ["bank_needs_sign_in"]
    person.does("POST", f"{url}/resume", 409)
    person.does("POST", f"{url}/link-token", 200)
    plaid.item().error = None
    person.once("POST", f"{url}/resume", 200, None, resumed, connection)

    # The bank is down for longer than we try.
    plaid.down = {"/accounts/get"}
    written = []
    for _ in range(len(RETRY_DELAYS) + 1):
        make_due(person.engine)
        written += by_worker(person, work)
    assert written == ["bank_paused"]
    plaid.down = set()
    plaid.item().error = "ITEM_LOGIN_REQUIRED"
    needed = Activity.BANK_NEEDS_SIGN_IN
    person.once("POST", f"{url}/resume", 409, None, needed, connection)
    plaid.item().error = None
    person.once("POST", f"{url}/resume", 200, None, resumed, connection)

    # The person shares one more account there, while the bank works.
    card = CARD | {"name": "Orchid Reserve three"}
    plaid.item().accounts.append(account(card))
    added = Activity.BANK_ACCOUNTS_ADDED
    person.once("POST", f"{url}/resume", 200, None, added, connection)
    return str(connection)


def test_everything_a_person_does_is_logged_once(
    admin: Engine,  # noqa: F811
    person: Person,
    plaid: FakePlaid,  # noqa: F811
    bank: object,  # noqa: F811
    deliver: Worker,  # noqa: F811
) -> None:
    """The whole story, from the first request to the deletion."""
    person.does("GET", "/v1/accounts", 200, None, (Activity.SIGNED_IN, None))
    own_accounts(person)
    a_card(person)
    a_passkey(person)
    connection = banks(person, plaid, deliver)

    list_ = person.confirm("export")
    body = {"confirmation_id": list_, "format": "csv"}
    url = "/v1/transactions/download"
    downloaded = (Activity.TRANSACTIONS_DOWNLOADED, list_)
    person.does("POST", url, 200, body, downloaded, with_code=True)
    person.does("POST", url, 403, body, with_code=True)
    everything = person.confirm("export")
    body = {"confirmation_id": everything}
    downloaded = (Activity.DATA_DOWNLOADED, everything)
    person.does("POST", "/v1/me/export", 200, body, downloaded, with_code=True)

    proof = person.confirm("disconnect", connection)
    url = f"{CONNECTIONS}/{connection}"
    gone = (Activity.BANK_DISCONNECTED, connection)
    options: dict[str, Any] = {"with_code": True, "confirmation_id": proof}
    person.does("DELETE", url, 202, None, gone, **options)
    person.does("DELETE", url, 202, None, **options)
    assert by_worker(person, deliver) == ["bank_access_ended"]

    # A bank that ended the access by itself, noticed when the owner tries it.
    savings = {"account_id": "sav", "name": "Savings", "mask": "0009"}
    second = link(person, plaid, savings)["id"]
    kept = dict(plaid.items)
    plaid.items.clear()
    ended = Activity.BANK_ACCESS_ENDED
    person.once("POST", f"{CONNECTIONS}/{second}/resume", 409, None, ended, second)
    plaid.items = kept

    proof = person.confirm("delete")
    asked = (Activity.DELETION_REQUESTED, None)
    options = {"with_code": True, "confirmation_id": proof}
    person.does("DELETE", "/v1/me", 202, None, asked, **options)
    # The first run ends the bank's access, and the second one deletes the rest.
    deliver()
    deliver()
    assert person.log() == []

    done = {
        name: found
        for name, found in person.seen.items()
        if not isinstance(EXPECTED[name], str)
    }
    tested_below = {
        "/possible-copies/{copy_id}": Activity.COPY_SETTLED,
        "/resume": Activity.COPY_CHANGE_DROPPED,
        "/link-token": Activity.BANK_ACCESS_ENDED,
        "/investments/link-token": Activity.BANK_ACCESS_ENDED,
        "/investments": Activity.BANK_ACCESS_ENDED,
    }
    for name, action in tested_below.items():
        done[f"POST /v1/connections/{{connection_id}}{name}"].add(action)
    done["POST /v1/connections"].add(Activity.BANK_LINK_NOT_KEPT)
    assert done == {n: e for n, e in EXPECTED.items() if not isinstance(e, str)}


@pytest.mark.parametrize(
    "path", ["link-token", "investments/link-token", "investments"]
)
def test_the_end_of_access_is_logged_wherever_it_is_noticed(
    person: Person,
    plaid: FakePlaid,  # noqa: F811
    bank: object,  # noqa: F811
    path: str,
) -> None:
    connection = link(person, plaid, CHECKING, BROKERAGE)["id"]
    url = f"{CONNECTIONS}/{connection}"
    consent = ask_to_share(person, connection)
    terms = person.request("GET", f"{CONNECTIONS}/consent/investments", 200)
    bodies: dict[str, dict[str, str]] = {
        "investments/link-token": {"consent_version": terms["version"]},
        "investments": {"consent_id": consent},
    }
    plaid.items.clear()
    before = len(person.log())
    person.request("POST", f"{url}/{path}", 409, bodies.get(path))
    last = person.log()[before:][-1]
    assert (last.action, str(last.record_id)) == ("bank_access_ended", connection)
    person.request("POST", f"{url}/{path}", 409, bodies.get(path))
    actions = [event.action for event in person.log()]
    assert actions.count("bank_access_ended") == 1


def test_a_link_that_is_ended_again_at_once_is_logged(
    person: Person,
    plaid: FakePlaid,  # noqa: F811
    bank: object,  # noqa: F811
) -> None:
    link(person, plaid, CHECKING)
    body = plaid.sign_in(CHECKING) | {"consent_id": agree(person)}
    body["accounts"] = [{"name": "Something else", "mask": "9999"}]
    refused = (Activity.BANK_LINK_NOT_KEPT, None)
    person.does("POST", CONNECTIONS, 409, body, refused)
    assert len(plaid.items) == 1

    # Plaid accepts this one, but can't say anything about it.
    plaid.down = {"/item/get"}
    body = plaid.sign_in(CHECKING) | {"consent_id": agree(person)}
    body["accounts"] = [{"name": "Something else", "mask": "9999"}]
    person.does("POST", CONNECTIONS, 409, body, refused)
    assert len(plaid.items) == 1


def test_the_last_question_settles_itself(
    person: Person,
    plaid: FakePlaid,  # noqa: F811
    bank: object,  # noqa: F811
    deliver: Worker,  # noqa: F811
) -> None:
    """Of two accounts that may be the same one, the other is a new one."""
    connection = link(person, plaid, CHECKING)["id"]
    deliver()
    url = f"{CONNECTIONS}/{connection}"
    plaid.item().accounts = [
        account(CHECKING | {"account_id": id_, "name": name})
        for id_, name in (("a", "Main"), ("b", "Second"))
    ]
    copies = person.request("POST", f"{url}/resume", 200)["possible_copies"]
    first, second = copies
    [old] = first["may_be"]
    person.does(
        "POST",
        f"{url}/possible-copies/{first['id']}",
        200,
        {"same_as": old},
        (Activity.COPY_ANSWERED, first["id"]),
        (Activity.COPY_SETTLED, second["id"]),
    )


def test_a_change_that_is_no_longer_possible_is_logged(
    person: Person,
    plaid: FakePlaid,  # noqa: F811
    bank: object,  # noqa: F811
    deliver: Worker,  # noqa: F811
) -> None:
    connection = link(person, plaid, CHECKING)["id"]
    deliver()
    url = f"{CONNECTIONS}/{connection}"
    plaid.item().accounts = [account(CHECKING | {"account_id": "a", "name": "Main"})]
    [copy] = person.request("POST", f"{url}/resume", 200)["possible_copies"]
    question = f"{url}/possible-copies/{copy['id']}"
    person.request("POST", question, 200, {"same_as": None})
    deliver()
    [old] = copy["may_be"]
    person.request("PUT", question, 200, {"same_as": old})
    # The bank lists the old account again before the worker gets to it.
    plaid.item().accounts.append(account(CHECKING))
    with person.engine.begin() as conn:
        conn.execute(
            text("UPDATE possible_copies SET may_be = ARRAY[gen_random_uuid()]")
        )
    assert by_worker(person, deliver) == ["copy_change_dropped"]


def test_a_change_that_a_new_account_id_overtakes_is_logged(
    person: Person,
    plaid: FakePlaid,  # noqa: F811
    bank: object,  # noqa: F811
    deliver: Worker,  # noqa: F811
) -> None:
    connection = link(person, plaid, CHECKING)["id"]
    deliver()
    url = f"{CONNECTIONS}/{connection}"
    plaid.item().accounts = [account(CHECKING | {"account_id": "a", "name": "Main"})]
    [copy] = person.request("POST", f"{url}/resume", 200)["possible_copies"]
    question = f"{url}/possible-copies/{copy['id']}"
    person.request("POST", question, 200, {"same_as": None})
    deliver()
    [old] = copy["may_be"]
    person.request("PUT", question, 200, {"same_as": old})
    # The account gets one more ID before the worker carries that out.
    plaid.item().accounts = [account(CHECKING | {"account_id": "b", "name": "Main"})]
    dropped = (Activity.COPY_CHANGE_DROPPED, copy["id"])
    person.does("POST", f"{url}/resume", 200, None, dropped)
    assert by_worker(person, deliver) == []


def test_one_repair_is_logged_once(
    person: Person,
    plaid: FakePlaid,  # noqa: F811
    bank: object,  # noqa: F811
    deliver: Worker,  # noqa: F811
) -> None:
    """The bank's message and the page both report it, in either order."""
    connection = link(person, plaid, CHECKING)["id"]
    deliver()
    resume = f"{CONNECTIONS}/{connection}/resume"

    def message() -> None:
        with person.engine.begin() as conn:
            add_job(conn, person.owner, UUID(connection), JobCause.REPAIRED)
        deliver()

    for message_first in (True, False):
        plaid.item().error = "ITEM_LOGIN_REQUIRED"
        make_due(person.engine)
        assert by_worker(person, deliver) == ["bank_needs_sign_in"]
        plaid.item().error = None
        if message_first:
            assert by_worker(person, message) == ["bank_resumed"]
            person.does("POST", resume, 200)
        else:
            resumed = (Activity.BANK_RESUMED, connection)
            person.does("POST", resume, 200, None, resumed)
            assert by_worker(person, message) == []


def test_sharing_investments_with_a_paused_bank_resumes_it(
    person: Person,
    plaid: FakePlaid,  # noqa: F811
    bank: object,  # noqa: F811
    deliver: Worker,  # noqa: F811
) -> None:
    connection = link(person, plaid, CHECKING, BROKERAGE)["id"]
    deliver()
    consent = {"consent_id": ask_to_share(person, connection)}
    plaid.item().consented.add("investments")
    set_state(person.engine, "paused")
    person.does(
        "POST",
        f"{CONNECTIONS}/{connection}/investments",
        200,
        consent,
        (Activity.BANK_RESUMED, connection),
        (Activity.INVESTMENTS_SHARED, connection),
    )


def test_the_log_says_whether_the_end_of_access_was_confirmed(
    person: Person,
    plaid: FakePlaid,  # noqa: F811
    bank: object,  # noqa: F811
    deliver: Worker,  # noqa: F811
) -> None:
    # The bank ended it by itself, and the worker notices.
    link(person, plaid, CHECKING)
    deliver()
    plaid.items.clear()
    make_due(person.engine)
    assert by_worker(person, deliver) == ["bank_access_ended"]
    # Nobody answers when we ask to end it.
    connection = link(person, plaid, BROKERAGE)["id"]
    deliver()
    disconnect(person.engine, connection)
    plaid.down = {"/item/remove"}
    written = []
    for _ in range(len(RETRY_DELAYS) + 1):
        make_due(person.engine)
        written += by_worker(person, deliver)
    assert written == ["bank_end_unconfirmed"]


def test_a_run_that_was_overtaken_logs_nothing(
    person: Person,
    plaid: FakePlaid,  # noqa: F811
    bank: object,  # noqa: F811
    deliver: Worker,  # noqa: F811
) -> None:
    connection = link(person, plaid, CHECKING)["id"]
    deliver()
    with owner_transaction(private_engine(), person.owner) as conn:
        seen = load_health(conn, person.owner, UUID(connection))
        assert resume_connection(conn, person.owner, UUID(connection))
    before = person.log()
    with owner_transaction(private_engine(), person.owner) as conn:
        state = ConnectionState.REAUTH_REQUIRED
        record_ended(conn, person.owner, UUID(connection), seen, state)
    assert person.log() == before


def test_a_first_request_that_is_refused_is_a_sign_in(person: Person) -> None:
    missing = f"/v1/accounts/{uuid4()}"
    signed_in = (Activity.SIGNED_IN, None)
    person.does("PATCH", missing, 404, {"name": "Main"}, signed_in)
    person.does("PATCH", missing, 404, {"name": "Main"})


def test_requests_that_arrive_together_are_one_sign_in(person: Person) -> None:
    """The other ones wait for the first only until its sign-in is stored."""
    together = Barrier(4)

    def first(_: int) -> None:
        together.wait()
        with verified_transaction(
            private_engine(), ISSUER, UUID(int=1), person.session, by_passkey=False
        ):
            # All of them are inside at the same time.
            together.wait(timeout=20)

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(first, range(4)))
    assert [event.action for event in person.log()] == ["signed_in"]


def test_each_session_is_one_sign_in(person: Person) -> None:
    for _ in range(3):
        person.request("GET", "/v1/accounts", 200)
    assert [event.action for event in person.log()] == ["signed_in"]
    second = UUID(int=555)
    with person.engine.begin() as conn:
        conn.execute(
            text("INSERT INTO auth.sessions VALUES (:id, :user, NULL, now(), NULL)"),
            {"id": second, "user": UUID(int=1)},
        )
    person.session = second
    person.request("GET", "/v1/accounts", 200)
    person.request("GET", "/v1/transactions", 200)
    log = person.log()
    assert [event.action for event in log] == ["signed_in"] * 2
    # Whoever reads the log or an export learns no session.
    assert not {UUID(int=101), second} & {e for event in log for e in tuple(event)}


def test_nothing_private_can_be_stored(
    admin: Engine,  # noqa: F811
    person: Person,
    plaid: FakePlaid,  # noqa: F811
    bank: object,  # noqa: F811
    deliver: Worker,  # noqa: F811
) -> None:
    person.request("GET", "/v1/accounts", 200)
    own_accounts(person)
    banks(person, plaid, deliver)
    log = person.log()
    assert len(log) > 20
    # Times and random IDs are left out, because "0001" can occur in them by chance.
    everything = repr([(event.action, event.written_by) for event in log])
    stored = repr([rows(admin, model) for model in Base.__subclasses__()])
    for secret in (*NAMES, "731.55", "845.21", "61.27", "Harbor", "0001"):
        assert secret not in everything
    assert SHOP in stored and "845.21" in stored and "Harbor" in stored

    # There is no other column, and the only text is a name from the list in the code.
    columns = sa.inspect(admin).get_columns("activity_events")
    assert {c["name"]: str(c["type"]) for c in columns} == {
        "owner_id": "UUID",
        "id": "UUID",
        "happened_at": "TIMESTAMP",
        "action": "VARCHAR",
        "record_id": "UUID",
        "written_by": "VARCHAR",
    }
    for value in (
        "12.34",
        SHOP,
        "a@example.test",
        "10.0.0.1",
        "file.csv",
        "",
        "x" * 41,
    ):
        with (
            pytest.raises(sa.exc.IntegrityError, match="activity_name"),
            admin.begin() as conn,
        ):
            conn.execute(
                sa.insert(ActivityEvent).values(
                    owner_id=person.owner, id=uuid4(), action=value
                )
            )


def test_an_event_and_its_change_are_stored_together(
    admin: Engine,  # noqa: F811
    person: Person,
) -> None:
    person.request("GET", "/v1/accounts", 200)
    with admin.begin() as conn:
        conn.exec_driver_sql("REVOKE INSERT ON activity_events FROM finance_private")
        conn.exec_driver_sql(
            "REVOKE INSERT (owner_id, id, action, record_id) "
            "ON activity_events FROM finance_private"
        )
    new = str(uuid4())
    body = {"request_id": new, "name": "A", "kind": "checking", "currency": "USD"}
    person.does("POST", "/v1/accounts", 503, body)
    assert UUID(new) not in {row.id for row in rows(admin, AccountRow)}


def test_the_app_can_only_add_events_of_its_own_owner(
    admin: Engine,  # noqa: F811
    person: Person,
    owners: dict[int, UUID],  # noqa: F811
    deliver: Worker,  # noqa: F811
) -> None:
    worker = service_engine(WORKER, os.environ["WORKER_DB_PASSWORD"])
    other = owners[2]
    with admin.begin() as conn:
        record_activity(conn, other, Activity.ACCOUNT_ADDED, uuid4())
    person.request("GET", "/v1/accounts", 200)
    event = ActivityEvent
    for engine, writer in ((private_engine(), "app"), (worker, "worker")):
        with owner_transaction(engine, person.owner) as conn:
            record_activity(conn, person.owner, Activity.BANK_RESUMED, uuid4())
        assert person.log()[-1].written_by == writer
        refused: list[sa.Executable] = [
            sa.update(event).values(action="signed_in"),
            sa.update(event).values(happened_at=sa.func.now()),
            sa.insert(event).values(
                owner_id=person.owner, id=uuid4(), action="a", written_by="worker"
            ),
            sa.insert(event).values(
                owner_id=person.owner,
                id=uuid4(),
                action="a",
                happened_at=sa.func.now(),
            ),
            sa.insert(event).values(owner_id=other, id=uuid4(), action="a"),
        ]
        if engine is not worker:
            refused.append(sa.delete(event))
        for statement in refused:
            with (
                pytest.raises(
                    sa.exc.ProgrammingError, match="permission denied|row-level"
                ),
                owner_transaction(engine, person.owner) as conn,
            ):
                conn.execute(statement)
        # It sees one owner. The worker deletes only for one who asked for it.
        with owner_transaction(engine, person.owner) as conn:
            assert set(conn.scalars(select(event.owner_id))) == {person.owner}
            if engine is worker:
                assert conn.execute(sa.delete(event)).rowcount == 0
    with admin.connect() as conn:
        assert len(events_of(conn, other)) == 1
    worker.dispose()


def test_events_go_after_a_year(
    admin: Engine,  # noqa: F811
    person: Person,
    owners: dict[int, UUID],  # noqa: F811
    deliver: Worker,  # noqa: F811
) -> None:
    ages = (timedelta(days=364), timedelta(days=367), timedelta(days=900))
    with admin.begin() as conn:
        for owner in owners.values():
            for age in ages:
                conn.execute(
                    sa.insert(ActivityEvent).values(
                        owner_id=owner,
                        id=uuid4(),
                        action="account_added",
                        happened_at=sa.func.now() - age,
                    )
                )
    deliver()
    for owner in owners.values():
        with admin.connect() as conn:
            assert len(events_of(conn, owner)) == 1


def test_a_deleted_owner_leaves_no_event(
    admin: Engine,  # noqa: F811
    person: Person,
    owners: dict[int, UUID],  # noqa: F811
    plaid: FakePlaid,  # noqa: F811
    bank: object,  # noqa: F811
    deliver: Worker,  # noqa: F811
) -> None:
    """Also not one about the end of the bank's access, which comes later."""
    with admin.begin() as conn:
        record_activity(conn, owners[2], Activity.ACCOUNT_ADDED, uuid4())
    link(person, plaid, CHECKING)
    deliver()
    plaid.down = {"/item/remove"}
    proof = person.confirm("delete")
    person.request("DELETE", "/v1/me", 202, with_code=True, confirmation_id=proof)
    deliver()
    assert rows(admin, ProviderConnection)
    assert person.log() == []
    plaid.down = set()
    make_due(admin)
    deliver()
    deliver()
    assert not rows(admin, ProviderConnection) and person.log() == []
    with admin.connect() as conn:
        assert len(events_of(conn, owners[2])) == 1


def test_an_older_worker_can_still_delete_an_owner(
    admin: Engine,  # noqa: F811
    person: Person,
    deliver: Worker,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """After going back, the table stays, and that worker does not know it."""
    person.request("GET", "/v1/accounts", 200)
    proof = person.confirm("delete")
    person.request("DELETE", "/v1/me", 202, with_code=True, confirmation_id=proof)
    assert person.log()
    older = erasure._owned() - {"activity_events"}
    monkeypatch.setattr(erasure, "_owned", lambda: older)
    deliver()
    assert person.log() == []
    [record] = rows(admin, Erasure)
    assert record.completed_at


def test_the_command_shows_one_person(
    person: Person,
    owners: dict[int, UUID],  # noqa: F811
    capsys: pytest.CaptureFixture[str],
) -> None:
    from database import activity

    body = {"name": "A", "kind": "checking", "currency": "USD"}
    ids = [str(uuid4()) for _ in range(2)]
    for id_ in ids:
        person.request("POST", "/v1/accounts", 201, body | {"request_id": id_})
    activity.main([str(person.owner)])
    lines = capsys.readouterr().out.splitlines()
    assert [line.split()[2:] for line in lines] == [
        ["app", "signed_in"],
        ["app", "account_added", ids[0]],
        ["app", "account_added", ids[1]],
    ]
    activity.main([str(owners[2])])
    assert capsys.readouterr().out == "No events of this person.\n"


def access(engine: Engine) -> list[str]:
    """What the logins may do with the log and the openings, the policies there, and the
    functions that delete what is too old."""
    names = "activity_events page_openings page_totals cost_months "
    names += "deleted_account_costs banks bank_months update_months"
    tables = str(tuple(names.split()))
    with engine.connect() as conn:
        return sorted(
            conn.scalars(
                text(f"""
                SELECT concat_ws(' ', table_name, grantee, privilege_type, column_name)
                FROM information_schema.column_privileges WHERE table_name IN {tables}
                UNION ALL SELECT concat_ws(' ', table_name, grantee, privilege_type)
                FROM information_schema.table_privileges WHERE table_name IN {tables}
                UNION ALL SELECT concat_ws(' ', tablename, policyname, permissive,
                    roles::text, cmd, qual, with_check)
                FROM pg_policies WHERE tablename IN {tables}
                UNION ALL SELECT concat_ws(' ', nspname, nspacl::text)
                FROM pg_namespace WHERE nspname = 'finance_costs'
                UNION ALL SELECT concat_ws(' ', regexp_replace(
                    pg_get_functiondef(p.oid), '\\s+', ' ', 'g'), p.proacl::text)
                FROM pg_proc p WHERE p.proname IN
                    ('expire_activity', 'expire_pages', 'keep_costs')
                """)
            )
        )


def test_an_update_gives_the_same_access_as_a_new_login(
    admin: Engine,  # noqa: F811
    person: Person,
    deliver: Worker,  # noqa: F811
) -> None:
    person.request("GET", "/v1/accounts", 200)
    fresh = access(admin)
    assert all(any(f"expire_{n}" in x for x in fresh) for n in ("activity", "pages"))
    command.downgrade(CONFIG, "0018")
    assert access(admin) == []
    upgrade_with_log(admin)
    command.check(CONFIG)
    assert access(admin) == fresh
    person.request("GET", "/v1/accounts", 200)
    deliver()
