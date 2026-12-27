"""Always using a category for a keyword, against a fresh PostgreSQL container.

Every value is made up. The rules are in docs/adr/0030-category-rules.md and
0037-keyword-rules.md.
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from financial_core.ledger import LABELS, SPENDING, Category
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

from database.category_rules import remove_rule, rules_in_use, save_rule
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


def ask(
    call: Call,  # noqa: F811
    row: object,
    category: str,
    keyword: str | None = None,
    status: int = 200,
    user: int = 1,
) -> Any:
    body = {"category": category, "keyword": keyword}
    return call(user, "POST", rule_url(row) + "/preview", status, json=body)


def body_of(category: str, agreed: int | None, keyword: str = CAFE_NAME) -> Any:
    return {"category": category, "keyword": keyword, "agreed_changes": agreed}


def add_merchant_rule(
    admin: Engine,  # noqa: F811
    owner: UUID,
    merchant: str,
    category: str,
) -> UUID:
    """One from before keywords. The website no longer makes them."""
    rule = uuid4()
    with admin.begin() as conn:
        values = dict(owner_id=owner, id=rule, merchant=merchant, category=category)
        conn.execute(sa.insert(CategoryRule).values(values))
    return rule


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
                ("case", "-2", {"merchant": "SQ  SYNTHETIC \t Cafe 12", **unknown}),
                ("bank", "-4", {"merchant": CAFE_NAME, "account_id": CARD}),
                ("same", "-8", {"merchant": CAFE_NAME, "provider_category": "dining"}),
                ("own", "-16", {"merchant": CAFE_NAME, **unknown}),
                ("other", "-32", {"merchant": "Synthetic caf", **unknown}),
                ("bare", "-64", {"merchant": None, **unknown}),
                ("blank", "-128", {"merchant": " ", **unknown}),
            )
        }
        theirs = str(record(conn, owners[2], "a", merchant=CAFE_NAME, **unknown))
    call(1, "PUT", f"{LIST}/{rows['own']}/category", json={"category": "travel"})
    before, stored = listed(call), everything(admin)
    old_spending = spending(call)

    url = rule_url(rows["first"])
    preview = ask(call, rows["first"], "dining")
    # The one with its own category stays, and one is in this category already.
    assert (preview["keyword"], preview["rule_category"]) == (CAFE_NAME, None)
    assert (preview["matches"], preview["changes"]) == (5, 3)
    shown = {row["id"]: row["changes"] for row in preview["transactions"]}
    assert shown == {
        rows[n]: n in ("first", "case", "bank")
        for n in ("first", "case", "bank", "same", "own")
    }
    assert sorted(shown.values(), reverse=True) == list(shown.values())
    assert everything(admin) == stored
    # What the owner agreed to has to be what happens.
    for agreed in (0, 2, 4):
        call(1, "PUT", url, 409, json=body_of("dining", agreed))
    assert everything(admin) == stored

    body = body_of("dining", 3)
    for _ in range(2):
        rule = call(1, "PUT", url, json=body)
        saved = rule.pop("transaction")
        assert (saved["id"], saved["rule_category"]) == (rows["first"], "dining")
        assert (rule["keyword"], rule["category"]) == (CAFE_NAME, "dining")
        assert rule["merchant"] is None
        assert rule["transactions"] == 4
        assert call(1, "GET", RULES) == [rule]
    after = listed(call)
    ruled = {"first", "case", "bank", "same"}
    for name, id in rows.items():
        expected = "dining" if name in ruled | {"own"} else None
        assert after[id]["rule_category"] == expected
        assert after[id]["rule_keyword"] == (expected and CAFE_NAME)
        # The original and the owner's own category are never changed.
        assert after[id] | {"rule_category": None, "rule_keyword": None} == before[
            id
        ] | {"exclusion": after[id]["exclusion"]}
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
    ask(call, rows["first"], "dining", status=404, user=2)
    call(2, "PUT", url, 404, json=body)
    change = {"category": "dining", "agreed_changes": 3}
    call(2, "PUT", f"{RULES}/{rule['id']}", 404, json=change)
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
    past = listed(call)
    for _ in range(2):
        rule = call(1, "PUT", rule_url(old), json=body_of("dining", None))
        assert rule["transactions"] == 0
        # The one that the owner started from gets the category all the same.
        assert rule["transaction"]["category_override"] == "dining"
    # Every other one stays as it is.
    kept = listed(call)
    assert kept.pop(str(old))["rule_category"] is None
    assert kept == {id: row for id, row in past.items() if id != str(old)}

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
    preview = ask(call, moved, "dining")
    # The moved one kept the category that the owner chose for it.
    assert (preview["rule_category"], preview["changes"]) == ("dining", 1)
    # Another category cannot leave the ones of this rule as they are.
    call(1, "PUT", url, 409, json=body_of("groceries", None))
    assert ask(call, moved, "groceries")["changes"] == 3
    rule = call(1, "PUT", url, json=body_of("groceries", 3))
    assert (rule["category"], rule["transactions"]) == ("groceries", 2)
    assert rule["transaction"]["category_override"] == "groceries"
    assert set(categories(call).values()) == {"groceries", "travel"}


def test_a_rule_can_set_every_category_but_not_replace_every_one(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        rows = {
            category: record(conn, owners[1], str(category), provider_category=category)
            for category in (*sorted(set(Category) - LABELS), None)
        }
        name = conn.scalar(select(TransactionRow.merchant).limit(1))
        assert name
    free = {None, *SPENDING - LABELS}
    url, before = rule_url(rows[None]), listed(call)
    wrong: tuple[dict[str, Any], ...] = (
        {},
        body_of("health", -1, name),
        body_of("health", 1, name) | {"agreed_changes": "1"},
        body_of("health", 1, name) | {"merchant": "x"},
        body_of("health", 1, name) | {"category": None},
        # Too short, or not in the description.
        body_of("health", 1, " x "),
        body_of("health", 1, "\0" + name),
        body_of("health", 1, name + "s"),
        body_of("health", 1, "%%"),
    )
    for bad in wrong:
        call(1, "PUT", url, 422, json=bad)
    ask(call, rows[None], "health", "nothing like it", status=422)

    # Only the answer about a card gives this one. See ADR 0042.
    call(1, "PUT", url, 422, json=body_of(Category.UNLINKED_CARDS, 1, name))
    for category in sorted(set(Category) - {Category.UNLINKED_CARDS}):
        changes = ask(call, rows[None], category)["changes"]
        rule = call(1, "PUT", url, json=body_of(category, changes, name))
        assert rule["transactions"] == len(free)
        found = categories(call)
        for original, row in rows.items():
            assert found[str(row)] == (category if original in free else original)
        if category not in SPENDING:
            assert spending(call)["total"] == "0"
        else:
            assert spending(call) == {category: "900", "total": "900"}
    income = call(1, "PUT", url, json=body_of("income", len(free), name))
    assert income["transaction"]["exclusion"] is None
    remove(call, income)
    assert listed(call) == before


def test_the_order_of_rules(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    names = {
        "rent": "Zelle payment to Synthetic Rentals",
        "friend": "Zelle payment to J. Synth",
        "back": "Zelle payment from J. Synth",
        "other": "Synthetic shop",
    }
    with admin.begin() as conn:
        rows = {
            key: record(conn, owners[1], key, merchant=name, provider_category=None)
            for key, name in names.items()
        }
        same = names["friend"].upper()
        rows["same"] = record(
            conn, owners[1], "same", merchant=same, provider_category=None
        )
    start = categories(call)
    # Rent is told apart, whether its rule comes first or last.
    question = ask(call, rows["rent"], "housing", "zelle payment to synth")
    assert (question["parties"], question["changes"]) == (1, 1)
    call(1, "PUT", rule_url(rows["rent"]), json=body_of("housing", 1, "to synthetic"))
    question = ask(call, rows["friend"], "transfer", "ZELLE")
    assert (question["matches"], question["changes"]) == (4, 3)
    assert question["parties"] == 2
    assert {name.lower() for name in question["examples"]} <= {
        name.lower() for name in names.values()
    }
    wide = call(
        1, "PUT", rule_url(rows["friend"]), json=body_of("transfer", 3, "zelle")
    )
    expected = {
        "rent": "housing",
        "friend": "transfer",
        "same": "transfer",
        "back": "transfer",
        "other": None,
    }

    def found() -> dict[str, str | None]:
        now = categories(call)
        return {key: now[str(row)] for key, row in rows.items()}

    assert found() == expected
    # An older rule for exactly one name comes before any keyword.
    older = add_merchant_rule(admin, owners[1], names["friend"], "other")
    assert found() == expected | {"friend": "other", "same": "other"}
    [ruled] = [r for r in listed(call).values() if r["id"] == str(rows["friend"])]
    assert (ruled["rule_category"], ruled["rule_keyword"]) == ("other", None)
    uses = {
        (r["merchant"], r["keyword"]): r["transactions"] for r in call(1, "GET", RULES)
    }
    assert uses == {
        (names["friend"], None): 2,
        (None, "zelle"): 1,
        (None, "to synthetic"): 1,
    }
    # It stands in the way of a new keyword too, except where the owner started.
    question = ask(call, rows["friend"], "dining", "j. synth")
    assert (question["matches"], question["changes"]) == (3, 2)
    saved = call(
        1, "PUT", rule_url(rows["friend"]), json=body_of("dining", 2, "j. synth")
    )
    assert saved["transaction"]["category_override"] == "dining"
    assert found() == expected | {"friend": "dining", "same": "other", "back": "dining"}
    # It can only be changed within spending, so that older code can read it.
    change = {"category": "income", "agreed_changes": 1}
    call(1, "PUT", f"{RULES}/{older}", 422, json=change)
    change["category"] = "fees"
    assert (
        call(1, "PUT", f"{RULES}/{older}", json=change)["merchant"] == names["friend"]
    )

    # Without a rule, the next one decides again.
    for rule in call(1, "GET", RULES):
        if rule["keyword"] != "zelle":
            remove(call, rule)
    call(1, "PUT", f"{LIST}/{rows['friend']}/category", json={"category": None})
    assert found() == expected | {"rent": "transfer"}
    remove(call, call(1, "GET", RULES)[0])
    assert categories(call) == start
    assert wide["keyword"] == "zelle"


def test_a_keyword_never_counts_money_twice(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    """A payment to a card that the bank leaves without a category on both sides."""
    unknown: dict[str, Any] = {"provider_category": None}
    with admin.begin() as conn:
        record(conn, owners[1], "bought", "-75", account_id=CARD)
        paid = record(
            conn, owners[1], "paid", "-75", merchant="Synth autopay", **unknown
        )
        came = record(
            conn,
            owners[1],
            "came",
            "75",
            merchant="AUTOPAY 12",
            account_id=CARD,
            **unknown,
        )
    assert spending(call)["total"] == "75"
    rule = call(1, "PUT", rule_url(paid), json=body_of("card_payment", 2, "autopay"))
    assert spending(call)["total"] == "75"
    assert rule["transaction"]["exclusion"] == {
        "kind": "card_payment",
        "counterpart_account_id": str(CARD),
    }
    [pair] = rule["transaction"]["transfers"]
    assert (pair["state"], pair["accepted"]) == ("matched", None)
    # The other side changed with it.
    others = {row["id"]: row["exclusion"] for row in rule["transaction"]["others"]}
    assert others[str(came)]["counterpart_account_id"] == str(CHECKING)
    remove(call, rule)
    assert listed(call)[str(paid)]["transfers"][0]["state"] == "review"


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
        name = "synthetic b" if row == b else "synthetic a"
        call(1, "PUT", rule_url(row), json=body_of("health", agreed, name))
    rules = call(1, "GET", RULES)
    assert [(r["keyword"], r["transactions"]) for r in rules] == [
        ("synthetic a", 0),
        ("synthetic b", 2),
    ]
    url = f"{RULES}/{rules[1]['id']}"
    call(1, "PUT", url, 409, json={"category": "fees", "agreed_changes": 1})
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
        for row, category, name, agreed in (
            (shop, Category.SHOPPING, "synthetic shop", 1),
            (cafe, Category.DINING, "cafe", None),
        ):
            assert save_rule(conn, owners[1], row, category, name, agreed)
    items = send(1, "GET", LIST, 200)["items"]
    assert {r["rule_category"] for r in items} == {"shopping", None}
    send(1, "DELETE", f"/v1/imports/{preview['id']}", 204)
    assert [r["keyword"] for r in send(1, "GET", RULES, 200)] == [
        "cafe",
        "synthetic shop",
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
        assert save_rule(conn, DEMO, pending, Category.DINING, CAFE_NAME, None)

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
        [use] = rules_in_use(conn, DEMO)
        assert use.transactions == 1
        remove_rule(conn, DEMO, use.rule.id, 1)
        assert set(ruled().values()) == {False}
    with owner_transaction(runtime, SECOND) as conn:
        add_accounts(conn, SECOND)
        theirs = record(conn, SECOND, "a", **cafe)
        assert save_rule(conn, SECOND, theirs, Category.HEALTH, CAFE_NAME, None)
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
        assert save_rule(conn, DEMO, first, Category.DINING, CAFE_NAME, None)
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
        assert save_rule(conn, DEMO, again, Category.DINING, "CAFÉ", 2)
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
        command.downgrade(CONFIG, "0022")
    assert everything(admin) == before
    with admin.begin() as conn:
        [use] = rules_in_use(conn, DEMO)
        remove_rule(conn, DEMO, use.rule.id, 2)
    command.downgrade(CONFIG, "0017")
    with admin.connect() as conn:
        tables = sa.inspect(conn).get_table_names()
        assert "category_rules" not in tables
        merchants = conn.exec_driver_sql("SELECT merchant FROM transactions")
        assert " Synthetic  CAFÉ " in set(merchants.scalars())
    assert row.merchant == " Synthetic  CAFÉ "


def test_keyword_rule_migration_keeps_older_rules(admin: Engine) -> None:  # noqa: F811
    command.upgrade(CONFIG, "0022")
    seed(admin)
    with admin.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO category_rules (owner_id, id, merchant, category) VALUES "
            f"('{DEMO}', gen_random_uuid(), '{CAFE_NAME}', 'dining')"
        )
    command.upgrade(CONFIG, "head")
    with admin.begin() as conn:
        [use] = rules_in_use(conn, DEMO)
        assert (use.rule.written, use.rule.whole) == (CAFE_NAME, True)
        values = dict(owner_id=DEMO, id=uuid4(), category="income")
        conn.execute(sa.insert(CategoryRule).values(**values, keyword="Refund"))
    for wrong in (
        {"merchant": "x", "category": "income"},
        {"keyword": "x", "category": "rent"},
        {"keyword": " ", "category": "fees"},
        {"keyword": "x", "merchant": "x", "category": "fees"},
        {"keyword": "REFUND ", "category": "fees"},
    ):
        with pytest.raises(sa.exc.IntegrityError), admin.begin() as conn:
            conn.execute(
                sa.insert(CategoryRule).values(values | {"id": uuid4()} | wrong)
            )
    # The keyword exists nowhere else. Without one, the older rule survives a rollback.
    with pytest.raises(sa.exc.IntegrityError):
        command.downgrade(CONFIG, "0022")
    with admin.begin() as conn:
        conn.execute(sa.delete(CategoryRule).where(CategoryRule.keyword == "Refund"))
    command.downgrade(CONFIG, "0022")
    with admin.connect() as conn:
        found = conn.exec_driver_sql("SELECT merchant, category FROM category_rules")
        assert [tuple(row) for row in found] == [(CAFE_NAME, "dining")]
    command.upgrade(CONFIG, "head")
    command.check(CONFIG)
