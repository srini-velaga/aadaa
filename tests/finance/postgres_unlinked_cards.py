"""Payments to a card that isn't linked, against a fresh PostgreSQL container.

Every value is made up. The rules are in docs/adr/0042-unlinked-cards.md.
"""

from datetime import date
from typing import Any
from uuid import UUID

import pytest
import sqlalchemy as sa
from alembic import command
from financial_core.ledger import Category
from postgres import admin  # noqa: F401
from postgres_category_rules import RULES, ask, body_of, listed, rule_url, spending
from postgres_ledger import CARD, CONFIG, everything, record
from postgres_own_categories import choose
from postgres_transactions import LIST, Call, call, ids, owners  # noqa: F401
from sqlalchemy import Engine, select

from database.models import ActivityEvent, CategoryRule

STORE = "SYNTH STORE CARD AUTOPAY"
ROWS: dict[str, tuple[str, dict[str, Any]]] = {
    "jan": ("-100", {"merchant": f"{STORE} 0101", "posted_on": date(2026, 1, 9)}),
    "feb": ("-110", {"merchant": f"{STORE} 0202", "posted_on": date(2026, 2, 9)}),
    "mar": (
        "-120",
        {"merchant": "Synth  Store card autopay 03", "posted_on": date(2026, 3, 9)},
    ),
    "air": ("-90", {"merchant": "Synth air card", "posted_on": date(2026, 3, 8)}),
    "bare": ("-80", {"merchant": None}),
}


def answer_url(row: object) -> str:
    return f"{LIST}/{row}/unlinked-card"


def answer(
    call: Call,  # noqa: F811
    row: object,
    counted: bool,
    agreed: int,
    status: int = 200,
    user: int = 1,
) -> Any:
    body = {"counted": counted, "agreed_payments": agreed}
    return call(user, "PUT", answer_url(row), status, json=body)


def add_rows(admin: Engine, owner: UUID) -> dict[str, str]:  # noqa: F811
    with admin.begin() as conn:
        return {
            name: str(
                record(
                    conn,
                    owner,
                    name,
                    amount,
                    **{"provider_category": Category.CARD_PAYMENT} | values,
                )
            )
            for name, (amount, values) in ROWS.items()
        }


def link_card(admin: Engine, owner: UUID) -> None:  # noqa: F811
    """The bank gives the card's transactions since February 1."""
    with admin.begin() as conn:
        for name, amount, category, day in (
            ("bought", "-110", Category.SHOPPING, date(2026, 2, 1)),
            ("paid-feb", "110", Category.CARD_PAYMENT, date(2026, 2, 10)),
            ("more", "-50", Category.DINING, date(2026, 2, 20)),
        ):
            record(
                conn,
                owner,
                name,
                amount,
                account_id=CARD,
                provider_category=category,
                posted_on=day,
                merchant="Synthetic on the card",
            )


def asked(call: Call) -> dict[str, tuple[int, bool, bool, bool]]:  # noqa: F811
    """What each payment to a card that isn't linked says about that card."""
    return {
        row_id: (card["payments"], card["counted"], card["linked"], card["latest"])
        for row_id, row in listed(call).items()
        if (card := row["unlinked_card"])
    }


def test_one_answer_covers_every_payment_to_that_card(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    rows = add_rows(admin, owners[1])
    theirs = add_rows(admin, owners[2])
    stored = everything(admin)
    assert spending(call) == {"total": "0"}
    before = asked(call)
    assert before == {
        rows["jan"]: (3, False, False, False),
        rows["feb"]: (3, False, False, False),
        rows["mar"]: (3, False, False, True),
        rows["air"]: (1, False, False, True),
    }
    # Another number than there is, a payment that names no card, and someone else's.
    answer(call, rows["mar"], True, 2, 409)
    answer(call, rows["bare"], True, 1, 409)
    answer(call, theirs["mar"], True, 3, 404)
    assert everything(admin) == stored

    changed = answer(call, rows["mar"], True, 3)["transactions"]
    assert {row["id"] for row in changed} == {rows[n] for n in ("jan", "feb", "mar")}
    for row in changed:
        assert row["rule_category"] == "unlinked_cards"
        assert row["provider_category"] == "card_payment"
        assert row["exclusion"] is None
    assert spending(call) == {"unlinked_cards": "330", "total": "330"}
    assert listed(call)[rows["air"]]["exclusion"]["kind"] == "card_payment"
    found = ids(call, 1, category="unlinked_cards")
    assert set(map(str, found)) == {rows[n] for n in ("jan", "feb", "mar")}
    # Every category in the breakdown can be opened.
    months = call(1, "GET", "/v1/cash-flow/breakdown")["periods"]
    opened = [
        call(
            1,
            "GET",
            "/v1/cash-flow/vendors",
            params={"period": month["period"], "category": found["category"]},
        )["vendors"][0]["amount"]
        for month in months
        for found in month["categories"]
        if found["category"]
    ]
    assert opened == ["100", "110", "120"]
    # Nobody else's payments changed.
    assert spending(call, 2) == {"total": "0"}
    # Repeating it changes nothing.
    stored = everything(admin)
    assert answer(call, rows["jan"], True, 3)["transactions"] == changed
    assert everything(admin) == stored

    # A new payment follows the answer, and only that card's.
    with admin.begin() as conn:
        payment = {"provider_category": Category.CARD_PAYMENT}
        day = date(2026, 4, 9)
        record(conn, owners[1], "a", "-7", merchant=STORE, posted_on=day, **payment)
        other = f"{STORE} plus"
        record(conn, owners[1], "b", "-8", merchant=other, posted_on=day, **payment)
    assert spending(call) == {"unlinked_cards": "337", "total": "337"}

    # The answer can be taken back from any of them.
    answer(call, rows["feb"], False, 3, 409)
    answer(call, rows["feb"], False, 4)
    assert spending(call) == {"total": "0"}
    with admin.connect() as conn:
        assert not conn.execute(select(CategoryRule.id)).all()
        assert conn.scalars(
            select(ActivityEvent.action)
            .where(
                ActivityEvent.owner_id == owners[1], ActivityEvent.action != "signed_in"
            )
            .order_by(ActivityEvent.happened_at)
        ).all() == ["category_rule_set", "category_rule_removed"]


def test_linking_the_card_later_counts_nothing_twice(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    rows = add_rows(admin, owners[1])
    answer(call, rows["mar"], True, 3)
    link_card(admin, owners[1])
    # January is from before the card's history. The payment of March waits for its
    # other side, and the purchases since February count themselves.
    assert spending(call) == {
        "unlinked_cards": "100",
        "shopping": "110",
        "dining": "50",
        "total": "260",
    }
    after = listed(call)
    assert after[rows["feb"]]["rule_category"] is None
    assert after[rows["mar"]]["exclusion"]["kind"] == "card_payment"
    cards = asked(call)
    assert cards == {
        rows["jan"]: (1, True, True, True),
        rows["air"]: (1, False, False, True),
    }
    # Settings names the same number, and can take it back as well.
    [rule] = call(1, "GET", RULES)
    assert (rule["category"], rule["transactions"]) == ("unlinked_cards", 1)
    assert rule["keyword"] == "Synth Store card autopay"
    # Rejecting the match says that the money never reached this card.
    [pair] = after[rows["feb"]]["transfers"]
    url = f"/v1/transfers/{pair['outflow_id']}/{pair['inflow_id']}"
    parted = call(1, "PUT", url, json={"accepted": False})["transactions"]
    # The answer names every payment that changed with it, not only equal amounts.
    assert {rows["jan"], rows["feb"], rows["mar"]} <= {row["id"] for row in parted}
    call(1, "PUT", url, json={"accepted": None})
    answer(call, rows["jan"], False, 1)
    assert spending(call)["total"] == "160"
    # A linked card is nothing to ask about.
    assert asked(call).keys() == {rows["air"]}
    answer(call, rows["jan"], True, 1, 409)
    # Taking it back again is safe, also without a question to go back to.
    [again] = answer(call, rows["jan"], False, 1)["transactions"]
    assert (again["id"], again["unlinked_card"]) == (rows["jan"], None)


def test_the_answer_and_keywords_never_meet(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    rows = add_rows(admin, owners[1])
    with admin.begin() as conn:
        # From a file, so without a category.
        plain = record(
            conn, owners[1], "plain", "-5", merchant=STORE, provider_category=None
        )
    answer(call, rows["jan"], True, 3)
    total = {"unlinked_cards": "330", None: "5", "total": "335"}
    assert spending(call) == total
    question = ask(call, plain, "housing", STORE)
    assert (question["rule_category"], question["changes"]) == (None, 1)
    call(1, "PUT", rule_url(plain), json=body_of("housing", 1, STORE))
    assert spending(call) == {"unlinked_cards": "330", "housing": "5", "total": "335"}
    found = {row["category"]: row for row in call(1, "GET", RULES)}
    assert {name: row["transactions"] for name, row in found.items()} == {
        "unlinked_cards": 3,
        "housing": 1,
    }
    # Nothing else gives this category, and Settings can only remove the answer.
    choose(call, plain, "unlinked_cards", 422)
    ask(call, plain, "unlinked_cards", STORE, 422)
    url = f"{RULES}/{found['unlinked_cards']['id']}"
    call(1, "PUT", url, 422, json={"category": "dining", "agreed_changes": 3})
    url = f"{RULES}/{found['housing']['id']}"
    call(1, "PUT", url, 422, json={"category": "unlinked_cards", "agreed_changes": 1})
    # The owner's category for one payment wins, and the rest still count.
    choose(call, rows["jan"], "card_payment")
    assert spending(call)["unlinked_cards"] == "230"
    url = f"{RULES}/{found['unlinked_cards']['id']}"
    with pytest.raises(ValueError, match="Expecting value"):
        call(1, "DELETE", url, 204, params={"agreed_changes": 2})
    assert spending(call) == {"housing": "5", "total": "5"}


def test_going_back_stops_while_an_answer_is_stored(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    rows = add_rows(admin, owners[1])
    command.downgrade(CONFIG, "0025")
    command.upgrade(CONFIG, "head")
    answer(call, rows["jan"], True, 3)
    stored = everything(admin)
    with pytest.raises(sa.exc.IntegrityError):
        command.downgrade(CONFIG, "0025")
    assert everything(admin) == stored
    answer(call, rows["jan"], False, 3)
    command.downgrade(CONFIG, "0025")
