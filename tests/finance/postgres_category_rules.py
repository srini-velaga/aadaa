"""Always using a category for a merchant, against a fresh PostgreSQL container.

Every value is made up. The rules are in docs/adr/0030-category-rules.md.
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from financial_core.ledger import SPENDING, Category
from postgres import admin, runtime  # noqa: F401
from postgres_imports import CAFE, HEAD, PREVIEW, SHOP, confirm_url, file, send  # noqa: F401
from postgres_ledger import (
    CARD,
    CHECKING,
    CONFIG,
    add_accounts,
    everything,
    record,
)
from postgres_transactions import LIST, Call, call, owners  # noqa: F401
from sqlalchemy import Engine, select

from database.category_rules import load_rules, remove_rule, save_rule
from database.connection import owner_transaction
from database.demo import DEMO
from database.ledger import (
    Move,
    Record,
    Remove,
    apply_changes,
    apply_one,
    load_ledger,
    move_transaction,
    remove_transaction,
    set_category,
)
from database.models import CategoryRule, Owner, TransactionRow
from database.seed import SECOND, seed

RULES = "/v1/category-rules"
CAFE_NAME = "Synthetic cafe"


def rule_url(row: object) -> str:
    return f"{LIST}/{row}/category-rule"


def listed(call: Call, user: int = 1) -> dict[str, dict[str, Any]]:  # noqa: F811
    return {row["id"]: row for row in call(user, "GET", LIST)["items"]}


def categories(call: Call, user: int = 1) -> dict[str, str | None]:  # noqa: F811
    return {
        id: row["category_override"] or row["rule_category"] or row["provider_category"]
        for id, row in listed(call, user).items()
    }


def spending(call: Call, user: int = 1) -> dict[str | None, str]:  # noqa: F811
    """Spending by category, from the same totals that the pages show."""
    flow = call(user, "GET", "/v1/cash-flow")
    found = {row["category"]: row["amount"] for row in flow["categories"]}
    found["total"] = flow["total"]["spending"]
    return found


def test_changing_every_past_transaction_of_a_merchant(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    unknown: dict[str, Any] = {"provider_category": None}
    with admin.begin() as conn:
        rows = {
            name: str(record(conn, owners[1], name, amount, **values))
            for name, amount, values in (
                ("first", "-1", {"merchant": CAFE_NAME, **unknown}),
                ("case", "-2", {"merchant": "  SYNTHETIC \t Cafe ", **unknown}),
                ("bank", "-4", {"merchant": CAFE_NAME, "account_id": CARD}),
                ("same", "-8", {"merchant": CAFE_NAME, "provider_category": "dining"}),
                ("own", "-16", {"merchant": CAFE_NAME, **unknown}),
                ("other", "-32", {"merchant": CAFE_NAME + " 2", **unknown}),
                ("bare", "-64", {"merchant": None, **unknown}),
                ("blank", "-128", {"merchant": " ", **unknown}),
            )
        }
        theirs = str(record(conn, owners[2], "a", merchant=CAFE_NAME, **unknown))
    call(1, "PUT", f"{LIST}/{rows['own']}/category", json={"category": "travel"})
    before, stored = listed(call), everything(admin)
    old_spending = spending(call)

    url = rule_url(rows["first"])
    preview = call(1, "GET", url, params={"category": "dining"})
    # The one with its own category stays, and one is in this category already.
    assert preview == {"merchant": CAFE_NAME, "rule_category": None, "changes": 3}
    assert everything(admin) == stored
    # What the owner agreed to has to be what happens.
    for agreed in (0, 2, 4):
        body = {"category": "dining", "agreed_changes": agreed}
        call(1, "PUT", url, 409, json=body)
    assert everything(admin) == stored

    body = {"category": "dining", "agreed_changes": 3}
    for _ in range(2):
        rule = call(1, "PUT", url, json=body)
        assert (rule["merchant"], rule["category"]) == (CAFE_NAME, "dining")
        assert rule["transactions"] == 4
        assert call(1, "GET", RULES) == [rule]
    after = listed(call)
    ruled = {"first", "case", "bank", "same"}
    for name, id in rows.items():
        expected = "dining" if name in ruled | {"own"} else None
        assert after[id]["rule_category"] == expected
        # The original and the owner's own category are never changed.
        assert after[id] | {"rule_category": None} == before[id] | {
            "exclusion": after[id]["exclusion"]
        }
    assert after[rows["own"]]["category_override"] == "travel"
    now = everything(admin)
    assert {name for name in now if now[name] != stored[name]} == {"category_rules"}
    assert (old_spending["dining"], spending(call)["dining"]) == ("8", "15")
    assert spending(call)["travel"] == "16"
    # The filter follows the category in effect.
    found = call(1, "GET", LIST, params={"category": "dining"})["items"]
    assert {row["id"] for row in found} == {rows[name] for name in ruled}

    # Nobody else is affected, or can see or change it.
    assert listed(call, 2)[theirs]["rule_category"] is None
    assert call(2, "GET", RULES) == []
    call(2, "GET", url, 404, params={"category": "dining"})
    call(2, "PUT", url, 404, json=body)
    call(2, "PUT", f"{RULES}/{rule['id']}", 404, json=body)
    remove(call, rule, user=2)
    assert everything(admin) == now

    # A row whose own category is removed follows the rule.
    call(1, "PUT", f"{LIST}/{rows['own']}/category", json={"category": None})
    assert categories(call)[rows["own"]] == "dining"
    call(1, "PUT", f"{LIST}/{rows['own']}/category", json={"category": "travel"})

    # Removing it restores what was there before, also only for the agreed number.
    for agreed in (3, 5):
        params = {"agreed_changes": agreed}
        call(1, "DELETE", f"{RULES}/{rule['id']}", 409, params=params)
    call(1, "DELETE", f"{RULES}/{rule['id']}", 422)
    assert everything(admin) == now
    # Repeating it is safe.
    for _ in range(2):
        remove(call, rule)
        assert listed(call) == before and spending(call) == old_spending
    assert everything(admin) == stored


def remove(call: Call, rule: dict[str, Any], user: int = 1) -> None:  # noqa: F811
    params = {"agreed_changes": rule["transactions"]}
    # The shared helper reads every answer as JSON, and this one is empty.
    with pytest.raises(ValueError, match="Expecting value"):
        call(user, "DELETE", f"{RULES}/{rule['id']}", 204, params=params)


def test_only_new_transactions(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    cafe: dict[str, Any] = {"merchant": CAFE_NAME, "provider_category": None}
    owner = owners[1]
    with admin.begin() as conn:
        old = record(conn, owner, "old", "-1", **cafe)
        waiting = record(conn, owner, "waiting", "-2", pending=True, **cafe)
        own = record(conn, owner, "own", "-4", **cafe)
        assert set_category(conn, owner, own, Category.TRAVEL)
    past = spending(call)
    body = {"category": "dining", "agreed_changes": None}
    for _ in range(2):
        rule = call(1, "PUT", rule_url(old), json=body)
        assert rule["transactions"] == 0
    assert set(r["rule_category"] for r in listed(call).values()) == {None}
    assert spending(call) == past

    with admin.begin() as conn:
        new = record(conn, owner, "new", "-8", merchant="SYNTHETIC CAFE")
        # An older charge that posts now is still the one from before.
        posted = record(
            conn, owner, "posted", "-2", predecessor_source_id="waiting", **cafe
        )
        # So is one that the bank lists in another account.
        record(conn, owner, "old", "-1", account_id=CARD, **cafe)
        move_transaction(conn, owner, "old", CHECKING, CARD)
    found = {UUID(id): row["rule_category"] for id, row in listed(call).items()}
    moved = (set(found) - {new, posted, own}).pop()
    assert found == {new: "dining", posted: None, own: None, moved: None}
    assert waiting not in found and old not in found
    assert call(1, "GET", RULES)[0]["transactions"] == 1

    # The owner can still include them later, and sees how many there are.
    url = rule_url(moved)
    preview = call(1, "GET", url, params={"category": "dining"})
    assert (preview["rule_category"], preview["changes"]) == ("dining", 2)
    # Another category cannot leave the ones of this rule as they are.
    call(1, "PUT", url, 409, json={"category": "groceries", "agreed_changes": None})
    assert call(1, "GET", url, params={"category": "groceries"})["changes"] == 3
    rule = call(1, "PUT", url, json={"category": "groceries", "agreed_changes": 3})
    assert (rule["category"], rule["transactions"]) == ("groceries", 3)
    assert set(categories(call).values()) == {"groceries", "travel"}


def test_a_rule_stays_within_spending(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        rows = {
            category: record(conn, owners[1], str(category), provider_category=category)
            for category in (*Category, None)
        }
    url = rule_url(rows[None])
    before = call(1, "GET", "/v1/cash-flow")
    for category in Category:
        if category not in SPENDING:
            call(1, "GET", url, 422, params={"category": category.value})
            body = {"category": category.value, "agreed_changes": None}
            call(1, "PUT", url, 422, json=body)
    for bad in (
        {},
        {"category": "health"},
        {"category": None, "agreed_changes": 1},
        {"category": "health", "agreed_changes": -1},
        {"category": "health", "agreed_changes": "1"},
        {"category": "health", "agreed_changes": 1, "merchant": "x"},
    ):
        call(1, "PUT", url, 422, json=bad)

    changes = call(1, "GET", url, params={"category": "health"})["changes"]
    assert changes == len(SPENDING)
    call(1, "PUT", url, json={"category": "health", "agreed_changes": changes})
    found = categories(call)
    for original, row in rows.items():
        kept = original is not None and original not in SPENDING
        assert found[str(row)] == (original if kept else "health")
    after = call(1, "GET", "/v1/cash-flow")
    # Money moves between spending categories, never into or out of spending.
    assert after["total"] == before["total"]
    assert after["categories"] == [
        {**after["categories"][0], "category": "health", "amount": "900"}
    ]


def test_the_list_in_settings(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        b, a = (
            record(conn, owners[1], name, merchant=f"Synthetic {name}")
            for name in ("b", "a")
        )
        record(conn, owners[1], "b2", merchant="Synthetic B")
        kept = record(conn, owners[1], "a2", merchant="Synthetic A")
    for row, agreed in ((b, 2), (a, None)):
        body = {"category": "health", "agreed_changes": agreed}
        call(1, "PUT", rule_url(row), json=body)
    rules = call(1, "GET", RULES)
    assert [(r["merchant"], r["transactions"]) for r in rules] == [
        ("Synthetic a", 0),
        ("Synthetic b", 2),
    ]
    url = f"{RULES}/{rules[1]['id']}"
    call(1, "PUT", url, 409, json={"category": "fees", "agreed_changes": 1})
    call(1, "PUT", url, 422, json={"category": "income", "agreed_changes": 2})
    for _ in range(2):
        changed = call(1, "PUT", url, json={"category": "fees", "agreed_changes": 2})
        assert changed == rules[1] | {"category": "fees"}
    assert categories(call)[str(b)] == "fees"
    # A transaction that was kept from before the rule stays as it is.
    first = f"{RULES}/{rules[0]['id']}"
    call(1, "PUT", first, json={"category": "fees", "agreed_changes": 0})
    assert categories(call)[str(kept)] == "shopping"
    missing = f"{RULES}/{uuid4()}"
    call(1, "PUT", missing, 404, json={"category": "fees", "agreed_changes": 0})


def test_uploads_follow_rules_and_undoing_one_leaves_them(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    send: Any,  # noqa: F811
) -> None:
    preview = send(1, "POST", PREVIEW, 201, file(SHOP, CAFE))
    send(1, "POST", confirm_url(preview), 200, {})
    with admin.begin() as conn:
        found = {r.merchant: r.id for r in load_ledger(conn, owners[1])[0]}
        shop, cafe = found["Synthetic shop"], found[CAFE_NAME]
        for row, category, agreed in (
            (shop, Category.SHOPPING, 1),
            (cafe, Category.DINING, None),
        ):
            assert save_rule(conn, owners[1], row, category, agreed)
    items = send(1, "GET", LIST, 200)["items"]
    assert {r["rule_category"] for r in items} == {"shopping", None}
    send(1, "DELETE", f"/v1/imports/{preview['id']}", 204)
    assert [r["merchant"] for r in send(1, "GET", RULES, 200)] == [
        "Synthetic cafe",
        "Synthetic shop",
    ]
    again = send(1, "POST", PREVIEW, 201, file(SHOP.upper(), CAFE))
    send(1, "POST", confirm_url(again), 200, {})
    items = send(1, "GET", LIST, 200)["items"]
    assert {(r["provider_category"], r["rule_category"]) for r in items} == {
        (None, "shopping"),
        (None, "dining"),
    }


def test_kept_rows_follow_every_version(runtime: Engine) -> None:  # noqa: F811
    """One at a time and in batches, as a sync applies them."""
    cafe: dict[str, Any] = {"merchant": CAFE_NAME, "provider_category": None}
    fields: dict[str, Any] = dict(
        currency="USD", amount=Decimal(-1), posted_on=date(2026, 3, 1), pending=False
    )
    with owner_transaction(runtime, DEMO) as conn:
        add_accounts(conn, DEMO)
        pending = record(conn, DEMO, "pending", pending=True, **cafe)
        record(conn, DEMO, "moving", **cafe)
        assert save_rule(conn, DEMO, pending, Category.DINING, None)

        def ruled() -> dict[UUID, bool]:
            rows, _ = load_ledger(conn, DEMO)
            return {r.id: r.rule_category is not None for r in rows}

        assert set(ruled().values()) == {False}
        apply_changes(
            conn,
            DEMO,
            [
                Record(
                    CHECKING,
                    "posted",
                    **fields,
                    **cafe,
                    predecessor_source_id="pending",
                ),
                Record(CARD, "moving", **fields, **cafe),
                Move("moving", CHECKING, CARD),
                Record(CHECKING, "new", **fields, **cafe),
            ],
        )
        assert sorted(ruled().values()) == [False, False, True]
        # The bank withdraws the posted version, so the pending one counts again.
        remove_transaction(conn, DEMO, CHECKING, "posted")
        assert ruled()[pending] is False
        [rule] = load_rules(conn, DEMO)
        assert rule.transactions == 1
        remove_rule(conn, DEMO, rule.id, 1)
        assert set(ruled().values()) == {False}
    with owner_transaction(runtime, SECOND) as conn:
        add_accounts(conn, SECOND)
        theirs = record(conn, SECOND, "a", **cafe)
        assert save_rule(conn, SECOND, theirs, Category.HEALTH, None)
    # A rule stays with one owner, also in the database itself.
    with (
        pytest.raises(sa.exc.ProgrammingError, match="row-level security"),
        owner_transaction(runtime, DEMO) as conn,
    ):
        assert not conn.execute(select(CategoryRule)).all()
        values = dict(owner_id=SECOND, id=uuid4(), merchant="x", category="health")
        conn.execute(sa.insert(CategoryRule).values(values))


@pytest.mark.parametrize("together", [False, True])
def test_kept_rows_stay_kept_when_the_bank_corrects_them(
    runtime: Engine,  # noqa: F811
    together: bool,
) -> None:
    """The name can arrive later, and a hidden row can return."""

    def charge(source_id: str, merchant: str | None, **values: Any) -> Record:
        fields: dict[str, Any] = dict(
            currency="USD",
            amount=Decimal(-1),
            posted_on=date(2026, 3, 1),
            pending=False,
            provider_category=None,
        )
        return Record(CHECKING, source_id, merchant=merchant, **fields | values)

    with owner_transaction(runtime, DEMO) as conn:

        def apply(*changes: Record | Move | Remove) -> None:
            if together:
                return apply_changes(conn, DEMO, changes)
            for change in changes:
                apply_one(conn, DEMO, change)

        add_accounts(conn, DEMO)
        apply(
            charge("first", CAFE_NAME),
            charge("other name", "SQ *SYNTH CAFE", pending=True),
            charge("no name", None, pending=True),
            charge("renamed", "SYNTH CAFE 0123"),
            charge("withdrawn", CAFE_NAME),
            charge("moved", "SYNTH CAFE 0123"),
            Remove(CHECKING, "withdrawn"),
        )
        [first] = conn.scalars(
            select(TransactionRow.id).where(TransactionRow.source_id == "first")
        )
        assert save_rule(conn, DEMO, first, Category.DINING, None)
        apply(
            charge("posted 1", CAFE_NAME, predecessor_source_id="other name"),
            charge("posted 2", CAFE_NAME, predecessor_source_id="no name"),
            charge("renamed", CAFE_NAME),
            charge("withdrawn", CAFE_NAME),
            replace(charge("moved", CAFE_NAME), account_id=CARD),
            Move("moved", CHECKING, CARD),
            charge("new", CAFE_NAME),
        )

        def ruled() -> set[str]:
            rows = {r.id: r.rule_category for r in load_ledger(conn, DEMO)[0]}
            names = select(TransactionRow.id, TransactionRow.source_id)
            return {s for id, s in conn.execute(names) if rows.get(id)}

        assert len(load_ledger(conn, DEMO)[0]) == 7
        assert ruled() == {"new"}
        # The next version of each is not new either.
        apply(
            charge("again 1", CAFE_NAME, predecessor_source_id="posted 1"),
            charge("again 2", CAFE_NAME, predecessor_source_id="new"),
        )
        assert ruled() == {"again 2"}


def test_category_rule_migration(admin: Engine) -> None:  # noqa: F811
    command.upgrade(CONFIG, "0017")
    seed(admin)
    with admin.begin() as conn:
        add_accounts(conn, DEMO)
        conn.exec_driver_sql(
            "INSERT INTO transactions (owner_id, id, account_id, source_id, currency, "
            "amount, posted_on, pending, merchant) VALUES "
            f"('{DEMO}', gen_random_uuid(), '{CHECKING}', 'a', 'USD', -1, "
            "'2026-03-01', false, ' Synthetic  CAFÉ ')"
        )
    command.upgrade(CONFIG, "head")
    command.check(CONFIG)
    with admin.begin() as conn:
        forced = "SELECT relforcerowsecurity FROM pg_class WHERE oid = to_regclass(:t)"
        assert conn.scalar(sa.text(forced), {"t": "category_rules"}) is True
        [row] = load_ledger(conn, DEMO)[0]
        again = record(conn, DEMO, "b", merchant="synthetic café")
        assert save_rule(conn, DEMO, again, Category.DINING, 2)
        assert {r.category for r in load_ledger(conn, DEMO)[0]} == {Category.DINING}
        # An older worker erases an owner without knowing about the rules.
        other = uuid4()
        conn.execute(sa.insert(Owner).values(id=other))
        values = dict(owner_id=other, id=uuid4(), merchant="x", category="health")
        conn.execute(sa.insert(CategoryRule).values(values))
        conn.execute(sa.delete(Owner).where(Owner.id == other))
        assert len(conn.execute(select(CategoryRule)).all()) == 1
    # The rules exist nowhere else, so a rollback must not drop them.
    before = everything(admin)
    with pytest.raises(sa.exc.IntegrityError):
        command.downgrade(CONFIG, "0017")
    assert everything(admin) == before
    with admin.begin() as conn:
        [rule] = load_rules(conn, DEMO)
        remove_rule(conn, DEMO, rule.id, 2)
    command.downgrade(CONFIG, "0017")
    with admin.connect() as conn:
        tables = sa.inspect(conn).get_table_names()
        assert "category_rules" not in tables
        merchants = conn.exec_driver_sql("SELECT merchant FROM transactions")
        assert " Synthetic  CAFÉ " in set(merchants.scalars())
    assert row.merchant == " Synthetic  CAFÉ "
