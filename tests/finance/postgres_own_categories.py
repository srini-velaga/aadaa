"""Categories that an owner adds, against a fresh PostgreSQL container.

Every value is made up. The rules are in docs/adr/0039-own-categories.md.
"""

from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from financial_core.ledger import Category
from financial_core.own_categories import CountsAs
from postgres import admin  # noqa: F401
from postgres_category_rules import (
    RULES,
    add_merchant_rule,
    ask,
    body_of,
    categories,
    listed,
    rule_url,
    spending,
)
from postgres_ledger import (
    CARD,
    CHECKING,
    CONFIG,
    DAY,
    add_accounts,
    everything,
    record,
)
from postgres_storage import refused
from postgres_transactions import LIST, Call, call, owners  # noqa: F401
from sqlalchemy import Engine, select

from database.demo import DEMO
from database.ledger import Move, Record, apply_one, load_ledger, set_category
from database.models import CategoryOverride, CategoryRule, OwnCategory, Owner
from database.own_categories import add_category
from database.seed import seed

OWN = "/v1/categories"
COFFEE = "Synthetic cafe"


def add(
    call: Call,  # noqa: F811
    name: str,
    counts_as: str = "spending",
    status: int = 201,
    user: int = 1,
) -> Any:
    body = {"name": name, "counts_as": counts_as}
    return call(user, "POST", OWN, status, json=body)


def use(call: Call, user: int = 1) -> dict[str, tuple[int, int]]:  # noqa: F811
    """How many transactions and rules each one has."""
    found = call(user, "GET", f"{OWN}/use")
    return {row["name"]: (row["transactions"], row["rules"]) for row in found}


def remove(call: Call, id: str, agreed: int, user: int = 1) -> None:  # noqa: F811
    # The shared helper reads every answer as JSON, and this one is empty.
    with pytest.raises(ValueError, match="Expecting value"):
        params = {"agreed_changes": agreed}
        call(user, "DELETE", f"{OWN}/{id}", 204, params=params)


def choose(call: Call, row: object, category: str | None, status: int = 200) -> Any:  # noqa: F811
    return call(1, "PUT", f"{LIST}/{row}/category", status, json={"category": category})


def totals(call: Call) -> dict[str, str]:  # noqa: F811
    total: dict[str, str] = call(1, "GET", "/v1/cash-flow")["total"]
    return total


def test_an_own_category_works_where_the_built_in_ones_do(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    unknown: dict[str, Any] = {"provider_category": None}
    with admin.begin() as conn:
        rows = {
            name: str(record(conn, owners[1], name, amount, **values))
            for name, amount, values in (
                ("one", "-1", {"merchant": COFFEE, **unknown}),
                ("two", "-2", {"merchant": f"{COFFEE} 2", **unknown}),
                ("refund", "0.5", {"merchant": COFFEE, "account_id": CARD}),
                ("bank", "-4", {"merchant": COFFEE, "provider_category": "transfer"}),
                ("bare", "-8", {"merchant": None, **unknown}),
                ("pay", "100", {"merchant": "Side job", **unknown}),
                ("lent", "-50", {"merchant": "Loan to a friend", **unknown}),
            )
        }
    before, old_spending = listed(call), spending(call)
    coffee = add(call, "  Coffee \t shops ")
    assert coffee == {
        "id": coffee["id"],
        "name": "Coffee shops",
        "counts_as": "spending",
    }
    side = add(call, "side projects", "income")
    lent = add(call, "Lent", "not_counted")
    assert call(1, "GET", OWN) == [coffee, lent, side]
    assert use(call) == {
        "Coffee shops": (0, 0),
        "Lent": (0, 0),
        "side projects": (0, 0),
    }

    # For one, also without a description.
    for _ in range(2):
        saved = choose(call, rows["bare"], coffee["id"])
        assert saved["category_override"] == coffee["id"]
    assert choose(call, rows["pay"], side["id"])["exclusion"] is None
    left_out = {"kind": "not_counted_category", "counterpart_account_id": None}
    assert choose(call, rows["lent"], lent["id"])["exclusion"] == left_out

    # For a keyword, with what the owner sees before.
    preview = ask(call, rows["one"], coffee["id"])
    assert (preview["matches"], preview["changes"]) == (4, 3)
    body = body_of(coffee["id"], 3)
    call(1, "PUT", rule_url(rows["one"]), 409, json=body_of(coffee["id"], 2))
    rule = call(1, "PUT", rule_url(rows["one"]), json=body)
    assert (rule["category"], rule["transactions"]) == (coffee["id"], 3)
    assert rule["transaction"]["rule_category"] == coffee["id"]
    [stored] = call(1, "GET", RULES)
    assert stored["category"] == coffee["id"]
    again = ask(call, rows["one"], coffee["id"])
    assert (again["rule_category"], again["changes"]) == (coffee["id"], 0)

    now = categories(call)
    assert now == {
        rows["one"]: coffee["id"],
        rows["two"]: coffee["id"],
        rows["refund"]: coffee["id"],
        rows["bank"]: "transfer",
        rows["bare"]: coffee["id"],
        rows["pay"]: side["id"],
        rows["lent"]: lent["id"],
    }
    assert use(call) == {
        "Coffee shops": (4, 1),
        "Lent": (1, 0),
        "side projects": (1, 0),
    }
    # Beside "other", which it counts like.
    assert spending(call) == {coffee["id"]: "10.5", "total": "10.5"}
    assert totals(call)["income"] == "100"
    flow = call(1, "GET", "/v1/cash-flow")
    reasons = {row["id"]: row["reason"] for row in flow["excluded"]}
    assert reasons == {
        rows["lent"]: "not_counted_category",
        rows["bank"]: "one_sided_transfer",
    }
    # The owner said so, and that is no gap in the figures.
    [warning] = [w for w in flow["warnings"] if w["code"] == "transactions_left_out"]
    assert warning["transaction_ids"] == [rows["bank"]]
    for category, expected in (
        (coffee["id"], {"one", "two", "refund", "bare"}),
        (lent["id"], {"lent"}),
        ("other", set()),
        ("income", set()),
        ("transfer", {"bank"}),
        (str(uuid4()), set()),
    ):
        found = call(1, "GET", LIST, params={"category": category})["items"]
        assert {row["id"] for row in found} == {rows[name] for name in expected}

    # Removing it takes its choices and rules along, and restores what was there.
    kept = everything(admin)
    for agreed in (3, 5):
        params = {"agreed_changes": agreed}
        call(1, "DELETE", f"{OWN}/{coffee['id']}", 409, params=params)
    call(1, "DELETE", f"{OWN}/{coffee['id']}", 422)
    assert everything(admin) == kept
    for _ in range(2):
        remove(call, coffee["id"], 4)
        assert call(1, "GET", RULES) == []
        assert call(1, "GET", OWN) == [lent, side]
    choose(call, rows["pay"], None)
    choose(call, rows["lent"], None)
    assert listed(call) == before and spending(call) == old_spending


def test_names_are_unique(owners: dict[int, UUID], call: Call) -> None:  # noqa: F811
    first = add(call, "Café Visits")
    second = add(call, "Pets")
    taken = (
        "café  VISITS",
        " Pets ",
        "groceries",
        "CARD payment",
        "Other",
        "uncategorized",
    )
    for name in taken:
        [error] = add(call, name, status=422)["detail"]
        assert (error["type"], error["loc"]) == ("name_taken", ["body", "name"])
        if name != " Pets ":
            body = {"name": name, "counts_as": "spending"}
            call(1, "PUT", f"{OWN}/{second['id']}", 422, json=body)
    for name in ("", " \n ", "x" * 41, "a\0b"):
        add(call, name, status=422)
    add(call, "Fine", "transfer", status=422)
    assert call(1, "GET", OWN) == [first, second]
    # Another owner can use the same name, and its own with other capitals.
    theirs = add(call, "Pets", user=2)
    body = {"name": "PETS", "counts_as": "spending"}
    assert call(1, "PUT", f"{OWN}/{second['id']}", json=body)["name"] == "PETS"
    assert call(2, "GET", OWN) == [theirs]


def test_changing_how_it_counts(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    unknown: dict[str, Any] = {"provider_category": None}
    with admin.begin() as conn:
        one = str(record(conn, owners[1], "one", "-10", merchant=COFFEE, **unknown))
        two = str(record(conn, owners[1], "two", "-20", merchant=COFFEE, **unknown))
        back = record(conn, owners[1], "back", "25", merchant="Refund", **unknown)
    own = add(call, "Work trips")
    url = f"{OWN}/{own['id']}"
    choose(call, one, own["id"])
    choose(call, back, own["id"])
    call(1, "PUT", rule_url(two), json=body_of(own["id"], 1))
    assert totals(call) == {"income": "0", "spending": "5", "net": "-5"}

    # A new name needs no agreement, and changes nothing else.
    renamed = {"name": "Business trips", "counts_as": "spending"}
    answer = call(1, "PUT", url, json=renamed)
    assert answer == own | renamed | {"transactions": 3, "rules": 1}
    assert categories(call) == {row: own["id"] for row in (one, two, str(back))}

    kept = everything(admin)
    for agreed in (None, 0, 2):
        body: Any = renamed | {"counts_as": "not_counted", "agreed_changes": agreed}
        call(1, "PUT", url, 409, json=body)
    assert everything(admin) == kept
    for effect, expected in (
        ("not_counted", {"income": "0", "spending": "0", "net": "0"}),
        ("income", {"income": "-5", "spending": "0", "net": "-5"}),
        ("spending", {"income": "0", "spending": "5", "net": "-5"}),
    ):
        body = renamed | {"counts_as": effect, "agreed_changes": 3}
        for _ in range(2):
            assert call(1, "PUT", url, json=body)["counts_as"] == effect
        assert totals(call) == expected
        assert use(call) == {"Business trips": (3, 1)}


def test_not_counted_takes_part_in_transfers_like_a_transfer(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    """Leaving out only one side of a move would count its other side alone."""
    with admin.begin() as conn:
        out = record(conn, owners[1], "out", provider_category=None)
        there = record(
            conn, owners[1], "in", "75", account_id=CARD, provider_category="transfer"
        )
    own = add(call, "Moves", "not_counted")
    saved = choose(call, out, own["id"])
    assert saved["exclusion"]["counterpart_account_id"] == str(CARD)
    [other] = saved["others"]
    assert (other["id"], other["transfers"][0]["state"]) == (str(there), "matched")


def test_only_the_owner_can_use_or_change_it(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    unknown: dict[str, Any] = {"provider_category": None, "merchant": COFFEE}
    with admin.begin() as conn:
        mine = str(record(conn, owners[1], "a", **unknown))
        theirs = str(record(conn, owners[2], "a", **unknown))
    own = add(call, "Theirs", user=2)
    call(2, "PUT", f"{LIST}/{theirs}/category", json={"category": own["id"]})
    kept = everything(admin)
    for unusable in (own["id"], str(uuid4())):
        choose(call, mine, unusable, 422)
        ask(call, mine, unusable, status=422)
        call(1, "PUT", rule_url(mine), 422, json=body_of(unusable, 1))
        body = {"name": "x", "counts_as": "income", "agreed_changes": 1}
        call(1, "PUT", f"{OWN}/{unusable}", 404, json=body)
        remove(call, unusable, 1)
    choose(call, uuid4(), own["id"], 404)
    assert call(1, "GET", OWN) == [] and use(call) == {}
    assert everything(admin) == kept
    # An older rule for one merchant stays within the built-in spending categories.
    rule = add_merchant_rule(admin, owners[1], COFFEE, "dining")
    body = {"category": add(call, "Mine")["id"], "agreed_changes": 1}
    call(1, "PUT", f"{RULES}/{rule}", 422, json=body)
    # The database refuses it too.
    values = dict(owner_id=owners[1], category="other", own_category_id=own["id"])
    for insert in (
        sa.insert(CategoryOverride).values(transaction_id=mine, **values),
        sa.insert(CategoryRule).values(id=uuid4(), keyword="x", **values),
    ):
        with pytest.raises(sa.exc.IntegrityError), admin.begin() as conn:
            conn.execute(insert)


def test_there_is_a_limit(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        conn.execute(
            sa.insert(OwnCategory),
            [
                dict(owner_id=owners[1], id=uuid4(), name=f"No {n}", counts_as="other")
                for n in range(99)
            ],
        )
    add(call, "The last")
    assert "100" in refused(add(call, "One more", status=422))
    assert len(call(1, "GET", OWN)) == 100
    add(call, "One more", user=2)


def test_a_choice_follows_its_transaction(admin: Engine) -> None:  # noqa: F811
    command.upgrade(CONFIG, "head")
    seed(admin)
    with admin.begin() as conn:
        add_accounts(conn, DEMO)
        own = add_category(conn, DEMO, "Trips", CountsAs.SPENDING)
        pending = record(conn, DEMO, "pending", pending=True)
        assert set_category(conn, DEMO, pending, own.id)
        record(conn, DEMO, "posted", predecessor_source_id="pending")
        [row] = load_ledger(conn, DEMO)[0]
        assert (row.shown_category, row.category) == (own.id, Category.OTHER)
        # Its bank lists one in another account later.
        other = record(conn, DEMO, "other", "-9")
        assert set_category(conn, DEMO, other, own.id)
        amount = Decimal(-9)
        moved = Record(CARD, "other", "USD", amount, DAY, False, None, None)
        apply_one(conn, DEMO, moved)
        apply_one(conn, DEMO, Move("other", CHECKING, CARD))
        found = {row.account_id: row for row in load_ledger(conn, DEMO)[0]}
        assert {row.shown_category for row in found.values()} == {own.id}
        assert found.keys() == {CHECKING, CARD}
        # The demo never reads what an older database lacks.
        shown = {row.shown_category for row in load_ledger(conn, DEMO, demo=True)[0]}
        assert shown == {Category.OTHER}


def test_migration(admin: Engine) -> None:  # noqa: F811
    command.upgrade(CONFIG, "0023")
    seed(admin)
    with admin.begin() as conn:
        add_accounts(conn, DEMO)
        owner = str(DEMO)
        conn.exec_driver_sql(
            "INSERT INTO transactions (owner_id, id, account_id, source_id, currency, "
            f"amount, posted_on, pending) SELECT '{owner}', gen_random_uuid(), id, "
            f"'a', 'USD', -1, '2026-03-01', false FROM accounts WHERE id = '{CARD}' "
            f"AND owner_id = '{owner}'"
        )
        conn.exec_driver_sql(
            "INSERT INTO category_overrides (owner_id, transaction_id, category) "
            "SELECT owner_id, id, 'dining' FROM transactions WHERE source_id = 'a'"
        )
        # The demo's API can be newer than its database.
        [row] = load_ledger(conn, DEMO, demo=True)[0]
        assert row.category == Category.DINING
    command.upgrade(CONFIG, "head")
    command.check(CONFIG)
    with admin.begin() as conn:
        forced = "SELECT relforcerowsecurity FROM pg_class WHERE oid = to_regclass(:t)"
        assert conn.scalar(sa.text(forced), {"t": "own_categories"}) is True
        [row] = load_ledger(conn, DEMO)[0]
        assert row.shown_category == Category.DINING
        own = add_category(conn, DEMO, "Trips", CountsAs.SPENDING)
        assert set_category(conn, DEMO, row.id, own.id)
        # An older worker erases an owner without knowing about them.
        other = uuid4()
        conn.execute(sa.insert(Owner).values(id=other))
        add_category(conn, other, "Trips", CountsAs.SPENDING)
        conn.exec_driver_sql(f"DELETE FROM activity_events WHERE owner_id = '{other}'")
        conn.execute(sa.delete(Owner).where(Owner.id == other))
        assert len(conn.execute(select(OwnCategory)).all()) == 1
    for wrong in (
        {"name": " "},
        {"name": "x" * 41},
        {"name": " TRIPS"},
        {"counts_as": "dining"},
    ):
        values = dict(owner_id=DEMO, id=uuid4(), name="x", counts_as="other") | wrong
        with pytest.raises(sa.exc.IntegrityError), admin.begin() as conn:
            conn.execute(sa.insert(OwnCategory).values(values))
    # The names exist nowhere else, so a rollback must not drop them.
    before = everything(admin)
    with pytest.raises(sa.exc.IntegrityError):
        command.downgrade(CONFIG, "0023")
    assert everything(admin) == before
    with admin.begin() as conn:
        conn.execute(sa.delete(OwnCategory))
        assert not conn.execute(select(CategoryOverride)).all()
    command.downgrade(CONFIG, "0023")
    assert "own_categories" not in sa.inspect(admin).get_table_names()
    command.upgrade(CONFIG, "head")
