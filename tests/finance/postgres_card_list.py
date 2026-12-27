"""The public list of credit cards, ADR 0046. Run by make check-database.

All cards are made up."""

import json
import logging
import re
from copy import deepcopy
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
import sqlalchemy as sa
from alembic import command
from fastapi.testclient import TestClient
from finance_worker.service import create_worker
from financial_core.card_rewards import DatedRate, RateKind, RewardCategory
from postgres import admin, runtime  # noqa: F401
from postgres_sync import ADRS, CONFIG, worker  # noqa: F401
from providers.card_list import CardListUnavailable, read_cards
from providers.contracts import Provider, Secret
from sqlalchemy import Engine, text

from database.card_list import load_rates, save_cards
from database.models import CardListRefresh, CardProduct, CardRateRow

TODAY = datetime.now(UTC).date()
JUNE, JULY = date(2026, 6, 1), date(2026, 7, 1)
LABELS = {
    "Restaurants": 3,
    "Hotels booked through Harbor Travel": 5,
    "Zanzibar Lantern Shop purchases": 4,
    "Wholesale clubs": 2,
    "Rotating quarterly categories (activation required)": 5,
    "Two categories you choose each quarter": 5,
}


def card(name: str, base: float = 1, **labels: float) -> dict[str, Any]:
    return {
        "id": f"us-harbor-{name}",
        "name": f"Harbor {name.title()}",
        "country": "us",
        "issuer": "Harbor Bank",
        "annual_fee": {"amount": 95, "currency": "USD"},
        "rewards": {
            "rate_type": "cashback_percent",
            "base_rate": {"points_per_dollar": base},
            "categories": [
                {"label": label, "points_per_dollar": rate, "cap": None}
                for label, rate in labels.items()
            ],
        },
    }


class CardList:
    """The made-up list, and the worker that asks for it."""

    def __init__(self, admin: Engine, worker: Engine) -> None:  # noqa: F811
        self.admin, self.engine = admin, worker
        self.cards = [
            card("everyday", **LABELS),
            card("travel", Dining=2),
            card("plain"),
            card("student"),
        ]
        self.content: bytes | None = None
        self.error: Exception | None = None
        self.downloads = 0
        self.worker = TestClient(
            create_worker(worker, self, self.access, self.download),
            raise_server_exceptions=False,
        )

    def enqueue(self, name: str, body: bytes) -> None:
        pytest.fail("no bank has work")

    def access(self, owner_id: UUID, connection_id: UUID) -> tuple[Provider, Secret]:
        pytest.fail("no bank has work")

    def download(self) -> bytes:
        self.downloads += 1
        if self.error:
            raise self.error
        return json.dumps(self.cards).encode() if self.content is None else self.content

    def sweep(self) -> None:
        """What the timer does. Trouble with the cards must never fail it."""
        assert self.worker.post("/tasks/sweep").status_code == 204

    def later(self, wait: timedelta) -> None:
        """Let this much time pass."""
        with self.admin.begin() as conn:
            conn.execute(
                sa.update(CardListRefresh).values(
                    next_try_at=CardListRefresh.next_try_at - wait,
                    succeeded_at=CardListRefresh.succeeded_at - wait,
                )
            )

    def listed(self) -> dict[str, bool]:
        with self.admin.connect() as conn:
            rows = conn.execute(sa.select(CardProduct.id, CardProduct.listed))
            return {r.id.removeprefix("us-harbor-"): r.listed for r in rows}

    def rates(self, name: str) -> dict[str | None, DatedRate]:
        """By label, for a card that never changed one."""
        found = self.history(name)
        assert len({r.rate.label for r in found}) == len(found)
        return {r.rate.label: r for r in found}

    def history(self, name: str) -> list[DatedRate]:
        with self.engine.connect() as conn:
            return load_rates(conn, f"us-harbor-{name}")

    def stored(self) -> list[tuple[object, ...]]:
        with self.admin.connect() as conn:
            return [
                tuple(row)
                for table in (CardProduct, CardRateRow)
                for row in conn.execute(
                    sa.select(table.__table__).order_by(*table.__table__.primary_key)
                )
            ]


@pytest.fixture
def cards(
    admin: Engine,  # noqa: F811
    worker: Engine,  # noqa: F811
    caplog: pytest.LogCaptureFixture,
) -> CardList:
    caplog.set_level(logging.INFO)
    return CardList(admin, worker)


def problems(caplog: pytest.LogCaptureFixture) -> list[int]:
    """The levels of what was logged since the last call. An error sends an email."""
    found = [r.levelno for r in caplog.records if r.levelno >= logging.WARNING]
    assert "synthetic secret" not in caplog.text
    caplog.clear()
    return found


def test_a_first_load_keeps_every_rate_matched_or_not(cards: CardList) -> None:
    cards.sweep()
    names = ("everyday", "travel", "plain", "student")
    assert cards.listed() == {name: True for name in names}
    with cards.admin.connect() as conn:
        row = conn.execute(
            sa.select(CardProduct.__table__).where(CardProduct.id.endswith("everyday"))
        ).one()
    assert (row.name, row.issuer) == ("Harbor Everyday", "Harbor Bank")
    assert (row.annual_fee, row.unit) == (Decimal(95), "percent")
    found = cards.rates("everyday")
    amounts = {label: r.rate.rate for label, r in found.items()}
    assert amounts.pop(None) == 1
    assert amounts == LABELS
    # They count for purchases from before we had the list, too.
    assert {(r.starts_on, r.ended_on) for r in found.values()} == {(None, None)}
    matched = {label: r.rate.categories for label, r in found.items()}
    assert matched.pop("Restaurants") == {RewardCategory.DINING}
    assert set(matched.values()) == {frozenset()}
    kinds = {label: r.rate.kind for label, r in found.items()}
    assert kinds.pop("Two categories you choose each quarter") == RateKind.CHOSEN
    rotating = "Rotating quarterly categories (activation required)"
    assert kinds.pop(rotating) == RateKind.ROTATING
    assert set(kinds.values()) == {RateKind.FIXED}


def test_it_is_fetched_once_a_week(cards: CardList) -> None:
    cards.sweep()
    before = cards.stored()
    cards.sweep()
    cards.later(timedelta(days=6, hours=23))
    cards.sweep()
    assert cards.downloads == 1
    cards.later(timedelta(hours=1))
    cards.sweep()
    cards.sweep()
    assert cards.downloads == 2
    # The same list again changes nothing, also not the dates.
    assert cards.stored() == before


def test_a_changed_rate_counts_from_the_day_we_saw_it(cards: CardList) -> None:
    cards.sweep()
    cards.cards[1] = card("travel", 1.5, Dining=3, Gas=2)
    cards.cards[1]["annual_fee"]["amount"] = None
    cards.later(timedelta(days=7))
    cards.sweep()
    found = {
        (r.rate.label, r.rate.rate, r.starts_on, r.ended_on)
        for r in cards.history("travel")
    }
    assert found == {
        (None, Decimal(1), None, TODAY),
        (None, Decimal("1.5"), TODAY, None),
        ("Dining", Decimal(2), None, TODAY),
        ("Dining", Decimal(3), TODAY, None),
        ("Gas", Decimal(2), TODAY, None),
    }
    with cards.admin.connect() as conn:
        fee = sa.select(CardProduct.annual_fee).where(CardProduct.id.endswith("travel"))
        assert conn.execute(fee).scalar_one() is None
    assert {(r.starts_on, r.ended_on) for r in cards.history("everyday")} == {
        (None, None)
    }


def test_a_changed_limit_is_a_changed_rate_and_a_return_starts_again(
    cards: CardList,
) -> None:
    def save(day: date, limit: int | None) -> None:
        listed = deepcopy(cards.cards)
        if limit:
            listed[1]["rewards"]["categories"][0]["cap"] = {
                "amount": limit,
                "currency": "USD",
                "period": "year",
            }
        with cards.engine.begin() as conn:
            save_cards(conn, read_cards(json.dumps(listed).encode()), day)

    save(date(2026, 5, 1), None)
    save(JUNE, 500)
    save(JULY, None)
    found = {
        (r.rate.limit_amount, r.starts_on, r.ended_on)
        for r in cards.history("travel")
        if r.rate.label
    }
    assert found == {(None, None, JUNE), (Decimal(500), JUNE, JULY), (None, JULY, None)}


def test_a_card_that_leaves_the_list_keeps_its_rates(cards: CardList) -> None:
    cards.sweep()
    before = cards.history("travel")
    gone = cards.cards.pop(1)
    cards.later(timedelta(days=7))
    cards.sweep()
    assert cards.listed() == {
        "everyday": True,
        "travel": False,
        "plain": True,
        "student": True,
    }
    assert cards.history("travel") == before
    cards.cards.append(gone)
    cards.later(timedelta(days=7))
    cards.sweep()
    assert cards.listed()["travel"]
    assert cards.history("travel") == before


def test_a_new_card_has_its_rates_from_the_beginning(cards: CardList) -> None:
    cards.sweep()
    cards.cards.append(card("new", Dining=4))
    cards.later(timedelta(days=7))
    cards.sweep()
    assert {(r.starts_on, r.ended_on) for r in cards.history("new")} == {(None, None)}


@pytest.mark.parametrize("trouble", ["broken", "short", "empty"])
def test_a_bad_file_changes_nothing_and_is_tried_again_tomorrow(
    cards: CardList, caplog: pytest.LogCaptureFixture, trouble: str
) -> None:
    cards.sweep()
    assert problems(caplog) == []
    before = cards.stored()
    whole = cards.cards
    if trouble == "short":
        # The part that is left has other rates, which must not be stored either.
        cards.cards = [card("everyday", 9), card("travel", 9)]
    else:
        cards.content = b"[]" if trouble == "empty" else b'[{"id": "synthetic secret'
    cards.later(timedelta(days=7))
    for _ in range(3):
        cards.sweep()
    assert cards.downloads == 2
    assert problems(caplog) == [logging.ERROR]
    assert cards.stored() == before
    cards.cards, cards.content = whole, None
    cards.later(timedelta(days=1))
    cards.sweep()
    assert (cards.downloads, problems(caplog)) == (3, [])
    # From then on weekly again.
    cards.later(timedelta(days=6))
    cards.sweep()
    assert cards.downloads == 3


def test_an_outage_sends_an_email_only_once_the_list_is_old(
    cards: CardList, caplog: pytest.LogCaptureFixture
) -> None:
    cards.error = CardListUnavailable("synthetic secret")
    cards.sweep()
    assert problems(caplog) == [logging.ERROR], "There is no list at all"
    cards.error = None
    cards.later(timedelta(days=1))
    cards.sweep()
    before = cards.stored()
    cards.error = CardListUnavailable("synthetic secret")
    cards.later(timedelta(days=7))
    cards.sweep()
    assert problems(caplog) == [logging.WARNING]
    for _ in range(7):
        cards.later(timedelta(days=1))
        cards.sweep()
    assert problems(caplog) == [logging.WARNING] * 6 + [logging.ERROR]
    assert cards.stored() == before


def test_an_error_of_our_own_never_fails_the_sweep(
    cards: CardList, caplog: pytest.LogCaptureFixture
) -> None:
    cards.error = RuntimeError("synthetic secret")
    cards.sweep()
    assert problems(caplog) == [logging.ERROR]
    command.downgrade(CONFIG, "0028")
    cards.sweep()
    assert problems(caplog) == [logging.ERROR]


def test_a_worker_without_a_download_never_asks(
    cards: CardList,
    worker: Engine,  # noqa: F811
) -> None:
    client = TestClient(create_worker(worker, cards, cards.access))
    assert client.post("/tasks/sweep").status_code == 204
    assert cards.listed() == {}


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE card_rates SET rate = 9",
        "UPDATE card_rates SET starts_on = now()",
        "DELETE FROM card_rates",
        "DELETE FROM card_products",
        "UPDATE card_products SET id = 'us-other'",
    ],
)
def test_the_worker_cannot_change_what_a_rate_was(
    cards: CardList, statement: str
) -> None:
    cards.sweep()
    with (
        pytest.raises(sa.exc.ProgrammingError, match="permission denied"),
        cards.engine.begin() as conn,
    ):
        conn.execute(text(statement))


def access(engine: Engine) -> list[str]:
    """What the logins may do with the three tables, except the tests' own `app`."""
    tables = "('card_products', 'card_rates', 'card_list_refresh')"
    with engine.connect() as conn:
        return sorted(
            conn.scalars(
                text(f"""
                SELECT concat_ws(' ', table_name, grantee, privilege_type, column_name)
                FROM information_schema.column_privileges WHERE table_name IN {tables}
                    AND grantee <> 'app'
                UNION ALL SELECT concat_ws(' ', table_name, grantee, privilege_type)
                FROM information_schema.table_privileges WHERE table_name IN {tables}
                    AND grantee <> 'app'
                UNION ALL SELECT concat_ws(' ', tablename, policyname, permissive,
                    roles::text, cmd, qual, with_check)
                FROM pg_policies WHERE tablename IN {tables}
                """)
            )
        )


def test_an_update_gives_the_same_access_as_a_new_login(
    cards: CardList, caplog: pytest.LogCaptureFixture
) -> None:
    fresh = access(cards.admin)
    assert any("finance_worker" in line for line in fresh)
    command.downgrade(CONFIG, "0028")
    assert access(cards.admin) == []
    command.upgrade(CONFIG, "head")
    command.check(CONFIG)
    [block] = re.findall(
        r"```sql\n(.*?)```", (ADRS / "0046-card-list.md").read_text(), re.S
    )
    with cards.admin.begin() as conn:
        conn.exec_driver_sql(block)
    assert access(cards.admin) == fresh
    cards.sweep()
    assert problems(caplog) == []
    assert cards.listed()


def test_a_login_without_its_own_policy_reads_nothing(
    cards: CardList,
    runtime: Engine,  # noqa: F811
) -> None:
    cards.sweep()
    with runtime.connect() as conn:
        assert conn.scalar(sa.select(sa.func.count(CardProduct.id))) == 0
