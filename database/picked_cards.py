"""Keep which card an account is, and the rates its owner added. See ADR 0047."""

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

import sqlalchemy as sa
from financial_core.activity import Activity
from financial_core.card_rewards import RewardCategory, RewardUnit
from financial_core.estimated_rewards import AddedRate, HeldCard
from sqlalchemy import Connection, Row, select
from sqlalchemy.dialects.postgresql import insert

from database.activity import record_activity
from database.balances import RequestConflict
from database.card_list import load_rates
from database.ledger import lock_ledger
from database.models import AddedCardRate, CardProduct, PickedCard


@dataclass(frozen=True)
class Product:
    id: str
    name: str
    issuer: str
    annual_fee: Decimal | None  # In USD. None if the list doesn't say.
    unit: RewardUnit
    # False once the list no longer has it.
    listed: bool


def all_products(conn: Connection) -> list[Product]:
    """The whole public list, also the cards that are no longer on it, by name."""
    query = select(CardProduct.__table__).order_by(CardProduct.name, CardProduct.id)
    return [_product(row) for row in conn.execute(query)]


def held_cards(
    conn: Connection, owner_id: UUID, account_id: UUID | None = None
) -> dict[UUID, tuple[Product, HeldCard]]:
    """The owner's accounts that they picked a card for, or only one of them."""
    query = (
        select(PickedCard.account_id, CardProduct.__table__)
        .join(CardProduct, CardProduct.id == PickedCard.card_id)
        .where(PickedCard.owner_id == owner_id)
    )
    if account_id is not None:
        query = query.where(PickedCard.account_id == account_id)
    rows = conn.execute(query).all()
    added = _added(conn, owner_id) if rows else {}
    rates = {card_id: load_rates(conn, card_id) for card_id in {row.id for row in rows}}
    return {
        row.account_id: (
            _product(row),
            HeldCard(
                row.account_id,
                tuple(rates[row.id]),
                tuple(added.get(row.account_id, ())),
            ),
        )
        for row in rows
    }


def pick_card(conn: Connection, owner_id: UUID, account_id: UUID, card_id: str) -> bool:
    """Say which card an account is. False if the list never had this card.

    The rates that the owner added stay when they pick another one. Check first that
    the account is the owner's and a credit card.
    """
    lock_ledger(conn, owner_id)
    if not conn.scalar(select(sa.exists().where(CardProduct.id == card_id))):
        return False
    pick = insert(PickedCard).values(
        owner_id=owner_id, account_id=account_id, card_id=card_id
    )
    changed = conn.scalar(
        pick.on_conflict_do_update(
            index_elements=[PickedCard.owner_id, PickedCard.account_id],
            set_={"card_id": pick.excluded.card_id},
            where=PickedCard.card_id != pick.excluded.card_id,
        ).returning(PickedCard.account_id)
    )
    if changed is not None:
        record_activity(conn, owner_id, Activity.CARD_PICKED, account_id)
    return True


def take_pick_back(conn: Connection, owner_id: UUID, account_id: UUID) -> None:
    """Forget the card and the rates added to it. One without a card is fine."""
    lock_ledger(conn, owner_id)
    # The database removes the rates.
    changed = conn.scalar(
        sa.delete(PickedCard)
        .where(PickedCard.owner_id == owner_id, PickedCard.account_id == account_id)
        .returning(PickedCard.account_id)
    )
    if changed is not None:
        record_activity(conn, owner_id, Activity.CARD_PICK_REMOVED, account_id)


def add_rate(
    conn: Connection, owner_id: UUID, account_id: UUID, rate: AddedRate
) -> bool:
    """Add a rate to a picked card. False if no card is picked for the account.

    Repeating it changes nothing. The same ID with other details raises
    RequestConflict.
    """
    lock_ledger(conn, owner_id)
    picked = sa.exists().where(
        PickedCard.owner_id == owner_id, PickedCard.account_id == account_id
    )
    if not conn.scalar(select(picked)):
        return False
    added = conn.scalar(
        insert(AddedCardRate)
        .values(
            owner_id=owner_id,
            id=rate.id,
            account_id=account_id,
            rate=rate.rate,
            categories=sorted(rate.categories),
            starts_on=rate.starts_on,
            ends_on=rate.ends_on,
        )
        .on_conflict_do_nothing()
        .returning(AddedCardRate.id)
    )
    if added is not None:
        record_activity(conn, owner_id, Activity.CARD_RATE_ADDED, rate.id)
    elif rate not in _added(conn, owner_id).get(account_id, ()):
        raise RequestConflict("Request ID was used for a different rate")
    return True


def remove_rate(
    conn: Connection, owner_id: UUID, account_id: UUID, rate_id: UUID
) -> None:
    """Remove a rate that the owner added. One that is gone is fine."""
    lock_ledger(conn, owner_id)
    removed = conn.scalar(
        sa.delete(AddedCardRate)
        .where(
            AddedCardRate.owner_id == owner_id,
            AddedCardRate.account_id == account_id,
            AddedCardRate.id == rate_id,
        )
        .returning(AddedCardRate.id)
    )
    if removed is not None:
        record_activity(conn, owner_id, Activity.CARD_RATE_REMOVED, rate_id)


def _added(conn: Connection, owner_id: UUID) -> dict[UUID, list[AddedRate]]:
    """By account, the newest dates first and those without a start last."""
    found: dict[UUID, list[AddedRate]] = defaultdict(list)
    query = (
        select(AddedCardRate)
        .where(AddedCardRate.owner_id == owner_id)
        .order_by(AddedCardRate.starts_on.desc().nulls_last(), AddedCardRate.id)
    )
    for row in conn.execute(query):
        found[row.account_id].append(
            AddedRate(
                row.id,
                row.rate,
                frozenset(RewardCategory(c) for c in row.categories),
                row.starts_on,
                row.ends_on,
            )
        )
    return found


def _product(row: Row[tuple[object, ...]]) -> Product:
    return Product(
        row.id, row.name, row.issuer, row.annual_fee, RewardUnit(row.unit), row.listed
    )
