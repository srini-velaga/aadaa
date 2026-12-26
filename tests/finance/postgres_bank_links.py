"""How many banks a person can link, ADR 0029. Run by make check-database."""

import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
import sqlalchemy as sa
from alembic import command
from fastapi.testclient import TestClient
from finance_api import app
from financial_core.connections import UNUSED_SIGN_INS
from postgres import admin  # noqa: F401
from postgres_linking import (  # noqa: F401
    BROKERAGE,
    CARD,
    CHECKING,
    CONNECTIONS,
    FakePlaid,
    Send,
    agree,
    ask_to_share,
    bank,
    deliver,
    disconnect,
    keys,
    link,
    plaid,
    rows,
    send,
    set_state,
    wait_for_locks,
)
from postgres_overview import owners  # noqa: F401
from postgres_sync import CONFIG, upgrade_with_log
from sqlalchemy import Engine

from database import linking
from database.ledger import lock_ledger
from database.models import BankConsent, ProviderConnection
from database.private import private_engine

DOCS = Path(__file__).parents[2] / "docs"
ADR, ALERTS = DOCS / "adr/0029-free-bank-links.md", DOCS / "alerts.md"
SQL = re.compile(r"```sql\n(.*?)```", re.S)
GIVE_ONE, FOR_THE_OWNER, GRANT = SQL.findall(ADR.read_text())
EMAIL = "person@example.com"
LINK_TOKEN = f"{CONNECTIONS}/link-token"


def fill(send: Send, plaid: FakePlaid, count: int, user: int = 1) -> list[str]:  # noqa: F811
    """Link that many banks, which share no account. Return their IDs."""
    masks = ({"mask": f"{n}{user}77"} for n in range(count))
    return [
        link(send, plaid, CHECKING | mask, CARD | mask, user=user)["id"]
        for mask in masks
    ]


def links(send: Send, user: int = 1) -> tuple[int, int]:  # noqa: F811
    found = send(user, "GET", f"{CONNECTIONS}/links", 200)
    return found["used"], found["limit"]


def refused(send: Send, user: int = 1) -> dict[str, Any]:  # noqa: F811
    version = send(user, "GET", f"{CONNECTIONS}/consent", 200)["version"]
    answer = send(user, "POST", LINK_TOKEN, 409, {"consent_version": version})
    assert isinstance(answer, dict)
    return answer


def run(engine: Engine, statement: str, user: int) -> list[int]:
    """Run a statement of the ADR for this person, as in Supabase's SQL editor."""
    with engine.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE auth.users ADD IF NOT EXISTS email text")
        name = sa.text("UPDATE auth.users SET email = :email WHERE id = :id")
        conn.execute(name, {"email": f"user{user}@example.test", "id": UUID(int=user)})
        assert statement.count(EMAIL) == 1
        done = statement.replace(EMAIL, f"user{user}@example.test")
        return list(conn.exec_driver_sql(done).scalars())


def test_the_fourth_bank_is_refused_before_plaid_opens(
    admin: Engine,  # noqa: F811
    send: Send,  # noqa: F811
    plaid: FakePlaid,  # noqa: F811
) -> None:
    assert links(send) == (0, 3)
    # Started twice and never finished.
    agree(send)
    agree(send)
    assert links(send) == (0, 3)
    # Two accounts at one bank are one link.
    fill(send, plaid, 2)
    assert links(send) == (2, 3)
    fill(send, plaid, 1, user=2)
    link(send, plaid, BROKERAGE)
    assert links(send) == (3, 3)
    consents, calls = len(rows(admin, BankConsent)), len(plaid.calls)
    answer = refused(send)
    assert answer["limit_reached"] and not answer["start_again"]
    assert (len(rows(admin, BankConsent)), len(plaid.calls)) == (consents, calls)
    # Somebody else's links are their own.
    assert links(send, 2) == (1, 3)
    agree(send, 2)


def test_only_a_linked_bank_uses_a_link(
    admin: Engine,  # noqa: F811
    send: Send,  # noqa: F811
    plaid: FakePlaid,  # noqa: F811
) -> None:
    body = plaid.sign_in(CHECKING) | {"consent_id": agree(send)}
    plaid.down = {"/accounts/get"}
    send(1, "POST", CONNECTIONS, 503, body)
    plaid.down = set()
    assert links(send) == (0, 3) and not plaid.items
    body = plaid.sign_in(CHECKING) | {"consent_id": agree(send)}
    first = send(1, "POST", CONNECTIONS, 201, body)
    # The page repeats a request whose answer was lost.
    assert send(1, "POST", CONNECTIONS, 201, body)["id"] == first["id"]
    duplicate = plaid.sign_in(CHECKING) | {"consent_id": agree(send)}
    assert not send(1, "POST", CONNECTIONS, 409, duplicate)["limit_reached"]
    assert links(send) == (1, 3)
    fill(send, plaid, 2)
    # Also once every link is used.
    assert send(1, "POST", CONNECTIONS, 201, body)["id"] == first["id"]
    assert links(send) == (3, 3)


def test_a_broken_or_disconnected_bank_keeps_its_link(
    admin: Engine,  # noqa: F811
    send: Send,  # noqa: F811
    plaid: FakePlaid,  # noqa: F811
    deliver: Callable[[], None],  # noqa: F811
) -> None:
    broken = link(send, plaid, BROKERAGE)["id"]
    set_state(admin, "reauth_required")
    left, ended = fill(send, plaid, 2)
    disconnect(admin, left)
    deliver()
    [item] = [i for i in plaid.items.values() if i.accounts[0]["account_id"] == "ira"]
    item.error = "ITEM_LOGIN_REQUIRED"
    send(1, "POST", f"{CONNECTIONS}/{broken}/resume", 409)
    # Access to the last one ended at the bank, so it cannot be repaired.
    del plaid.items[next(t for t, i in plaid.items.items() if i is not item)]
    send(1, "POST", f"{CONNECTIONS}/{ended}/resume", 409)
    states = {str(r.id): r.state for r in rows(admin, ProviderConnection)}
    assert states == {
        broken: "reauth_required",
        left: "disconnected",
        ended: "disconnected",
    }
    assert links(send) == (3, 3)
    assert refused(send)["limit_reached"]

    # A repair and more data from a linked bank stay possible.
    send(1, "POST", f"{CONNECTIONS}/{broken}/link-token", 200)
    item.error = None
    send(1, "POST", f"{CONNECTIONS}/{broken}/resume", 200)
    consent = ask_to_share(send, broken)
    send(1, "POST", f"{CONNECTIONS}/{broken}/investments", 200, {"consent_id": consent})
    assert links(send) == (3, 3)


def test_two_sign_ins_cannot_both_take_the_last_link(
    admin: Engine,  # noqa: F811
    send: Send,  # noqa: F811
    plaid: FakePlaid,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    token: Callable[..., str],
) -> None:
    fill(send, plaid, 2)
    bodies = [
        plaid.sign_in(shape) | {"consent_id": agree(send)}
        for shape in (BROKERAGE, CARD | {"mask": "9999"})
    ]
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
    assert [answer.status_code for answer in answers] == [201, 409]
    assert answers[1].json()["limit_reached"] and answers[1].json()["start_again"]
    # The other one is gone at Plaid too.
    assert len(rows(admin, ProviderConnection)) == len(plaid.items) == 3
    assert plaid.paths().count("/item/remove") == 1


def test_a_link_can_be_given_back_by_hand(
    admin: Engine,  # noqa: F811
    send: Send,  # noqa: F811
    plaid: FakePlaid,  # noqa: F811
) -> None:
    fill(send, plaid, 3)
    refused(send)
    assert run(admin, GIVE_ONE, 1) == [1]
    assert (links(send), links(send, 2)) == ((3, 4), (0, 3))
    link(send, plaid, BROKERAGE)
    refused(send)
    # Pretend banks do not take from the ten that Plaid's Trial has.
    assert run(admin, FOR_THE_OWNER, 1) == [11]
    assert links(send) == (4, 14)
    with (
        pytest.raises(sa.exc.ProgrammingError, match="permission denied"),
        private_engine().begin() as conn,
    ):
        conn.exec_driver_sql("UPDATE owners SET extra_bank_links = 99")
    with pytest.raises(sa.exc.IntegrityError), admin.begin() as conn:
        conn.exec_driver_sql("UPDATE owners SET extra_bank_links = -1")


def test_links_come_back_if_the_key_is_lost(
    admin: Engine,  # noqa: F811
    send: Send,  # noqa: F811
    plaid: FakePlaid,  # noqa: F811
) -> None:
    # Agreed to, but the bank's window was closed.
    for _ in range(UNUSED_SIGN_INS):
        agree(send)
    left, *_ = fill(send, plaid, 3)
    disconnect(admin, left)
    fill(send, plaid, 1, user=2)
    [block] = [b for b in SQL.findall(ALERTS.read_text()) if "extra_bank_links" in b]
    for _ in range(2):
        with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            conn.exec_driver_sql(block)
    # Not the one that the owner disconnected, and nothing the second time.
    assert (links(send), links(send, 2)) == ((3, 5), (1, 4))
    link(send, plaid, BROKERAGE)


def test_a_lower_number_disconnects_nobody(
    send: Send,  # noqa: F811
    plaid: FakePlaid,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connections = fill(send, plaid, 2)
    monkeypatch.setattr(linking, "FREE_BANK_LINKS", 1)
    assert links(send) == (2, 1)
    refused(send)
    for connection in connections:
        send(1, "POST", f"{CONNECTIONS}/{connection}/resume", 200)
    states = {c["state"] for c in send(1, "GET", CONNECTIONS, 200)}
    assert states == {"active"} and len(plaid.items) == 2


def test_an_update_keeps_everyone_and_needs_one_statement(
    admin: Engine,  # noqa: F811
    send: Send,  # noqa: F811
    plaid: FakePlaid,  # noqa: F811
) -> None:
    fill(send, plaid, 1)
    command.downgrade(CONFIG, "0016")
    upgrade_with_log(admin)
    send(1, "GET", f"{CONNECTIONS}/links", 503)
    # The rest of the site works before the statement has run.
    send(1, "GET", CONNECTIONS, 200)
    with admin.begin() as conn:
        conn.exec_driver_sql(GRANT)
    assert (links(send), links(send, 2)) == ((1, 3), (0, 3))
