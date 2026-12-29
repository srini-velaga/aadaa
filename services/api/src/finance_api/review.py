"""Every question about transfers and cards that waits for the owner.

Nothing here changes what counts. See ADR 0007 and ADR 0042.
"""

from uuid import UUID

from fastapi import APIRouter
from financial_core.cash_flow import TransferPair
from financial_core.ledger import Transaction
from pydantic import BaseModel, Field
from sqlalchemy import Connection

from database.ledger import load_ledger

from .accounts import Access
from .overview import Transfer
from .transactions import (
    SIGN_IN,
    Ledger,
    LedgerRow,
    TransactionItem,
    TransferState,
    _item,
    _ledger,
    _state,
)

router = APIRouter(prefix="/v1", responses={503: {"description": "Unavailable"}})


class ReviewedPair(Transfer):
    state: TransferState = Field(
        description=(
            "What the answer does now. One that no longer fits, because a side "
            "changed, leaves the pair separate."
        )
    )


class Review(BaseModel):
    transfers: list[Transfer] = Field(
        description="Pairs that may be one move between accounts, newest first."
    )
    answered: list[ReviewedPair] = Field(
        description=(
            "Every pair with an answer of the owner, so that one whose response was "
            "lost can be told from one that was not saved."
        )
    )
    cards: list[TransactionItem] = Field(
        description=(
            "For each card that isn't linked and has no answer, its newest payment. "
            "Its unlinked_card has how many payments an answer is about."
        )
    )


def _row(row: Transaction) -> LedgerRow:
    return LedgerRow(
        id=row.id,
        account_id=row.account_id,
        posted_on=row.posted_on,
        merchant=row.merchant,
        amount=format(row.amount.amount, "f"),
        currency=row.amount.currency,
    )


def _review(conn: Connection, owner_id: UUID) -> Review:
    rows, decisions = load_ledger(conn, owner_id)
    ledger: Ledger = _ledger(conn, owner_id, rows, decisions)
    known = {row.id: row for row in ledger.rows}
    answers = {decision.pair: decision.accepted for decision in decisions}
    pairs = sorted(
        ledger.flow.transfers.review,
        key=lambda p: (known[p.outflow_id].posted_on, p.outflow_id, p.inflow_id),
        reverse=True,
    )
    cards = sorted(
        (
            known[card.latest]
            for card in ledger.flow.unlinked_cards
            if not card.counted and not card.linked
        ),
        key=lambda row: (row.posted_on, row.id),
        reverse=True,
    )

    def transfer(pair: TransferPair) -> Transfer:
        return Transfer(
            outflow=_row(known[pair.outflow_id]),
            inflow=_row(known[pair.inflow_id]),
            accepted=answers.get(pair),
        )

    return Review(
        transfers=[transfer(pair) for pair in pairs],
        answered=[
            ReviewedPair(**dict(transfer(pair)), state=_state(ledger.flow, pair))
            for pair in answers
            # An answer can wait for a row that its source does not list now.
            if pair.outflow_id in known and pair.inflow_id in known
        ],
        cards=[_item(row, ledger) for row in cards],
    )


@router.get("/review", responses=SIGN_IN)
def own_review(access: Access) -> Review:
    """What waits for an answer, over the whole history."""
    return _review(*access)
