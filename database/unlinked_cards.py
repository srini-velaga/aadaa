"""Count payments to a card that isn't linked, as its owner says. See ADR 0042.

An answer is a category rule for the words that name the card. Which payments it
reaches depends on the whole ledger, so that nothing counts twice.
"""

from collections import Counter
from datetime import UTC, datetime
from uuid import UUID, uuid4

import sqlalchemy as sa
from financial_core.activity import Activity
from financial_core.cash_flow import cash_flow
from financial_core.category_rules import card_keyword
from financial_core.ledger import Category
from sqlalchemy import Connection, select

from database.activity import record_activity
from database.balances import accounts_on
from database.ledger import load_ledger, lock_ledger
from database.models import CategoryRule, key_from


class PaymentsChanged(Exception):
    """Other payments would change than the owner agreed to."""


def counted_payments(conn: Connection, owner_id: UUID) -> Counter[str]:
    """How many payments count as spending, by the key of the card's rule."""
    rows, decisions = load_ledger(conn, owner_id)
    # Accounts come second, as wherever a ledger is read.
    accounts = accounts_on(conn, owner_id, datetime.now(UTC).date())
    names = {row.id: row.card for row in rows}
    return Counter(
        {
            name: len(card.payments)
            for card in cash_flow(owner_id, accounts, rows, decisions).unlinked_cards
            if card.counted and (name := names[card.latest])
        }
    )


def count_card_payments(
    conn: Connection, owner_id: UUID, transaction_id: UUID, counted: bool, agreed: int
) -> list[UUID] | None:
    """Count payments to the card that this one names, or stop that.

    Returns every payment that the answer is about, or None if this transaction is not
    current. `agreed` is how many of them the owner has seen.
    """
    lock_ledger(conn, owner_id)
    rows, decisions = load_ledger(conn, owner_id)
    chosen = next((row for row in rows if row.id == transaction_id), None)
    if chosen is None:
        return None
    accounts = accounts_on(conn, owner_id, datetime.now(UTC).date())
    cards = cash_flow(owner_id, accounts, rows, decisions).unlinked_cards
    card = next((card for card in cards if transaction_id in card.payments), None)
    if card is None and chosen.card and not (counted or chosen.card_counts):
        # Taken back already, and a linked card is not asked about again.
        return [transaction_id]
    if card is None or len(card.payments) != agreed:
        raise PaymentsChanged
    if card.counted == counted:
        return list(card.payments)

    assert chosen.card is not None and chosen.merchant is not None
    if counted:
        # As the bank writes it, unless its small letters are not the same words.
        keyword = card_keyword(chosen.merchant)
        if conn.scalar(select(key_from(keyword))) != chosen.card:
            keyword = chosen.card
        rule_id, action = uuid4(), Activity.CATEGORY_RULE_SET
        conn.execute(
            sa.insert(CategoryRule).values(
                owner_id=owner_id,
                id=rule_id,
                keyword=keyword,
                category=Category.UNLINKED_CARDS,
            )
        )
    else:
        action = Activity.CATEGORY_RULE_REMOVED
        rule_id = conn.scalars(
            sa.delete(CategoryRule)
            .where(
                CategoryRule.owner_id == owner_id,
                CategoryRule.keyword_key == chosen.card,
                CategoryRule.category == Category.UNLINKED_CARDS,
            )
            .returning(CategoryRule.id)
        ).one()
    record_activity(conn, owner_id, action, rule_id)
    return list(card.payments)
