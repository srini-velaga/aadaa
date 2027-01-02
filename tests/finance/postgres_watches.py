"""What an owner watches, against a fresh PostgreSQL container.

Every value is made up. The rules are in docs/adr/0059-watches.md.
"""

from datetime import date
from typing import Any
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from financial_core.breakdown import vendor_key
from postgres import admin  # noqa: F401
from postgres_ledger import CONFIG, everything, record
from postgres_storage import refused
from postgres_transactions import LIST, Call, call, owners  # noqa: F401
from sqlalchemy import Engine

from database.models import WatchMember

WATCHES = "/v1/watches"
CAFE = "Corner Cafe"


def ledger(admin: Engine, owner: UUID) -> None:  # noqa: F811
    with admin.begin() as conn:
        for name, day, amount, merchant, category in (
            ("old", date(2026, 1, 2), "-30", f"{CAFE} #1", "dining"),
            ("one", date(2026, 2, 2), "-40", f"{CAFE} #2", "dining"),
            ("two", date(2026, 2, 3), "-8.50", CAFE.upper(), "groceries"),
            ("back", date(2026, 2, 4), "10", CAFE, "dining"),
            ("other", date(2026, 2, 5), "-100", "Green Grocer", "groceries"),
            ("wait", date(2026, 2, 6), "-900", CAFE, "dining"),
        ):
            record(
                conn,
                owner,
                name,
                amount,
                posted_on=day,
                merchant=merchant,
                provider_category=category,
                pending=name == "wait",
            )


def body(**changes: Any) -> dict[str, Any]:
    return {
        "name": "Coffee",
        "target": None,
        "merchants": [CAFE],
        "categories": [],
    } | changes


def add(call: Call, user: int = 1, **changes: Any) -> Any:  # noqa: F811
    new = body(request_id=str(uuid4()), **changes)
    return call(user, "POST", WATCHES, 201, json=new)


def change(
    call: Call,  # noqa: F811
    id: str,
    status: int = 200,
    **changes: Any,
) -> Any:
    [seen] = [watch["version"] for watch in read(call)["watches"] if watch["id"] == id]
    new = body(**{"version": seen} | changes)
    return call(1, "PUT", f"{WATCHES}/{id}", status, json=new)


def read(call: Call, user: int = 1, **params: str) -> Any:  # noqa: F811
    return call(user, "GET", WATCHES, params=params)


def remove(call: Call, id: str, user: int = 1) -> None:  # noqa: F811
    # The shared helper reads every answer as JSON, and this one is empty.
    with pytest.raises(ValueError, match="Expecting value"):
        call(user, "DELETE", f"{WATCHES}/{id}", 204)


def test_a_watch_adds_up_like_its_transactions(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    nothing = read(call)
    assert (nothing["period"], nothing["watches"]) == (None, [])
    ledger(admin, owners[1])
    assert read(call)["watches"] == []
    coffee = add(call, name="  Coffee \t runs ", target="400")
    assert coffee == {
        "id": coffee["id"],
        "version": coffee["version"],
        "name": "Coffee runs",
        "target": "400",
        "merchants": [CAFE],
        "merchant_keys": [vendor_key(CAFE)],
        "categories": [],
    }
    food = add(call, name="Food", merchants=[], categories=["groceries", "dining"])
    month = {"start": "2026-02-01", "end": "2026-03-01"}
    found = read(call, period="2026-02")
    flow = call(1, "GET", "/v1/cash-flow/breakdown")["periods"][-1]
    for name in ("period", "start", "partial"):
        assert found[name] == flow[name]
    assert [
        (w["name"], w["amount"], w["before"], w["change"], w["left"])
        for w in found["watches"]
    ] == [
        ("Coffee runs", "38.50", "30", "8.50", "361.50"),
        ("Food", "138.50", "30", "108.50", None),
    ]
    # The list has exactly these, and one that doesn't count says so in its totals.
    for watch, count in ((coffee, 4), (food, 5)):
        page = call(1, "GET", LIST, params={"watch": watch["id"], **month})
        [shown] = [w for w in found["watches"] if w["id"] == watch["id"]]
        assert page["totals"]["spending"] == shown["amount"]
        assert page["totals"]["matches"] == len(page["items"]) == count

    # Over the target, another month and a month without anything known.
    change(call, coffee["id"], target="38.25")
    assert read(call, period="2026-02")["watches"][0]["left"] == "-0.25"
    first = read(call, period="2026-01")["watches"][0]
    assert (first["amount"], first["before"], first["change"]) == ("30", None, None)
    unknown = read(call, period="2020-01")
    assert (unknown["period"], unknown["start"]) == ("2020-01", None)
    assert {w["amount"] for w in unknown["watches"]} == {None}

    # Someone else has neither the watch nor a way to find out that there is one.
    before = everything(admin)
    assert read(call, 2)["watches"] == []
    call(2, "GET", LIST, 404, params={"watch": coffee["id"]})
    theirs = f"{WATCHES}/{coffee['id']}"
    call(2, "PUT", theirs, 404, json=body(version=coffee["version"]))
    remove(call, coffee["id"], 2)
    assert everything(admin) == before
    call(1, "GET", LIST, 404, params={"watch": str(uuid4())})

    # Removing it leaves every transaction as it was.
    rows = call(1, "GET", LIST)
    for _ in range(2):
        remove(call, coffee["id"])
    assert [w["name"] for w in read(call)["watches"]] == ["Food"]
    assert call(1, "GET", LIST) == rows


def test_nothing_is_in_a_watch_twice(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    saved = add(
        call,
        merchants=[CAFE, f"{CAFE} #12", CAFE.upper()],
        categories=["dining", "dining"],
    )
    assert (saved["merchants"], saved["categories"]) == ([CAFE], ["dining"])
    members = sa.select(sa.func.count()).select_from(WatchMember)
    for _ in range(2):
        change(call, saved["id"], categories=["travel"])
        with admin.connect() as conn:
            assert conn.scalar(members) == 2
    wrongs: list[dict[str, Any]] = [
        {"merchants": []},
        {"merchants": ["   "]},
        {"merchants": ["a\0b"]},
        {"merchants": [f"Shop {n}" for n in range(31)]},
        {"name": " "},
        {"name": "x" * 41},
        {"target": "0"},
        {"target": "-5"},
        {"target": "1.005"},
        {"target": "2000000000"},
        {"categories": ["income"]},
        {"categories": ["transfer"]},
        {"categories": [str(uuid4())]},
        {"extra": 1},
    ]
    for wrong in wrongs:
        change(call, saved["id"], 422, **wrong)
        call(1, "POST", WATCHES, 422, json=body(request_id=str(uuid4()), **wrong))
    # Zeros at the end change nothing.
    changed = change(call, saved["id"], target="400.000")
    assert changed["target"] == "400"
    assert changed["version"] == read(call)["watches"][0]["version"]
    call(1, "GET", WATCHES, 422, params={"period": "2026-13"})
    assert len(read(call)["watches"]) == 1


def test_an_own_category_that_is_removed_leaves_the_watch(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    ledger(admin, owners[1])
    url = "/v1/categories"
    spent = {"name": "Pets", "counts_as": "spending"}
    pets = call(1, "POST", url, 201, json=spent)["id"]
    side = call(
        1, "POST", url, 201, json=spent | {"name": "Side", "counts_as": "income"}
    )
    theirs = call(2, "POST", url, 201, json=spent)["id"]
    for other in (side["id"], theirs):
        new = body(request_id=str(uuid4()), categories=[other])
        call(1, "POST", WATCHES, 422, json=new)
    only = add(call, name="Pets", merchants=[], categories=[pets])
    mixed = add(call, name="Pets and coffee", categories=[pets])
    [row] = call(1, "GET", LIST, params={"search": "Green"})["items"]
    call(1, "PUT", f"{LIST}/{row['id']}/category", json={"category": pets})
    month = read(call, period="2026-02")["watches"]
    assert [w["amount"] for w in month] == ["100", "138.50"]
    with pytest.raises(ValueError, match="Expecting value"):
        call(1, "DELETE", f"{url}/{pets}", 204, params={"agreed_changes": 1})
    # The one that has nothing left is not at zero.
    month = read(call, period="2026-02")["watches"]
    assert [(w["id"], w["categories"], w["amount"]) for w in month] == [
        (only["id"], [], None),
        (mixed["id"], [], "38.50"),
    ]
    page = call(1, "GET", LIST, params={"watch": only["id"]})
    assert page["items"] == []


def test_adding_can_be_sent_again(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    new = body(request_id=str(uuid4()))
    first = call(1, "POST", WATCHES, 201, json=new)
    assert first["id"] == new["request_id"]
    saved = everything(admin)
    assert call(1, "POST", WATCHES, 201, json=new) == first
    assert everything(admin) == saved
    # Trying again never undoes what was changed elsewhere since.
    changed = change(call, first["id"], target="400")
    call(1, "POST", WATCHES, 409, json=new)
    assert read(call)["watches"][0]["target"] == changed["target"]
    # The same ID of someone else is another watch.
    call(2, "POST", WATCHES, 201, json=new | {"name": "Theirs"})
    assert [w["name"] for w in read(call)["watches"]] == ["Coffee"]


def test_a_category_that_stops_being_spending_leaves_the_watch(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    ledger(admin, owners[1])
    pets = {"name": "Pets", "counts_as": "spending"}
    own = call(1, "POST", "/v1/categories", 201, json=pets)["id"]
    saved = add(call, categories=[own])
    changed = pets | {"counts_as": "income", "agreed_changes": 0}
    call(1, "PUT", f"/v1/categories/{own}", json=changed)
    [watch] = read(call, period="2026-02")["watches"]
    assert (watch["categories"], watch["amount"]) == ([], "38.50")
    change(call, saved["id"], name="Cafe")


def test_a_change_never_undoes_one_that_was_not_seen(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    seen = add(call)
    changes: dict[str, Any] = {"target": "500", "categories": ["groceries"]}
    phone = change(call, seen["id"], **changes)
    assert phone["version"] != seen["version"]
    saved = everything(admin)
    # Sent again after its answer was lost, it is not in its own way.
    change(call, seen["id"], version=seen["version"], **changes)
    more = {"merchants": [CAFE, "Night Noodles"], "version": seen["version"]}
    change(call, seen["id"], 409, **more)
    assert everything(admin) == saved
    change(call, seen["id"], **changes | {"merchants": more["merchants"]})
    call(1, "PUT", f"{WATCHES}/{seen['id']}", 422, json=body())


def test_the_page_can_tell_what_is_watched(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    ledger(admin, owners[1])
    [key] = add(call, merchants=[f"{CAFE} #77"])["merchant_keys"]
    params = {"period": "2026-01", "category": "dining"}
    [cafe] = call(1, "GET", "/v1/cash-flow/vendors", params=params)["vendors"]
    assert (cafe["name"], cafe["key"]) == (f"{CAFE} #1", key)


def test_there_is_a_limit(owners: dict[int, UUID], call: Call) -> None:  # noqa: F811
    for number in range(50):
        add(call, name=f"Watch {number}")
    answer = call(1, "POST", WATCHES, 422, json=body(request_id=str(uuid4())))
    assert "50" in refused(answer)
    assert len(read(call)["watches"]) == 50
    add(call, 2)


def test_the_demo_has_no_watches(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    from finance_api.transactions import Filters, _watch

    with admin.connect() as conn, pytest.raises(Exception, match="Watch not found"):
        _watch(conn, owners[1], Filters.model_validate({"watch": uuid4()}), demo=True)


def test_rolling_back_never_loses_a_watch(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    saved = add(call)
    with pytest.raises(sa.exc.IntegrityError, match="downgrade_empty"):
        command.downgrade(CONFIG, "0035")
    assert [w["id"] for w in read(call)["watches"]] == [saved["id"]]
    remove(call, saved["id"])
    command.downgrade(CONFIG, "0035")
    command.upgrade(CONFIG, "head")
