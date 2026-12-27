"""Keep the public list of credit cards. Nothing here has an owner. See ADR 0046."""

from collections.abc import Sequence
from dataclasses import asdict
from datetime import date, timedelta

import sqlalchemy as sa
from financial_core.card_rewards import CardRate, DatedRate, ListedCard
from sqlalchemy import Connection, Row, func, select
from sqlalchemy.dialects.postgresql import insert

from database.models import CardListRefresh, CardProduct, CardRateRow

REFRESH_EVERY = timedelta(days=7)
# After a try that failed, or that never ended.
TRY_AGAIN_AFTER = timedelta(days=1)
OLD_AFTER = timedelta(days=14)
# A file with less than this part of the cards that we know is taken for a broken one.
SHORTEST = 0.75


class CardListTooShort(Exception):
    """The new list has far fewer cards than the last one."""


def claim_refresh(conn: Connection) -> bool:
    """Whether the list is due. Then it is this caller's turn, and nobody else's.

    Commit before the download, so that a run that dies is only repeated a day later.
    """
    now = func.clock_timestamp()
    claimed = conn.scalar(
        insert(CardListRefresh)
        .values(next_try_at=now + TRY_AGAIN_AFTER)
        .on_conflict_do_update(
            index_elements=[CardListRefresh.single],
            set_={"next_try_at": now + TRY_AGAIN_AFTER},
            where=CardListRefresh.next_try_at <= now,
        )
        .returning(CardListRefresh.single)
    )
    return claimed is not None


def list_is_old(conn: Connection) -> bool:
    """Whether the last good list is two weeks old, or there is none yet."""
    recent = func.clock_timestamp() - OLD_AFTER
    query = select(CardListRefresh.single).where(CardListRefresh.succeeded_at > recent)
    return conn.scalar(query) is None


def save_cards(conn: Connection, cards: Sequence[ListedCard], today: date) -> None:
    """Store a list that was seen today. Repeating it changes nothing.

    A changed rate counts from today, and the old one stays for earlier purchases. The
    first rates of a card count for all of them. A card that is gone keeps its rates.
    """
    now = func.clock_timestamp()
    # The first statement, so that two lists are never compared at the same time.
    conn.execute(
        sa.update(CardListRefresh).values(
            next_try_at=now + REFRESH_EVERY, succeeded_at=now
        )
    )
    known = {row.id: row.listed for row in conn.execute(select(CardProduct.__table__))}
    if len(cards) < sum(known.values()) * SHORTEST:
        raise CardListTooShort
    added = insert(CardProduct)
    details = ("name", "issuer", "annual_fee", "unit", "listed")
    conn.execute(
        added.on_conflict_do_update(
            index_elements=[CardProduct.id],
            set_={name: added.excluded[name] for name in details},
        ),
        [
            {
                "id": card.id,
                "name": card.name,
                "issuer": card.issuer,
                "annual_fee": card.annual_fee,
                "unit": card.unit.value,
                "listed": True,
            }
            for card in cards
        ],
    )
    conn.execute(
        sa.update(CardProduct)
        .where(CardProduct.id.not_in([card.id for card in cards]))
        .values(listed=False)
    )
    current: dict[str, dict[CardRate, Row[tuple[object, ...]]]] = {}
    for row in conn.execute(
        select(CardRateRow.__table__).where(CardRateRow.ended_on.is_(None))
    ):
        current.setdefault(row.card_id, {})[_rate(row)] = row
    new = [
        {
            "card_id": card.id,
            "starts_on": today if card.id in known else None,
            **asdict(rate),
        }
        for card in cards
        for rate in card.rates - current.get(card.id, {}).keys()
    ]
    gone = [
        row.id
        for card in cards
        for rate, row in current.get(card.id, {}).items()
        if rate not in card.rates
    ]
    if gone:
        conn.execute(
            sa.update(CardRateRow)
            .where(CardRateRow.id.in_(gone))
            .values(ended_on=today)
        )
    if new:
        conn.execute(insert(CardRateRow), new)


def load_rates(conn: Connection, card_id: str) -> list[DatedRate]:
    """Every rate that the card has or had, the highest first."""
    rows = conn.execute(
        select(CardRateRow.__table__)
        .where(CardRateRow.card_id == card_id)
        .order_by(CardRateRow.rate.desc(), CardRateRow.label, CardRateRow.starts_on)
    )
    return [DatedRate(_rate(row), row.starts_on, row.ended_on) for row in rows]


def _rate(row: Row[tuple[object, ...]]) -> CardRate:
    return CardRate(
        label=row.label,
        rate=row.rate,
        limit_amount=row.limit_amount,
        limit_currency=row.limit_currency,
        limit_period=row.limit_period,
    )
