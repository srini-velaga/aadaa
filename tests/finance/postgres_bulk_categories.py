"""Changing the category of several transactions, against a fresh PostgreSQL."""

from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import UUID, uuid4

import sqlalchemy as sa
from financial_core.bulk_categories import MAX_SELECTED
from financial_core.ledger import Category
from postgres import admin  # noqa: F401
from postgres_ledger import CARD, CHECKING, everything, record
from postgres_transactions import LIST, Call, call, owners  # noqa: F401
from postgres_unlinked_cards import add_rows, answer
from sqlalchemy import Engine

from database.ledger import remove_transaction
from database.models import CategoryOverride

URL = f"{LIST}/categories"
CAFE = {"merchant": "Synthetic Corner Cafe", "provider_category": Category.GROCERIES}


def asked(call: Call, ids: Iterable[UUID], category: str = "dining") -> Any:  # noqa: F811
    body = {"category": category, "transaction_ids": [str(i) for i in ids]}
    return call(1, "POST", f"{URL}/preview", json=body)["transactions"]


def agreed(found: Any, category: str = "dining") -> dict[str, Any]:
    """What the page sends: those that change, as the owner saw them."""
    return {
        "category": category,
        "transactions": [
            {"id": one["id"], "category": one["category"]}
            for one in found
            if one["outcome"] == "changes"
        ],
    }


def shown(call: Call, user: int = 1) -> dict[str, str | None]:  # noqa: F811
    items = call(user, "GET", LIST, params={"limit": 100})["items"]
    return {
        i["id"]: i["category_override"] or i["rule_category"] or i["provider_category"]
        for i in items
    }


def test_only_the_chosen_ones_that_differ_change(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        one, two, lookalike = (
            record(conn, owners[1], f"cafe-{i}", **CAFE) for i in "abc"
        )
        already = record(conn, owners[1], "d", provider_category=Category.DINING)
    found = asked(call, [one, already, two, one])
    assert found == [
        {"id": str(one), "category": "groceries", "outcome": "changes"},
        {"id": str(already), "category": "dining", "outcome": "same"},
        {"id": str(two), "category": "groceries", "outcome": "changes"},
    ]
    assert shown(call)[str(one)] == "groceries"

    body = agreed(found)
    saved = call(1, "PUT", URL, json=body)["transactions"]
    assert {str(one), str(two)} <= {item["id"] for item in saved}
    expected = {str(one), str(two), str(already)}
    after = shown(call)
    assert {i for i, category in after.items() if category == "dining"} == expected
    assert after[str(lookalike)] == "groceries"
    # The one that was in it already got no choice of its own, and nothing set a rule.
    with admin.begin() as conn:
        chosen = conn.scalars(sa.select(CategoryOverride.transaction_id)).all()
    assert set(chosen) == {one, two}
    assert call(1, "GET", "/v1/category-rules") == []

    # A second press, or an answer that got lost, changes nothing more.
    stored = everything(admin)
    call(1, "PUT", URL, json=body)
    assert everything(admin) == stored
    with ThreadPoolExecutor() as both:
        back = {**agreed(asked(call, [one, two], "health"), "health")}
        [*_] = both.map(lambda _: call(1, "PUT", URL, json=back), range(2))
    assert shown(call)[str(one)] == shown(call)[str(two)] == "health"


def test_a_changed_selection_saves_nothing(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        one, two, gone = (record(conn, owners[1], f"cafe-{i}", **CAFE) for i in "abc")
        theirs = record(conn, owners[2], "theirs", **CAFE)
    body = agreed(asked(call, [one, two, gone]))
    assert len(body["transactions"]) == 3
    # Another tab gave one of them something else.
    call(1, "PUT", f"{LIST}/{two}/category", json={"category": "travel"})
    before = everything(admin)
    call(1, "PUT", URL, 409, json=body)
    assert everything(admin) == before

    body = agreed(asked(call, [one, two, gone]))
    with admin.begin() as conn:
        remove_transaction(conn, owners[1], CHECKING, "cafe-c")
    before = everything(admin)
    call(1, "PUT", URL, 409, json=body)
    # Another person's transaction is the same as one that never was.
    for stranger in (theirs, uuid4()):
        assert asked(call, [stranger, one]) == [
            {"id": str(stranger), "category": None, "outcome": "not_found"},
            {"id": str(one), "category": "groceries", "outcome": "changes"},
        ]
        forged = {"id": str(stranger), "category": "groceries"}
        mixed = {**body, "transactions": [forged, *body["transactions"][:1]]}
        call(1, "PUT", URL, 409, json=mixed)
    assert everything(admin) == before
    assert shown(call, 2) == {str(theirs): "groceries"}


def test_moves_between_accounts_are_left_alone(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    def add(source: str, amount: str, category: Category | None, **values: Any) -> UUID:
        return record(
            conn, owners[1], source, amount, provider_category=category, **values
        )

    with admin.begin() as conn:
        rows = {
            add("out", "-300", Category.CARD_PAYMENT): "card_payment",
            add("in", "300", Category.TRANSFER, account_id=CARD): "card_payment",
            add("alone", "-120", Category.TRANSFER): "transfer",
            add("paid", "-90", Category.CARD_PAYMENT): "card_payment",
            # It counts, and may still be the other side of the one below.
            add("maybe", "-60", Category.SHOPPING): "transfer",
            add("other", "60", Category.TRANSFER, account_id=CARD): "card_payment",
            add("wait", "-8", Category.SHOPPING, pending=True): "changes",
            add("bare", "-9", None): "changes",
        }
    found = {UUID(one["id"]): one["outcome"] for one in asked(call, rows)}
    assert found == rows
    # Nobody can get around the preview.
    before = everything(admin)
    for one in asked(call, rows):
        if one["outcome"] != "changes":
            body = agreed([one | {"outcome": "changes"}])
            call(1, "PUT", URL, 409, json=body)
    assert everything(admin) == before
    call(1, "PUT", URL, json=agreed(asked(call, rows)))
    totals = call(1, "GET", LIST, params={"category": "dining"})["totals"]
    assert (totals["matches"], totals["spending"]) == (2, "9")


def test_a_change_to_a_transfer_can_be_sent_again(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        rows = [record(conn, owners[1], f"cafe-{i}", **CAFE) for i in "ab"]
    for category in ("transfer", "card_payment"):
        body = agreed(asked(call, rows, category), category)
        assert len(body["transactions"]) == 2
        call(1, "PUT", URL, json=body)
        saved = everything(admin)
        # The first answer was lost.
        call(1, "PUT", URL, json=body)
        assert everything(admin) == saved
        assert {one["outcome"] for one in asked(call, rows, category)} == {"same"}
        for row in rows:
            call(1, "PUT", f"{LIST}/{row}/category", json={"category": "dining"})


def test_what_can_be_asked(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        rows = [record(conn, owners[1], str(i), **CAFE) for i in range(MAX_SELECTED)]
    own = {"name": "Synthetic treats", "counts_as": "not_counted"}
    mine = call(1, "POST", "/v1/categories", 201, json=own)["id"]
    theirs = call(2, "POST", "/v1/categories", 201, json=own)["id"]
    body = agreed(asked(call, rows, mine), mine)
    assert len(body["transactions"]) == MAX_SELECTED
    call(1, "PUT", URL, json=body)
    assert set(shown(call).values()) == {mine}
    # One of the owner's own that does not count is no transfer.
    call(1, "PUT", URL, json=agreed(asked(call, rows[:2])))
    assert [*shown(call).values()].count("dining") == 2

    more = [*map(str, rows), str(uuid4())]
    preview = f"{URL}/preview"
    for ids in ([], more):
        question: dict[str, Any] = {"category": "dining", "transaction_ids": ids}
        call(1, "POST", preview, 422, json=question)
        changes = [{"id": i, "category": None} for i in ids]
        body = {"category": "dining", "transactions": changes}
        call(1, "PUT", URL, 422, json=body)
    twice = [{"id": more[0], "category": c} for c in ("dining", None)]
    call(1, "PUT", URL, 422, json={"category": "travel", "transactions": twice})
    one = [{"id": more[0], "category": "dining"}]
    for refused in (theirs, "unlinked_cards", None):
        question = {"category": refused, "transaction_ids": more[0:1]}
        call(1, "POST", preview, 422, json=question)
        call(1, "PUT", URL, 422, json={"category": refused, "transactions": one})


def test_a_counted_card_payment_is_left_alone(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    rows = add_rows(admin, owners[1])
    chosen = [UUID(rows["mar"])]
    answer(call, rows["mar"], True, 3)
    # The list says "Unlinked cards", so the preview may not say that nothing changes.
    for category in ("card_payment", "dining"):
        [found] = asked(call, chosen, category)
        assert (found["category"], found["outcome"]) == (
            "unlinked_cards",
            "card_payment",
        )
