"""Alert endpoints against a fresh PostgreSQL container. See ADR 0043."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from finance_api import app
from financial_core.breakdown import month_shift
from financial_core.card_rewards import CardRate, ListedCard, RewardUnit
from financial_core.connections import ConnectionState
from financial_core.ledger import Category
from postgres import add_account, admin  # noqa: F401
from postgres_ledger import CARD, record
from postgres_transactions import Call, call, owners  # noqa: F401
from sqlalchemy import Engine

from database.alerts import KEPT, mark_read, read_alerts
from database.card_list import claim_refresh, save_cards
from database.history import seed_history
from database.models import AccountRow, AlertRead, ProviderConnection
from database.provision_demo import provision
from database.seed import seed
from database.sync import add_connection

ALERTS = "/v1/alerts"


def months_ago(count: int) -> date:
    """The first day of an earlier month."""
    now = datetime.now(UTC).date()
    year, month = divmod(now.year * 12 + now.month - 1 - count, 12)
    return date(year, month + 1, 1)


def spend_more(conn: sa.Connection, owner: UUID, now: str = "-300") -> None:
    for count, amount in ((3, "-90"), (2, "-110"), (1, "-100"), (0, now)):
        record(
            conn,
            owner,
            f"dinner {count}",
            amount,
            posted_on=months_ago(count),
            provider_category=Category.DINING,
        )


def break_bank(conn: sa.Connection, owner: UUID, success: datetime) -> UUID:
    bank: UUID = add_connection(conn, owner, "plaid", "synthetic item")
    change(conn, bank, success)
    return bank


def change(conn: sa.Connection, bank: UUID, success: datetime) -> None:
    conn.execute(
        sa.update(ProviderConnection)
        .where(ProviderConnection.id == bank)
        .values(
            institution_name="Synthetic Bank",
            state=ConnectionState.REAUTH_REQUIRED,
            last_success_at=success,
            next_attempt_at=None,
        )
    )


def told(call: Call, user: int = 1) -> dict[str, bool]:  # noqa: F811
    """Whether each one was read."""
    return {a["kind"]: a["read"] for a in call(user, "GET", ALERTS)["alerts"]}


def test_alerts_are_exact_and_private(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    today = datetime.now(UTC).date()
    with admin.begin() as conn:
        spend_more(conn, owners[1])
        bank = break_bank(conn, owners[1], datetime(2026, 3, 1, tzinfo=UTC))
        paid = [
            record(
                conn,
                owners[1],
                f"pay {days}",
                "1300.50",
                merchant="Synthetic payroll",
                posted_on=today - timedelta(days=days),
                provider_category=Category.INCOME,
            )
            for days in (14, 0)
        ]
    report = call(1, "GET", ALERTS)
    assert report.pop("as_of")
    month = f"{today:%Y-%m}"
    expected: list[dict[str, Any]] = [
        {
            "id": f"bank_sign_in:{bank}:2026-03-01T00:00:00+00:00",
            "read": False,
            "kind": "bank_sign_in",
            "connection_id": str(bank),
            "institution_name": "Synthetic Bank",
        },
        {
            "id": f"above_usual:dining:{month}",
            "read": False,
            "kind": "above_usual",
            "category": "dining",
            "period": month,
            "spent": "300",
            "usual": "100.00",
            "over": "200.00",
        },
        {
            "id": report["alerts"][2]["id"],
            "read": False,
            "kind": "paycheck",
            "transaction_id": str(paid[1]),
            "source": "Synthetic payroll",
            "posted_on": f"{today}",
            "period": month,
            "amount": "1300.50",
        },
    ]
    assert report == {"currency": "USD", "alerts": expected}
    # It names neither the source nor an amount, because it is stored once read.
    kind, code, day = expected[2]["id"].split(":")
    assert (kind, UUID(code).version, day) == ("paycheck", 5, f"{today}")
    # They agree with the page that a click on one opens.
    now = call(1, "GET", "/v1/cash-flow/breakdown")["periods"][-1]
    assert [(c["category"], c["amount"]) for c in now["categories"]] == [
        ("dining", "300")
    ]
    assert told(call, 2) == {}
    # Another owner cannot mark it, and nothing is stored for them.
    assert call(2, "POST", f"{ALERTS}/read", json={"id": expected[1]["id"]})
    with admin.connect() as conn:
        assert not read_alerts(conn, owners[1]) | read_alerts(conn, owners[2])


def test_a_read_alert_stays_read_until_all_come_back(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        spend_more(conn, owners[1])
        spend_more(conn, owners[2])
        bank = break_bank(conn, owners[1], datetime(2026, 3, 1, tzinfo=UTC))
    for alert in call(1, "GET", ALERTS)["alerts"]:
        for _ in range(2):
            answer = call(1, "POST", f"{ALERTS}/read", json={"id": alert["id"]})
        assert next(a for a in answer["alerts"] if a["id"] == alert["id"])["read"]
    assert told(call) == {"bank_sign_in": True, "above_usual": True}
    assert told(call, 2) == {"above_usual": False}

    # A larger amount says the same thing. A bank that worked in between does not.
    with admin.begin() as conn:
        spend_more(conn, owners[1], "-450")
        change(conn, bank, datetime(2026, 3, 9, tzinfo=UTC))
    assert told(call) == {"bank_sign_in": False, "above_usual": True}

    answer = call(1, "POST", f"{ALERTS}/reset")
    assert [alert["read"] for alert in answer["alerts"]] == [False, False]
    assert told(call) == {"bank_sign_in": False, "above_usual": False}
    call(1, "POST", f"{ALERTS}/read", 422, json={"id": "x" * 101})
    call(1, "POST", f"{ALERTS}/read", 422, json={})


def subscribe(conn: sa.Connection, owner: UUID, *amounts: str) -> list[UUID]:
    """Pay each month, the last time three days ago."""
    last = datetime.now(UTC).date() - timedelta(days=3)
    return [
        record(
            conn,
            owner,
            f"Streamly {len(amounts) - at}",
            amount,
            merchant="Streamly",
            posted_on=month_shift(last, at + 1 - len(amounts)),
            provider_category=Category.ENTERTAINMENT,
        )
        for at, amount in enumerate(amounts)
    ]


def test_a_recurring_payment_that_went_up(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        rows = subscribe(conn, owners[1], "-15.49", "-15.49", "-15.49", "-17.99")
        subscribe(conn, owners[2], "-15.49", "-15.49", "-15.49", "-15.49")
    (alert,) = call(1, "GET", ALERTS)["alerts"]
    assert alert == {
        "id": f"price_rise:{rows[3]}",
        "read": False,
        "kind": "price_rise",
        "payment_id": str(rows[0]),
        "name": "Streamly",
        "category": "entertainment",
        "posted_on": f"{datetime.now(UTC).date() - timedelta(days=3)}",
        "amount_before": "15.49",
        "amount": "17.99",
        "rise": "2.50",
    }
    assert told(call, 2) == {}
    # It agrees with the payment that a click on it opens.
    (payment,) = call(1, "GET", "/v1/recurring-payments")["payments"]
    assert {k: payment[k] for k in ("id", "amount_before", "amount")} == {
        "id": alert["payment_id"],
        "amount_before": "15.49",
        "amount": "17.99",
    }

    call(2, "POST", f"{ALERTS}/read", json={"id": alert["id"]})
    assert told(call) == {"price_rise": False}
    for _ in range(2):
        call(1, "POST", f"{ALERTS}/read", json={"id": alert["id"]})
        assert told(call) == {"price_rise": True}
    call(1, "POST", f"{ALERTS}/reset")
    assert told(call) == {"price_rise": False}

    url = f"/v1/recurring-payments/{rows[0]}"
    call(1, "PUT", url, json={"dropped": True})
    assert told(call) == {}
    call(1, "PUT", url, json={"dropped": False})
    assert told(call) == {"price_rise": False}


SECOND_CARD = UUID(int=703)


def list_cards(conn: sa.Connection) -> None:
    """Three made-up cards. The bonus categories of two of them rotate."""
    assert claim_refresh(conn)
    rotating, dining = "Rotating quarterly categories", "Dining"
    save_cards(
        conn,
        [
            ListedCard(
                id=card,
                name=name,
                issuer="Harbor Bank",
                annual_fee=None,
                unit=RewardUnit.POINTS,
                rates=frozenset(
                    {
                        CardRate(label=label, rate=Decimal(rate)),
                        CardRate(label=None, rate=Decimal(1)),
                    }
                ),
            )
            for card, name, label, rate in (
                ("us-harbor", "Harbor Quarterly", rotating, "5.00"),
                ("us-lantern", "Lantern Quarterly", rotating, "3.5"),
                ("us-plain", "Lantern Plain", dining, "3"),
            )
        ],
        months_ago(6),
    )


def quarter_of(start: date) -> dict[str, str]:
    last = month_shift(start, 3) - timedelta(days=1)
    return {"starts_on": f"{start}", "ends_on": f"{last}"}


def test_a_new_quarter_of_a_card(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    call: Call,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        list_cards(conn)
        add_account(conn, owners[1], SECOND_CARD.int, kind="credit_card")
    today = datetime.now(UTC).date()
    this = months_ago((today.month - 1) % 3)
    # In the last two weeks of a quarter, the next one is told as well.
    following = month_shift(this, 3)
    near = today >= following - timedelta(days=14)
    open_quarters = [following, this] if near else [this]
    first, second = (f"/v1/accounts/{a}/card" for a in (CARD, SECOND_CARD))

    call(1, "PUT", first, json={"card_id": "us-plain"})
    assert told(call) == {}
    call(1, "PUT", first, json={"card_id": "us-harbor"})
    call(1, "PUT", second, json={"card_id": "us-lantern"})
    found = call(1, "GET", ALERTS)["alerts"]
    assert found == [
        {
            "id": alert["id"],
            "read": False,
            "kind": "new_quarter",
            "account_id": str(account),
            "card": name,
            "unit": "points",
            "rate": rate,
            **quarter_of(start),
        }
        for alert, (start, account, name, rate) in zip(
            found,
            [
                (start, *card)
                for start in open_quarters
                for card in (
                    (CARD, "Harbor Quarterly", "5"),
                    (SECOND_CARD, "Lantern Quarterly", "3.5"),
                )
            ],
            strict=True,
        )
    ]
    # Another owner has the same account ID and no card. They cannot mark it.
    assert told(call, 2) == {}
    call(2, "POST", f"{ALERTS}/read", json={"id": found[0]["id"]})
    assert not any(a["read"] for a in call(1, "GET", ALERTS)["alerts"])

    def reads() -> dict[str, bool]:
        return {a["id"]: a["read"] for a in call(1, "GET", ALERTS)["alerts"]}

    # Once read, it stays read, also when the card is taken back for a while.
    call(1, "POST", f"{ALERTS}/read", json={"id": found[0]["id"]})
    assert reads() == {a["id"]: a is found[0] for a in found}
    with pytest.raises(ValueError, match="Expecting value"):
        call(1, "DELETE", first, 204)
    others = [a["id"] for a in found if a["account_id"] == str(SECOND_CARD)]
    assert reads() == dict.fromkeys(others, False)
    call(1, "PUT", first, json={"card_id": "us-harbor"})
    assert reads() == {a["id"]: a is found[0] for a in found}

    # A category for each quarter ends the alerts of that card only.
    for start in open_quarters:
        entry = {
            "request_id": str(uuid4()),
            "rate": "5",
            "categories": ["dining"],
            **quarter_of(start),
        }
        call(1, "POST", f"{first}/rates", 201, json=entry)
    assert reads() == dict.fromkeys(others, False)
    # An archived card has no alerts, as it has no rewards.
    with admin.begin() as conn:
        conn.execute(
            sa.update(AccountRow)
            .where(AccountRow.owner_id == owners[1], AccountRow.id == SECOND_CARD)
            .values(archived_at=datetime.now(UTC))
        )
    assert reads() == {}


def test_what_was_read_long_ago_is_forgotten(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
) -> None:
    long_ago = datetime.now(UTC) - KEPT - timedelta(days=1)
    with admin.begin() as conn:
        for owner, alert, read_at in (
            (owners[1], "gone", long_ago),
            (owners[1], "still there", long_ago),
            (owners[1], "recent", long_ago + timedelta(days=2)),
            (owners[2], "gone", long_ago),
        ):
            conn.execute(
                sa.insert(AlertRead).values(
                    owner_id=owner, alert=alert, read_at=read_at
                )
            )
        mark_read(conn, owners[1], "new", {"new", "still there"})
        assert read_alerts(conn, owners[1]) == {"new", "still there", "recent"}
        assert read_alerts(conn, owners[2]) == {"gone"}


def test_the_demo_tells_what_its_last_month_shows(
    admin: Engine,  # noqa: F811
    owners: dict[int, UUID],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed(admin)
    seed_history(admin)
    monkeypatch.setenv("DEMO_DB_PASSWORD", "synthetic-password")
    provision()
    with TestClient(app) as client:
        response = client.get("/v1/demo/alerts")
        assert response.status_code == 200, response.text
        found = response.json()["alerts"]
        assert [
            (
                a["kind"],
                a.get("category") or a.get("source") or a["card"],
                a.get("over") or a.get("rise") or a.get("starts_on"),
            )
            for a in found
        ] == [
            ("above_usual", "transport", "968.20"),
            ("above_usual", "shopping", "109.65"),
            ("usual_reached", "groceries", "7.96"),
            ("paycheck", "Willow Studio", None),
            ("price_rise", "entertainment", "2.00"),
            ("new_quarter", "Quarterly Cash", "2026-01-01"),
        ]
        assert not any(alert["read"] for alert in found)
        assert client.post("/v1/demo/alerts/read", json={"id": "x"}).status_code == 404
