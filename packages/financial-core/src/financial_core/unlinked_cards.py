"""Payments to a card whose purchases are not in the ledger. See ADR 0042."""

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date
from uuid import UUID

from financial_core.accounts import Account, AccountType
from financial_core.ledger import Category, Transaction


@dataclass(frozen=True)
class UnlinkedCard:
    # What an answer is about, oldest first. A payment that came back is one too.
    payments: tuple[UUID, ...]
    # Whether the owner said that they count as spending.
    counted: bool
    # A payment has reached a linked card since. These are from before its history.
    linked: bool
    # The newest one that left an account, where the question stands.
    latest: UUID


def find_unlinked_cards(
    accounts: Mapping[UUID, Account],
    rows: Mapping[UUID, Transaction],
    matched: Iterable[tuple[UUID, UUID]],
    waiting: Collection[UUID],
) -> tuple[UnlinkedCard, ...]:
    """Group the payments whose purchases are missing by the card that they name.

    Pass the rows oldest first, the two sides of each transfer and what waits for a
    review. Once a payment has reached a linked card, only those from before that
    card's first transaction are left, because its purchases count from then on.
    """
    first: dict[UUID, date] = {}
    for row in rows.values():
        if accounts[row.account_id].kind == AccountType.CREDIT_CARD:
            first.setdefault(row.account_id, row.posted_on)
    settled = set(waiting)
    since: dict[str, date] = {}
    for outflow_id, inflow_id in matched:
        settled |= {outflow_id, inflow_id}
        card, start = rows[outflow_id].card, first.get(rows[inflow_id].account_id)
        if card is not None and start is not None:
            since[card] = min(start, since.get(card, start))

    found: dict[str, list[Transaction]] = {}
    for row in rows.values():
        if (
            row.card is not None
            and row.id not in settled
            and row.user_category is None
            and not (row.pending or row.left_out)
            and row.amount.currency == "USD"
            and not accounts[row.account_id].kind.is_debt
            and row.posted_on < since.get(row.card, date.max)
        ):
            found.setdefault(row.card, []).append(row)

    cards = []
    for card, payments in found.items():
        left = [row.id for row in payments if row.amount.amount < 0]
        counted = any(row.card_counts for row in payments)
        linked = card in since
        # Nothing to ask about a card that is linked already.
        if left and (counted or not linked):
            ids = tuple(row.id for row in payments)
            cards.append(UnlinkedCard(ids, counted, linked, left[-1]))
    return tuple(cards)


def with_answers(
    rows: Iterable[Transaction], cards: Iterable[UnlinkedCard]
) -> list[Transaction]:
    """Give every payment that counts as spending the category that says so."""
    counted = {row_id for card in cards if card.counted for row_id in card.payments}
    return [
        replace(row, rule_category=Category.UNLINKED_CARDS)
        if row.id in counted
        else row
        for row in rows
    ]
