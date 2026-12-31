"""Overview and cash flow endpoints against a fresh PostgreSQL container."""

from collections.abc import Callable, Iterator
from datetime import date
from decimal import Decimal
from secrets import token_hex
from typing import Any
from uuid import UUID

import httpx
import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from finance_api import app
from financial_core.cash_flow import MAX_PARTNERS, TransferPair
from financial_core.ledger import Category
from financial_core.own_categories import CountsAs
from incomplete_sample import lose_balance
from postgres import add_account, admin, invite_two_owners  # noqa: F401
from postgres_ledger import CARD, CHECKING, record
from sqlalchemy import Engine

from database.balances import record_balance
from database.history import BROKERAGE as SAMPLE_BROKERAGE
from database.history import SAVINGS, seed_history, transactions
from database.ledger import (
    answer_transfer,
    remove_transaction,
    set_category,
    set_left_out,
)
from database.own_categories import add_category
from database.portfolio import seed_portfolio, values
from database.private import private_engine
from database.provision_demo import provision
from database.provision_private import provision_private
from database.seed import SECOND, seed
from database.sync import (
    Gap,
    SourcePage,
    SyncChanges,
    add_connection,
    link_account,
    save_sync,
)

BROKERAGE = UUID(int=703)
JAN, FEB = date(2026, 1, 31), date(2026, 2, 28)
Call = Callable[..., Any]


@pytest.fixture
def owners(
    admin: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[dict[int, UUID]]:
    command.upgrade(Config("database/alembic.ini"), "head")
    with admin.begin() as conn:
        owners = invite_two_owners(conn)
        for owner in owners.values():
            add_account(conn, owner, CHECKING.int, kind="checking")
            add_account(conn, owner, CARD.int, kind="credit_card")
            add_account(conn, owner, BROKERAGE.int, kind="investment")
    monkeypatch.setenv("PRIVATE_DB_PASSWORD", token_hex(16))
    provision_private()
    private_engine.cache_clear()
    yield owners
    private_engine().dispose()
    private_engine.cache_clear()


@pytest.fixture
def get(token: Callable[..., str]) -> Iterator[Call]:
    with TestClient(app) as client:

        def send(user: int, path: str, **params: str) -> Any:
            headers = {"Authorization": "Bearer " + token(user)}
            result: httpx.Response = client.get(path, headers=headers, params=params)
            assert result.status_code == 200, result.text
            assert "no-store" in result.headers["cache-control"]
            return result.json()

        yield send


def codes(report: dict[str, Any]) -> list[str]:
    return [warning["code"] for warning in report["warnings"]]


def test_overview_is_exact_and_private(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],
    get: Call,
) -> None:
    amounts = {CHECKING: "1000", BROKERAGE: "500", CARD: "200"}
    with admin.begin() as conn:
        for account, amount in amounts.items():
            for day, value in ((JAN, "100"), (FEB, amount)):
                record_balance(
                    conn, owners[1], account, "USD", Decimal(value), day, None
                )
        # The other owner's account has the same ID and a newer balance.
        record_balance(
            conn, owners[2], CHECKING, "USD", Decimal("7.05"), date(2026, 3, 9)
        )
    report = get(1, "/v1/overview", start="2026-02-01")
    assert report.pop("as_of")
    assert report == {
        "currency": "USD",
        "coverage": {"included": 3, "total": 3, "unavailable": [], "unsupported": []},
        "warnings": [],
        "day": "2026-02-28",
        "oldest_balance": "2026-02-28",
        "net_worth": "1300",
        "assets": "1500",
        "debts": "200",
        "change": {
            "since": "2026-01-31",
            "baseline": "100",
            "amount": "1200",
            "percent": "1200.00",
        },
        "interval": "month",
        "history": [
            {
                "period": "2026-02",
                "day": "2026-02-28",
                "amount": "1300",
                "partial": False,
                "change": {"amount": "1200", "percent": "1200.00"},
                "change_to_end": {"amount": "0", "percent": "0.00"},
            }
        ],
        "estimated_history": None,
    }
    # Every day before the first balance is unknown, and later days carry it forward.
    daily = get(1, "/v1/overview", start="2026-01-30", end="2026-02-02", interval="day")
    assert [(p["period"], p["amount"]) for p in daily["history"]] == [
        ("2026-01-30", None),
        ("2026-01-31", "100"),
        ("2026-02-01", "100"),
    ]
    assert codes(daily) == ["unknown_periods", "change_unavailable"]

    other = get(2, "/v1/overview")
    assert other["day"] == "2026-03-09"
    assert (other["net_worth"], other["assets"], other["debts"]) == (
        "7.05",
        "7.05",
        None,
    )
    assert other["coverage"]["unavailable"] == [str(CARD), str(BROKERAGE)]


def test_history_compares_only_months_that_count_the_same_accounts(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],
    get: Call,
) -> None:
    readings: dict[UUID, dict[int, str | None]] = {
        CHECKING: {1: "-50", 2: "100", 3: None, 4: "80", 5: "80", 6: "100", 7: "130"},
        # Added later, which is not a gain.
        BROKERAGE: {5: "500"},
    }
    with admin.begin() as conn:
        for account, months in readings.items():
            for month, amount in months.items():
                value = None if amount is None else Decimal(amount)
                day = date(2026, month, 1)
                record_balance(conn, owners[1], account, "USD", value, day)
    report = get(1, "/v1/overview", start="2026-02-01", end="2026-08-01")
    unknown = (None, None)

    def changes(name: str) -> dict[str, tuple[str | None, str | None]]:
        return {
            point["period"]: (point[name]["amount"], point[name]["percent"])
            for point in report["history"]
        }

    assert [p["amount"] for p in report["history"]] == [
        "100",
        None,
        "80",
        "580",
        "600",
        "630",
    ]
    assert changes("change") == {
        # Compared with the day before the range, when net worth was negative.
        "2026-02": ("150", None),
        "2026-03": unknown,
        "2026-04": unknown,
        "2026-05": unknown,
        "2026-06": ("20", "3.45"),
        "2026-07": ("30", "5.00"),
    }
    assert changes("change_to_end") == {
        "2026-02": unknown,
        "2026-03": unknown,
        "2026-04": unknown,
        "2026-05": ("50", "8.62"),
        "2026-06": ("30", "5.00"),
        "2026-07": ("0", "0.00"),
    }


def test_a_new_banks_past_is_estimated_from_its_transactions(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],
    get: Call,
) -> None:
    linked = date(2026, 4, 20)
    savings, card, broker = (UUID(int=i) for i in (711, 712, 713))
    with admin.begin() as conn:
        for owner in owners.values():
            conn.exec_driver_sql("DELETE FROM accounts WHERE owner_id = %s", (owner,))
            add_account(conn, owner, savings.int, kind="savings", source="plaid")
            add_account(conn, owner, card.int, kind="credit_card", source="plaid")
            add_account(conn, owner, broker.int, kind="investment", source="plaid")
        for account, amount in ((savings, "1000"), (card, "200"), (broker, "9000")):
            record_balance(conn, owners[1], account, "USD", Decimal(amount), linked)

        def add(name: str, account: UUID, amount: str, day: date, **more: Any) -> UUID:
            more = {"owner": owners[1], **more}
            owner = more.pop("owner")
            return record(
                conn, owner, name, amount, account_id=account, posted_on=day, **more
            )

        add("first", savings, "1", date(2026, 1, 10))
        add("pay", savings, "300.50", date(2026, 3, 5))
        add("pay-2", savings, "9.50", date(2026, 3, 5))
        add("same day", savings, "-40", linked)
        add("card first", card, "-1", date(2026, 1, 20))
        # The owner's choice about spending does not bring the money back.
        bought = add("bought", card, "-70", date(2026, 4, 2))
        assert set_left_out(conn, owners[1], bought, True)
        # None of these were part of the balance, or are part of the account now.
        add("pending", card, "-5000", date(2026, 4, 3), pending=True)
        add("removed", savings, "-6000", date(2026, 4, 3))
        remove_transaction(conn, owners[1], savings, "removed")
        add("dividend", broker, "80", date(2026, 2, 3))
        add("theirs", savings, "-7000", date(2026, 4, 3), owner=owners[2])

    report = get(1, "/v1/overview", start="2025-12-01")
    # The reported figures and what they say about gaps stay as they were.
    assert [p["amount"] for p in report["history"]] == [None] * 4 + ["9800"]
    assert (report["net_worth"], report["change"]["amount"]) == ("9800", None)
    assert codes(report) == ["unknown_periods", "change_unavailable"]
    found = report["estimated_history"]
    assert (found["covers"], found["left_out"]) == ("cash_and_cards", [str(broker)])
    assert found["reported_from"] == "2026-04-20"
    assert [
        (p["period"], p["day"], p["amount"], p["estimated"], p["partial"])
        for p in found["history"]
    ] == [
        ("2025-12", "2025-12-31", None, False, True),
        ("2026-01", "2026-01-31", "600.00", True, False),
        ("2026-02", "2026-02-28", "600.00", True, False),
        ("2026-03", "2026-03-31", "910", True, False),
        ("2026-04", "2026-04-20", "800", False, False),
    ]
    assert found["change"] == {
        "since": "2026-01-31",
        "baseline": "600.00",
        "amount": "200.00",
        "percent": "33.33",
        "estimated": True,
    }
    march, april = found["history"][3:]
    assert march["change"] == {
        "amount": "310.00",
        "percent": "51.67",
        "estimated": True,
    }
    assert april["change"]["estimated"] and not april["change_to_end"]["estimated"]
    # Once every day is a reported one, net worth is all there is.
    report = get(1, "/v1/overview", start="2026-04-20", interval="day")
    assert report["estimated_history"] is None
    assert get(2, "/v1/overview")["estimated_history"] is None


def test_unsaved_transactions_make_an_estimate_partial(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],
    get: Call,
) -> None:
    bank = UUID(int=711)
    with admin.begin() as conn:
        add_account(conn, owners[1], bank.int, kind="checking", source="plaid")
        connection = add_connection(conn, owners[1], "plaid", "item")
        link_account(conn, owners[1], connection, "chk", bank)
        page = SourcePage([], [Gap("lost", "chk", FEB)], [])
        changes = SyncChanges("next", True, [page])
        assert save_sync(conn, owners[1], connection, None, changes)
        record_balance(conn, owners[1], bank, "USD", Decimal(5), date(2026, 3, 9))
        record(conn, owners[1], "row", "1", account_id=bank, posted_on=JAN)
    points = get(1, "/v1/overview")["estimated_history"]["history"]
    assert [p["partial"] for p in points if p["amount"]] == [True] * 3


def test_a_paid_off_card_is_plain_zero(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],
    get: Call,
) -> None:
    with admin.begin() as conn:
        record_balance(conn, owners[1], CARD, "USD", Decimal("0.00"), JAN)
    report = get(1, "/v1/overview")
    assert report["net_worth"] == report["debts"] == "0.00"
    assert report["history"][-1]["amount"] == "0.00" and report["assets"] is None


def test_archiving_removes_an_account_from_the_default_view(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],
    get: Call,
) -> None:
    with admin.begin() as conn:
        for account in (CHECKING, BROKERAGE, CARD):
            record_balance(conn, owners[1], account, "USD", Decimal(10), JAN)
        conn.exec_driver_sql(
            "UPDATE accounts SET archived_at = '2026-02-10T09:00Z' WHERE id = %s",
            (BROKERAGE,),
        )
    report = get(1, "/v1/overview", interval="day")
    assert report["day"] == "2026-02-10" and report["assets"] == "10"
    assert report["coverage"]["total"] == 2
    assert [p["amount"] for p in report["history"][-2:]] == ["10", "0"]


def test_cash_flow_lists_what_it_leaves_out(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],
    get: Call,
) -> None:
    owner = owners[1]
    euro = UUID(int=704)
    with admin.begin() as conn:
        add_account(conn, owner, euro.int, kind="savings", currency="EUR")
        record(conn, owners[2], "other", "-999")

        def add(name: str, amount: str, day: date, **values: Any) -> str:
            return str(record(conn, owner, name, amount, posted_on=day, **values))

        payment, card_payment = Category.CARD_PAYMENT, {"account_id": CARD}
        add("pay", "1000.10", date(2026, 1, 5), provider_category=Category.INCOME)
        add("buy", "-75", date(2026, 1, 6), **card_payment)
        add("refund", "20", date(2026, 1, 7), **card_payment)
        out = add("out", "-55", date(2026, 1, 30), provider_category=payment)
        into = add(
            "in", "55", date(2026, 2, 2), provider_category=payment, **card_payment
        )
        left_out = {
            add("wait", "-5", date(2026, 1, 8), pending=True): "pending",
            add(
                "euro", "-6", date(2026, 1, 9), account_id=euro, currency="EUR"
            ): "unsupported_currency",
            add(
                "lone", "-7", date(2026, 1, 10), provider_category=Category.TRANSFER
            ): "one_sided_transfer",
            add(
                "what", "8", date(2026, 1, 11), provider_category=None
            ): "uncategorized",
        }
        maybe = add("maybe", "-30", date(2026, 1, 12), provider_category=None)
        half = add("half", "30", date(2026, 1, 13), **card_payment)
        half_pair = TransferPair(UUID(maybe), UUID(half))
        assert answer_transfer(conn, owner, half_pair, True)
        # The bank then changes the amount, so the saved answer no longer fits.
        add("half", "31", date(2026, 1, 13), **card_payment)
        add("late", "-1", date(2026, 3, 3))

    report = get(1, "/v1/cash-flow", start="2025-12", end="2026-03")
    assert report["currency"] == "USD" and report["as_of"]
    january = {"income": "1000.10", "spending": "54", "net": "946.10"}
    zero = {"income": "0", "spending": "0", "net": "0"}
    assert report["months"] == [
        {
            "period": "2025-12",
            "income": None,
            "spending": None,
            "net": None,
            "partial": True,
        },
        {"period": "2026-01", **january, "partial": True},
        # February has only the arriving half of a matched payment.
        {"period": "2026-02", **zero, "partial": True},
    ]
    assert report["total"] == january
    assert report["categories"] == [
        {"category": None, "amount": "30"},
        {"category": "shopping", "amount": "24"},
    ]
    assert {row["id"]: row["reason"] for row in report["excluded"]} == left_out
    (match,) = report["matched_transfers"]
    assert (match["outflow"]["id"], match["inflow"]["id"]) == (out, into)
    assert match["outflow"]["amount"] == "-55" and not report["transfers_to_review"]
    assert report["coverage"] == {
        "included": 2,
        "total": 4,
        "unavailable": [str(BROKERAGE)],
        "unsupported": [str(euro)],
    }
    assert codes(report) == [
        "missing_transactions",
        "unsupported_currency",
        "unknown_periods",
        "transactions_left_out",
        "transfer_answers_not_applied",
    ]
    assert report["warnings"][-1]["transaction_ids"] == [maybe, half]

    # By default the range ends with the month of the latest transaction.
    months = [m["period"] for m in get(1, "/v1/cash-flow")["months"]]
    assert months[0] == "2025-04" and months[-1] == "2026-03" and len(months) == 12
    other = get(2, "/v1/cash-flow")
    assert other["total"]["spending"] == "999" and not other["excluded"]

    # A row the source withdrew counts nowhere.
    with admin.begin() as conn:
        remove_transaction(conn, owner, CHECKING, "pay")
    assert get(1, "/v1/cash-flow")["total"]["income"] == "0"


def test_the_breakdown_is_exact_and_private(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],
    get: Call,
) -> None:
    with admin.begin() as conn:
        record(conn, owners[2], "other", "-999", posted_on=date(2026, 2, 3))
        chosen = None
        for name, amount, day, category in (
            ("pay", "1000.10", date(2026, 1, 5), Category.INCOME),
            ("jan", "-75.10", date(2026, 1, 6), Category.SHOPPING),
            ("feb", "-20", date(2026, 2, 6), Category.SHOPPING),
            ("own", "-9.90", date(2026, 2, 7), Category.SHOPPING),
        ):
            chosen = record(
                conn,
                owners[1],
                name,
                amount,
                posted_on=day,
                provider_category=category,
            )
        assert chosen and set_category(conn, owners[1], chosen, Category.DINING)

    report = get(1, "/v1/cash-flow/breakdown")
    january, february = report["periods"]
    assert (january["period"], january["before"]) == ("2026-01", None)
    assert (january["income"], january["net"]) == ("1000.10", "925.00")
    assert [source["amount"] for source in january["sources"]] == ["1000.10"]
    assert february["before"] == {
        "period": "2026-01",
        "end": "2026-02-01",
        "spending": "75.10",
        "change": "-45.20",
        "income": "1000.10",
        "income_change": "-1000.10",
        "net_change": "-954.90",
    }
    assert february["categories"] == [
        {
            "category": "shopping",
            "amount": "20",
            "before": "75.10",
            "change": "-55.10",
        },
        {"category": "dining", "amount": "9.90", "before": "0", "change": "9.90"},
    ]
    for interval, period in (("quarter", "2026-Q1"), ("year", "2026")):
        (whole,) = get(1, "/v1/cash-flow/breakdown", interval=interval)["periods"]
        assert (whole["period"], whole["spending"]) == (period, "105.00")
        assert whole["partial"]

    top = get(1, "/v1/cash-flow/merchants", period="2026-02")["merchants"]
    # In two categories, and never what another owner spent.
    assert [(m["amount"], m["count"], m["categories"]) for m in top] == [
        ("29.90", 2, ["shopping", "dining"])
    ]
    assert get(1, "/v1/cash-flow/merchants", period="2020")["merchants"] == []

    path = "/v1/cash-flow/vendors"
    found = get(1, path, period="2026-02", category="shopping")
    assert found["start"] == "2026-02-01"
    assert sum(Decimal(vendor["amount"]) for vendor in found["vendors"]) == 20
    rows = [row["amount"] for v in found["vendors"] for row in v["transactions"]]
    assert sorted(rows) == ["-20", "-75.10"]
    assert not get(1, path, period="2026-02", category="travel")["vendors"]
    missing = get(1, path, period="2031", category="shopping")
    assert missing["start"] is None and missing["vendors"] == []

    # One of the owner's own categories is shown as itself and not as Other.
    with admin.begin() as conn:
        own = add_category(conn, owners[1], "Hobbies", CountsAs.SPENDING).id
        assert set_category(conn, owners[1], chosen, own)
    february = get(1, "/v1/cash-flow/breakdown")["periods"][1]
    assert [c["category"] for c in february["categories"]] == ["shopping", str(own)]
    (vendor,) = get(1, path, period="2026-02", category=str(own))["vendors"]
    assert (vendor["amount"], vendor["change"]) == ("9.90", "9.90")
    assert not get(1, path, period="2026-02", category="other")["vendors"]
    assert not get(2, path, period="2026-02", category=str(own))["vendors"]

    (other,) = get(2, "/v1/cash-flow/breakdown")["periods"]
    assert other["spending"] == "999"


def test_cash_flow_says_what_the_owner_left_out(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],
    get: Call,
) -> None:
    with admin.begin() as conn:
        rows = {
            user: [
                record(conn, owner, name, amount, posted_on=day)
                for name, amount, day in (
                    ("kept", "-10", date(2026, 1, 5)),
                    ("glitch", "-999", date(2026, 1, 6)),
                    ("theirs", "-5", date(2026, 1, 7)),
                    ("february", "-1", date(2026, 2, 7)),
                )
            ]
            for user, owner in owners.items()
        }
        record_balance(conn, owners[1], CHECKING, "USD", Decimal(100), JAN)
        waiting = record(conn, owners[1], "wait", posted_on=JAN, pending=True)
    before, net_worth = get(1, "/v1/cash-flow"), get(1, "/v1/overview")
    chosen = [str(row) for row in reversed(rows[1][1:3])]
    with admin.begin() as conn:
        for row in rows[1][1:]:
            assert set_left_out(conn, owners[1], row, True)
    report = get(1, "/v1/cash-flow", start="2026-01", end="2026-02")
    assert report["total"] == {"income": "0", "spending": "10", "net": "-10"}
    assert report["categories"] == [{"category": "shopping", "amount": "10"}]
    # The count covers the range, and stays apart from what the rules leave out.
    warnings = {w["code"]: w for w in report["warnings"]}
    assert warnings["left_out_by_owner"]["transaction_ids"] == chosen
    assert warnings["left_out_by_owner"]["message"] == (
        "You left 2 transactions out of income and spending."
    )
    assert warnings["transactions_left_out"]["transaction_ids"] == [str(waiting)]
    assert [(row["id"], row["reason"]) for row in report["excluded"]] == [
        (str(waiting), "pending"),
        *((row, "left_out_by_owner") for row in chosen),
    ]
    # Balances come from the bank, so net worth does not move.
    after = get(1, "/v1/overview")
    assert after | {"as_of": None} == net_worth | {"as_of": None}
    assert get(2, "/v1/cash-flow")["total"]["spending"] == "1015"
    assert "left_out_by_owner" not in codes(get(2, "/v1/cash-flow"))

    with admin.begin() as conn:
        for row in rows[1][1:]:
            assert set_left_out(conn, owners[1], row, False)
    again = get(1, "/v1/cash-flow")
    assert again | {"as_of": None} == before | {"as_of": None}


def test_transfers_to_review(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],
    get: Call,
) -> None:
    with admin.begin() as conn:
        day = date(2026, 1, 5)
        out = record(
            conn,
            owners[1],
            "out",
            "-40",
            posted_on=day,
            provider_category=Category.TRANSFER,
        )
        into = record(
            conn,
            owners[1],
            "in",
            "40",
            posted_on=day,
            account_id=CARD,
            provider_category=Category.INCOME,
        )
    report = get(1, "/v1/cash-flow")
    (pair,) = report["transfers_to_review"]
    assert (pair["outflow"]["id"], pair["inflow"]["id"]) == (str(out), str(into))
    assert pair["accepted"] is None
    assert report["total"]["income"] == "40"
    assert codes(report)[-1] == "transfers_to_review"


def test_too_many_possible_transfers_are_counted_and_not_listed(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],
    get: Call,
    token: Callable[..., str],
) -> None:
    with admin.begin() as conn:
        day = date(2026, 1, 5)
        plain = {"posted_on": day, "provider_category": None}
        record(conn, owners[1], "in", "40", account_id=CARD, **plain)
        for i in range(MAX_PARTNERS + 1):
            record(conn, owners[1], f"out-{i}", "-40", **plain)
    report = get(1, "/v1/cash-flow")
    assert not report["transfers_to_review"] and not report["matched_transfers"]
    assert report["total"] == {"income": "0", "spending": "0", "net": "0"}
    assert report["months"][0]["partial"]
    [warning] = (w for w in report["warnings"] if w["code"] == "transfers_not_listed")
    assert warning["message"].startswith(f"{MAX_PARTNERS + 2} transactions have")
    page = get(1, "/v1/transactions")
    assert not any(item["transfers"] for item in page["items"])
    # An answer matches a pair. Without it, the two wait again.
    [into] = (item["id"] for item in page["items"] if item["amount"] == "40")
    out = next(item["id"] for item in page["items"] if item["amount"] == "-40")
    for accepted, state in ((True, "matched"), (None, "review"), (False, "separate")):
        answered = TestClient(app).put(
            f"/v1/transfers/{out}/{into}",
            json={"accepted": accepted},
            headers={"Authorization": "Bearer " + token(1)},
        )
        assert answered.json()["state"] == state
    # A category settles one, and then the others can be listed.
    chosen = next(item for item in page["items"] if item["amount"] == "-40")
    with admin.begin() as conn:
        assert set_category(conn, owners[1], UUID(chosen["id"]), Category.DINING)
    assert len(get(1, "/v1/cash-flow")["transfers_to_review"]) == MAX_PARTNERS


def test_demo_reads_only_the_synthetic_year(
    admin: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    command.upgrade(Config("database/alembic.ini"), "head")
    monkeypatch.setenv("DEMO_DB_PASSWORD", token_hex(16))
    provision()
    seed(admin)
    seed_history(admin)
    client = TestClient(app)

    def read(path: str) -> Any:
        response = client.get(path, headers={"X-Owner": str(SECOND)})
        assert response.status_code == 200, response.text
        assert "no-store" in response.headers["cache-control"]
        return response.json()

    report = read("/v1/demo/overview")
    # The demo opens on its latest balance and not on today.
    assert report["day"] == "2026-01-01"
    assert (report["net_worth"], report["assets"], report["debts"]) == (
        "9143.32",
        "9785.50",
        "642.18",
    )
    # Until its values are seeded below, only the brokerage is unknown.
    unknown = SAMPLE_BROKERAGE
    assert report["coverage"] == {
        "included": 4,
        "total": 5,
        "unavailable": [str(unknown)],
        "unsupported": [],
    }
    history = {p["period"]: p["amount"] for p in report["history"]}
    assert len(history) == 13 and None not in history.values()
    change = report["change"]
    assert change["since"] == "2024-12-31" and change["percent"] is not None
    assert Decimal(change["baseline"]) + Decimal(change["amount"]) == Decimal("9143.32")

    flow = read("/v1/demo/cash-flow")
    assert [m["period"] for m in flow["months"]] == [
        f"2025-{month:02}" for month in range(1, 13)
    ]
    # A new job starts in October.
    assert [m["income"] for m in flow["months"]] == ["3000.00"] * 9 + ["4800.00"] * 3
    assert not any(m["partial"] for m in flow["months"])
    december = flow["months"][-1]
    assert (december["spending"], december["net"]) == ("3283.13", "1516.87")
    assert (flow["coverage"]["included"], flow["coverage"]["total"]) == (5, 5)
    assert flow["warnings"] == []
    internal = {Category.TRANSFER, Category.CARD_PAYMENT, Category.INCOME}
    spent = -sum(
        row.amount.amount for row in transactions() if row.category not in internal
    )
    assert Decimal(flow["total"]["spending"]) == spent
    assert sum(Decimal(c["amount"]) for c in flow["categories"]) == spent
    assert flow["excluded"] == flow["transfers_to_review"] == []
    assert len(flow["matched_transfers"]) == 51
    assert client.get("/v1/demo/overview?owner_id=2").status_code == 422

    # Each interval has the same total as the report above.
    for interval, count in (("month", 12), ("quarter", 4), ("year", 1)):
        periods = read(f"/v1/demo/cash-flow/breakdown?interval={interval}")["periods"]
        assert len(periods) == count
        assert sum(Decimal(period["spending"]) for period in periods) == spent
        assert all(period["before"] for period in periods[1:])
        for period in periods:
            top = read(f"/v1/demo/cash-flow/merchants?period={period['period']}")
            for merchant in top["merchants"]:
                listed = sum(Decimal(row["amount"]) for row in merchant["transactions"])
                assert listed == -Decimal(merchant["amount"])
            for category in period["categories"]:
                name = category["category"] or "uncategorized"
                found = read(
                    "/v1/demo/cash-flow/vendors"
                    f"?period={period['period']}&category={name}"
                )["vendors"]
                for field in ("amount", "change") if period["before"] else ("amount",):
                    total = sum(Decimal(vendor[field]) for vendor in found)
                    assert total == Decimal(category[field])

    # The sample brokerage account adds its reported value and nothing else.
    seed_portfolio(admin)
    worth = {value.as_of: value.value.amount for value in values()}
    full = read("/v1/demo/overview")
    last, first = (
        Decimal(worth[day]) for day in (date(2026, 1, 1), date(2024, 12, 31))
    )
    assert Decimal(full["net_worth"]) == Decimal("9143.32") + last
    assert Decimal(full["change"]["baseline"]) == Decimal(change["baseline"]) + first
    assert full["change"]["percent"] is not None
    assert (full["coverage"]["included"], full["coverage"]["total"]) == (5, 5)
    assert full["net_worth"] == "26929.52"
    invested = read("/v1/demo/cash-flow")
    assert invested["total"] == flow["total"]
    # A month without one balance has no net worth.
    lose_balance(admin, SAVINGS, date(2025, 8, 31))
    history = {p["period"]: p["amount"] for p in read("/v1/demo/overview")["history"]}
    assert [p for p, amount in history.items() if amount is None] == ["2025-08"]
    with admin.begin() as conn:
        conn.execute(sa.text("REVOKE SELECT ON transactions FROM finance_demo_reader"))
    assert client.get("/v1/demo/cash-flow").status_code == 503
    assert client.get("/v1/demo/cash-flow/breakdown").status_code == 503
