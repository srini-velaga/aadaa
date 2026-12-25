"""Record source transactions and load the ledger. See ADRs 0007, 0009 and 0019."""

from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from itertools import batched
from typing import Any
from uuid import UUID, uuid4

import sqlalchemy as sa
from financial_core.accounts import Money
from financial_core.cash_flow import TransferDecision, TransferPair
from financial_core.ledger import Category, Transaction
from sqlalchemy import Connection, Row, select
from sqlalchemy.dialects.postgresql import insert

from database.models import (
    CategoryOverride,
    LeftOutTransaction,
    TransactionRow,
    TransferLink,
)

# Rows in one statement. PostgreSQL takes at most 65,535 values in each.
BATCH = 1000

# An account and the source's ID for a row in it.
type Key = tuple[UUID, str]


@dataclass(frozen=True)
class Record:
    """The source's latest version of a row, as record_transaction takes it."""

    account_id: UUID
    source_id: str
    currency: str
    amount: Decimal
    posted_on: date
    pending: bool
    merchant: str | None
    provider_category: Category | None
    predecessor_source_id: str | None = None
    link_number: int = 0


@dataclass(frozen=True)
class Move:
    """The source moved a row to an account where it has just been recorded."""

    source_id: str
    old_account_id: UUID
    new_account_id: UUID


@dataclass(frozen=True)
class Remove:
    """The source withdrew a row."""

    account_id: UUID
    source_id: str


type Change = Record | Move | Remove


def apply_one(conn: Connection, owner_id: UUID, change: Change) -> None:
    match change:
        case Record():
            record_transaction(conn, owner_id=owner_id, **vars(change))
        case Move(source_id, old_account_id, new_account_id):
            move_transaction(conn, owner_id, source_id, old_account_id, new_account_id)
        case Remove(account_id, source_id):
            remove_transaction(conn, owner_id, account_id, source_id)


def apply_changes(conn: Connection, owner_id: UUID, changes: Sequence[Change]) -> None:
    """Apply a source's changes with the same result as one at a time, in order.

    What is stored for a charge depends only on what the source last said about each
    of its versions. Only the owner's answers depend on the order, because they move
    from version to version when one of them is hidden, replaced or listed again. So
    a charge where that can happen goes one change at a time. Everything else is
    worked out here and written in batches.
    """
    if not changes:
        return
    lock_ledger(conn, owner_id)
    stored = _stored_versions(conn, owner_id, changes)
    charges = _Charges()
    for key, row in stored.items():
        charges.add(key, row.predecessor_source_id)
    for change in changes:
        charges.add(_key(change), getattr(change, "predecessor_source_id", None))
        if isinstance(change, Move):
            old = (change.old_account_id, change.source_id)
            charges.join(old, _key(change))

    answered = answered_transactions(conn, owner_id)
    known = stored.keys() | {_key(c) for c in changes if isinstance(c, Record)}
    versions = Counter(charges.find(key) for key in known)
    altered = {
        charges.find(_key(change))
        for change in changes
        if _may_move_answers(change, stored, answered)
    }
    in_order = {
        charge
        for key, row in stored.items()
        if row.id in answered
        and (charge := charges.find(key)) in altered
        and versions[charge] > 1
    }
    together: list[Change] = []
    for change in changes:
        if charges.find(_key(change)) in in_order:
            apply_one(conn, owner_id, change)
        else:
            together.append(change)
    touched = {charges.find(_key(change)) for change in together}
    _apply_together(
        conn,
        owner_id,
        {key: row for key, row in stored.items() if charges.find(key) in touched},
        together,
    )


def _key(change: Change) -> Key:
    if isinstance(change, Move):
        return change.new_account_id, change.source_id
    return change.account_id, change.source_id


def _may_move_answers(
    change: Change, stored: Mapping[Key, Row[Any]], answered: Collection[UUID]
) -> bool:
    """Whether it can change which versions are current, or move a hidden answer."""
    if isinstance(change, Record):
        row = stored.get(_key(change))
        return (
            row is None
            or row.removed_at is not None
            or change.predecessor_source_id not in (None, row.predecessor_source_id)
        )
    if isinstance(change, Move):
        row = stored.get((change.old_account_id, change.source_id))
        return row is not None and (row.current or row.id in answered)
    row = stored.get(_key(change))
    # One that is not current is hidden already, or replaced by one that still stands.
    return row is not None and row.current


class _Charges:
    """Group the versions of each charge, by the links that were ever reported."""

    def __init__(self) -> None:
        self._parents: dict[Key, Key] = {}

    def find(self, key: Key) -> Key:
        while (parent := self._parents.setdefault(key, key)) != key:
            # Skip a step for the next search, so that long chains stay quick.
            self._parents[key] = self._parents[parent]
            key = parent
        return key

    def join(self, one: Key, other: Key) -> None:
        self._parents[self.find(one)] = self.find(other)

    def add(self, key: Key, predecessor_source_id: str | None) -> None:
        if predecessor_source_id is not None:
            self.join(key, (key[0], predecessor_source_id))


def _stored_versions(
    conn: Connection, owner_id: UUID, changes: Iterable[Change]
) -> dict[Key, Row[Any]]:
    """Load every version in the accounts that the changes are about."""
    accounts = {_key(change)[0] for change in changes}
    accounts |= {c.old_account_id for c in changes if isinstance(c, Move)}
    found = conn.execute(
        select(
            TransactionRow.id,
            TransactionRow.account_id,
            TransactionRow.source_id,
            TransactionRow.predecessor_source_id,
            TransactionRow.removed_at,
            TransactionRow.current,
        ).where(
            TransactionRow.owner_id == owner_id,
            TransactionRow.account_id.in_(accounts),
        )
    )
    return {(row.account_id, row.source_id): row for row in found}


def _apply_together(
    conn: Connection,
    owner_id: UUID,
    stored: Mapping[Key, Row[Any]],
    changes: Iterable[Change],
) -> None:
    """Write the final state of whole charges, none of whose answers can move."""
    records: dict[Key, Record] = {}
    predecessors = {key: row.predecessor_source_id for key, row in stored.items()}
    listed = {key for key, row in stored.items() if row.removed_at is None}
    withdrawn: set[Key] = set()
    for change in changes:
        key = _key(change)
        if isinstance(change, Record):
            # A later edit may leave the predecessor out. Keep the known one.
            older = change.predecessor_source_id or predecessors.get(key)
            predecessors[key] = older
            number = max(change.link_number, records.get(key, change).link_number)
            records[key] = replace(
                change, predecessor_source_id=older, link_number=number
            )
            listed.add(key)
            withdrawn.discard(key)
            continue
        if isinstance(change, Move):
            key = (change.old_account_id, change.source_id)
        if key in listed:
            listed.remove(key)
            withdrawn.add(key)

    current = listed - _replaced(predecessors, listed)
    ids = {key: stored[key].id if key in stored else uuid4() for key in predecessors}
    for batch in batched(records.items(), BATCH, strict=False):
        new = insert(TransactionRow).values(
            [
                {
                    "owner_id": owner_id,
                    "id": ids[key],
                    "removed_at": None,
                    "current": key in current,
                    **vars(record),
                }
                for key, record in batch
            ]
        )
        facts = (
            "currency",
            "amount",
            "posted_on",
            "pending",
            "merchant",
            "provider_category",
            "predecessor_source_id",
            "removed_at",
            "current",
        )
        conn.execute(
            new.on_conflict_do_update(
                constraint="transaction_source",
                set_={
                    **{name: new.excluded[name] for name in facts},
                    "link_number": sa.func.greatest(
                        TransactionRow.link_number, new.excluded.link_number
                    ),
                },
            )
        )
    _update(
        conn,
        owner_id,
        [ids[key] for key in withdrawn],
        {"removed_at": sa.func.now(), "current": False},
    )
    settled = [
        (row.id, key in current)
        for key, row in stored.items()
        if key not in records
        and key not in withdrawn
        and row.current != (key in current)
    ]
    for is_current in (False, True):
        changed = [row_id for row_id, value in settled if value is is_current]
        _update(conn, owner_id, changed, {"current": is_current})


def _update(
    conn: Connection, owner_id: UUID, ids: Iterable[UUID], values: dict[str, Any]
) -> None:
    for batch in batched(ids, BATCH, strict=False):
        conn.execute(
            sa.update(TransactionRow)
            .where(TransactionRow.owner_id == owner_id, TransactionRow.id.in_(batch))
            .values(**values)
        )


def _replaced(
    predecessors: Mapping[Key, str | None], listed: Iterable[Key]
) -> set[Key]:
    """Find the versions that a listed one replaces, directly or through others."""
    replaced: set[Key] = set()
    for account_id, source_id in listed:
        older = predecessors[account_id, source_id]
        while older is not None:
            key = (account_id, older)
            if key not in predecessors or key in replaced:
                break
            replaced.add(key)
            older = predecessors[key]
    return replaced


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
            # Any fixed order will do. It decides whose answers win if several have one.
            .order_by(TransactionRow.source_id)
        ).all()
        wider = linked | {row.source_id for row in found}
        wider |= {r.predecessor_source_id for r in found if r.predecessor_source_id}
        if wider == linked:
            break
        linked = wider

    replaced = _replaced(
        {(account_id, row.source_id): row.predecessor_source_id for row in found},
        [(account_id, row.source_id) for row in found if row.removed_at is None],
    )

    current: list[UUID] = []
    hidden: list[UUID] = []
    for row in found:
        is_replaced = (account_id, row.source_id) in replaced
        is_current = row.removed_at is None and not is_replaced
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
