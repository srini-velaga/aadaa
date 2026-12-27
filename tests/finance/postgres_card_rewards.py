"""Which card an account is and what it earned, ADR 0047. Run by make check-database.

All cards and purchases are made up."""

import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from fastapi.testclient import TestClient
from finance_api import app
from finance_api.card_rewards import RewardCard
from financial_core.card_rewards import CardRate, ListedCard, RewardUnit
from financial_core.ledger import Category
from postgres import add_account, admin  # noqa: F401
from postgres_ledger import CARD, CHECKING, CONFIG, everything, record
from postgres_storage import refused
from postgres_transactions import Call, call, owners  # noqa: F401
from sqlalchemy import Engine, text

from database.card_list import claim_refresh, save_cards
from database.export import load_export
from database.models import AccountRow, AddedCardRate, CardProduct, PickedCard
from database.private import private_engine

REWARDS, PRODUCTS = "/v1/card-rewards", "/v1/card-products"
PICK = f"/v1/accounts/{CARD}/card"
RATES = f"{PICK}/rates"
TODAY = datetime.now(UTC).date()
START = date(TODAY.year, 1, 1)
HARBOR = {
    "id": "us-harbor",
    "name": "Harbor Quarterly",
    "issuer": "Harbor Bank",
    "annual_fee": "95",
    "unit": "points",
    "listed": True,
}
PLAIN = {
    "id": "us-plain",
    "name": "Lantern Plain",
    "issuer": "Lantern Bank",
    "annual_fee": None,
    "unit": "percent",
    "listed": True,
}


def rate(label: str | None, amount: str, limit: int | None = None) -> CardRate:
    if limit is None:
        return CardRate(label=label, rate=Decimal(amount))
    return CardRate(
        label=label,
        rate=Decimal(amount),
        limit_amount=Decimal(limit),
        limit_currency="USD",
        limit_period="quarter",
    )


def listed(card: dict[str, Any], *rates: CardRate) -> ListedCard:
    fee = card["annual_fee"]
    return ListedCard(
        id=card["id"],
        name=card["name"],
        issuer=card["issuer"],
        annual_fee=None if fee is None else Decimal(fee),
        unit=RewardUnit(card["unit"]),
        rates=frozenset(rates),
    )


BOTH = (
    listed(
        HARBOR,
        rate("Rotating quarterly categories", "5", 1500),
        rate("Dining", "3.0"),
        rate("Wholesale clubs", "2"),
        rate(None, "1"),
    ),
    listed(PLAIN, rate(None, "2")),
)


@pytest.fixture(autouse=True)
def card_list(admin: Engine, owners: dict[int, UUID]) -> None:  # noqa: F811
    with admin.begin() as conn:
        assert claim_refresh(conn)
        save_cards(conn, BOTH, TODAY)


def buy(engine: Engine, owner: UUID, *amounts: str, **values: Any) -> None:
    """Buy groceries with the card on January 1, or get money back for them."""
    with engine.begin() as conn:
        for amount in amounts:
            fields = {
                "account_id": CARD,
                "posted_on": START,
                "provider_category": Category.GROCERIES,
                "category_detail": "FOOD_AND_DRINK_GROCERIES",
                **values,
            }
            record(conn, owner, f"{uuid4()}", amount, **fields)


def new(amount: str = "5", *categories: str, **values: Any) -> dict[str, Any]:
    kinds = list(categories or ["groceries"])
    return {"request_id": str(uuid4()), "rate": amount, "categories": kinds, **values}


def empty(call: Call, path: str, user: int = 1) -> None:  # noqa: F811
    # The shared helper reads every answer as JSON, and this one is empty.
    with pytest.raises(ValueError, match="Expecting value"):
        call(user, "DELETE", path, 204)


def earned(card: dict[str, Any]) -> dict[str | None, str | None]:
    return {r["label"]: r["earned"] for r in card["rates"]}


def test_the_report_is_exact_and_private(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    buy(admin, owners[1], "-1000", "-1000", "40")
    dining = {"provider_category": "dining", "category_detail": "FOOD_AND_DRINK_COFFEE"}
    buy(admin, owners[1], "-10.10", **dining)
    # Paid with another account.
    buy(admin, owners[1], "-500", account_id=CHECKING)
    before = call(1, "GET", "/v1/cash-flow")["total"]
    nothing = RewardCard(
        account_id=CARD, card=None, since=None, earned=None, rates=[], added=[]
    ).model_dump(mode="json")
    report = call(1, "GET", REWARDS)
    assert report.pop("as_of")
    account = {"account_id": str(CARD)}
    assert report == {
        "currency": "USD",
        "year": TODAY.year,
        "cards": [nothing],
    }

    picked = call(1, "PUT", PICK, json={"card_id": "us-harbor"})
    rotating = "Rotating quarterly categories"
    assert earned(picked) == {
        rotating: None,
        "Dining": "0.30",
        "Wholesale clubs": None,
        None: "19.60",
    }
    entry = new(starts_on=f"{START}", ends_on=f"{START + timedelta(days=89)}")
    answer = call(1, "POST", RATES, 201, json=entry)
    always: dict[str, Any] = {"starts_on": None, "ended_on": None}
    assert answer == account | {
        "card": HARBOR,
        "since": f"{START}",
        # 1500 of 2000 at 5, and the refund comes off the 500 at 1.
        "earned": "79.90",
        "rates": [
            {
                "label": rotating,
                "rate": "5",
                "kind": "rotating",
                "categories": [],
                "limit": {"amount": "1500", "period": "quarter"},
                "earned": None,
                **always,
            },
            {
                "label": "Dining",
                "rate": "3",
                "kind": "fixed",
                "categories": ["dining"],
                "limit": None,
                "earned": "0.30",
                **always,
            },
            {
                "label": "Wholesale clubs",
                "rate": "2",
                "kind": "fixed",
                "categories": [],
                "limit": None,
                "earned": None,
                **always,
            },
            {
                "label": None,
                "rate": "1",
                "kind": "fixed",
                "categories": [],
                "limit": None,
                "earned": "4.60",
                **always,
            },
        ],
        "added": [
            {
                "id": entry["request_id"],
                "rate": "5",
                "categories": ["groceries"],
                "limit": {"amount": "1500", "period": "quarter"},
                "starts_on": entry["starts_on"],
                "ends_on": entry["ends_on"],
                "earned": "75.00",
            }
        ],
    }
    assert call(1, "GET", REWARDS)["cards"] == [answer]
    # It is in no other total.
    assert call(1, "GET", "/v1/cash-flow")["total"] == before

    # Owner 2 has an account with the same ID, and sees and changes only their own.
    assert call(2, "GET", REWARDS)["cards"] == [nothing]
    empty(call, f"{RATES}/{entry['request_id']}", user=2)
    empty(call, PICK, user=2)
    call(2, "POST", RATES, 409, json=new())
    assert call(1, "GET", REWARDS)["cards"] == [answer]
    theirs = call(2, "PUT", PICK, json={"card_id": "us-plain"})
    assert (theirs["card"], theirs["added"]) == (PLAIN, [])
    assert (theirs["since"], theirs["earned"]) == (None, None)
    assert call(1, "GET", REWARDS)["cards"] == [answer]


def test_picking_changing_and_taking_back(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    buy(admin, owners[1], "-100")
    assert call(1, "GET", PRODUCTS) == [HARBOR, PLAIN]
    harbor, plain = {"card_id": "us-harbor"}, {"card_id": "us-plain"}
    call(1, "PUT", PICK, 404, json={"card_id": "us-other"})
    call(1, "PUT", f"/v1/accounts/{UUID(int=799)}/card", 404, json=harbor)
    call(1, "PUT", f"/v1/accounts/{CHECKING}/card", 409, json=harbor)
    call(1, "PUT", PICK, 422, json={"card_id": "us\0harbor"})
    assert call(1, "POST", RATES, 409, json=new())["detail"] == (
        "Pick the card of this account first"
    )
    for _ in range(2):
        assert call(1, "PUT", PICK, json=harbor)["earned"] == "1.00"
    entry = new("4")
    assert call(1, "POST", RATES, 201, json=entry)["earned"] == "4.00"
    # What they added stays with another card, also one that the list no longer has.
    with admin.begin() as conn:
        conn.execute(
            sa.update(CardProduct).where(CardProduct.id == "us-plain"),
            {"listed": False},
        )
    changed = call(1, "PUT", PICK, json=plain)
    assert changed["card"] == PLAIN | {"listed": False}
    assert [a["id"] for a in changed["added"]] == [entry["request_id"]]
    assert (changed["earned"], earned(changed)) == ("4.00", {None: "0.00"})
    for _ in range(2):
        empty(call, f"{RATES}/{entry['request_id']}")
    assert call(1, "GET", REWARDS)["cards"][0]["earned"] == "2.00"
    call(1, "POST", RATES, 201, json=entry)
    for _ in range(2):
        empty(call, PICK)
    # Picking again starts without them.
    assert call(1, "PUT", PICK, json=plain)["added"] == []

    # An archived one is neither shown nor changed.
    with admin.begin() as conn:
        conn.execute(
            sa.update(AccountRow)
            .where(AccountRow.owner_id == owners[1], AccountRow.id == CARD)
            .values(archived_at=sa.func.now())
        )
    assert call(1, "GET", REWARDS)["cards"] == []
    call(1, "PUT", PICK, 409, json=harbor)
    call(1, "POST", RATES, 409, json=new())


def test_two_cards_of_one_kind_are_apart(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    second = UUID(int=790)
    with admin.begin() as conn:
        add_account(conn, owners[1], second.int, kind="credit_card")
    buy(admin, owners[1], "-100")
    buy(admin, owners[1], "-300", account_id=second)
    for account in (CARD, second):
        path = f"/v1/accounts/{account}/card"
        call(1, "PUT", path, json={"card_id": "us-harbor"})
    call(1, "POST", RATES, 201, json=new("4"))
    found = {c["account_id"]: c for c in call(1, "GET", REWARDS)["cards"]}
    assert found[str(CARD)]["earned"] == "4.00"
    assert (found[str(second)]["earned"], found[str(second)]["added"]) == ("3.00", [])


def test_a_rate_is_added_once_and_only_if_it_makes_sense(
    call: Call,  # noqa: F811
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
) -> None:
    call(1, "PUT", PICK, json={"card_id": "us-harbor"})
    entry = new("5.50", "gas", "dining", "gas", ends_on="2027-03-31")
    first = call(1, "POST", RATES, 201, json=entry)
    assert call(1, "POST", RATES, 201, json=entry | {"rate": "5.5"}) == first
    [added] = first["added"]
    assert (added["rate"], added["categories"]) == ("5.5", ["dining", "gas"])
    assert (added["starts_on"], added["ends_on"]) == (None, "2027-03-31")
    # Nothing is known about an account without transactions.
    assert (first["since"], first["earned"], added["earned"]) == (None, None, None)
    for other in ({"rate": "5"}, {"categories": ["gas"]}, {"ends_on": None}):
        call(1, "POST", RATES, 409, json=entry | other)
    wrong: dict[str, Any]
    for wrong in (
        {"rate": "0"},
        {"rate": "0.00"},
        {"rate": "100.01"},
        {"rate": "-5"},
        {"rate": "5.555"},
        {"rate": "NaN"},
        {"rate": 5},
        {"categories": []},
        {"categories": ["wholesale_clubs"]},
        {"starts_on": "2027-04-01"},
        {"starts_on": 0},
        {"note": "x"},
    ):
        call(1, "POST", RATES, 422, json=new(ends_on="2027-03-31") | wrong)
    # One day is fine, and so is one that is over. It is no longer listed.
    day = {"starts_on": "2020-01-01", "ends_on": "2020-01-01"}
    assert call(1, "POST", RATES, 201, json=new(**day))["added"] == [added]
    with admin.begin() as conn:
        rows = [
            {
                "owner_id": owners[1],
                "id": uuid4(),
                "account_id": CARD,
                "rate": 5,
                "categories": ["gas"],
            }
            for _ in range(198)
        ]
        conn.execute(sa.insert(AddedCardRate), rows)
    assert "200" in refused(call(1, "POST", RATES, 422, json=new()))
    assert len(call(1, "GET", REWARDS)["cards"][0]["added"]) == 199


def test_storage_refuses_what_makes_no_sense(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
) -> None:
    ours = {"owner_id": owners[1], "account_id": CARD}
    good = ours | {"id": uuid4(), "rate": 5, "categories": ["gas"]}
    statements: list[tuple[type[Any], dict[str, Any]]] = [
        # The card has to be on the list, the account the owner's, and picked first.
        (PickedCard, ours | {"card_id": "us-other"}),
        (PickedCard, ours | {"card_id": "us-harbor", "account_id": UUID(int=799)}),
        (AddedCardRate, good),
    ]
    for model, values in statements:
        with pytest.raises(sa.exc.IntegrityError), admin.begin() as conn:
            conn.execute(sa.insert(model).values(**values))
    with admin.begin() as conn:
        conn.execute(sa.insert(PickedCard).values(card_id="us-harbor", **ours))
        conn.execute(sa.insert(AddedCardRate).values(**good))
    wrong: dict[str, Any]
    for wrong in (
        {"rate": 0},
        {"rate": Decimal("NaN")},
        {"rate": 101},
        {"categories": []},
        {"categories": ["gas", None]},
        {"categories": ["wholesale_clubs"]},
        {"starts_on": date(2026, 2, 1), "ends_on": date(2026, 1, 31)},
    ):
        with pytest.raises(sa.exc.IntegrityError), admin.begin() as conn:
            row = good | {"id": uuid4()} | wrong
            conn.execute(sa.insert(AddedCardRate).values(**row))


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE card_products SET annual_fee = 0",
        "INSERT INTO card_rates (card_id, rate) VALUES ('us-harbor', 9)",
        "DELETE FROM card_rates",
        "SELECT * FROM card_list_refresh",
        "UPDATE added_card_rates SET rate = 9",
    ],
)
def test_the_website_only_reads_the_list(call: Call, statement: str) -> None:  # noqa: F811
    call(1, "GET", PRODUCTS)
    with (
        pytest.raises(sa.exc.ProgrammingError, match="permission denied"),
        private_engine().begin() as conn,
    ):
        conn.execute(text(statement))


def test_it_is_exported_and_goes_with_the_account(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    for user in (1, 2):
        call(user, "PUT", PICK, json={"card_id": "us-harbor"})
    entry = new("5", "gas", starts_on="2026-10-01")
    call(1, "POST", RATES, 201, json=entry)
    with admin.begin() as conn:
        files = {
            name: [dict(row) for row in rows]
            for name, _, rows in load_export(conn, owners[1])
        }
        assert files["cards_you_picked"] == [
            {"account_id": CARD, "card_id": "us-harbor"}
        ]
        assert files["card_rates_you_added"] == [
            {
                "id": UUID(entry["request_id"]),
                "account_id": CARD,
                "rate": 5,
                "categories": ["gas"],
                "starts_on": date(2026, 10, 1),
                "ends_on": None,
            }
        ]
        # An older worker erases an owner without knowing about them.
        conn.execute(sa.delete(AccountRow).where(AccountRow.owner_id == owners[1]))
    left = everything(admin)
    assert left["added_card_rates"] == []
    assert left["picked_cards"] == [(owners[2], CARD, "us-harbor")]


def test_migration(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    call(1, "PUT", PICK, json={"card_id": "us-harbor"})
    before = everything(admin)
    with pytest.raises(sa.exc.IntegrityError):
        command.downgrade(CONFIG, "0029")
    assert everything(admin) == before
    empty(call, PICK)
    command.downgrade(CONFIG, "0029")
    assert not {"picked_cards", "added_card_rates"} & set(
        sa.inspect(admin).get_table_names()
    )
    command.upgrade(CONFIG, "head")
    command.check(CONFIG)


@pytest.mark.parametrize("path", [REWARDS, PRODUCTS])
def test_sign_in_is_required(path: str) -> None:
    answer = TestClient(app).get(path)
    assert answer.status_code == 401
    assert re.search("no-store", answer.headers["cache-control"])
