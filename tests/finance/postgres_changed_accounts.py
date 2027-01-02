"""An account that Plaid lists under a new ID. Run by make check-database.

It must never count twice, and nothing uncertain may be decided for the owner.
"""

from collections.abc import Callable
from typing import Any, cast
from uuid import UUID

import pytest
import sqlalchemy as sa
from alembic import command
from financial_core.account_matching import UNNAMED
from postgres import admin  # noqa: F401
from postgres_linking import (  # noqa: F401
    CARD,
    CHECKING,
    CONNECTIONS,
    WALLET,
    FakePlaid,
    Send,
    account,
    bank,
    deliver,
    keys,
    link,
    make_due,
    plaid,
    purchase,
    rows,
    send,
    set_state,
    state,
)
from postgres_overview import codes, owners  # noqa: F401
from postgres_sync import CONFIG, upgrade_with_log
from sqlalchemy import Engine

from database.models import (
    AccountRow,
    CategoryOverride,
    PossibleCopy,
    ProviderAccountRow,
    ProviderConnection,
    SyncJob,
    TransactionRow,
    UnreadableRow,
)

RENAMED = CHECKING | {"account_id": "chk-2", "name": "Main Checking"}
SAME_ACCOUNT = CHECKING | {"account_id": "chk-2"}


class Linked:
    """Owner 1's bank, linked and synced once."""

    def __init__(
        self,
        engine: Engine,
        send: Send,  # noqa: F811
        plaid: FakePlaid,  # noqa: F811
        deliver: Callable[[], None],  # noqa: F811
    ) -> None:
        self.engine, self.send, self.plaid = engine, send, plaid
        self.deliver = deliver
        self.url = ""

    def link(self, *shapes: dict[str, Any]) -> list[str]:
        connection = link(self.send, self.plaid, *shapes)
        self.url = f"{CONNECTIONS}/{connection['id']}"
        self.deliver()
        assert state(self.engine) == "active"
        return self.accounts()

    def report(self, *shapes: dict[str, Any]) -> None:
        """Let Plaid list these accounts from now on."""
        self.plaid.item().accounts = [account(shape) for shape in shapes]

    def resume(self) -> Any:
        return self.send(1, "POST", f"{self.url}/resume", 200)

    def answer(self, copy: str, same_as: str | None, status: int = 200) -> Any:
        url = f"{self.url}/possible-copies/{copy}"
        return self.send(1, "POST", url, status, {"same_as": same_as})

    def accounts(self) -> list[str]:
        """The linked accounts by the ID that Plaid gives them."""
        [connection] = self.send(1, "GET", CONNECTIONS, 200)
        return [found["account_id"] for found in connection["accounts"]]

    def total(self) -> tuple[str, list[str]]:
        report = self.send(1, "GET", "/v1/overview", 200)
        return report["net_worth"], codes(report)

    def spending(self) -> tuple[str | None, list[str]]:
        report = self.send(1, "GET", "/v1/cash-flow", 200)
        return report["total"]["spending"], codes(report)

    def reviewed(self) -> list[str]:
        """What the reviews of the finished months warn about."""
        return codes(self.send(1, "GET", "/v1/recaps", 200))

    def plan(self) -> dict[str, Any]:
        plan: dict[str, Any] = self.send(1, "GET", "/v1/monthly-plan", 200)
        return plan

    def update(self) -> None:
        """Let the next planned update run."""
        make_due(self.engine)
        self.deliver()

    def sync_again(self) -> None:
        """Let the next update fetch the whole history."""
        with self.engine.begin() as conn:
            conn.execute(sa.update(ProviderConnection).values(cursor=None))
        self.update()

    def unsaved(self) -> list[dict[str, Any]]:
        found = self.send(1, "GET", "/v1/transactions", 200)["unsaved"]
        return cast(list[dict[str, Any]], found)

    def categorize(self, source_id: str, category: str) -> None:
        [row] = [
            r for r in rows(self.engine, TransactionRow) if r.source_id == source_id
        ]
        path = f"/v1/transactions/{row.id}/category"
        self.send(1, "PUT", path, 200, {"category": category})

    def leave_out(self, source_id: str) -> None:
        [row] = [
            r for r in rows(self.engine, TransactionRow) if r.source_id == source_id
        ]
        path = f"/v1/transactions/{row.id}/left-out"
        self.send(1, "PUT", path, 200, {"left_out": True})

    def source_of(self, account_id: str) -> str:
        [found] = [
            row.source_id
            for row in rows(self.engine, ProviderAccountRow)
            if row.account_id == UUID(account_id) and not row.retired
        ]
        return str(found)


@pytest.fixture
def linked(
    admin: Engine,  # noqa: F811
    send: Send,  # noqa: F811
    plaid: FakePlaid,  # noqa: F811
    deliver: Callable[[], None],  # noqa: F811
) -> Linked:
    # The fixture's other accounts have no balance and no transactions.
    plaid.history = [food()]
    return Linked(admin, send, plaid, deliver)


def food(**changes: Any) -> dict[str, Any]:
    return purchase(personal_finance_category={"primary": "FOOD_AND_DRINK"}, **changes)


def current(engine: Engine) -> dict[str, UUID]:
    return {
        r.source_id: r.account_id for r in rows(engine, TransactionRow) if r.current
    }


def test_a_changed_id_keeps_the_account_and_its_history(
    admin: Engine,  # noqa: F811
    linked: Linked,
) -> None:
    linked.plaid.history = [
        food(),
        food(transaction_id="early", date="2025-02-01", amount=5),
        food(transaction_id="foreign", iso_currency_code="EUR"),
    ]
    before = linked.link(CHECKING, CARD)
    totals, spent = linked.total(), linked.spending()
    assert spent[0] == "12.34"
    linked.categorize("purchase", "shopping")

    # Plaid may give the transactions new IDs as well, and offer fewer of them.
    linked.report(SAME_ACCOUNT, CARD)
    linked.plaid.history = [
        food(transaction_id="purchase-2", account_id="chk-2"),
        food(transaction_id="foreign-2", account_id="chk-2", iso_currency_code="EUR"),
    ]
    linked.sync_again()
    assert (linked.total()[0], linked.spending()[0]) == (totals[0], spent[0])

    resumed = linked.resume()
    assert resumed["possible_copies"] == []
    linked.deliver()
    assert linked.accounts() == before
    assert (linked.total(), linked.spending()) == (totals, spent)
    checking = UUID(next(a for a in before if linked.source_of(a) == "chk-2"))
    assert current(admin) == {"purchase-2": checking, "early": checking}
    # The owner's answer went along, and the account has one gap as before.
    [now] = [r for r in rows(admin, TransactionRow) if r.source_id == "purchase-2"]
    [chosen] = rows(admin, CategoryOverride)
    assert (chosen.transaction_id, chosen.category) == (now.id, "shopping")
    [gap] = rows(admin, UnreadableRow)
    assert (gap.source_id, gap.source_account_id) == ("foreign-2", "chk-2")
    [connection] = rows(admin, ProviderConnection)
    assert connection.failures == 0 and connection.state == "active"

    # Plaid can also go back to the first ID.
    linked.report(CHECKING, CARD)
    linked.plaid.history = [
        food(),
        food(transaction_id="foreign", iso_currency_code="EUR"),
    ]
    assert linked.resume()["possible_copies"] == []
    linked.deliver()
    assert linked.accounts() == before and linked.total() == totals
    assert linked.spending() == spent


@pytest.mark.parametrize(
    "then",
    [
        (CHECKING, CARD),
        (SAME_ACCOUNT | {"account_id": "chk-3"}, CARD),
        (CARD,),
    ],
)
def test_transactions_of_a_dropped_question_are_not_missing_for_ever(
    linked: Linked,
    then: tuple[dict[str, Any], ...],
) -> None:
    linked.plaid.history = [food(), food(transaction_id="early", date="2026-01-05")]
    linked.link(CHECKING, CARD)
    linked.report(RENAMED, CARD)
    linked.plaid.history = [food(account_id="chk-2")]
    assert linked.resume()["possible_copies"]
    linked.sync_again()
    # The question says why, and the totals are marked as incomplete meanwhile.
    for found in (linked.total()[1], linked.spending()[1]):
        assert {"possible_copies", "unsaved_transactions"} <= set(found)
    assert linked.reviewed() == ["possible_copies"]
    assert codes(plan := linked.plan()) == ["possible_copies"]
    assert not plan["incomplete"]
    assert linked.unsaved()

    linked.report(*then)
    linked.plaid.history = [
        food(transaction_id=shape["account_id"], account_id=shape["account_id"])
        for shape in then
    ]
    assert linked.resume()["possible_copies"] == []
    linked.deliver()
    for found in (linked.total()[1], linked.spending()[1]):
        assert not {"possible_copies", "unsaved_transactions"} & set(found)
    assert linked.reviewed() == []
    assert linked.unsaved() == []


@pytest.mark.parametrize(
    "before",
    [
        # The ledger cannot hold this one.
        [WALLET],
        # A question that was dropped before its account was gone.
        [RENAMED, RENAMED | {"balances": {"current": 1, "iso_currency_code": None}}],
    ],
)
def test_an_account_without_a_place_is_not_missing_once_it_is_gone(
    linked: Linked, before: list[dict[str, Any]]
) -> None:
    linked.link(CHECKING, CARD)
    for shape in before:
        linked.report(CARD, shape)
        linked.plaid.history = [food(account_id=shape["account_id"])]
        linked.resume()
        linked.sync_again()
        assert linked.unsaved()
    linked.report(CARD)
    linked.plaid.history = [food(transaction_id="card", account_id="card")]
    linked.resume()
    linked.deliver()
    assert linked.unsaved() == []


@pytest.mark.parametrize("first_part", [[], ["purchase"]])
def test_history_that_arrives_in_parts_counts_once(
    admin: Engine,  # noqa: F811
    linked: Linked,
    first_part: list[str],
) -> None:
    linked.plaid.history = [
        food(),
        food(transaction_id="older", date="2026-11-01", amount=50),
        food(transaction_id="foreign", date="2026-11-02", iso_currency_code="EUR"),
    ]
    linked.link(CHECKING)
    assert linked.spending()[0] == "62.34"
    linked.report(SAME_ACCOUNT)
    new = [
        shape
        | {"transaction_id": f"{shape['transaction_id']}-2", "account_id": "chk-2"}
        for shape in linked.plaid.history
    ]
    old_ids = [shape["transaction_id"] for shape in linked.plaid.history]
    ready = [n for n, old in zip(new, old_ids, strict=True) if old in first_part]
    linked.plaid.history = ready
    linked.resume()
    linked.deliver()
    assert linked.spending()[0] == "62.34"
    linked.plaid.added = [shape for shape in new if shape not in ready]
    linked.update()
    assert linked.spending()[0] == "62.34"
    assert set(current(admin)) == {"purchase-2", "older-2"}
    assert [gap.source_id for gap in rows(admin, UnreadableRow)] == ["foreign-2"]


def test_answers_survive_every_change(
    admin: Engine,  # noqa: F811
    linked: Linked,
) -> None:
    """A transfer is no spending, so a lost answer would change the total."""
    [first] = linked.link(CHECKING)
    linked.categorize("purchase", "transfer")
    spent = linked.spending()[0]
    assert spent != "12.34"

    # The old rows go while the owner is asked.
    linked.report(RENAMED)
    [copy] = linked.resume()["possible_copies"]
    linked.plaid.removed = ["purchase"]
    linked.update()
    linked.plaid.history = [food(transaction_id="second", account_id="chk-2")]
    linked.answer(copy["id"], first)
    linked.deliver()
    assert (linked.spending()[0], set(current(admin))) == (spent, {"second"})

    # Plaid changes the transactions later than the account.
    linked.report(RENAMED | {"account_id": "chk-3"})
    linked.plaid.history = [food(transaction_id="second", account_id="chk-3")]
    linked.resume()
    linked.deliver()
    linked.plaid.removed = ["second"]
    linked.plaid.added = [food(transaction_id="third", account_id="chk-3")]
    linked.update()
    assert (linked.spending()[0], set(current(admin))) == (spent, {"third"})

    # Everything is as it was at first.
    linked.report(RENAMED | {"account_id": "chk"})
    linked.plaid.history = [food()]
    linked.resume()
    linked.deliver()
    assert (linked.spending()[0], set(current(admin))) == (spent, {"purchase"})
    assert linked.accounts() == [first]


def test_an_id_that_returns_replaces_its_history_in_parts(
    admin: Engine,  # noqa: F811
    linked: Linked,
) -> None:
    """Rows from its first time are old too, even though the ID is the same."""

    def rows_under(id_: str, suffix: str) -> list[dict[str, Any]]:
        return [
            food(transaction_id=f"{name}{suffix}", account_id=id_, date=day, amount=n)
            for name, day, n in (
                ("new", "2026-12-19", 12.34),
                ("middle", "2026-11-01", 7),
                ("early", "2026-09-10", 50),
            )
        ]

    linked.plaid.history = rows_under("chk", "")
    linked.link(CHECKING)
    # This ID offers less history.
    linked.report(SAME_ACCOUNT)
    linked.plaid.history = rows_under("chk-2", "-2")[:2]
    linked.resume()
    linked.deliver()
    assert linked.spending()[0] == "69.34"

    linked.report(CHECKING)
    linked.plaid.history = []
    linked.resume()
    linked.deliver()
    assert linked.spending()[0] == "69.34"
    for part in rows_under("chk", "-3"):
        linked.plaid.added = [part]
        linked.update()
        assert linked.spending()[0] == "69.34"
    assert set(current(admin)) == {"new-3", "middle-3", "early-3"}


@pytest.mark.parametrize("first", ["new", "late"])
def test_one_early_row_does_not_hide_later_history(linked: Linked, first: str) -> None:
    linked.plaid.history = [
        food(transaction_id="october", date="2026-10-20", amount=200),
        food(transaction_id="september", date="2026-09-05", amount=100),
    ]
    linked.link(CHECKING)
    linked.report(SAME_ACCOUNT)
    new = [
        food(transaction_id="new", account_id="chk-2"),
        food(transaction_id="late", account_id="chk-2", date="2026-09-01", amount=1),
    ]
    linked.plaid.history = [row for row in new if row["transaction_id"] == first]
    linked.plaid.added = [row for row in new if row["transaction_id"] != first]
    linked.resume()
    linked.deliver()
    linked.update()
    # September is covered now. October is not, and nothing else has it.
    assert linked.spending()[0] == "213.34"
    # The same when everything is fetched again.
    linked.plaid.history = new
    linked.sync_again()
    assert linked.spending()[0] == "213.34"


def test_a_row_that_plaid_lists_unreadably_stays(linked: Linked) -> None:
    linked.plaid.history = [food(), food(transaction_id="other", amount=5)]
    linked.link(CHECKING)
    linked.report(SAME_ACCOUNT)
    linked.plaid.history = [
        food(account_id="chk-2", iso_currency_code=None),
        food(transaction_id="other", account_id="chk-2", amount=5),
    ]
    linked.resume()
    for _ in range(2):
        linked.deliver()
        assert linked.spending()[0] == "17.34"
        make_due(linked.engine)


def test_a_history_under_both_ids_counts_once(
    admin: Engine,  # noqa: F811
    linked: Linked,
) -> None:
    linked.link(CHECKING)
    linked.categorize("purchase", "shopping")
    linked.report(SAME_ACCOUNT)
    new = food(transaction_id="purchase-2", account_id="chk-2")
    # One of the old ID was never seen before, and is hidden at once.
    linked.plaid.history = [food(), food(transaction_id="unseen"), new]
    linked.resume()
    linked.deliver()
    assert state(admin) == "active" and current(admin).keys() == {"purchase-2"}
    assert linked.spending()[0] == "12.34"
    # The answer comes from the row that counted before.
    [now] = [r for r in rows(admin, TransactionRow) if r.source_id == "purchase-2"]
    [chosen] = rows(admin, CategoryOverride)
    assert (chosen.transaction_id, chosen.category) == (now.id, "shopping")

    # Plaid lists the hidden ones again, beside a new one.
    more = food(transaction_id="next", account_id="chk-2", amount=1)
    linked.plaid.history.append(more)
    linked.sync_again()
    assert state(admin) == "active"
    assert current(admin).keys() == {"purchase-2", "next"}
    assert linked.spending()[0] == "13.34"
    [chosen] = rows(admin, CategoryOverride)
    assert chosen.transaction_id == now.id


@pytest.mark.parametrize("withdrawn", ["before", "with the change"])
def test_an_answer_about_a_duplicate_does_not_reach_the_real_charge(
    linked: Linked, withdrawn: str
) -> None:
    linked.plaid.history = [food(), food(transaction_id="duplicate")]
    linked.link(CHECKING)
    linked.leave_out("duplicate")
    assert linked.spending()[0] == "12.34"
    if withdrawn == "before":
        linked.plaid.removed = ["duplicate"]
        linked.update()
    linked.report(SAME_ACCOUNT)
    linked.plaid.history = [food(transaction_id="purchase-2", account_id="chk-2")]
    linked.resume()
    linked.deliver()
    assert linked.spending()[0] == "12.34"


def test_equal_charges_that_arrive_in_parts_keep_their_answers(linked: Linked) -> None:
    linked.plaid.history = [food(), food(transaction_id="other")]
    linked.link(CHECKING)
    linked.leave_out("other")
    linked.report(SAME_ACCOUNT)
    linked.plaid.history = []
    linked.resume()
    linked.deliver()
    for name in ("first", "second"):
        linked.plaid.added = [food(transaction_id=name, account_id="chk-2")]
        linked.update()
        assert linked.spending()[0] == "12.34"


def test_a_charge_that_returns_does_not_take_the_answer_of_a_duplicate(
    linked: Linked,
) -> None:
    """The account gets a new ID here, and its transactions keep theirs."""
    other = food(transaction_id="other", account_id="chk-2", amount=5)
    linked.plaid.history = [
        food(),
        food(transaction_id="duplicate"),
        other | {"account_id": "chk"},
    ]
    linked.link(CHECKING)
    linked.leave_out("duplicate")
    linked.plaid.removed = ["duplicate"]
    linked.update()
    assert linked.spending()[0] == "17.34"
    linked.report(SAME_ACCOUNT)
    linked.plaid.history = [other]
    linked.resume()
    linked.deliver()
    linked.plaid.added = [food(account_id="chk-2")]
    linked.update()
    assert linked.spending()[0] == "17.34"


def test_an_account_that_kept_its_id_keeps_each_answer_in_place(linked: Linked) -> None:
    linked.plaid.history = [food(), food(transaction_id="duplicate")]
    linked.link(CHECKING)
    linked.leave_out("duplicate")
    linked.plaid.removed = ["purchase", "duplicate"]
    linked.plaid.added = [food(transaction_id="other")]
    linked.update()
    assert linked.spending()[0] == "12.34"


def test_an_answer_leaves_with_the_posted_row_and_not_the_pending_one(
    admin: Engine,  # noqa: F811
    linked: Linked,
) -> None:
    names = [f"row-{n}" for n in range(6)]
    pending = [food(transaction_id=f"{name}-pending", pending=True) for name in names]
    posted = [
        food(
            transaction_id=name,
            amount=n + 1,
            pending_transaction_id=f"{name}-pending",
        )
        for n, name in enumerate(names)
    ]
    linked.plaid.history = pending
    linked.link(CHECKING)
    linked.plaid.added = posted
    linked.update()
    for name in names:
        linked.categorize(name, "transfer")
    spent = linked.spending()[0]
    linked.report(SAME_ACCOUNT)
    linked.plaid.history = [
        shape | {"transaction_id": f"{shape['transaction_id']}-2"} for shape in posted
    ]
    for shape in linked.plaid.history:
        shape |= {"account_id": "chk-2", "pending_transaction_id": None}
    linked.resume()
    linked.deliver()
    assert linked.spending()[0] == spent
    assert set(current(admin)) == {f"{name}-2" for name in names}


def test_sharing_another_account_fetches_nothing_again(
    admin: Engine,  # noqa: F811
    linked: Linked,
) -> None:
    linked.link(CHECKING)
    linked.report(CHECKING, CARD)
    assert len(linked.resume()["accounts"]) == 2
    [connection] = rows(admin, ProviderConnection)
    assert connection.cursor


def test_equal_rows_keep_their_own_answers(
    admin: Engine,  # noqa: F811
    linked: Linked,
) -> None:
    linked.link(CHECKING)
    linked.report(SAME_ACCOUNT)
    names = ("one", "two")
    linked.plaid.history = [
        food(transaction_id=name, account_id="chk-2") for name in names
    ]
    linked.resume()
    linked.deliver()
    linked.categorize("one", "shopping")
    linked.categorize("two", "transfer")
    linked.plaid.removed = list(names)
    linked.update()
    for name in names:
        linked.plaid.added = [food(transaction_id=name, account_id="chk-2")]
        linked.update()
    assert linked.spending()[0] == "12.34"
    assert {row.category for row in rows(admin, CategoryOverride)} == {
        "shopping",
        "transfer",
    }


def test_an_old_id_that_comes_back_stops_the_updates(
    admin: Engine,  # noqa: F811
    linked: Linked,
) -> None:
    """The balance would freeze otherwise, and nobody would know."""
    [first] = linked.link(CHECKING)
    linked.report(SAME_ACCOUNT)
    linked.plaid.history = [food(transaction_id="purchase-2", account_id="chk-2")]
    linked.resume()
    linked.deliver()

    linked.report(CHECKING | {"balances": {"current": 99, "iso_currency_code": "USD"}})
    linked.plaid.added = [food()]
    linked.update()
    [connection] = linked.send(1, "GET", CONNECTIONS, 200)
    assert connection["last_update_failed"]
    assert (linked.total()[0], linked.spending()[0]) == ("10.5", "12.34")
    linked.plaid.history = [food()]
    linked.resume()
    linked.deliver()
    assert (linked.total()[0], linked.spending()[0]) == ("99", "12.34")
    assert linked.accounts() == [first] and set(current(admin)) == {"purchase"}


def test_an_unclear_match_counts_nowhere_until_the_owner_answers(
    admin: Engine,  # noqa: F811
    linked: Linked,
) -> None:
    [first] = linked.link(CHECKING)
    total, spent = linked.total()[0], linked.spending()[0]
    linked.report(RENAMED)
    linked.plaid.history = [food(transaction_id="purchase-2", account_id="chk-2")]
    [copy] = linked.resume()["possible_copies"]
    assert copy.pop("id")
    assert copy == {
        "name": "Main Checking",
        "mask": "0001",
        "kind": "checking",
        "currency": "USD",
        "may_be": [first],
    }
    # Asking again keeps the question, and updates go on.
    question = rows(admin, PossibleCopy)
    linked.resume()
    assert rows(admin, PossibleCopy) == question
    linked.deliver()
    assert state(admin) == "active" and linked.accounts() == [first]
    for report, amount in ((linked.total(), total), (linked.spending(), spent)):
        assert report[0] == amount and "possible_copies" in report[1]

    [id_] = [str(q.id) for q in question]
    done = linked.answer(id_, first)
    assert done["possible_copies"] == []
    assert [a["account_id"] for a in done["accounts"]] == [first]
    linked.deliver()
    assert (linked.total()[0], linked.spending()[0]) == (total, spent)
    assert "possible_copies" not in linked.total()[1] + linked.spending()[1]
    assert current(admin) == {"purchase-2": UUID(first)}
    assert linked.source_of(first) == "chk-2"
    linked.answer(id_, first, 404)


def test_an_account_that_the_owner_calls_separate_counts_from_then_on(
    admin: Engine,  # noqa: F811
    linked: Linked,
) -> None:
    [first] = linked.link(CHECKING)
    linked.report(RENAMED)
    linked.plaid.history = [food(transaction_id="other", account_id="chk-2")]
    [copy] = linked.resume()["possible_copies"]
    linked.deliver()
    jobs = len(rows(admin, SyncJob))
    linked.answer(copy["id"], None)
    assert len(rows(admin, SyncJob)) == jobs + 1
    linked.deliver()
    assert set(linked.accounts()) == {first, copy["id"]}
    assert linked.total()[0] == "21.0" and linked.spending()[0] == "24.68"
    # It is not asked again.
    assert linked.resume()["possible_copies"] == []
    [added] = [r for r in rows(admin, AccountRow) if str(r.id) == copy["id"]]
    assert (added.name, added.kind, added.source) == (
        "Main Checking",
        "checking",
        "plaid",
    )


def test_accounts_that_look_alike_stay_apart(
    admin: Engine,  # noqa: F811
    linked: Linked,
) -> None:
    """The same name and digits twice, as some banks do."""
    twin = CHECKING | {"account_id": "twin"}
    before = linked.link(CHECKING, twin)
    assert len(before) == 2
    assert linked.resume()["possible_copies"] == [] and linked.accounts() == before

    linked.report(twin, SAME_ACCOUNT)
    [copy] = linked.resume()["possible_copies"]
    [gone] = copy["may_be"]
    assert linked.source_of(gone) == "chk"

    # Both changed, so either new one could be either old one.
    linked.report(SAME_ACCOUNT, CHECKING | {"account_id": "twin-2"})
    asked = linked.resume()["possible_copies"]
    assert [sorted(c["may_be"]) for c in asked] == [sorted(before)] * 2
    one, other = asked
    # The first answer leaves one account for the second question.
    [left] = linked.answer(one["id"], before[0])["possible_copies"]
    assert (left["id"], left["may_be"]) == (other["id"], [before[1]])
    linked.answer(other["id"], before[0], 422)
    linked.answer(other["id"], before[1])
    assert linked.accounts() == before
    assert len(rows(admin, AccountRow)) == len(before) + 6


def test_the_last_candidate_settles_the_other_question(linked: Linked) -> None:
    [first] = linked.link(CHECKING)
    linked.report(SAME_ACCOUNT, CHECKING | {"account_id": "chk-3"})
    one, other = linked.resume()["possible_copies"]
    done = linked.answer(one["id"], first)
    # Only one of them can continue the old account.
    assert done["possible_copies"] == []
    assert {a["account_id"] for a in done["accounts"]} == {first, other["id"]}


def test_another_account_at_the_same_bank_is_added(linked: Linked) -> None:
    [first] = linked.link(CHECKING)
    savings = {"account_id": "sav", "name": "Savings", "mask": "0002"}
    linked.report(savings | {"subtype": "savings"}, WALLET)
    resumed = linked.resume()
    assert resumed["possible_copies"] == [] and len(resumed["accounts"]) == 2
    assert linked.source_of(first) == "chk"


def test_a_question_ends_when_plaid_settles_it(
    admin: Engine,  # noqa: F811
    linked: Linked,
) -> None:
    [first] = linked.link(CHECKING)
    linked.report(RENAMED)
    [copy] = linked.resume()["possible_copies"]
    # The old ID is back beside the new one, so they are two accounts.
    linked.report(CHECKING, RENAMED)
    resumed = linked.resume()
    assert resumed["possible_copies"] == []
    assert {a["account_id"] for a in resumed["accounts"]} == {first, copy["id"]}

    linked.report(CHECKING | {"account_id": "chk-4", "mask": None})
    assert len(linked.resume()["possible_copies"]) == 1
    # The account in question is gone. If it comes back, it is not left out silently.
    linked.report(CHECKING, RENAMED)
    assert linked.resume()["possible_copies"] == []
    assert not rows(admin, PossibleCopy)
    linked.deliver()
    unnamed = CHECKING | {"account_id": "chk-4", "mask": None}
    linked.report(CHECKING, RENAMED, unnamed)
    linked.update()
    [connection] = linked.send(1, "GET", CONNECTIONS, 200)
    assert connection["last_update_failed"]
    assert len(linked.resume()["accounts"]) == 3


def test_questions_are_private_and_need_a_real_answer(
    admin: Engine,  # noqa: F811
    linked: Linked,
) -> None:
    [first] = linked.link(CHECKING)
    linked.report(RENAMED)
    [copy] = linked.resume()["possible_copies"]
    url = f"{linked.url}/possible-copies/{copy['id']}"
    linked.send(2, "POST", url, 404, {"same_as": None})
    linked.send(1, "POST", url, 422, {})
    linked.send(1, "POST", url, 422, {"same_as": str(UUID(int=1))})
    assert len(rows(admin, PossibleCopy)) == 1

    # Nothing is asked about a bank that is no longer connected.
    set_state(admin, "disconnected")
    [connection] = linked.send(1, "GET", CONNECTIONS, 200)
    assert connection["possible_copies"] == []
    assert "possible_copies" not in linked.total()[1]
    linked.send(1, "POST", url, 404, {"same_as": first})


def test_rollback_keeps_the_accounts_and_the_next_resume_asks_again(
    admin: Engine,  # noqa: F811
    linked: Linked,
) -> None:
    linked.link(CHECKING)
    linked.report(SAME_ACCOUNT)
    linked.resume()
    linked.report(RENAMED | {"account_id": "chk-3"})
    assert len(linked.resume()["possible_copies"]) == 1
    command.downgrade(CONFIG, "0013")
    assert "possible_copies" not in sa.inspect(admin).get_table_names()
    held = "SELECT source_id, account_id IS NOT NULL FROM provider_accounts ORDER BY 1"
    with admin.connect() as conn:
        found = [tuple(row) for row in conn.exec_driver_sql(held)]
    assert found == [("chk", False), ("chk-2", True), ("chk-3", False)]
    upgrade_with_log(admin)
    with admin.begin() as conn:
        # As ADR 0021 says for a login from before this revision.
        conn.exec_driver_sql(
            "GRANT UPDATE (account_id, retired, link_number, name, mask) "
            "ON public.provider_accounts TO finance_private;"
            "GRANT SELECT, INSERT, DELETE, UPDATE "
            "ON public.possible_copies TO finance_private"
        )
    assert len(linked.resume()["possible_copies"]) == 1


def test_accounts_without_a_name_are_never_matched_by_it(linked: Linked) -> None:
    linked.link(CHECKING | {"name": None})
    linked.report(SAME_ACCOUNT | {"name": None})
    assert len(linked.resume()["possible_copies"]) == 1


def test_the_question_uses_the_latest_name(linked: Linked) -> None:
    linked.link(CHECKING)
    linked.report(RENAMED)
    linked.resume()
    linked.report(RENAMED | {"name": "Third Name", "mask": "0009"})
    [copy] = linked.resume()["possible_copies"]
    assert (copy["name"], copy["mask"]) == ("Third Name", "0009")


def test_nickname_survives_a_bank_rename(linked: Linked) -> None:
    [account] = linked.link(CHECKING)
    path = f"/v1/accounts/{account}"
    before = linked.total(), linked.spending()
    linked.send(1, "PUT", path + "/nickname", 200, {"nickname": "Daily"})
    linked.report(CHECKING | {"name": "New bank label"})
    linked.resume()
    linked.deliver()
    saved = linked.send(1, "GET", path, 200)
    assert saved["name"] == "Daily"
    assert saved["original_name"] == "New bank label"
    fallback = linked.send(1, "PUT", path + "/nickname", 200, {"nickname": ""})
    assert fallback["name"] == "New bank label"
    assert (linked.total(), linked.spending()) == before
    # The adapter's placeholder is no name, so the stored one stands in for it.
    linked.report(CHECKING | {"name": UNNAMED})
    linked.resume()
    linked.deliver()
    assert linked.send(1, "GET", path, 200)["name"] == CHECKING["name"]
