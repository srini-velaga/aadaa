"""An owner who changes an answer about a possible copy. Run by make check-database.

Afterwards everything must be as if they had given the new answer at first.
"""

import os
import sys
from datetime import UTC, datetime
from threading import Thread
from typing import Any
from uuid import UUID, uuid4

import finance_worker.jobs as worker
import pytest
import sqlalchemy as sa
from alembic import command
from financial_core.connections import closing_day
from postgres import admin  # noqa: F401
from postgres_changed_accounts import (  # noqa: F401
    RENAMED,
    SAME_ACCOUNT,
    Linked,
    current,
    food,
    linked,
)
from postgres_linking import (  # noqa: F401
    BROKERAGE,
    CHECKING,
    CONNECTIONS,
    ask_to_share,
    bank,
    deliver,
    holding,
    keys,
    plaid,
    rows,
    send,
    set_state,
)
from postgres_overview import owners  # noqa: F401
from postgres_sync import CONFIG
from sqlalchemy import Engine

from database import sync
from database.connection import owner_transaction, service_engine
from database.linking import carry_out_changes
from database.models import (
    AccountRow,
    BalanceSnapshot,
    CategoryOverride,
    HoldingRow,
    HoldingSnapshotRow,
    Observation,
    PossibleCopy,
    ProviderAccountRow,
    SyncJob,
    TransactionRow,
)
from database.provision_worker import WORKER

OLD = [
    food(transaction_id="old", amount=10),
    food(transaction_id="older", date="2026-11-10", amount=20),
]
NEW = [
    food(transaction_id="new", account_id="chk-2", amount=1),
    food(transaction_id="newer", account_id="chk-2", date="2026-11-05", amount=2),
]


def worth(shape: dict[str, Any], amount: float) -> dict[str, Any]:
    return shape | {"balances": {"current": amount, "iso_currency_code": "USD"}}


def change(
    linked: Linked,  # noqa: F811
    copy: str,
    same_as: str | None,
    status: int = 200,
) -> Any:
    url = f"{linked.url}/possible-copies/{copy}"
    return linked.send(1, "PUT", url, status, {"same_as": same_as})


def asked(linked: Linked, *history: dict[str, Any]) -> tuple[str, str]:  # noqa: F811
    """Link an account worth 100, let the bank list one worth 7, and be asked."""
    linked.plaid.history = OLD
    [first] = linked.link(worth(CHECKING, 100))
    linked.report(worth(RENAMED, 7))
    linked.plaid.history = list(history or NEW)
    [copy] = linked.resume()["possible_copies"]
    return first, copy["id"]


def report(linked: Linked) -> Any:  # noqa: F811
    """What the owner sees, day by day."""
    seen = {}
    for name in ("overview?interval=day&start=2026-12-01", "cash-flow"):
        found = linked.send(1, "GET", f"/v1/{name}", 200)
        found.pop("as_of")
        seen[name] = found
    seen["accounts"] = linked.send(1, "GET", "/v1/accounts", 200)
    for one in seen["accounts"]:
        # The bank's balance is saved again each time it is read.
        (one["balance"] or {}).pop("observed_at", None)
        path = f"/v1/accounts/{one['id']}/balances"
        one["balances"] = [
            (b["as_of"], b["amount"]) for b in linked.send(1, "GET", path, 200)
        ]
    return seen


def test_each_answer_can_become_the_other(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
) -> None:
    first, copy = asked(linked)
    done = linked.answer(copy, first)
    [answered] = done["answered_copies"]
    assert (answered["id"], answered["same_as"]) == (copy, first)
    assert (answered["may_be"], answered["changing"]) == ([first], False)
    linked.deliver()
    same = report(linked)
    assert (linked.total()[0], linked.spending()[0]) == ("7", "3")

    # It is another account after all. Nothing moves until the update has run.
    jobs = len(rows(admin, SyncJob))
    [answered] = change(linked, copy, None)["answered_copies"]
    assert (answered["same_as"], answered["changing"]) == (None, True)
    assert len(rows(admin, SyncJob)) == jobs + 1
    assert report(linked) == same
    linked.deliver()
    separate = report(linked)
    assert (linked.total()[0], linked.spending()[0]) == ("107", "33")
    assert set(linked.accounts()) == {first, copy}
    assert current(admin) == {
        "old": UUID(first),
        "older": UUID(first),
        "new": UUID(copy),
        "newer": UUID(copy),
    }
    [connection] = linked.send(1, "GET", CONNECTIONS, 200)
    [answered] = connection["answered_copies"]
    assert (answered["same_as"], answered["changing"]) == (None, False)

    # Back and forth once more ends in the same two places.
    for answer, expected in ((first, same), (None, separate), (first, same)):
        change(linked, copy, answer)
        linked.deliver()
        assert report(linked) == expected
        linked.update()
        assert report(linked) == expected


def test_separate_accounts_can_become_one(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
) -> None:
    first, copy = asked(linked)
    linked.answer(copy, None)
    linked.deliver()
    assert (linked.total()[0], linked.spending()[0]) == ("107", "33")
    plan = {
        "from_account_id": copy,
        "to_account_id": None,
        "amount": "5",
        "due_on": f"{closing_day(datetime.now(UTC))}",
    }
    linked.send(1, "PUT", f"/v1/planned-payments/{uuid4()}", 200, plan)
    change(linked, copy, first)
    linked.deliver()
    assert (linked.total()[0], linked.spending()[0]) == ("7", "3")
    assert linked.accounts() == [first] and linked.source_of(first) == "chk-2"
    # No trace is left of the second one, also not among the archived accounts.
    assert copy not in {str(row.id) for row in rows(admin, AccountRow)}
    # What the owner planned follows.
    [planned] = linked.send(1, "GET", "/v1/cash-projections", 200)["planned"]
    assert planned["from_account_id"] == first
    # Updates go on in the one that stays.
    linked.report(worth(RENAMED, 8))
    linked.plaid.added = [food(transaction_id="next", account_id="chk-2", amount=4)]
    linked.update()
    assert (linked.total()[0], linked.spending()[0]) == ("8", "7")


def test_every_day_has_the_right_balance_afterwards(linked: Linked) -> None:  # noqa: F811
    linked.plaid.history = []
    linked.plaid.updated = "2026-12-10T12:00:00Z"
    [first] = linked.link(worth(CHECKING, 100))
    linked.plaid.updated = "2026-12-12T12:00:00Z"
    linked.report(worth(CHECKING, 110))
    linked.update()
    linked.report(worth(RENAMED, 7))
    [copy] = [c["id"] for c in linked.resume()["possible_copies"]]
    linked.answer(copy, first)
    # The bank's first reading under the new ID is on the same day as the last old one.
    linked.deliver()
    linked.plaid.updated = "2026-12-14T12:00:00Z"
    linked.report(worth(RENAMED, 8))
    linked.update()

    def by_day() -> list[str]:
        path = "/v1/overview?interval=day&start=2026-12-10&end=2026-12-16"
        points = linked.send(1, "GET", path, 200)["history"]
        return [point["amount"] for point in points]

    same = ["100", "100", "7", "7", "8", "8"]
    separate = ["100", "100", "117", "117", "118", "118"]
    assert by_day() == same
    for _ in range(2):
        change(linked, copy, None)
        linked.deliver()
        assert by_day() == separate
        change(linked, copy, first)
        linked.deliver()
        assert by_day() == same


def test_the_old_account_takes_the_next_reading_after_a_split(
    linked: Linked,  # noqa: F811
) -> None:
    linked.plaid.history = []
    [first] = linked.link(worth(CHECKING, 100))
    linked.report(worth(RENAMED, 7))
    [copy] = [c["id"] for c in linked.resume()["possible_copies"]]
    linked.answer(copy, first)
    linked.deliver()
    change(linked, copy, None)
    linked.deliver()
    # The bank lists both now. This is newer than its last reading of the old account,
    # but older than the moment when we saved that one.
    linked.plaid.updated = "2026-12-20T12:10:00Z"
    linked.report(worth(CHECKING, 90), worth(RENAMED, 7))
    linked.update()
    assert linked.total()[0] == "97"


def test_a_change_needs_no_working_bank(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
) -> None:
    first, copy = asked(linked)
    linked.answer(copy, first)
    linked.deliver()
    for state in ("reauth_required", "paused"):
        with admin.begin() as conn:
            conn.exec_driver_sql(
                "UPDATE provider_connections SET next_attempt_at = NULL, state = "
                f"'{state}'"
            )
        calls = len(linked.plaid.calls)
        for answer, total in ((None, "107"), (first, "7")):
            change(linked, copy, answer)
            linked.deliver()
            assert linked.total()[0] == total
        assert len(linked.plaid.calls) == calls


def test_the_owners_answers_follow_their_transactions(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
) -> None:
    """The bank lists the same two purchases under other IDs."""
    history = [
        shape
        | {"transaction_id": f"{shape['transaction_id']}-2", "account_id": "chk-2"}
        for shape in OLD
    ]
    linked.plaid.history = OLD
    [first] = linked.link(worth(CHECKING, 100))
    linked.leave_out("older")
    linked.categorize("old", "shopping")
    linked.report(worth(RENAMED, 7))
    linked.plaid.history = history
    [copy] = [c["id"] for c in linked.resume()["possible_copies"]]
    linked.answer(copy, first)
    linked.deliver()
    assert set(current(admin)) == {"old-2", "older-2"}
    assert linked.spending()[0] == "10"
    for _ in range(2):
        change(linked, copy, None)
        linked.deliver()
        # Those of the first account are its own again.
        assert linked.spending()[0] == "40"
        change(linked, copy, first)
        linked.deliver()
        assert linked.spending()[0] == "10"
        [chosen] = rows(admin, CategoryOverride)
        names = {row.id: row.source_id for row in rows(admin, TransactionRow)}
        assert names[chosen.transaction_id] == "old-2"


def test_transactions_that_a_rule_left_alone_stay_so(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
) -> None:
    """See ADR 0030. The rule began after all of them, in both accounts."""
    first, copy = asked(
        linked,
        *(
            shape
            | {"transaction_id": f"{shape['transaction_id']}-2", "account_id": "chk-2"}
            for shape in OLD
        ),
    )
    linked.answer(copy, first)
    linked.deliver()
    new_ones_only(linked, admin)
    for answer, count in ((None, 4), (first, 2), (None, 4)):
        change(linked, copy, answer)
        linked.deliver()
        items = linked.send(1, "GET", "/v1/transactions", 200)["items"]
        assert [item["rule_category"] for item in items] == [None] * count
    # One that the bank adds later is new.
    linked.plaid.history = [
        *linked.plaid.history,
        food(transaction_id="later", account_id="chk-2"),
    ]
    linked.sync_again()
    items = linked.send(1, "GET", "/v1/transactions", 200)["items"]
    assert [i["rule_category"] for i in items if i["rule_category"]] == ["health"]


def new_ones_only(linked: Linked, admin: Engine) -> None:  # noqa: F811
    """Always use health for the merchant, but not for what is there."""
    [row, *_] = [r for r in rows(admin, TransactionRow) if r.current]
    url = f"/v1/transactions/{row.id}"
    body = {"category": "health", "keyword": row.merchant, "agreed_changes": None}
    linked.send(1, "PUT", f"{url}/category-rule", 200, body)
    # The one that the owner starts from gets it as its own. Take that back, so that
    # only the rule decides about every one.
    linked.send(1, "PUT", f"{url}/category", 200, {"category": None})


def ruled(linked: Linked, admin: Engine) -> set[str]:  # noqa: F811
    items = linked.send(1, "GET", "/v1/transactions", 200)["items"]
    names = {str(r.id): r.source_id for r in rows(admin, TransactionRow)}
    return {names[item["id"]] for item in items if item["rule_category"]}


def renamed(one: dict[str, Any], **changes: Any) -> dict[str, Any]:
    """The same transaction under the account's other ID and one of its own."""
    new = {"transaction_id": f"{one['transaction_id']}-2", "account_id": "chk-2"}
    return one | new | changes


@pytest.mark.parametrize("shape", [SAME_ACCOUNT, RENAMED])
def test_a_rule_for_new_ones_leaves_history_under_another_id_alone(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
    shape: dict[str, Any],
) -> None:
    """See ADR 0030. The bank lists everything again, some of it differently."""
    linked.plaid.history = OLD
    [first] = linked.link(worth(CHECKING, 100))
    new_ones_only(linked, admin)
    # Two that are new under the old ID. The bank reports one of them late.
    since = [
        food(transaction_id="next", date="2026-12-20", amount=1),
        food(transaction_id="late", date="2026-11-20", amount=2),
    ]
    linked.plaid.history = [*OLD, *since]
    linked.sync_again()
    assert ruled(linked, admin) == {"next", "late"}
    again = [renamed(one) for one in (*OLD, *since)]
    # Another amount, and one that the bank did not list before.
    again[1] |= {"amount": 21}
    again += [
        food(transaction_id="unseen", account_id="chk-2", date="2026-11-09"),
        food(transaction_id="new", account_id="chk-2", date="2026-12-21"),
    ]
    linked.report(worth(shape, 7))
    linked.plaid.history = again
    copies = linked.resume()["possible_copies"]
    assert len(copies) == (shape is RENAMED)
    for copy in copies:
        linked.answer(copy["id"], first)
    linked.deliver()
    assert set(current(admin)) == {one["transaction_id"] for one in again}
    assert ruled(linked, admin) == {"next-2", "late-2", "new"}
    # A correction by the bank and a later sync leave both as they are.
    again[3] |= {"amount": 3}
    linked.sync_again()
    linked.plaid.history = [*again, renamed(OLD[0], transaction_id="newest")]
    linked.sync_again()
    assert ruled(linked, admin) == {"next-2", "late-2", "new"}


@pytest.mark.parametrize("gap", [False, True])
def test_a_rule_for_new_ones_when_the_ids_change_one_after_the_other(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
    gap: bool,
) -> None:
    linked.plaid.history = OLD
    linked.link(CHECKING)
    new_ones_only(linked, admin)
    linked.report(SAME_ACCOUNT)
    linked.plaid.history = [one | {"account_id": "chk-2"} for one in OLD]
    linked.resume()
    linked.deliver()
    assert ruled(linked, admin) == set()
    if gap:
        linked.plaid.removed = ["old", "older"]
        linked.update()
        assert not current(admin)
    # One of them is listed differently as well, if we can still tell.
    amount = 20 if gap else 21
    linked.plaid.history = [renamed(OLD[0]), renamed(OLD[1], amount=amount)]
    linked.sync_again()
    assert set(current(admin)) == {"old-2", "older-2"}
    assert ruled(linked, admin) == set()


def test_a_rule_for_new_ones_when_only_some_transactions_get_another_id(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
) -> None:
    linked.plaid.history = OLD
    linked.link(CHECKING)
    new_ones_only(linked, admin)
    linked.report(SAME_ACCOUNT)
    kept = OLD[0] | {"account_id": "chk-2"}
    changed = renamed(OLD[1], amount=21, date="2026-11-11")
    linked.plaid.history = [kept, changed]
    linked.resume()
    linked.deliver()
    # The new history starts a day later, so the first one stays.
    assert set(current(admin)) == {"old", "older", "older-2"}
    assert ruled(linked, admin) == set()


def test_a_rule_for_new_ones_and_two_equal_charges(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
) -> None:
    """The second is new, although it looks like the pending version of the first."""
    linked.plaid.history = OLD
    linked.link(CHECKING)
    linked.report(SAME_ACCOUNT)
    again = [renamed(one) for one in OLD]
    linked.plaid.history = again
    linked.resume()
    linked.deliver()
    # A day that nothing under the first ID had.
    hold = food(transaction_id="hold", account_id="chk-2", date="2026-12-21")
    linked.plaid.history = [*again, hold | {"pending": True}]
    linked.sync_again()
    new_ones_only(linked, admin)
    done = hold | {"transaction_id": "done", "pending_transaction_id": "hold"}
    twin = hold | {"transaction_id": "twin", "pending": True}
    linked.plaid.history = [*again, done, twin]
    linked.sync_again()
    assert set(current(admin)) == {"old-2", "older-2", "done", "twin"}
    assert ruled(linked, admin) == {"twin"}


def test_a_rule_for_new_ones_and_a_version_that_never_counted(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
) -> None:
    """The bank adds and withdraws it in one update, and its amount was another."""
    hold = food(transaction_id="hold", pending=True, amount=5, date="2026-12-10")
    linked.plaid.history = [*OLD, hold]
    linked.link(CHECKING)
    new_ones_only(linked, admin)
    linked.report(SAME_ACCOUNT)
    linked.plaid.history = [renamed(OLD[0])]
    linked.resume()
    linked.deliver()
    late = renamed(hold, amount=6)
    done = late | {
        "transaction_id": "done",
        "pending": False,
        "pending_transaction_id": "hold-2",
    }
    linked.plaid.added = [late, done]
    linked.plaid.removed = ["hold-2"]
    linked.update()
    assert "done" in current(admin) and "hold-2" not in current(admin)
    assert ruled(linked, admin) == set()


def test_a_rule_for_new_ones_and_a_charge_that_posted_in_the_other_account(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
) -> None:
    hold = food(transaction_id="hold", pending=True, date="2026-12-20")
    linked.plaid.history = [*OLD, hold]
    [first] = linked.link(worth(CHECKING, 100))
    new_ones_only(linked, admin)
    linked.report(worth(RENAMED, 7))
    linked.plaid.history = [one | {"account_id": "chk-2"} for one in (*OLD, hold)]
    [copy] = [c["id"] for c in linked.resume()["possible_copies"]]
    linked.answer(copy, None)
    linked.deliver()
    done = renamed(
        hold,
        transaction_id="done",
        pending=False,
        pending_transaction_id="hold",
        date="2026-12-21",
    )
    linked.plaid.history = [*linked.plaid.history[:2], done]
    linked.sync_again()
    change(linked, copy, first)
    linked.deliver()
    assert "done" in current(admin)
    assert ruled(linked, admin) == set()


@pytest.mark.parametrize("known", [False, True])
@pytest.mark.parametrize("together", [False, True])
def test_a_rule_for_new_ones_and_a_charge_that_posts_under_another_id(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
    known: bool,
    together: bool,
) -> None:
    """All versions of it follow the rule, or none does."""
    hold = food(transaction_id="hold", pending=True, amount=5)
    linked.plaid.history = [*OLD, hold] if known else OLD
    linked.link(CHECKING)
    new_ones_only(linked, admin)
    linked.plaid.history = [*OLD, hold]
    linked.sync_again()
    assert ruled(linked, admin) == (set() if known else {"hold"})
    posted = renamed(
        hold,
        transaction_id="done",
        pending=False,
        pending_transaction_id="hold-2",
        # Later than everything from the first ID, or on a day that it had.
        date="2026-12-21" if known else hold["date"],
    )
    again = [renamed(one) for one in (*OLD, hold)]
    linked.report(SAME_ACCOUNT)
    linked.plaid.history = [*again, posted] if together else again
    linked.resume()
    linked.deliver()
    if together:
        assert ruled(linked, admin) == (set() if known else {"done"})
    linked.plaid.history = [*again[:2], posted]
    linked.sync_again()
    assert set(current(admin)) == {"old-2", "older-2", "done"}
    assert ruled(linked, admin) == (set() if known else {"done"})


def test_a_transaction_that_kept_its_id_counts_once(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
) -> None:
    """Then it was the same account, so the owner's change is the mistake."""
    first, copy = asked(linked, *[row | {"account_id": "chk-2"} for row in OLD])
    linked.answer(copy, first)
    linked.deliver()
    linked.leave_out("older")
    assert linked.spending()[0] == "10"
    for answer in (None, first, None, first):
        change(linked, copy, answer)
        linked.deliver()
        assert linked.spending()[0] == "10"
        assert len(current(admin)) == 2


def test_pending_charges_move_with_the_posted_ones(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
) -> None:
    pending = food(transaction_id="hold", account_id="chk-2", pending=True, amount=5)
    first, copy = asked(linked, pending)
    linked.answer(copy, first)
    linked.deliver()
    linked.categorize("hold", "transfer")
    linked.plaid.added = [
        pending
        | {
            "transaction_id": "done",
            "pending": False,
            "pending_transaction_id": "hold",
        }
    ]
    linked.update()
    spent = linked.spending()[0]
    for answer in (None, first):
        change(linked, copy, answer)
        linked.deliver()
        assert linked.spending()[0] == ("30" if answer is None else spent)
        assert "hold" not in current(admin) and "done" in current(admin)


def test_holdings_go_where_they_belong(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
) -> None:
    linked.plaid.history = []
    [first] = linked.link(BROKERAGE)
    consent = ask_to_share(linked.send, linked.url.rsplit("/", 1)[1])
    item = linked.plaid.item()
    item.consented.add("investments")
    item.holdings = [holding("fund", 2.0, 4.0), holding("usd", 2.5, 1.0)]
    linked.send(1, "POST", f"{linked.url}/investments", 200, {"consent_id": consent})
    linked.deliver()

    def quantity(account_id: str) -> str:
        path = f"/v1/accounts/{account_id}/holdings"
        [fund] = linked.send(1, "GET", path, 200)["holdings"]["positions"]
        return str(fund["quantity"])

    assert quantity(first) == "2.0"
    linked.plaid.updated = "2026-12-21T12:00:00Z"
    linked.report(BROKERAGE | {"account_id": "ira-2", "name": "Rollover"})
    item.holdings = [
        shape | {"account_id": "ira-2"}
        for shape in (holding("fund", 1.0, 4.0), holding("usd", 6.5, 1.0))
    ]
    [copy] = [c["id"] for c in linked.resume()["possible_copies"]]
    linked.answer(copy, first)
    linked.deliver()
    assert quantity(first) == "1.0"
    stored = [len(rows(admin, m)) for m in (HoldingSnapshotRow, HoldingRow)]
    set_state(admin, "paused")
    for _ in range(2):
        change(linked, copy, None)
        linked.deliver()
        assert (quantity(first), quantity(copy)) == ("2.0", "1.0")
        change(linked, copy, first)
        linked.deliver()
        assert quantity(first) == "1.0"
    assert [len(rows(admin, m)) for m in (HoldingSnapshotRow, HoldingRow)] == stored


def test_a_transaction_that_moved_elsewhere_counts_once(
    linked: Linked,  # noqa: F811
) -> None:
    """Since the answer, the bank lists a purchase under another account."""
    savings = {"account_id": "sav", "name": "Savings", "mask": "9999"}
    shapes = worth(RENAMED, 7), worth(CHECKING | savings, 1000)
    linked.plaid.history = OLD
    linked.link(worth(CHECKING, 100), shapes[1])
    [first] = [a for a in linked.accounts() if linked.source_of(a) == "chk"]
    linked.report(*shapes)
    linked.plaid.history = [*NEW, OLD[0] | {"account_id": "sav"}]
    [copy] = [c["id"] for c in linked.resume()["possible_copies"]]
    linked.answer(copy, first)
    linked.deliver()
    assert linked.spending()[0] == "13"
    for answer, spent in ((None, "33"), (first, "13"), (None, "33")):
        change(linked, copy, answer)
        linked.deliver()
        assert linked.spending()[0] == spent


def test_crossed_answers_count_everything_once_on_the_way(
    linked: Linked,  # noqa: F811
) -> None:
    twin = CHECKING | {"account_id": "twin"}
    one = food(transaction_id="one", amount=10)
    two = food(transaction_id="two", account_id="twin", amount=100)
    linked.plaid.history = [one, two]
    linked.link(worth(CHECKING, 100), worth(twin, 1000))
    checking, other = sorted(linked.accounts(), key=linked.source_of)
    linked.report(worth(SAME_ACCOUNT, 5), worth(CHECKING | {"account_id": "twin-2"}, 6))
    # The bank keeps the IDs of the transactions.
    linked.plaid.history = [
        one | {"account_id": "chk-2"},
        two | {"account_id": "twin-2"},
    ]
    linked.resume()
    by_source = {r.source_id: str(r.id) for r in rows(linked.engine, PossibleCopy)}
    five, six = by_source["chk-2"], by_source["twin-2"]
    linked.answer(five, other)
    linked.answer(six, checking)
    linked.deliver()
    assert linked.spending()[0] == "110"
    for copy, answer in ((six, None), (five, checking), (six, other)):
        change(linked, copy, answer)
        linked.deliver()
        assert linked.spending()[0] == "110"
        linked.update()
        assert linked.spending()[0] == "110"


def test_an_equal_first_balance_belongs_to_the_new_account(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
) -> None:
    linked.plaid.history = []
    linked.plaid.updated = "2026-12-10T12:00:00Z"
    [first] = linked.link(worth(CHECKING, 100))
    linked.report(worth(RENAMED, 100))
    [copy] = [c["id"] for c in linked.resume()["possible_copies"]]
    linked.answer(copy, first)
    linked.deliver()
    linked.update()
    # A repeated reading is still stored once.
    assert len(rows(admin, Observation)) == 2
    linked.plaid.updated = "2026-12-14T12:00:00Z"
    linked.update()
    set_state(admin, "paused")
    change(linked, copy, None)
    linked.deliver()
    path = "/v1/overview?interval=day&start=2026-12-10&end=2026-12-15"
    points = linked.send(1, "GET", path, 200)["history"]
    assert {point["amount"] for point in points} == {"200"}


def test_a_withdrawn_transaction_gives_its_answer_back(
    linked: Linked,  # noqa: F811
) -> None:
    linked.plaid.history = OLD
    [first] = linked.link(worth(CHECKING, 100))
    linked.leave_out("old")
    linked.report(worth(RENAMED, 7))
    again = OLD[0] | {"transaction_id": "again", "account_id": "chk-2"}
    linked.plaid.history = [again, NEW[1]]
    [copy] = [c["id"] for c in linked.resume()["possible_copies"]]
    linked.answer(copy, first)
    linked.deliver()
    assert linked.spending()[0] == "2"
    linked.plaid.removed = ["again"]
    linked.update()
    change(linked, copy, None)
    linked.deliver()
    # The owner left out "old", and only "older" and "newer" count.
    assert linked.spending()[0] == "22"


def test_a_withdrawn_transaction_does_not_come_back(
    linked: Linked,  # noqa: F811
) -> None:
    """While the accounts were separate, the bank withdrew the new version."""
    again = OLD[0] | {"transaction_id": "again", "account_id": "chk-2"}
    first, copy = asked(linked, again)
    linked.answer(copy, None)
    linked.deliver()
    linked.plaid.history, linked.plaid.removed = [], ["again"]
    linked.update()
    assert linked.spending()[0] == "30"
    change(linked, copy, first)
    linked.deliver()
    # As if it had been one account all along, "older" is from before its new history.
    assert linked.spending()[0] == "20"


def test_combining_covers_the_same_days_as_a_sync(linked: Linked) -> None:  # noqa: F811
    """Two old purchases came more than a month after what the bank lists now."""
    late = food(transaction_id="late", date="2026-12-15", amount=1)
    linked.plaid.history = [*OLD, late]
    [first] = linked.link(worth(CHECKING, 100))
    linked.report(worth(RENAMED, 7))
    linked.plaid.history = [NEW[1]]
    [copy] = [c["id"] for c in linked.resume()["possible_copies"]]
    linked.answer(copy, first)
    linked.deliver()
    assert linked.spending()[0] == "13"
    for answer, spent in ((None, "33"), (first, "13")):
        change(linked, copy, answer)
        linked.deliver()
        assert linked.spending()[0] == spent


def test_an_old_pending_charge_stays_away(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
) -> None:
    hold = food(transaction_id="hold", pending=True, amount=50)
    linked.plaid.history = [*OLD, hold]
    [first] = linked.link(worth(CHECKING, 100))
    linked.report(worth(RENAMED, 7))
    linked.plaid.history = NEW
    [copy] = [c["id"] for c in linked.resume()["possible_copies"]]
    linked.answer(copy, first)
    linked.deliver()
    assert "hold" not in current(admin)
    change(linked, copy, None)
    linked.deliver()
    assert set(current(admin)) == {"old", "older", "new", "newer"}


def test_a_pending_charge_that_was_never_replaced_goes_too(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
) -> None:
    """The bank has no posted purchase under the new ID, so no sync hid the charge."""
    hold = food(transaction_id="hold", pending=True, amount=50)
    linked.plaid.history = [*OLD, hold]
    [first] = linked.link(worth(CHECKING, 100))
    linked.report(worth(RENAMED, 7))
    linked.plaid.history = []
    [copy] = [c["id"] for c in linked.resume()["possible_copies"]]
    linked.answer(copy, first)
    linked.deliver()
    assert "hold" in current(admin)
    change(linked, copy, None)
    linked.deliver()
    assert set(current(admin)) == {"old", "older"}


@pytest.mark.parametrize("at_first", [True, False])
def test_a_choice_follows_a_charge_that_posted_under_the_new_id(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
    at_first: bool,
) -> None:
    hold = food(transaction_id="hold", pending=True, amount=50)
    linked.plaid.history = [*OLD, hold]
    [first] = linked.link(worth(CHECKING, 100))
    linked.leave_out("hold")
    linked.report(worth(RENAMED, 7))
    done = {"transaction_id": "done", "pending_transaction_id": "hold"}
    linked.plaid.history = [food(account_id="chk-2", amount=50, **done)]
    [copy] = [c["id"] for c in linked.resume()["possible_copies"]]
    linked.answer(copy, first if at_first else None)
    linked.deliver()
    if not at_first:
        change(linked, copy, first)
        linked.deliver()
    assert "hold" not in current(admin)
    assert linked.spending()[0] == "20"


def test_many_kept_transactions_are_combined_in_batches(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
) -> None:
    """The bank kept every transaction ID, so both accounts hold each of them."""
    linked.plaid.history = [food(transaction_id=f"t{i}", amount=1) for i in range(60)]
    [first] = linked.link(worth(CHECKING, 100))
    linked.report(worth(RENAMED, 7))
    linked.plaid.history = [
        row | {"account_id": "chk-2"} for row in linked.plaid.history
    ]
    [copy] = [c["id"] for c in linked.resume()["possible_copies"]]
    linked.answer(copy, None)
    linked.deliver()
    assert set(current(admin).values()) == {UUID(copy)}
    change(linked, copy, first)
    statements: list[str] = []

    def count(*args: Any) -> None:
        statements.append(args[2])

    sa.event.listen(Engine, "before_cursor_execute", count)
    try:
        linked.deliver()
    finally:
        sa.event.remove(Engine, "before_cursor_execute", count)
    assert len(statements) < 300
    assert len(current(admin)) == 60
    assert set(current(admin).values()) == {UUID(first)}
    assert linked.spending()[0] == "60"


def test_a_change_is_not_missed_by_a_job_that_starts_just_then(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first, copy = asked(linked)
    linked.answer(copy, first)
    linked.deliver()
    set_state(admin, "paused")
    change(linked, copy, first)  # Leaves a job that waits to start.
    # The package exports a router under the module's name.
    api = sys.modules["finance_api.linking"]
    load, jobs = vars(api)["_connection"], []

    def slow(*args: Any) -> Any:
        """The job starts after the change was stored and before it is committed."""
        monkeypatch.setattr(api, "_connection", load)
        jobs.append(Thread(target=linked.deliver))
        jobs[0].start()
        jobs[0].join(timeout=3)
        return load(*args)

    monkeypatch.setattr(api, "_connection", slow)
    change(linked, copy, None)
    jobs[0].join()
    assert linked.total()[0] == "107"


def test_a_balance_saved_just_before_the_answer_stays(
    linked: Linked,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    [first] = linked.link(worth(CHECKING, 100))
    linked.report(worth(RENAMED, 7))
    [copy] = [c["id"] for c in linked.resume()["possible_copies"]]
    linked.deliver()
    api = sys.modules["finance_api.linking"]
    lock = vars(api)["lock_ledger"]

    def slow(*args: Any) -> None:
        """An update finishes while the answer waits for its turn."""
        monkeypatch.setattr(api, "lock_ledger", lock)
        linked.report(worth(CHECKING, 90))
        linked.plaid.updated = "2026-12-21T12:00:00Z"
        linked.update()
        lock(*args)

    monkeypatch.setattr(api, "lock_ledger", slow)
    linked.answer(copy, first)
    linked.report(worth(RENAMED, 7))
    linked.deliver()
    assert linked.total()[0] == "7"
    change(linked, copy, None)
    linked.deliver()
    assert linked.total()[0] == "97"


@pytest.mark.parametrize("changes", [False, True])
def test_a_sync_that_began_before_an_answer_keeps_the_old_history(
    linked: Linked,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    changes: bool,
) -> None:
    first, copy = asked(linked)
    if changes:
        linked.answer(copy, None)
    with linked.engine.begin() as conn:
        conn.exec_driver_sql("UPDATE provider_connections SET cursor = NULL")
    lock = vars(sync)["lock_ledger"]

    def slow(*args: Any) -> None:
        """The answer gets its turn while the sync, which fetched it all, waits."""
        monkeypatch.setattr(sync, "lock_ledger", lock)
        if changes:
            change(linked, copy, first)
            engine = service_engine(WORKER, os.environ["WORKER_DB_PASSWORD"])
            with owner_transaction(engine, owners[1]) as conn:
                carry_out_changes(conn, owners[1], UUID(linked.url.split("/")[-1]))
        else:
            linked.answer(copy, first)
        lock(*args)

    monkeypatch.setattr(sync, "lock_ledger", slow)
    linked.update()
    linked.update()
    assert linked.spending()[0] == "3"
    change(linked, copy, None)
    linked.deliver()
    assert linked.spending()[0] == "33"


def test_a_change_that_fails_is_tried_again(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Also at a bank that is not updated by itself."""
    first, copy = asked(linked)
    linked.answer(copy, first)
    linked.deliver()
    set_state(admin, "paused")

    def fail(*args: Any) -> None:
        raise RuntimeError("synthetic")

    def next_task() -> None:
        with admin.begin() as conn:
            conn.exec_driver_sql(
                "UPDATE sync_jobs SET expected_by = now() WHERE expected_by IS NOT NULL"
            )
        linked.deliver()

    change(linked, copy, None)
    with monkeypatch.context() as patch:
        patch.setattr(worker, "carry_out_changes", fail)
        linked.deliver()
        # It gives up in the end, and then the owner can ask for it again.
        for _ in range(3):
            next_task()
        assert not [job for job in rows(admin, SyncJob) if job.expected_by]
        with admin.begin() as conn:
            conn.exec_driver_sql(
                "UPDATE possible_copies SET change_asked_at = now() - interval '2 h'"
            )
        [answered] = linked.send(1, "GET", CONNECTIONS, 200)[0]["answered_copies"]
        assert answered["changing"] and answered["change_is_late"]
        [answered] = change(linked, copy, None)["answered_copies"]
        assert not answered["change_is_late"]
        linked.deliver()
    assert linked.total()[0] == "7"
    next_task()
    assert linked.total()[0] == "107"


def test_a_change_that_always_fails_ends_at_a_working_bank(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(*args: Any) -> None:
        raise RuntimeError("synthetic")

    first, copy = asked(linked)
    linked.answer(copy, first)
    linked.deliver()
    monkeypatch.setattr(worker, "carry_out_changes", fail)
    change(linked, copy, None)
    jobs = len(rows(admin, SyncJob))
    for _ in range(6):
        linked.deliver()
        with admin.begin() as conn:
            conn.exec_driver_sql(
                "UPDATE sync_jobs SET expected_by = now() WHERE expected_by IS NOT NULL"
            )
    # The update itself went well, so the connection is not due and has no failure.
    assert len(rows(admin, SyncJob)) == jobs
    [connection] = linked.send(1, "GET", CONNECTIONS, 200)
    assert not connection["last_update_failed"]
    assert not [job for job in rows(admin, SyncJob) if job.expected_by]


def test_an_account_that_went_on_by_itself_is_no_candidate(
    linked: Linked,  # noqa: F811
) -> None:
    first, copy = asked(linked)
    linked.answer(copy, None)
    linked.deliver()
    change(linked, copy, first)
    # Before that is done, the bank lists the old account under a third ID.
    linked.report(worth(RENAMED, 7), worth(CHECKING | {"account_id": "chk-3"}, 100))
    connection = linked.resume()
    assert linked.source_of(first) == "chk-3"
    assert connection["answered_copies"] == []
    change(linked, copy, first, 404)
    linked.deliver()
    assert set(linked.accounts()) == {first, copy}
    assert linked.total()[0] == "107"


def test_a_change_is_carried_out_although_the_bank_is_disconnected(
    linked: Linked,  # noqa: F811
) -> None:
    first, copy = asked(linked)
    linked.answer(copy, first)
    linked.deliver()
    change(linked, copy, None)
    with linked.engine.begin() as conn:
        conn.exec_driver_sql(
            "UPDATE provider_connections SET state = 'disconnecting', "
            "withdrawn_at = now(), next_attempt_at = now()"
        )
    linked.deliver()
    assert (linked.total()[0], linked.spending()[0]) == ("107", "33")
    change(linked, copy, first, 404)


def test_the_balance_from_before_counts_again_on_the_same_day(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
) -> None:
    first, copy = asked(linked)
    linked.answer(copy, first)
    linked.deliver()
    [reading] = rows(admin, BalanceSnapshot)
    assert len(rows(admin, Observation)) == 2
    change(linked, copy, None)
    linked.deliver()
    both = {str(r.account_id): r for r in rows(admin, BalanceSnapshot)}
    assert {r.as_of for r in both.values()} == {reading.as_of}
    amounts = {
        str(r.account_id): (r.observed_at, r.amount) for r in rows(admin, Observation)
    }
    assert {k: str(v[1]) for k, v in amounts.items()} == {first: "100", copy: "7"}
    assert {k: r.observed_at for k, r in both.items()} == {
        k: v[0] for k, v in amounts.items()
    }


def test_one_of_two_accounts_can_be_chosen_later(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
) -> None:
    linked.plaid.history = []
    twin = CHECKING | {"account_id": "twin"}
    linked.link(worth(CHECKING, 100), worth(twin, 1000))
    checking, other = sorted(linked.accounts(), key=linked.source_of)
    linked.report(worth(SAME_ACCOUNT, 5), worth(CHECKING | {"account_id": "twin-2"}, 6))
    copies = linked.resume()["possible_copies"]
    by_source = {r.id: r.source_id for r in rows(admin, PossibleCopy)}
    five, six = sorted((c["id"] for c in copies), key=lambda i: by_source[UUID(i)])
    # Both are the wrong way around.
    linked.answer(five, other)
    linked.answer(six, checking)
    linked.deliver()
    assert linked.source_of(other) == "chk-2" and linked.total()[0] == "11"
    change(linked, five, checking, 422)

    change(linked, six, None)
    # The account is free only once that is done.
    change(linked, five, checking, 422)
    linked.deliver()
    assert linked.total()[0] == "111"
    [found] = [
        c
        for c in linked.send(1, "GET", CONNECTIONS, 200)[0]["answered_copies"]
        if c["id"] == five
    ]
    assert sorted(found["may_be"]) == sorted([checking, other])
    change(linked, five, checking)
    # Another answer cannot take it meanwhile.
    change(linked, six, checking, 404)
    linked.deliver()
    change(linked, six, other)
    linked.deliver()
    assert linked.source_of(checking) == "chk-2" and linked.source_of(other) == "twin-2"
    assert linked.total()[0] == "11" and len(linked.accounts()) == 2


def test_a_change_can_open_and_settle_other_questions(linked: Linked) -> None:  # noqa: F811
    linked.plaid.history = []
    [first] = linked.link(worth(CHECKING, 100))
    linked.report(worth(SAME_ACCOUNT, 5), worth(CHECKING | {"account_id": "chk-3"}, 6))
    one, other = (c["id"] for c in linked.resume()["possible_copies"])
    linked.answer(one, None)
    linked.deliver()
    # Now the open question has no account left, so that one is new as well.
    change(linked, one, first)
    [question] = linked.send(1, "GET", CONNECTIONS, 200)[0]["possible_copies"]
    assert question["may_be"] == []
    linked.answer(other, first, 422)
    linked.deliver()
    [connection] = linked.send(1, "GET", CONNECTIONS, 200)
    assert connection["possible_copies"] == []
    assert set(linked.accounts()) == {first, other}


def test_an_answer_stays_once_the_bank_has_moved_on(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
) -> None:
    first, copy = asked(linked)
    linked.answer(copy, first)
    linked.deliver()
    change(linked, copy, None)
    # The change waits while the bank gives the account a third ID.
    linked.report(worth(RENAMED | {"account_id": "chk-3"}, 9))
    linked.plaid.history = [row | {"account_id": "chk-3"} for row in NEW]
    assert linked.resume()["answered_copies"] == []
    linked.deliver()
    assert (linked.total()[0], linked.spending()[0]) == ("9", "3")
    assert linked.accounts() == [first]
    change(linked, copy, None, 404)
    # The second ID can come back, and then it can be asked about again.
    linked.report(worth(CHECKING | {"account_id": "chk-2", "name": "Fourth"}, 9))
    [again] = linked.resume()["possible_copies"]
    assert again["id"] != copy


def test_an_account_that_the_bank_still_lists_is_no_candidate(linked: Linked) -> None:  # noqa: F811
    first, copy = asked(linked)
    linked.answer(copy, None)
    linked.deliver()
    change(linked, copy, first)
    change(linked, copy, None)  # Never mind.
    # Its balance and the time of it are what they were.
    linked.report(worth(CHECKING, 100), worth(RENAMED, 7))
    linked.update()
    [connection] = linked.send(1, "GET", CONNECTIONS, 200)
    assert connection["answered_copies"] == []
    change(linked, copy, first, 404)
    assert linked.total()[0] == "107"


def test_changes_are_private_and_need_a_real_account(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
) -> None:
    first, copy = asked(linked)
    change(linked, copy, None, 404)  # It has no answer yet.
    linked.answer(copy, first)
    url = f"{linked.url}/possible-copies/{copy}"
    linked.send(2, "PUT", url, 404, {"same_as": None})
    linked.send(1, "PUT", url, 422, {})
    change(linked, copy, str(UUID(int=1)), 422)
    set_state(admin, "disconnected")
    [connection] = linked.send(1, "GET", CONNECTIONS, 200)
    assert connection["answered_copies"] == []
    change(linked, copy, None, 404)


def test_the_worker_deletes_only_what_the_owner_asked_to_move(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
) -> None:
    first, copy = asked(linked)
    linked.answer(copy, None)
    linked.deliver()
    tables = ("transactions", "balance_snapshots", "balance_observations")

    def deleted() -> list[int]:
        found = []
        with admin.connect() as conn:
            [owner] = conn.scalars(sa.select(PossibleCopy.owner_id))
            conn.execute(
                sa.text("SELECT set_config('finance.owner_id', :o, false)"),
                {"o": str(owner)},
            )
            conn.exec_driver_sql("SET ROLE finance_worker")
            for table in tables:
                with conn.begin_nested():
                    result = conn.exec_driver_sql(f"DELETE FROM {table}")
                    found.append(result.rowcount)
            conn.rollback()
        return found

    assert deleted() == [0, 0, 0]
    before = len(rows(admin, TransactionRow))
    change(linked, copy, first)
    assert deleted()[0] == 2 and len(rows(admin, TransactionRow)) == before == 4
    with admin.connect() as conn, pytest.raises(sa.exc.ProgrammingError):
        # It cannot ask for a change itself.
        [owner] = conn.scalars(sa.select(PossibleCopy.owner_id))
        conn.execute(
            sa.text("SELECT set_config('finance.owner_id', :o, false)"),
            {"o": str(owner)},
        )
        conn.exec_driver_sql("SET ROLE finance_worker")
        conn.exec_driver_sql("UPDATE possible_copies SET change_asked_at = now()")


def test_rollback_keeps_the_answers_as_they_are(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
) -> None:
    first, copy = asked(linked)
    linked.answer(copy, first)
    linked.deliver()
    change(linked, copy, None)
    command.downgrade(CONFIG, "0014")
    policies = "SELECT tablename, qual FROM pg_policies WHERE policyname = '{}'"
    with admin.connect() as conn:
        found = conn.exec_driver_sql(policies.format("worker_erases")).all()
        moved = [r.tablename for r in found if "possible_copies c" in r.qual]
        assert found and not moved
        assert "accounts" in {row.tablename for row in found}
        assert not conn.exec_driver_sql(policies.format("worker_ends_changes")).all()
        assert not conn.exec_driver_sql("SELECT id FROM possible_copies").all()
    command.upgrade(CONFIG, "head")
    [link] = [r for r in rows(admin, ProviderAccountRow) if not r.retired]
    assert (str(link.account_id), link.source_id) == (first, "chk-2")
