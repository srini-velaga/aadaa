"""Give several transactions one category, all of them or none. See ADR 0049."""

from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from uuid import UUID

from financial_core.bulk_categories import Outcome, Selected, check_selection
from financial_core.cash_flow import cash_flow
from financial_core.exclusions import explain
from financial_core.ledger import Category
from financial_core.unlinked_cards import with_answers
from sqlalchemy import Connection

from database.balances import accounts_on
from database.ledger import load_ledger, lock_ledger, set_category, stored_category


class SelectionChanged(Exception):
    """A chosen transaction is no longer as the owner saw it."""


def preview_categories(
    conn: Connection,
    owner_id: UUID,
    selected: Iterable[UUID],
    category: Category | UUID,
) -> list[Selected]:
    """Say what would change, and why the others would not. Nothing is saved."""
    stored_category(conn, owner_id, category)
    rows, decisions = load_ledger(conn, owner_id)
    # Accounts come second, as wherever a ledger is read.
    accounts = accounts_on(conn, owner_id, datetime.now(UTC).date())
    flow = cash_flow(owner_id, accounts, rows, decisions)
    reasons = explain(flow, accounts, rows)
    # As the list shows them, also a payment that counts as spending on a card.
    shown = with_answers(rows, flow.unlinked_cards)
    return check_selection(flow, reasons, shown, selected, category)


def set_categories(
    conn: Connection,
    owner_id: UUID,
    agreed: Mapping[UUID, Category | UUID | None],
    category: Category | UUID,
) -> None:
    """Change these from the categories that the owner saw. Raise if one has another.

    Repeating it is fine, because one that already has the new category stays as it is.
    """
    lock_ledger(conn, owner_id)
    changes = []
    for found in preview_categories(conn, owner_id, agreed, category):
        if found.outcome == Outcome.SAME:
            continue
        if found.outcome != Outcome.CHANGES or found.before != agreed[found.id]:
            raise SelectionChanged
        changes.append(found.id)
    # In one order, whatever order they were picked in.
    for row_id in sorted(changes):
        set_category(conn, owner_id, row_id, category)
