"""Record source transactions and load the ledger. See ADRs 0007 and 0009."""

from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import sqlalchemy as sa
from financial_core.accounts import Money
from financial_core.cash_flow import TransferDecision, TransferPair
from financial_core.ledger import Category, Transaction
from sqlalchemy import Connection, select
from sqlalchemy.dialects.postgresql import insert

from database.models import CategoryOverride, TransactionRow, TransferLink


def record_transaction(
    conn: Connection,
    *,
    owner_id: UUID,
    account_id: UUID,
    source_id: str,
    currency: str,
    amount: Decimal,
    posted_on: date,
    pending: bool,
    merchant: str | None,
    provider_category: Category | None,
    predecessor_source_id: str | None = None,
) -> UUID:
    """Store the source's latest version of a row and return its stable ID.

    A posted row names the pending row it replaces as its predecessor. That row
    is hidden and the owner's answers move to the new one, in whatever order the
    two arrive and however often. The caller serializes writes for an account and
    commits them with its sync checkpoint.
    """
    in_account = sa.and_(
        TransactionRow.owner_id == owner_id, TransactionRow.account_id == account_id
    )
    replaced = conn.scalar(
        select(
            sa.exists().where(
                in_account, TransactionRow.predecessor_source_id == source_id
            )
        )
    )
    facts = {
        "currency": currency,
        "amount": amount,
        "posted_on": posted_on,
        "pending": pending,
        "merchant": merchant,
        "provider_category": provider_category,
    }
    now = sa.func.now()
    row_id = conn.execute(
        insert(TransactionRow)
        .values(
            owner_id=owner_id,
            id=uuid4(),
            account_id=account_id,
            source_id=source_id,
            predecessor_source_id=predecessor_source_id,
            removed_at=now if replaced else None,
            **facts,
        )
        .on_conflict_do_update(
            constraint="transaction_source",
            set_={
                **facts,
                # A later edit may leave the predecessor out. Keep the known one.
                "predecessor_source_id": sa.func.coalesce(
                    predecessor_source_id, TransactionRow.predecessor_source_id
                ),
                "removed_at": sa.func.coalesce(TransactionRow.removed_at, now)
                if replaced
                else None,
            },
        )
        .returning(TransactionRow.id)
    ).scalar_one()
    if predecessor_source_id is not None:
        old_id = conn.scalar(
            sa.update(TransactionRow)
            .where(in_account, TransactionRow.source_id == predecessor_source_id)
            .values(removed_at=sa.func.coalesce(TransactionRow.removed_at, now))
            .returning(TransactionRow.id)
        )
        if old_id is not None:
            _move_answers(conn, owner_id, old_id, row_id)
    return row_id


def _move_answers(conn: Connection, owner_id: UUID, old_id: UUID, new_id: UUID) -> None:
    """Move answers to a replacement. One already given for it wins."""
    category = conn.scalar(
        sa.delete(CategoryOverride)
        .where(
            CategoryOverride.owner_id == owner_id,
            CategoryOverride.transaction_id == old_id,
        )
        .returning(CategoryOverride.category)
    )
    if category is not None:
        conn.execute(
            insert(CategoryOverride)
            .values(owner_id=owner_id, transaction_id=new_id, category=category)
            .on_conflict_do_nothing()
        )
    links = conn.execute(
        sa.delete(TransferLink)
        .where(
            TransferLink.owner_id == owner_id,
            sa.or_(TransferLink.outflow_id == old_id, TransferLink.inflow_id == old_id),
        )
        .returning(
            TransferLink.outflow_id, TransferLink.inflow_id, TransferLink.accepted
        )
    ).all()
    for link in links:
        outflow_id, inflow_id = (
            new_id if row_id == old_id else row_id
            for row_id in (link.outflow_id, link.inflow_id)
        )
        # A replacement cannot be a transfer to the row it replaced.
        if outflow_id != inflow_id:
            conn.execute(
                insert(TransferLink)
                .values(
                    owner_id=owner_id,
                    outflow_id=outflow_id,
                    inflow_id=inflow_id,
                    accepted=link.accepted,
                )
                .on_conflict_do_nothing()
            )


def load_ledger(
    conn: Connection, owner_id: UUID
) -> tuple[list[Transaction], list[TransferDecision]]:
    """Load every current row and transfer answer, as cash_flow expects them."""
    rows = conn.execute(
        select(
            *TransactionRow.__table__.columns,
            CategoryOverride.category.label("user_category"),
        )
        .outerjoin(
            CategoryOverride,
            sa.and_(
                CategoryOverride.owner_id == TransactionRow.owner_id,
                CategoryOverride.transaction_id == TransactionRow.id,
            ),
        )
        .where(TransactionRow.owner_id == owner_id, TransactionRow.removed_at.is_(None))
        .order_by(TransactionRow.posted_on, TransactionRow.id)
    )
    transactions = [
        Transaction(
            owner_id=row.owner_id,
            id=row.id,
            account_id=row.account_id,
            amount=Money(row.amount, row.currency),
            posted_on=row.posted_on,
            pending=row.pending,
            merchant=row.merchant,
            provider_category=_category(row.provider_category),
            user_category=_category(row.user_category),
        )
        for row in rows
    ]
    links = conn.execute(
        select(TransferLink.outflow_id, TransferLink.inflow_id, TransferLink.accepted)
        .where(TransferLink.owner_id == owner_id)
        .order_by(TransferLink.outflow_id, TransferLink.inflow_id)
    )
    return transactions, [
        TransferDecision(TransferPair(link.outflow_id, link.inflow_id), link.accepted)
        for link in links
    ]


def _category(value: str | None) -> Category | None:
    return None if value is None else Category(value)
