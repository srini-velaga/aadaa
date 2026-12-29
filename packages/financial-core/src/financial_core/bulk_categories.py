"""Which of the chosen transactions one new category can change. See ADR 0049."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from financial_core.cash_flow import CashFlow
from financial_core.exclusions import Exclusion, ExclusionKind
from financial_core.ledger import Category, Transaction

# Each one is picked by hand, and nobody looks through more.
MAX_SELECTED = 100


class Outcome(StrEnum):
    CHANGES = "changes"
    # It is in that category already, whoever gave it.
    SAME = "same"
    # It moves money between the owner's accounts, or may do so.
    TRANSFER = "transfer"
    CARD_PAYMENT = "card_payment"
    # A newer version replaced it, or it never was the owner's.
    NOT_FOUND = "not_found"


@dataclass(frozen=True)
class Selected:
    id: UUID
    before: Category | UUID | None
    outcome: Outcome


def _moves(
    row: Transaction, reason: Exclusion | None, paired: set[UUID]
) -> Outcome | None:
    if row.id in paired:
        card = reason is not None and reason.kind == ExclusionKind.CARD_PAYMENT
        return Outcome.CARD_PAYMENT if card else Outcome.TRANSFER
    # The owner's own category that does not count is stored as a transfer.
    if row.own_category:
        return None
    if row.category in (Category.CARD_PAYMENT, Category.UNLINKED_CARDS):
        return Outcome.CARD_PAYMENT
    return Outcome.TRANSFER if row.category == Category.TRANSFER else None


def check_selection(
    flow: CashFlow,
    reasons: Mapping[UUID, Exclusion],
    rows: Iterable[Transaction],
    selected: Iterable[UUID],
    category: Category | UUID,
) -> list[Selected]:
    """Say what the category would do to each one, in the order they were given.

    Pass the whole ledger. A category of the owner decides whether a transaction can be
    one side of a transfer, so those that are, or that wait for that answer, are left
    to be changed one at a time, where the page explains it.
    """
    known = {row.id: row for row in rows}
    paired = {
        row_id
        for pair in (*flow.transfers.matched, *flow.transfers.review)
        for row_id in (pair.outflow_id, pair.inflow_id)
    }.union(flow.transfers.unlisted)
    found = []
    for row_id in dict.fromkeys(selected):
        row = known.get(row_id)
        if row is None:
            found.append(Selected(row_id, None, Outcome.NOT_FOUND))
            continue
        before = row.shown_category
        # First, so that a change to a transfer can be sent again.
        if before == category:
            outcome = Outcome.SAME
        else:
            moves = _moves(row, reasons.get(row_id), paired)
            outcome = moves or Outcome.CHANGES
        found.append(Selected(row_id, before, outcome))
    return found
