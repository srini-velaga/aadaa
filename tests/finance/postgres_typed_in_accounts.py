"""An account from a bank that the owner may have typed in already.

Its money must never count twice, on any day. Run by make check-database.
"""

from base64 import b64encode
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from postgres import admin  # noqa: F401
from postgres_changed_accounts import Linked, current, food, linked  # noqa: F401
from postgres_changed_answers import change, worth
from postgres_linking import (  # noqa: F401
    BROKERAGE,
    CARD,
    CHECKING,
    CONNECTIONS,
    account,
    bank,
    deliver,
    keys,
    link,
    plaid,
    rows,
    send,
    set_state,
)
from postgres_overview import owners  # noqa: F401
from sqlalchemy import Engine

from database.models import (
    AccountRow,
    ActivityEvent,
    PossibleCopy,
    SyncJob,
    TransactionRow,
)

SAVINGS = CHECKING | {
    "account_id": "sav",
    "name": "Harbor Savings",
    "mask": "0002",
    "subtype": "savings",
}


def type_in(
    linked: Linked,  # noqa: F811
    name: str = "My checking",
    kind: str = "checking",
    amount: str = "100",
    as_of: str = "2026-12-01",
    **changes: Any,
) -> str:
    body = {
        "request_id": str(uuid4()),
        "name": name,
        "kind": kind,
        "currency": "USD",
        "opening_balance": {"amount": amount, "as_of": as_of},
    }
    return str(linked.send(1, "POST", "/v1/accounts", 201, body | changes)["id"])


def upload(linked: Linked, account_id: str, *lines: str) -> str:  # noqa: F811
    """Add rows from a file, each as date and amount."""
    text = "\n".join(["Date,Amount,Description", *(f"{x},Upload" for x in lines)])
    body = {
        "account_id": account_id,
        "file_name": "synthetic.csv",
        "content": b64encode(text.encode()).decode(),
        "date_column": "Date",
        "date_format": "YYYY-MM-DD",
        "amount_column": "Amount",
        "positive_amounts": "money_in",
        "merchant_column": "Description",
    }
    preview = linked.send(1, "POST", "/v1/imports/preview", 201, body)
    url = f"/v1/imports/{preview['id']}/confirm"
    linked.send(1, "POST", url, 200, {"keep_lines": []})
    return str(preview["id"])


def connect(linked: Linked, *shapes: dict[str, Any], **changes: Any) -> Any:  # noqa: F811
    """Link another bank, without the first update."""
    found = link(linked.send, linked.plaid, *shapes, **changes)
    linked.url = f"{CONNECTIONS}/{found['id']}"
    return found


def by_day(linked: Linked, start: str = "2026-12-15") -> dict[str, str]:  # noqa: F811
    path = f"/v1/overview?interval=day&start={start}"
    report = linked.send(1, "GET", path, 200)
    return {point["period"]: point["amount"] for point in report["history"]}


def accounts(linked: Linked) -> dict[str, Any]:  # noqa: F811
    return {a["id"]: a for a in linked.send(1, "GET", "/v1/accounts", 200)}


def asked(linked: Linked, amount: float = 107) -> tuple[str, str]:  # noqa: F811
    """Type in an account, link a bank that has one of its type, and be asked."""
    typed = type_in(linked)
    [copy] = connect(linked, worth(CHECKING, amount))["possible_copies"]
    assert copy["may_be"] == [typed]
    linked.deliver()
    return typed, copy["id"]


def test_the_banks_account_waits_for_an_answer(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
) -> None:
    typed, copy = asked(linked)
    [bank_now] = linked.send(1, "GET", CONNECTIONS, 200)
    assert bank_now["accounts"] == [] and bank_now["state"] == "active"
    [question] = bank_now["possible_copies"]
    assert (question["name"], question["mask"]) == ("Everyday Checking", "0001")
    assert copy not in accounts(linked)
    total, warnings = linked.total()
    assert (total, "possible_copies" in warnings) == ("100", True)
    assert "possible_copies" in linked.spending()[1]
    # Nobody else is asked, and nobody else can answer.
    assert linked.send(2, "GET", CONNECTIONS, 200) == []
    linked.send(
        2, "POST", f"{linked.url}/possible-copies/{copy}", 404, {"same_as": None}
    )
    linked.answer(copy, str(uuid4()), 422)

    # Resuming asks the same question again.
    [again] = linked.resume()["possible_copies"]
    assert (again["id"], again["may_be"]) == (copy, [typed])
    assert len(rows(admin, PossibleCopy)) == 1


def test_the_same_account_counts_once_on_every_day(
    linked: Linked,  # noqa: F811
) -> None:
    typed, copy = asked(linked)
    before = by_day(linked)
    done = linked.answer(copy, typed)
    assert done["possible_copies"] == []
    [answer] = done["answered_copies"]
    assert (answer["same_as"], answer["may_be"]) == (typed, [typed])
    assert not answer["changing"]
    # The bank's balance is still on its way, so no day loses the money.
    assert by_day(linked) == before
    assert linked.total()[0] == "100"
    found = accounts(linked)
    assert found[typed]["archived_at"] and found[copy]["balance"] is None
    assert found[copy]["archived_at"] is None
    assert (found[typed]["continued_by"], found[copy]["continued_by"]) == (copy, None)
    # Its money is in the bank's account now, so only the answer can bring it back.
    linked.send(1, "POST", f"/v1/accounts/{typed}/restore", 409)

    # Plaid's balance is from the 20th, days before the answer.
    linked.deliver()
    assert by_day(linked) == {
        day: "100" if day < "2026-12-20" else "107" for day in by_day(linked)
    }
    path = f"/v1/accounts/{typed}/balances"
    assert [b["amount"] for b in linked.send(1, "GET", path, 200)] == ["100"]
    report = linked.send(1, "GET", "/v1/overview?start=2026-12-10", 200)
    assert (report["net_worth"], report["change"]["amount"]) == ("107", None)
    assert report["coverage"]["included"] == 1
    # The owner chose not to compare what they typed with what the bank says.
    [why] = [w for w in report["warnings"] if w["code"] == "change_unavailable"]
    assert set(why["account_ids"]) == {typed, copy}
    report = linked.send(1, "GET", "/v1/overview?start=2026-12-21", 200)
    assert report["change"]["amount"] == "0"


def test_a_typed_in_balance_wins_over_an_estimate(
    linked: Linked,  # noqa: F811
) -> None:
    linked.plaid.history = [food(), food(transaction_id="b", date="2026-11-20")]
    typed, copy = asked(linked)
    # A file for the typed-in account has the same transaction once more.
    upload(linked, typed, "2026-11-20,-12.34")
    linked.answer(copy, typed)
    linked.deliver()

    path = "/v1/overview?interval=day&start=2026-11-19&end=2026-12-21"
    report = linked.send(1, "GET", path, 200)["estimated_history"]
    assert (report["covers"], report["left_out"]) == ("net_worth", [])
    assert {p["period"]: (p["amount"], p["estimated"]) for p in report["history"]} == {
        "2026-11-19": (None, False),
        **{f"2026-11-{day}": ("119.34", True) for day in range(20, 31)},
        **{f"2026-12-{day:02}": ("100", False) for day in range(1, 20)},
        "2026-12-20": ("107", False),
    }


@pytest.mark.parametrize("updated", ["2026-12-21T03:30:00Z", "2026-12-21T06:00:00Z"])
def test_an_evening_in_new_york_counts_once(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
    updated: str,
) -> None:
    """Archiving goes by the UTC day, and a bank's balance by the one in New York."""
    typed, copy = asked(linked)
    linked.plaid.updated = updated
    linked.answer(copy, typed)
    at = datetime.fromisoformat(updated)
    with admin.begin() as conn:
        conn.execute(
            sa.update(AccountRow)
            .where(AccountRow.id == UUID(typed))
            .values(archived_at=at)
        )
        conn.execute(
            sa.update(PossibleCopy).values(answered_at=at - timedelta(minutes=1))
        )
    linked.deliver()
    assert set(by_day(linked).values()) == {"100", "107"}


def test_another_account_counts_beside_the_typed_in_one(
    linked: Linked,  # noqa: F811
) -> None:
    typed, copy = asked(linked)
    linked.answer(copy, None)
    linked.deliver()
    assert linked.total()[0] == "207"
    assert "possible_copies" not in linked.total()[1]
    assert accounts(linked)[typed]["archived_at"] is None


def test_an_answer_can_change_at_once(
    linked: Linked,  # noqa: F811
) -> None:
    typed, copy = asked(linked)
    upload(linked, typed, "2026-12-20,-5", "2026-01-05,-1")
    linked.answer(copy, None)
    linked.deliver()
    apart = (linked.total(), linked.spending(), by_day(linked))
    assert (apart[0][0], apart[1][0]) == ("207", "18.34")

    [answer] = change(linked, copy, typed)["answered_copies"]
    assert (answer["same_as"], answer["changing"]) == (typed, False)
    joined = (linked.total(), linked.spending(), by_day(linked))
    assert (joined[0][0], joined[1][0]) == ("107", "13.34")
    assert accounts(linked)[typed]["archived_at"]
    linked.deliver()
    assert (linked.total(), linked.spending(), by_day(linked)) == joined
    # Repeating it changes nothing.
    change(linked, copy, typed)
    assert (linked.total(), linked.spending(), by_day(linked)) == joined

    change(linked, copy, None)
    assert (linked.total(), linked.spending(), by_day(linked)) == apart
    assert accounts(linked)[typed]["archived_at"] is None
    change(linked, copy, str(uuid4()), 422)


def test_uploaded_rows_count_only_before_the_banks_history(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
) -> None:
    typed = type_in(linked)
    batch = upload(linked, typed, "2026-12-18,-1", "2026-12-19,-12.34", "2026-12-22,-4")
    linked.plaid.history = [food(), food(transaction_id="b", date="2026-12-21")]
    [copy] = connect(linked, CHECKING)["possible_copies"]
    linked.deliver()
    assert linked.spending()[0] == "17.34"

    linked.answer(copy["id"], typed)
    # Nothing goes before something else is there.
    assert linked.spending()[0] == "17.34"
    linked.deliver()
    assert linked.spending()[0] == "25.68"
    page = linked.send(1, "GET", "/v1/transactions", 200)["items"]
    assert sorted((r["posted_on"], r["merchant"]) for r in page) == [
        ("2026-12-18", "Upload"),
        ("2026-12-19", "Corner Grocery"),
        ("2026-12-21", "Corner Grocery"),
    ]
    # A hidden row can't be edited, and the one that counts can.
    stored = {(str(r.posted_on), r.merchant): r for r in rows(admin, TransactionRow)}
    for day, status in (("2026-12-18", 200), ("2026-12-19", 404)):
        path = f"/v1/transactions/{stored[day, 'Upload'].id}"
        linked.send(1, "PUT", f"{path}/left-out", status, {"left_out": True})
        body = {"category": "shopping"}
        linked.send(1, "PUT", f"{path}/category", status, body)
    # Everything that was uploaded is still stored, and the batch can be undone.
    assert len([r for r in stored.values() if r.import_id and r.current]) == 3
    linked.send(1, "DELETE", f"/v1/imports/{batch}", 204)
    assert linked.spending()[0] == "24.68"


def test_older_history_from_the_bank_takes_over_later(
    linked: Linked,  # noqa: F811
) -> None:
    typed = type_in(linked)
    upload(linked, typed, "2026-11-01,-1", "2026-12-01,-2")
    [copy] = connect(linked, CHECKING)["possible_copies"]
    linked.answer(copy["id"], typed)
    linked.deliver()
    assert linked.spending()[0] == "15.34"
    linked.plaid.added = [food(transaction_id="older", date="2026-11-15", amount=2)]
    linked.update()
    assert linked.spending()[0] == "15.34"
    # A pending charge says nothing about the days before it.
    linked.plaid.added = [
        food(transaction_id="new", date="2026-10-01", amount=9, pending=True)
    ]
    linked.update()
    assert linked.spending()[0] == "15.34"


@pytest.mark.parametrize(
    ("typed", "is_asked"),
    [
        ({}, True),
        # The same name, whatever case and spaces it was typed with.
        ({"name": " everyday  CHECKING", "kind": "savings"}, True),
        ({"kind": "savings"}, False),
        ({"name": "Everyday Checking", "kind": "credit_card"}, False),
        ({"currency": "EUR"}, False),
    ],
)
def test_who_is_asked(
    linked: Linked,  # noqa: F811
    typed: dict[str, Any],
    is_asked: bool,
) -> None:
    type_in(linked, **typed)
    found = connect(linked, CHECKING)
    assert bool(found["possible_copies"]) is is_asked
    assert bool(found["accounts"]) is not is_asked


def test_an_archived_account_is_not_asked_about(
    linked: Linked,  # noqa: F811
) -> None:
    typed = type_in(linked)
    linked.send(1, "POST", f"/v1/accounts/{typed}/archive", 200)
    assert connect(linked, CHECKING)["possible_copies"] == []


def test_archiving_by_hand_leaves_the_question_open(
    linked: Linked,  # noqa: F811
) -> None:
    """Otherwise the uploaded rows would count beside the bank's."""
    typed, copy = asked(linked)
    upload(linked, typed, "2026-12-20,-5")
    linked.send(1, "POST", f"/v1/accounts/{typed}/archive", 200)
    [question] = linked.resume()["possible_copies"]
    assert (question["id"], question["may_be"]) == (copy, [typed])
    linked.answer(copy, typed)
    linked.deliver()
    assert (linked.total()[0], linked.spending()[0]) == ("107", "12.34")
    # It was archived before the answer, so it stays so without it.
    change(linked, copy, None)
    assert accounts(linked)[typed]["archived_at"]


def test_archiving_by_hand_between_two_answers_stays(
    linked: Linked,  # noqa: F811
) -> None:
    typed, copy = asked(linked)
    linked.answer(copy, None)
    linked.deliver()
    linked.send(1, "POST", f"/v1/accounts/{typed}/archive", 200)
    archived = accounts(linked)[typed]["archived_at"]
    before = linked.total()[0]
    for same_as in (typed, None):
        change(linked, copy, same_as)
        assert linked.total()[0] == before == "107"
        assert accounts(linked)[typed]["archived_at"] == archived


def test_a_new_name_keeps_the_question(
    linked: Linked,  # noqa: F811
) -> None:
    """Otherwise the bank's account would be added without a question."""
    typed = type_in(linked, "everyday checking", "savings")
    [copy] = connect(linked, CHECKING)["possible_copies"]
    linked.send(1, "PATCH", f"/v1/accounts/{typed}", 200, {"name": "Mine"})
    [again] = linked.resume()["possible_copies"]
    assert (again["id"], again["may_be"]) == (copy["id"], [typed])


def test_replaced_rows_count_nowhere_else(
    linked: Linked,  # noqa: F811
) -> None:
    """Not for a merchant's category or in a transfer."""
    typed, other = type_in(linked), type_in(linked, "Cash box", "cash")
    upload(linked, typed, "2026-12-18,-1", "2026-12-20,-50", "2026-12-21,60")
    upload(linked, other, "2026-12-20,50", "2026-12-21,-60")
    row = {
        (r["account_id"], r["amount"]): r["id"]
        for r in linked.send(1, "GET", "/v1/transactions", 200)["items"]
    }
    pairs = [
        f"/v1/transfers/{row[typed, '-50']}/{row[other, '50']}",
        f"/v1/transfers/{row[other, '-60']}/{row[typed, '60']}",
    ]
    for pair in pairs:
        linked.send(1, "PUT", pair, 200, {"accepted": True})
    rule = f"/v1/transactions/{row[typed, '-1']}/category-rule"
    asked = {"category": "travel", "keyword": None}
    seen = linked.send(1, "POST", f"{rule}/preview", 200, asked)
    agreed, keyword = seen["changes"], seen["keyword"]
    body = {"category": "travel", "keyword": keyword, "agreed_changes": agreed}
    assert linked.send(1, "PUT", rule, 200, body)["transactions"] == agreed == 5

    [copy] = connect(linked, CHECKING)["possible_copies"]
    linked.answer(copy["id"], typed)
    linked.deliver()
    [found] = linked.send(1, "GET", "/v1/category-rules", 200)
    assert found["transactions"] == 3
    asked = {"category": "dining", "keyword": None}
    seen = linked.send(1, "POST", f"{rule}/preview", 200, asked)
    assert seen["matches"] == seen["changes"] == 3
    hidden = f"/v1/transactions/{row[typed, '-50']}/category-rule/preview"
    linked.send(1, "POST", hidden, 404, asked)
    # The answers wait with their rows, and nobody is told about what they can't change.
    assert "transfer_answers_not_applied" not in linked.spending()[1]
    change(linked, copy["id"], None)
    for pair in pairs:
        linked.send(1, "PUT", pair, 200, {"accepted": None})


def test_one_answer_settles_what_has_no_other_account_left(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
) -> None:
    """Also at another bank, because typed-in accounts belong to none."""
    typed = type_in(linked)
    first = connect(linked, worth(CHECKING, 1))
    second = connect(
        linked,
        worth(CHECKING | {"account_id": "chk-b", "name": "Second"}, 2),
        institution="ins_000002",
    )
    linked.deliver()
    [copy], [other] = first["possible_copies"], second["possible_copies"]
    assert other["may_be"] == [typed]
    linked.url = f"{CONNECTIONS}/{first['id']}"
    linked.answer(copy["id"], typed)
    found = {b["id"]: b for b in linked.send(1, "GET", CONNECTIONS, 200)}
    assert found[second["id"]]["possible_copies"] == []
    # Both are updated soon, not only the bank that was answered about.
    waiting = {str(j.connection_id) for j in rows(admin, SyncJob) if j.expected_by}
    assert waiting == {first["id"], second["id"]}
    linked.deliver()
    assert linked.total()[0] == "3"

    # A typed-in account goes on as one only, also after that bank is gone.
    linked.url = f"{CONNECTIONS}/{second['id']}"
    change(linked, other["id"], typed, 404)
    linked.url = f"{CONNECTIONS}/{first['id']}"
    change(linked, copy["id"], None)
    linked.url = f"{CONNECTIONS}/{second['id']}"
    change(linked, other["id"], typed)
    assert linked.total()[0] == "3"
    # The answer archived the account, which is no event of its own.
    log = [(row.action, str(row.record_id)) for row in rows(admin, ActivityEvent)]
    assert sorted(event for event in log if event[0].startswith("copy")) == sorted(
        [
            ("copy_answered", copy["id"]),
            ("copy_settled", other["id"]),
            ("copy_answer_changed", copy["id"]),
            ("copy_answer_changed", other["id"]),
        ]
    )
    assert "account_archived" not in dict(log)


def test_a_changed_answer_settles_another_question(
    linked: Linked,  # noqa: F811
) -> None:
    typed, copy = asked(linked)
    linked.answer(copy, None)
    first = linked.url
    second = connect(
        linked,
        worth(CHECKING | {"account_id": "chk-b", "name": "Second"}, 2),
        institution="ins_000002",
    )
    [other] = second["possible_copies"]
    linked.deliver()
    assert linked.total()[0] == "207"
    linked.url = first
    change(linked, copy, typed)
    linked.deliver()
    assert all(
        not b["possible_copies"] for b in linked.send(1, "GET", CONNECTIONS, 200)
    )
    assert accounts(linked)[other["id"]]["balance"]["amount"] == "2"
    assert linked.total()[0] == "109"


def test_a_typed_in_account_is_taken_once(
    admin: Engine,  # noqa: F811
    linked: Linked,  # noqa: F811
) -> None:
    typed, other_typed = type_in(linked), type_in(linked, "Second", amount="50")
    shapes = [CHECKING, CHECKING | {"account_id": "chk-b", "name": "Main", "mask": "9"}]
    first, second = connect(linked, *shapes)["possible_copies"]
    assert set(first["may_be"]) == set(second["may_be"]) == {typed, other_typed}
    linked.answer(first["id"], typed)
    linked.answer(second["id"], typed, 422)
    # Also once the bank that took it is gone.
    set_state(admin, "disconnected")
    connected = connect(
        linked, CHECKING | {"account_id": "x"}, institution="ins_000002"
    )
    [third] = connected["possible_copies"]
    assert third["may_be"] == [other_typed]


def test_a_bank_that_gives_its_account_a_new_id_later(
    linked: Linked,  # noqa: F811
) -> None:
    """Both kinds of question can come up for one account, one after the other."""
    typed, copy = asked(linked)
    upload(linked, typed, "2026-12-20,-5", "2026-12-01,-1")
    linked.answer(copy, typed)
    linked.deliver()
    totals, spent = linked.total(), linked.spending()
    linked.report(worth(CHECKING | {"account_id": "chk-2", "name": "Main"}, 107))
    linked.plaid.history = [food(transaction_id="again", account_id="chk-2")]
    [question] = linked.resume()["possible_copies"]
    assert question["may_be"] == [copy]
    linked.answer(question["id"], copy)
    linked.deliver()
    assert (linked.total(), linked.spending()) == (totals, spent)
    # And back, through the worker.
    change(linked, question["id"], None)
    linked.deliver()
    assert linked.total()[0] == "214"


def test_a_question_about_both_kinds(
    linked: Linked,  # noqa: F811
) -> None:
    """A new ID can continue the bank's old account or the one that was typed in."""
    [old] = linked.link(worth(CHECKING, 7))
    typed = type_in(linked)
    linked.report(worth(CHECKING | {"account_id": "chk-2", "name": "Main"}, 9))
    linked.plaid.history = [food(transaction_id="again", account_id="chk-2")]
    [question] = linked.resume()["possible_copies"]
    copy = question["id"]
    assert set(question["may_be"]) == {old, typed}

    [answer] = linked.answer(copy, typed)["answered_copies"]
    assert set(answer["may_be"]) == {old, typed}
    linked.deliver()
    assert linked.total()[0] == "16"
    # The typed-in account counts by itself again before the worker moves anything.
    [answer] = change(linked, copy, old)["answered_copies"]
    assert (answer["same_as"], answer["changing"]) == (old, True)
    assert accounts(linked)[typed]["archived_at"] is None
    linked.deliver()
    assert linked.total()[0] == "109"
    # From one to the other takes two steps, because the worker does the first.
    change(linked, copy, typed, 422)
    change(linked, copy, None)
    linked.deliver()
    change(linked, copy, typed)
    assert linked.total()[0] == "16"
    assert copy in accounts(linked)


def test_a_change_that_waits_can_become_a_typed_in_one(
    linked: Linked,  # noqa: F811
) -> None:
    [old] = linked.link(worth(CHECKING, 7))
    typed = type_in(linked)
    linked.report(worth(CHECKING | {"account_id": "chk-2", "name": "Main"}, 9))
    linked.plaid.history = [food(transaction_id="again", account_id="chk-2")]
    [question] = linked.resume()["possible_copies"]
    linked.answer(question["id"], None)
    linked.deliver()
    change(linked, question["id"], old)
    [answer] = change(linked, question["id"], typed)["answered_copies"]
    assert (answer["same_as"], answer["changing"]) == (typed, False)
    linked.deliver()
    assert linked.total()[0] == "16"


def test_no_balance_from_the_bank_loses_nothing(
    linked: Linked,  # noqa: F811
) -> None:
    typed = type_in(linked)
    shape = CHECKING | {"balances": {"current": None, "iso_currency_code": "USD"}}
    [copy] = connect(linked, shape)["possible_copies"]
    linked.answer(copy["id"], typed)
    linked.deliver()
    assert linked.total()[0] == "100"
    assert set(by_day(linked).values()) == {"100"}
