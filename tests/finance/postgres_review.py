"""The queue of questions against a fresh PostgreSQL container. Every value is made up.

See docs/adr/0007-cash-flow-and-transfers.md and docs/adr/0042-unlinked-cards.md.
"""

from datetime import date
from typing import Any
from uuid import UUID

from fastapi.testclient import TestClient
from finance_api import app
from financial_core.ledger import Category
from postgres import admin  # noqa: F401
from postgres_ledger import CARD, everything, record
from postgres_transactions import LIST, Call, call, owners  # noqa: F401
from postgres_unlinked_cards import add_rows, answer
from sqlalchemy import Engine

REVIEW = "/v1/review"
CASH_FLOW = "/v1/cash-flow?start=2026-01&end=2026-03"


def add_pairs(admin: Engine, owner: UUID) -> dict[str, str]:  # noqa: F811
    """One withdrawal with two possible arrivals of the same amount."""
    values: dict[str, Any] = {"posted_on": date(2026, 3, 2)}
    with admin.begin() as conn:
        return {
            name: str(
                record(
                    conn,
                    owner,
                    name,
                    amount,
                    merchant=f"Synthetic {name}",
                    provider_category=category,
                    **account,
                    **values,
                )
            )
            for name, amount, category, account in (
                ("out", "-300", Category.TRANSFER, {}),
                ("first", "300", Category.TRANSFER, {"account_id": CARD}),
                ("second", "300", Category.TRANSFER, {"account_id": CARD}),
                # The same amount for another reason is no question.
                ("shop", "-42", Category.SHOPPING, {}),
                ("pay", "42", Category.INCOME, {"account_id": CARD}),
            )
        }


def waiting(call: Call, user: int = 1) -> tuple[list[tuple[str, str]], list[str]]:  # noqa: F811
    found = call(user, "GET", REVIEW)
    return (
        [(p["outflow"]["id"], p["inflow"]["id"]) for p in found["transfers"]],
        [row["id"] for row in found["cards"]],
    )


def test_one_queue_for_the_owner_only(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    pairs = add_pairs(admin, owners[1])
    cards = add_rows(admin, owners[1])
    stored = everything(admin)
    questions, asked = waiting(call)
    assert sorted(questions) == sorted(
        [(pairs["out"], pairs["first"]), (pairs["out"], pairs["second"])]
    )
    # One question for each card, on its newest payment, with how many it is about.
    # A payment without a description names no card, so nothing asks about it.
    assert set(asked) == {cards["mar"], cards["air"]}
    newest = call(1, "GET", REVIEW)["cards"]
    counts = {row["id"]: row["unlinked_card"]["payments"] for row in newest}
    assert counts[cards["mar"]] == 3
    assert call(1, "GET", CASH_FLOW)["cards_to_review"] == 2
    assert waiting(call, 2) == ([], [])
    assert call(2, "GET", CASH_FLOW)["cards_to_review"] == 0
    assert everything(admin) == stored

    # A stale count saves nothing, and an answer can be taken back.
    answer(call, cards["mar"], True, 2, status=409)
    answer(call, cards["mar"], True, 3)
    answer(call, cards["mar"], True, 3)
    assert waiting(call)[1] == [cards["air"]]
    assert call(1, "GET", CASH_FLOW)["cards_to_review"] == 1
    answer(call, cards["mar"], False, 3)
    assert cards["mar"] in waiting(call)[1]

    # One answer settles both possible pairs of that row, and taking it back asks again.
    url = f"/v1/transfers/{pairs['out']}/{pairs['first']}"
    call(1, "PUT", url, json={"accepted": True})
    call(1, "PUT", url, json={"accepted": True})
    assert waiting(call)[0] == []
    (kept,) = call(1, "GET", REVIEW)["answered"]
    assert (kept["outflow"]["id"], kept["accepted"]) == (pairs["out"], True)
    assert kept["state"] == "matched"
    assert call(2, "GET", REVIEW)["answered"] == []
    call(1, "PUT", url, json={"accepted": None})
    assert len(waiting(call)[0]) == 2
    rows = call(1, "GET", LIST)["items"]
    assert {row["id"] for row in rows} >= set(pairs.values())

    # A side that changes leaves the answer unused, and the list says so.
    call(1, "PUT", url, json={"accepted": True})
    with admin.begin() as conn:
        record(
            conn,
            owners[1],
            "first",
            "301",
            account_id=CARD,
            merchant="Synthetic first",
            posted_on=date(2026, 3, 2),
            provider_category=Category.TRANSFER,
        )
    (kept,) = call(1, "GET", REVIEW)["answered"]
    assert (kept["state"], kept["accepted"]) == ("separate", True)


def test_it_needs_a_sign_in() -> None:
    assert TestClient(app).get(REVIEW).status_code == 401
