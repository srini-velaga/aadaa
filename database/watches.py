"""Keep what an owner watches. See ADR 0059."""

from collections import defaultdict
from collections.abc import Iterable
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import sqlalchemy as sa
from financial_core.activity import Activity
from financial_core.breakdown import vendor_key
from financial_core.ledger import Category
from financial_core.own_categories import STAND_INS, CountsAs
from financial_core.watches import WATCHABLE, Watch
from sqlalchemy import Connection, select

from database.activity import record_activity
from database.ledger import UnknownCategory, lock_ledger
from database.models import OwnCategory, WatchMember, WatchRow


def load_watches(conn: Connection, owner_id: UUID) -> list[Watch]:
    """Every watch in alphabetical order. One can have no members left."""
    members = defaultdict(list)
    query = select(WatchMember).where(WatchMember.owner_id == owner_id)
    for row in conn.execute(query):
        members[row.watch_id].append(row)
    found = conn.execute(select(WatchRow).where(WatchRow.owner_id == owner_id))
    return sorted(
        (
            Watch(
                row.id,
                row.name,
                row.target,
                tuple(sorted(m.merchant for m in members[row.id] if m.merchant)),
                tuple(
                    sorted(
                        (
                            m.own_category_id or Category(m.category)
                            for m in members[row.id]
                            if not m.merchant
                        ),
                        key=str,
                    )
                ),
            )
            for row in found
        ),
        key=lambda watch: (watch.name.casefold(), str(watch.id)),
    )


class WatchChanged(Exception):
    """It is not as the owner saw it. Nothing was saved."""


def save_watch(
    conn: Connection,
    owner_id: UUID,
    watch_id: UUID,
    name: str,
    target: Decimal | None,
    merchants: Iterable[str],
    categories: Iterable[Category | UUID],
    *,
    new: bool,
    seen: str | None = None,
) -> Watch | None:
    """Replace the watch with this ID, or add it if it is new. None if there is none.

    With the version that the owner saw, a watch that changed since stays as it is.

    Two spellings of one vendor are one member, the first of them.
    """
    # Two requests that overlap wait here, and so does removing a category.
    lock_ledger(conn, owner_id)
    before = {watch.id: watch for watch in load_watches(conn, owner_id)}
    exists = watch_id in before
    if not exists and not new:
        return None
    by_vendor: dict[str | None, str] = {}
    for merchant in merchants:
        by_vendor.setdefault(vendor_key(merchant), merchant)
    if None in by_vendor:
        raise ValueError("This merchant has no name to look for")
    chosen = sorted(set(categories), key=str)
    saved = Watch(
        watch_id,
        name,
        target,
        tuple(sorted(by_vendor.values())),
        tuple(chosen),
    )
    if saved == before.get(saved.id):
        return saved
    if exists and seen is not None and before[saved.id].version != seen:
        raise WatchChanged("This watch changed since it was read")
    _check_categories(conn, owner_id, chosen)
    values: dict[str, Any] = {"name": name, "target": target}
    if not exists:
        conn.execute(
            sa.insert(WatchRow).values(owner_id=owner_id, id=saved.id, **values)
        )
    else:
        conn.execute(
            _of(sa.update(WatchRow), WatchRow, owner_id, saved.id).values(values)
        )
        conn.execute(
            sa.delete(WatchMember).where(
                WatchMember.owner_id == owner_id, WatchMember.watch_id == saved.id
            )
        )
    conn.execute(
        sa.insert(WatchMember),
        [
            {
                "owner_id": owner_id,
                "id": uuid4(),
                "watch_id": saved.id,
                "merchant": merchant,
                "category": None if isinstance(category, UUID) else category,
                "own_category_id": category if isinstance(category, UUID) else None,
            }
            for merchant, category in (
                *((merchant, None) for merchant in saved.merchants),
                *((None, category) for category in saved.categories),
            )
        ],
    )
    action = Activity.WATCH_CHANGED if exists else Activity.WATCH_ADDED
    record_activity(conn, owner_id, action, saved.id)
    return saved


def remove_watch(conn: Connection, owner_id: UUID, watch_id: UUID) -> None:
    """Stop watching. The transactions stay as they are. One that is gone is fine."""
    lock_ledger(conn, owner_id)
    if conn.execute(_of(sa.delete(WatchRow), WatchRow, owner_id, watch_id)).rowcount:
        record_activity(conn, owner_id, Activity.WATCH_REMOVED, watch_id)


def unwatch_category(conn: Connection, owner_id: UUID, category_id: UUID) -> None:
    """Take one of the owner's own categories out of every watch."""
    conn.execute(
        sa.delete(WatchMember).where(
            WatchMember.owner_id == owner_id, WatchMember.own_category_id == category_id
        )
    )


def _of(statement: Any, table: Any, owner_id: UUID, row_id: UUID) -> Any:
    return statement.where(table.owner_id == owner_id, table.id == row_id)


def _check_categories(
    conn: Connection, owner_id: UUID, categories: Iterable[Category | UUID]
) -> None:
    own = {category for category in categories if isinstance(category, UUID)}
    if any(c not in WATCHABLE for c in categories if isinstance(c, Category)):
        raise UnknownCategory("Only categories that count as spending can be watched")
    spending = set(
        conn.scalars(
            select(OwnCategory.id).where(
                OwnCategory.owner_id == owner_id,
                OwnCategory.id.in_(own),
                OwnCategory.counts_as == STAND_INS[CountsAs.SPENDING],
            )
        )
    )
    if own - spending:
        raise UnknownCategory("This category does not exist or is not spending")
