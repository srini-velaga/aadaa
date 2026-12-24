"""Record source transactions and load the ledger. See ADRs 0007, 0009 and 0019."""

from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import sqlalchemy as sa
from financial_core.accounts import Money
from financial_core.cash_flow import TransferDecision, TransferPair
from financial_core.ledger import Category, Transaction
from sqlalchemy import Connection, select
from sqlalchemy.dialects.postgresql import insert

from database.models import (
    CategoryOverride,
    LeftOutTransaction,
    TransactionRow,
    TransferLink,
)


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
    link_number: int = 0,
) -> UUID:
    """Store the source's latest version of a row and return its stable ID.

    A posted row names the pending row it replaces as its predecessor. Commit the
    rows together with their sync checkpoint.
    """
    lock_ledger(conn, owner_id)
    known_predecessor = conn.scalar(
        select(TransactionRow.predecessor_source_id).where(
            TransactionRow.owner_id == owner_id,
            TransactionRow.account_id == account_id,
            TransactionRow.source_id == source_id,
        )
    )
    facts = {
        "currency": currency,
        "amount": amount,
        "posted_on": posted_on,
        "pending": pending,
        "merchant": merchant,
        "provider_category": provider_category,
        "removed_at": None,
    }
    # Only an account that went on under another ID has a number.
    added, kept = {}, {}
    if link_number:
        added["link_number"] = link_number
        kept["link_number"] = sa.func.greatest(TransactionRow.link_number, link_number)
    row_id: UUID = conn.execute(
        insert(TransactionRow)
        .values(
            owner_id=owner_id,
            id=uuid4(),
            account_id=account_id,
            source_id=source_id,
            predecessor_source_id=predecessor_source_id,
            **facts,
            **added,
        )
        .on_conflict_do_update(
            constraint="transaction_source",
            set_={
                **facts,
                **kept,
                # A later edit may leave the predecessor out. Keep the known one.
                "predecessor_source_id": predecessor_source_id or known_predecessor,
            },
        )
        .returning(TransactionRow.id)
    ).scalar_one()
    _settle(conn, owner_id, account_id, source_id)
    if predecessor_source_id and known_predecessor not in (None, predecessor_source_id):
        # The source corrected the link, so the row it named before may be current.
        _settle(conn, owner_id, account_id, known_predecessor)
    return row_id


def remove_transaction(
    conn: Connection, owner_id: UUID, account_id: UUID, source_id: str
) -> None:
    """Hide a row that its source withdrew. An unknown or hidden row is fine."""
    lock_ledger(conn, owner_id)
    conn.execute(
        sa.update(TransactionRow)
        .where(
            TransactionRow.owner_id == owner_id,
            TransactionRow.account_id == account_id,
            TransactionRow.source_id == source_id,
            TransactionRow.removed_at.is_(None),
        )
        .values(removed_at=sa.func.now(), current=False)
    )
    _settle(conn, owner_id, account_id, source_id)


def move_transaction(
    conn: Connection,
    owner_id: UUID,
    source_id: str,
    old_account_id: UUID,
    new_account_id: UUID,
) -> None:
    """Hide the old copy of a row that its source moved to another account.

    Record the row in the new account first. The owner's answers go with it, or to
    the row that has already replaced it there.
    """
    old, new = (old_account_id, source_id), (new_account_id, source_id)
    _replace(conn, owner_id, old, new)


def renumber_transaction(
    conn: Connection,
    owner_id: UUID,
    account_id: UUID,
    old_source_id: str,
    new_source_id: str,
) -> None:
    """Hide a row that its source now lists under another ID, and keep its answers.

    Record the row under the new ID first.
    """
    old, new = (account_id, old_source_id), (account_id, new_source_id)
    _replace(conn, owner_id, old, new)


def _replace(
    conn: Connection, owner_id: UUID, old: tuple[UUID, str], new: tuple[UUID, str]
) -> None:
    lock_ledger(conn, owner_id)
    old_id, new_id = (
        conn.execute(
            select(TransactionRow.id).where(
                TransactionRow.owner_id == owner_id,
                TransactionRow.account_id == account_id,
                TransactionRow.source_id == source_id,
            )
        ).scalar_one()
        for account_id, source_id in (old, new)
    )
    _move_answers(conn, owner_id, old_id, new_id)
    remove_transaction(conn, owner_id, *old)
    _settle(conn, owner_id, *new)


def _settle(conn: Connection, owner_id: UUID, account_id: UUID, source_id: str) -> None:
    """Decide which versions of one charge are current and give them its answers.

    A version is current unless its source withdrew it or a version that replaces
    it, directly or through others, still stands. This depends only on what the
    source last said about each version, never on the order it arrived in.
    """
    linked = {source_id}
    while True:
        found = conn.execute(
            select(
                TransactionRow.id,
                TransactionRow.source_id,
                TransactionRow.predecessor_source_id,
                TransactionRow.removed_at,
                TransactionRow.current,
            )
            .where(
                TransactionRow.owner_id == owner_id,
                TransactionRow.account_id == account_id,
                sa.or_(
                    TransactionRow.source_id.in_(linked),
                    TransactionRow.predecessor_source_id.in_(linked),
                ),
            )
            .order_by(TransactionRow.id)
        ).all()
        versions = {row.source_id: row for row in found}
        wider = linked | set(versions)
        wider |= {r.predecessor_source_id for r in found if r.predecessor_source_id}
        if wider == linked:
            break
        linked = wider

    replaced: set[str] = set()
    for row in found:
        older = row.predecessor_source_id if row.removed_at is None else None
        while older is not None and older in versions and older not in replaced:
            replaced.add(older)
            older = versions[older].predecessor_source_id

    current: list[UUID] = []
    hidden: list[UUID] = []
    for row in found:
        is_current = row.removed_at is None and row.source_id not in replaced
        (current if is_current else hidden).append(row.id)
        if row.current != is_current:
            conn.execute(
                sa.update(TransactionRow)
                .where(TransactionRow.owner_id == owner_id, TransactionRow.id == row.id)
                .values(current=is_current)
            )
    # With no current version the answers stay put until one appears.
    if current:
        for old_id in hidden:
            _move_answers(conn, owner_id, old_id, current[0])


def set_category(
    conn: Connection, owner_id: UUID, transaction_id: UUID, category: Category | None
) -> bool:
    """Override a category, or clear it with None. False if the row is not current."""
    lock_ledger(conn, owner_id)
    if not _current(conn, owner_id, transaction_id):
        return False
    if category is None:
        conn.execute(
            sa.delete(CategoryOverride).where(
                CategoryOverride.owner_id == owner_id,
                CategoryOverride.transaction_id == transaction_id,
            )
        )
    else:
        conn.execute(
            insert(CategoryOverride)
            .values(owner_id=owner_id, transaction_id=transaction_id, category=category)
            .on_conflict_do_update(
                index_elements=["owner_id", "transaction_id"],
                set_={"category": category},
            )
        )
    return True


def set_left_out(
    conn: Connection, owner_id: UUID, transaction_id: UUID, left_out: bool
) -> bool:
    """Leave a row out of the totals, or bring it back. False if it is not current."""
    lock_ledger(conn, owner_id)
    if not _current(conn, owner_id, transaction_id):
        return False
    if left_out:
        conn.execute(
            insert(LeftOutTransaction)
            .values(owner_id=owner_id, transaction_id=transaction_id)
            .on_conflict_do_nothing()
        )
    else:
        conn.execute(
            sa.delete(LeftOutTransaction).where(
                LeftOutTransaction.owner_id == owner_id,
                LeftOutTransaction.transaction_id == transaction_id,
            )
        )
    return True


def answer_transfer(
    conn: Connection, owner_id: UUID, pair: TransferPair, accepted: bool | None
) -> bool:
    """Accept or reject a pair, or clear the answer with None.

    False if either row is not current or both are the same row.
    """
    if pair.outflow_id == pair.inflow_id:
        return False
    lock_ledger(conn, owner_id)
    if not _current(conn, owner_id, pair.outflow_id, pair.inflow_id):
        return False
    if accepted is None:
        conn.execute(
            sa.delete(TransferLink).where(
                TransferLink.owner_id == owner_id,
                TransferLink.outflow_id == pair.outflow_id,
                TransferLink.inflow_id == pair.inflow_id,
            )
        )
    else:
        conn.execute(
            insert(TransferLink)
            .values(
                owner_id=owner_id,
                outflow_id=pair.outflow_id,
                inflow_id=pair.inflow_id,
                accepted=accepted,
            )
            .on_conflict_do_update(
                index_elements=["owner_id", "outflow_id", "inflow_id"],
                set_={"accepted": accepted},
            )
        )
    return True


def lock_ledger(conn: Connection, owner_id: UUID) -> None:
    """Make other ledger writes for this owner wait until this transaction ends.

    A transfer spans two accounts, so a lock per account would let two syncs each
    replace one side and lose the owner's answer.
    """
    conn.execute(
        select(
            sa.func.pg_advisory_xact_lock(
                sa.func.hashtextextended(f"finance.ledger/{owner_id}", 0)
            )
        )
    )


def _current(conn: Connection, owner_id: UUID, *transaction_ids: UUID) -> bool:
    found = conn.scalars(
        select(TransactionRow.id).where(
            TransactionRow.owner_id == owner_id,
            TransactionRow.id.in_(transaction_ids),
            TransactionRow.current,
        )
    )
    return set(found) == set(transaction_ids)


def answered_transactions(conn: Connection, owner_id: UUID) -> set[UUID]:
    """Every row that holds an answer of the owner, also a hidden one."""
    held = (
        (CategoryOverride.owner_id, CategoryOverride.transaction_id),
        (LeftOutTransaction.owner_id, LeftOutTransaction.transaction_id),
        (TransferLink.owner_id, TransferLink.outflow_id),
        (TransferLink.owner_id, TransferLink.inflow_id),
    )
    rows = (select(row_id).where(owner == owner_id) for owner, row_id in held)
    return set(conn.scalars(sa.union(*rows)))


def _move_answers(conn: Connection, owner_id: UUID, old_id: UUID, new_id: UUID) -> None:
    """Move answers between versions of a row. One the target already has wins."""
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
    left_out = conn.scalar(
        sa.delete(LeftOutTransaction)
        .where(
            LeftOutTransaction.owner_id == owner_id,
            LeftOutTransaction.transaction_id == old_id,
        )
        .returning(LeftOutTransaction.transaction_id)
    )
    if left_out is not None:
        conn.execute(
            insert(LeftOutTransaction)
            .values(owner_id=owner_id, transaction_id=new_id)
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
    conn: Connection, owner_id: UUID, *, left_out: bool = True
) -> tuple[list[Transaction], list[TransferDecision]]:
    """Load every current row and transfer answer, as cash_flow expects them.

    Only the demo passes left_out=False. Its database can be older than 0010, and
    its login has no access to that table.
    """
    # One statement sees one moment. With two, a sync could commit in between and
    # leave an answer pointing at a row that the first read did not return.
    query = (
        select(
            # Name them. The hosted demo can run without the newest migration.
            TransactionRow.owner_id,
            TransactionRow.id,
            TransactionRow.account_id,
            TransactionRow.currency,
            TransactionRow.amount,
            TransactionRow.posted_on,
            TransactionRow.pending,
            TransactionRow.merchant,
            TransactionRow.provider_category,
            TransactionRow.current,
            CategoryOverride.category.label("user_category"),
            TransferLink.inflow_id,
            TransferLink.accepted,
        )
        .outerjoin(
            CategoryOverride,
            sa.and_(
                CategoryOverride.owner_id == TransactionRow.owner_id,
                CategoryOverride.transaction_id == TransactionRow.id,
            ),
        )
        .outerjoin(
            TransferLink,
            sa.and_(
                TransferLink.owner_id == TransactionRow.owner_id,
                TransferLink.outflow_id == TransactionRow.id,
            ),
        )
        .where(
            TransactionRow.owner_id == owner_id,
            sa.or_(TransactionRow.current, TransferLink.inflow_id.is_not(None)),
        )
        .order_by(TransactionRow.posted_on, TransactionRow.id, TransferLink.inflow_id)
    )
    if left_out:
        query = query.add_columns(
            LeftOutTransaction.transaction_id.is_not(None).label("left_out")
        ).outerjoin(
            LeftOutTransaction,
            sa.and_(
                LeftOutTransaction.owner_id == TransactionRow.owner_id,
                LeftOutTransaction.transaction_id == TransactionRow.id,
            ),
        )
    found = conn.execute(query)
    # A row repeats once for each answer about it as the outflow.
    transactions: dict[UUID, Transaction] = {}
    decisions: list[TransferDecision] = []
    for row in found:
        if row.current and row.id not in transactions:
            transactions[row.id] = Transaction(
                owner_id=row.owner_id,
                id=row.id,
                account_id=row.account_id,
                amount=Money(row.amount, row.currency),
                posted_on=row.posted_on,
                pending=row.pending,
                merchant=row.merchant,
                provider_category=_category(row.provider_category),
                user_category=_category(row.user_category),
                left_out=left_out and row.left_out,
            )
        if row.inflow_id is not None:
            pair = TransferPair(row.id, row.inflow_id)
            decisions.append(TransferDecision(pair, row.accepted))
    return list(transactions.values()), decisions


def _category(value: str | None) -> Category | None:
    return None if value is None else Category(value)
