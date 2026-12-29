"""Record source transactions and load the ledger. See ADRs 0007, 0009, 0019, 0039.

Our own labels are worked out here too, and never stored. See ADR 0040.
"""

from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from itertools import batched
from typing import Any
from uuid import UUID, uuid4

import sqlalchemy as sa
from financial_core.accounts import Money
from financial_core.activity import Activity
from financial_core.automatic_labels import automatic_category
from financial_core.cash_flow import TransferDecision, TransferPair
from financial_core.category_rules import CategoryRule, RuleBook, card_keyword
from financial_core.ledger import Category, Transaction
from sqlalchemy import Connection, Row, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import aliased

from database.activity import record_activity
from database.models import (
    BillPayment,
    CategoryOverride,
    LeftOutTransaction,
    NotPayday,
    NotRecurring,
    OwnCategory,
    PaydayDeposit,
    PossibleCopy,
    TransactionRow,
    TransferLink,
)
from database.models import CategoryRule as RuleRow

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
    # Stored for later. See ADR 0028.
    authorized_on: date | None = None
    merchant_source_id: str | None = None
    category_detail: str | None = None
    category_confidence: str | None = None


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
        charges,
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
            TransactionRow.known_since,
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
    charges: _Charges,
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
    # Every version of a charge has the time of the first one.
    now = conn.scalars(select(sa.func.clock_timestamp())).one()
    known: dict[Key, datetime] = {}
    for key, row in stored.items():
        charge = charges.find(key)
        known[charge] = min(row.known_since, known.get(charge, now))
    for batch in batched(records.items(), BATCH, strict=False):
        new = insert(TransactionRow).values(
            [
                {
                    "owner_id": owner_id,
                    "id": ids[key],
                    "removed_at": None,
                    "current": key in current,
                    "known_since": known.get(charges.find(key), now),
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
            "authorized_on",
            "merchant_source_id",
            "category_detail",
            "category_confidence",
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
    later = [
        (row.id, since)
        for key, row in stored.items()
        if row.known_since != (since := known[charges.find(key)])
    ]
    set_known_since(conn, owner_id, later)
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


def set_known_since(
    conn: Connection, owner_id: UUID, changed: Iterable[tuple[UUID, datetime]]
) -> None:
    """Say since when we have these rows. Hold the ledger lock."""
    for pairs in batched(changed, BATCH, strict=False):
        first = sa.values(
            sa.column("id", sa.Uuid),
            sa.column("since", sa.DateTime(timezone=True)),
            name="first",
        ).data(pairs)
        conn.execute(
            sa.update(TransactionRow)
            .where(TransactionRow.owner_id == owner_id, TransactionRow.id == first.c.id)
            .values(known_since=first.c.since)
        )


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
    authorized_on: date | None = None,
    merchant_source_id: str | None = None,
    category_detail: str | None = None,
    category_confidence: str | None = None,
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
        "authorized_on": authorized_on,
        "merchant_source_id": merchant_source_id,
        "category_detail": category_detail,
        "category_confidence": category_confidence,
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
    _share_known_since(conn, owner_id, [old_id, new_id])
    _move_answers(conn, owner_id, old_id, new_id)
    remove_transaction(conn, owner_id, *old)
    _settle(conn, owner_id, *new)


def split_transactions(
    conn: Connection,
    owner_id: UUID,
    old_account_id: UUID,
    new_account_id: UUID,
    link_number: int,
    since: datetime,
) -> None:
    """Give a new account the rows that came under this link or a later one.

    What was hidden in the old account since then counts there again, unless its source
    lists it in another account now. A pending row is hidden or stays so, because its
    source reports nothing more under the old link. Where both now hold an equal row,
    the owner's answer returns to the one in the old account.
    """
    lock_ledger(conn, owner_id)
    elsewhere = aliased(TransactionRow)
    synced = (
        TransactionRow.owner_id == owner_id,
        TransactionRow.account_id == old_account_id,
        TransactionRow.import_id.is_(None),
    )
    conn.execute(
        sa.update(TransactionRow)
        .where(*synced, TransactionRow.link_number >= link_number)
        .values(account_id=new_account_id, link_number=0)
    )
    conn.execute(
        sa.update(TransactionRow)
        .where(*synced, TransactionRow.removed_at.is_(None), TransactionRow.pending)
        .values(removed_at=sa.func.now(), current=False)
    )
    conn.execute(
        sa.update(TransactionRow)
        .where(
            *synced,
            TransactionRow.removed_at >= since,
            ~TransactionRow.pending,
            ~sa.exists().where(
                elsewhere.owner_id == TransactionRow.owner_id,
                elsewhere.source_id == TransactionRow.source_id,
                elsewhere.import_id.is_(None),
                elsewhere.removed_at.is_(None),
            ),
        )
        .values(removed_at=None)
    )
    _settle_waiting(conn, owner_id, old_account_id)
    answered = answered_transactions(conn, owner_id)
    moved: dict[tuple[Any, ...], list[UUID]] = {}
    # The source may have withdrawn the row that the answer had gone to.
    for current in (True, False):
        for row in _facts(conn, owner_id, new_account_id, current):
            if row.id in answered:
                moved.setdefault(tuple(row)[1:], []).append(row.id)
    for row in _facts(conn, owner_id, old_account_id, True) if moved else ():
        if row.id not in answered and (equal := moved.get(tuple(row)[1:])):
            _move_answers(conn, owner_id, equal.pop(0), row.id)


def combine_transactions(
    conn: Connection,
    owner_id: UUID,
    old_account_id: UUID,
    new_account_id: UUID,
    link_number: int,
) -> None:
    """Move every row into another account, under this link, and leave none behind."""
    lock_ledger(conn, owner_id)
    of_owner = TransactionRow.owner_id == owner_id
    held = select(TransactionRow.source_id).where(
        of_owner, TransactionRow.account_id == new_account_id
    )
    old = (of_owner, TransactionRow.account_id == old_account_id)
    shared = conn.execute(
        select(TransactionRow.__table__).where(*old, TransactionRow.source_id.in_(held))
    ).all()
    conn.execute(
        sa.update(TransactionRow)
        .where(*old, TransactionRow.source_id.not_in(held))
        .values(account_id=new_account_id, link_number=link_number)
    )
    conn.execute(
        # Also if both were withdrawn, because the days still count as covered.
        sa.update(TransactionRow)
        .where(
            of_owner,
            TransactionRow.account_id == new_account_id,
            TransactionRow.source_id.in_([row.source_id for row in shared]),
        )
        .values(link_number=link_number)
    )
    changes: list[Change] = []
    for row in shared:
        if row.removed_at is None:
            changes.append(
                Record(
                    account_id=new_account_id,
                    source_id=row.source_id,
                    currency=row.currency,
                    amount=row.amount,
                    posted_on=row.posted_on,
                    pending=row.pending,
                    merchant=row.merchant,
                    provider_category=_category(row.provider_category),
                    predecessor_source_id=row.predecessor_source_id,
                    link_number=link_number,
                    authorized_on=row.authorized_on,
                    merchant_source_id=row.merchant_source_id,
                    category_detail=row.category_detail,
                    category_confidence=row.category_confidence,
                )
            )
        changes.append(Move(row.source_id, old_account_id, new_account_id))
    apply_changes(conn, owner_id, changes)
    if shared:
        conn.execute(sa.delete(TransactionRow).where(*old))
    _settle_waiting(conn, owner_id, new_account_id)


def _settle_waiting(conn: Connection, owner_id: UUID, account_id: UUID) -> None:
    """Settle what the rows that came to an account change in it.

    A row that its source still lists may count now. One that was here can have been
    replaced by one that came, which then takes over its answers.
    """
    row, newer = TransactionRow, aliased(TransactionRow)
    waiting = (
        row.owner_id == owner_id,
        row.account_id == account_id,
        row.removed_at.is_(None),
        ~row.current,
    )
    linked = sa.exists().where(
        newer.owner_id == row.owner_id,
        newer.account_id == row.account_id,
        newer.predecessor_source_id == row.source_id,
    )
    # Most rows replace nothing and are not replaced.
    conn.execute(
        sa.update(row)
        .where(*waiting, row.predecessor_source_id.is_(None), ~linked)
        .values(current=True)
    )
    answered = answered_transactions(conn, owner_id)
    replaced = select(row.source_id).where(
        row.owner_id == owner_id,
        row.account_id == account_id,
        sa.or_(row.current, row.id.in_(answered)),
        linked.where(newer.removed_at.is_(None)),
    )
    unsettled = select(row.source_id).where(*waiting).union(replaced)
    for source_id in conn.scalars(unsettled).all():
        _settle(conn, owner_id, account_id, source_id)


def _facts(
    conn: Connection, owner_id: UUID, account_id: UUID, current: bool
) -> Sequence[Row[Any]]:
    """The ID of each row that is current, or is not, and what an equal one has too."""
    return conn.execute(
        select(
            TransactionRow.id,
            TransactionRow.posted_on,
            TransactionRow.pending,
            TransactionRow.amount,
            TransactionRow.merchant,
        )
        .where(
            TransactionRow.owner_id == owner_id,
            TransactionRow.account_id == account_id,
            TransactionRow.current == current,
        )
        .order_by(TransactionRow.id)
    ).all()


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
    if len(found) > 1:
        _share_known_since(conn, owner_id, [row.id for row in found])
    # With no current version the answers stay put until one appears.
    if current:
        for old_id in hidden:
            _move_answers(conn, owner_id, old_id, current[0])


def _share_known_since(
    conn: Connection, owner_id: UUID, row_ids: Collection[UUID]
) -> None:
    """Give every version of a charge the time of the first one."""
    versions = (TransactionRow.owner_id == owner_id, TransactionRow.id.in_(row_ids))
    first = select(sa.func.min(TransactionRow.known_since)).where(*versions)
    conn.execute(
        sa.update(TransactionRow)
        .where(*versions, TransactionRow.known_since > first.scalar_subquery())
        .values(known_since=first.scalar_subquery())
    )


class UnknownCategory(ValueError):
    """The owner has no category of their own with this ID."""


def stored_category(
    conn: Connection, owner_id: UUID, category: Category | UUID
) -> dict[str, Any]:
    """What a choice or a rule stores for a category. To store it, hold the ledger lock.

    For one of the owner's own, that is also what it counts as.
    """
    if category == Category.UNLINKED_CARDS:
        # Whether a payment counts depends on the ledger. See database.unlinked_cards.
        raise UnknownCategory("Only the answer about a card gives this category")
    if isinstance(category, Category):
        return {"category": category, "own_category_id": None}
    counts_as = conn.scalar(
        select(OwnCategory.counts_as).where(
            OwnCategory.owner_id == owner_id, OwnCategory.id == category
        )
    )
    if counts_as is None:
        raise UnknownCategory("This category does not exist")
    return {"category": Category(counts_as), "own_category_id": category}


def set_category(
    conn: Connection,
    owner_id: UUID,
    transaction_id: UUID,
    category: Category | UUID | None,
) -> bool:
    """Override a category, or clear it with None. False if the row is not current."""
    lock_ledger(conn, owner_id)
    if not _current(conn, owner_id, transaction_id):
        return False
    if category is None:
        action = Activity.CATEGORY_REMOVED
        changed = conn.scalar(
            sa.delete(CategoryOverride)
            .where(
                CategoryOverride.owner_id == owner_id,
                CategoryOverride.transaction_id == transaction_id,
            )
            .returning(CategoryOverride.transaction_id)
        )
    else:
        action = Activity.CATEGORY_CHOSEN
        chosen = stored_category(conn, owner_id, category)
        changed = conn.scalar(
            insert(CategoryOverride)
            .values(owner_id=owner_id, transaction_id=transaction_id, **chosen)
            .on_conflict_do_update(
                index_elements=["owner_id", "transaction_id"],
                set_=chosen,
                where=sa.or_(
                    *(
                        getattr(CategoryOverride, name).is_distinct_from(value)
                        for name, value in chosen.items()
                    )
                ),
            )
            .returning(CategoryOverride.transaction_id)
        )
    if changed is not None:
        record_activity(conn, owner_id, action, transaction_id)
    return True


def set_left_out(
    conn: Connection, owner_id: UUID, transaction_id: UUID, left_out: bool
) -> bool:
    """Leave a row out of the totals, or bring it back. False if it is not current."""
    lock_ledger(conn, owner_id)
    if not _current(conn, owner_id, transaction_id):
        return False
    if left_out:
        action = Activity.TRANSACTION_LEFT_OUT
        changed = conn.scalar(
            insert(LeftOutTransaction)
            .values(owner_id=owner_id, transaction_id=transaction_id)
            .on_conflict_do_nothing()
            .returning(LeftOutTransaction.transaction_id)
        )
    else:
        action = Activity.TRANSACTION_BROUGHT_BACK
        changed = conn.scalar(
            sa.delete(LeftOutTransaction)
            .where(
                LeftOutTransaction.owner_id == owner_id,
                LeftOutTransaction.transaction_id == transaction_id,
            )
            .returning(LeftOutTransaction.transaction_id)
        )
    if changed is not None:
        record_activity(conn, owner_id, action, transaction_id)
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
        action = Activity.TRANSFER_ANSWER_REMOVED
        changed = conn.scalar(
            sa.delete(TransferLink)
            .where(
                TransferLink.owner_id == owner_id,
                TransferLink.outflow_id == pair.outflow_id,
                TransferLink.inflow_id == pair.inflow_id,
            )
            .returning(TransferLink.outflow_id)
        )
    else:
        action = Activity.TRANSFER_ANSWERED
        changed = conn.scalar(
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
                where=TransferLink.accepted != accepted,
            )
            .returning(TransferLink.outflow_id)
        )
    if changed is not None:
        record_activity(conn, owner_id, action, pair.outflow_id)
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


def _taken_over(owner_id: UUID) -> sa.Subquery:
    """Each typed-in account that a bank's continues, with the bank's first posted day.

    What the owner uploaded for that day and later ones is in the bank's history too.
    The account with the ID of the question is the bank's. See ADR 0034.
    """
    row = aliased(TransactionRow)
    return (
        select(
            PossibleCopy.same_as.label("account_id"),
            sa.func.min(row.posted_on).label("since"),
        )
        .join(
            row,
            sa.and_(
                row.owner_id == PossibleCopy.owner_id, row.account_id == PossibleCopy.id
            ),
        )
        .where(
            PossibleCopy.owner_id == owner_id,
            PossibleCopy.same_as.is_not(None),
            row.current,
            ~row.pending,
        )
        .group_by(PossibleCopy.same_as)
        .subquery("taken_over")
    )


def counts(owner_id: UUID) -> sa.ColumnElement[bool]:
    """Whether a transaction is current, and not one that a bank has taken over."""
    taken = _taken_over(owner_id)
    return sa.and_(
        TransactionRow.current,
        ~sa.exists().where(
            taken.c.account_id == TransactionRow.account_id,
            taken.c.since <= TransactionRow.posted_on,
        ),
    )


def _current(conn: Connection, owner_id: UUID, *transaction_ids: UUID) -> bool:
    found = conn.scalars(
        select(TransactionRow.id).where(
            TransactionRow.owner_id == owner_id,
            TransactionRow.id.in_(transaction_ids),
            counts(owner_id),
        )
    )
    return set(found) == set(transaction_ids)


def answered_transactions(conn: Connection, owner_id: UUID) -> set[UUID]:
    """Every row that holds an answer of the owner, also a hidden one."""
    held = (
        (CategoryOverride.owner_id, CategoryOverride.transaction_id),
        (LeftOutTransaction.owner_id, LeftOutTransaction.transaction_id),
        (NotRecurring.owner_id, NotRecurring.transaction_id),
        (BillPayment.owner_id, BillPayment.transaction_id),
        (PaydayDeposit.owner_id, PaydayDeposit.transaction_id),
        (NotPayday.owner_id, NotPayday.transaction_id),
        (TransferLink.owner_id, TransferLink.outflow_id),
        (TransferLink.owner_id, TransferLink.inflow_id),
    )
    rows = (select(row_id).where(owner == owner_id) for owner, row_id in held)
    return set(conn.scalars(sa.union(*rows)))


def _move_answers(conn: Connection, owner_id: UUID, old_id: UUID, new_id: UUID) -> None:
    """Move answers between versions of a row. One the target already has wins."""
    chosen = conn.execute(
        sa.delete(CategoryOverride)
        .where(
            CategoryOverride.owner_id == owner_id,
            CategoryOverride.transaction_id == old_id,
        )
        .returning(CategoryOverride.category, CategoryOverride.own_category_id)
    ).one_or_none()
    if chosen is not None:
        conn.execute(
            insert(CategoryOverride)
            .values(owner_id=owner_id, transaction_id=new_id, **chosen._mapping)
            .on_conflict_do_nothing()
        )
    for table in (LeftOutTransaction, NotRecurring, NotPayday):
        held = conn.scalar(
            sa.delete(table)
            .where(table.owner_id == owner_id, table.transaction_id == old_id)
            .returning(table.transaction_id)
        )
        if held is not None:
            conn.execute(
                insert(table)
                .values(owner_id=owner_id, transaction_id=new_id)
                .on_conflict_do_nothing()
            )
    bills = conn.execute(
        sa.delete(BillPayment)
        .where(BillPayment.owner_id == owner_id, BillPayment.transaction_id == old_id)
        .returning(BillPayment.schedule_id, BillPayment.belongs)
    ).all()
    for bill in bills:
        conn.execute(
            insert(BillPayment)
            .values(owner_id=owner_id, transaction_id=new_id, **bill._mapping)
            .on_conflict_do_nothing()
        )
    deposits = conn.execute(
        sa.delete(PaydayDeposit)
        .where(
            PaydayDeposit.owner_id == owner_id,
            PaydayDeposit.transaction_id == old_id,
        )
        .returning(PaydayDeposit.payday_id, PaydayDeposit.belongs)
    ).all()
    for deposit in deposits:
        conn.execute(
            insert(PaydayDeposit)
            .values(owner_id=owner_id, transaction_id=new_id, **deposit._mapping)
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


def load_rules(conn: Connection, owner_id: UUID) -> list[CategoryRule]:
    query = select(RuleRow).where(RuleRow.owner_id == owner_id)
    return [
        CategoryRule(
            id=row.id,
            written=row.keyword or row.merchant,
            key=row.keyword_key or row.merchant_key,
            whole=row.keyword_key is None,
            category=Category(row.category),
            only_after=row.only_after,
            own_category=row.own_category_id,
        )
        for row in conn.execute(query)
    ]


def load_ledger(
    conn: Connection, owner_id: UUID, *, demo: bool = False
) -> tuple[list[Transaction], list[TransferDecision]]:
    """Load every row that counts and transfer answer, as cash_flow expects them.

    The demo has no left-out rows, category rules, own categories, labels or banks. Its
    database can be older than their tables, and its login has no access to them.
    """
    # Each row is asked on its own, so a rule that changes in between does no harm.
    rules = RuleBook([] if demo else load_rules(conn, owner_id))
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
    if not demo:
        taken = _taken_over(owner_id)
        query = (
            query.add_columns(
                LeftOutTransaction.transaction_id.is_not(None).label("left_out"),
                TransactionRow.merchant_key,
                TransactionRow.known_since,
                TransactionRow.category_detail,
                TransactionRow.category_confidence,
                CategoryOverride.own_category_id,
                taken.c.since,
            )
            .outerjoin(taken, taken.c.account_id == TransactionRow.account_id)
            .outerjoin(
                LeftOutTransaction,
                sa.and_(
                    LeftOutTransaction.owner_id == TransactionRow.owner_id,
                    LeftOutTransaction.transaction_id == TransactionRow.id,
                ),
            )
        )
    found = conn.execute(query)
    # A row repeats once for each answer about it as the outflow.
    transactions: dict[UUID, Transaction] = {}
    decisions: list[TransferDecision] = []
    replaced: set[UUID] = set()
    for row in found:
        # What the owner uploaded gives way to the bank's history.
        if not demo and row.since is not None and row.posted_on >= row.since:
            replaced.add(row.id)
        elif row.current and row.id not in transactions:
            original = _category(row.provider_category)
            rule = (
                None
                if demo
                else rules.rule_for(row.merchant_key, row.known_since, original)
            )
            card = (
                card_keyword(row.merchant_key) or None
                if not demo and original == Category.CARD_PAYMENT and row.merchant_key
                else None
            )
            transactions[row.id] = Transaction(
                owner_id=row.owner_id,
                id=row.id,
                account_id=row.account_id,
                amount=Money(row.amount, row.currency),
                posted_on=row.posted_on,
                pending=row.pending,
                merchant=row.merchant,
                provider_category=original,
                user_category=_category(row.user_category),
                left_out=not demo and row.left_out,
                rule_category=rule.category if rule else None,
                rule_keyword=rule.keyword if rule else None,
                automatic_category=None if demo else label_for(row),
                user_own_category=None if demo else row.own_category_id,
                rule_own_category=rule.own_category if rule else None,
                card=card,
                card_counts=card in rules.counted_cards,
                category_detail=None if demo else row.category_detail,
            )
        if row.inflow_id is not None:
            pair = TransferPair(row.id, row.inflow_id)
            decisions.append(TransferDecision(pair, row.accepted))
    # An answer about a replaced row waits with it, and is no gap.
    return list(transactions.values()), [
        decision
        for decision in decisions
        if replaced.isdisjoint((decision.pair.outflow_id, decision.pair.inflow_id))
    ]


def label_for(row: Row[Any]) -> Category | None:
    """Our own label for a stored row that its source did not name."""
    if row.provider_category is not None:
        return None
    return automatic_category(
        row.merchant, row.amount, row.category_detail, row.category_confidence
    )


def _category(value: str | None) -> Category | None:
    return None if value is None else Category(value)
