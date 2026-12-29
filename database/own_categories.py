"""Keep the categories that an owner adds to the built-in ones. See ADR 0039."""

from collections import Counter
from dataclasses import dataclass
from uuid import UUID, uuid4

import sqlalchemy as sa
from financial_core.activity import Activity
from financial_core.own_categories import (
    STAND_INS,
    CountsAs,
    OwnCategory,
    is_built_in,
)
from sqlalchemy import Connection, select

from database.activity import record_activity
from database.category_rules import RuleConflict, own_categories_in_use
from database.ledger import load_rules, lock_ledger
from database.models import OwnCategory as OwnRow
from database.models import key_from
from database.watches import unwatch_category

EFFECTS = {stand_in.value: effect for effect, stand_in in STAND_INS.items()}


@dataclass(frozen=True)
class CategoryUse:
    category: OwnCategory
    # How many current transactions are in it.
    transactions: int
    # How many of the owner's rules set it.
    rules: int


class NameTaken(ValueError):
    """Another category has this name, or the app uses it itself."""


def own_categories(conn: Connection, owner_id: UUID) -> list[OwnCategory]:
    """Every category that the owner added, in alphabetical order."""
    query = select(OwnRow).where(OwnRow.owner_id == owner_id).order_by(OwnRow.name_key)
    return [
        OwnCategory(row.id, row.name, EFFECTS[row.counts_as])
        for row in conn.execute(query)
    ]


def categories_in_use(conn: Connection, owner_id: UUID) -> list[CategoryUse]:
    found = own_categories(conn, owner_id)
    if not found:
        return []
    transactions = own_categories_in_use(conn, owner_id)
    rules = Counter(rule.own_category for rule in load_rules(conn, owner_id))
    return [CategoryUse(c, transactions[c.id], rules[c.id]) for c in found]


def add_category(
    conn: Connection, owner_id: UUID, name: str, counts_as: CountsAs
) -> OwnCategory:
    # Requests that overlap wait here, so that two cannot take the same name.
    lock_ledger(conn, owner_id)
    _check_name(conn, owner_id, name)
    added = OwnCategory(uuid4(), name, counts_as)
    conn.execute(
        sa.insert(OwnRow).values(
            owner_id=owner_id, id=added.id, name=name, counts_as=STAND_INS[counts_as]
        )
    )
    record_activity(conn, owner_id, Activity.OWN_CATEGORY_ADDED, added.id)
    return added


def change_category(
    conn: Connection,
    owner_id: UUID,
    category_id: UUID,
    name: str,
    counts_as: CountsAs,
    agreed: int | None,
) -> CategoryUse | None:
    """Rename it, or change how it counts. None if the owner has none with this ID.

    To change how it counts, `agreed` has to be how many transactions are in it.
    """
    lock_ledger(conn, owner_id)
    found = _in_use(conn, owner_id, category_id)
    if found is None:
        return None
    _check_name(conn, owner_id, name, except_id=category_id)
    if found.category.counts_as != counts_as and found.transactions != agreed:
        raise RuleConflict
    if found.category != (changed := OwnCategory(category_id, name, counts_as)):
        # The database repeats what it counts as in the choices and rules that use it.
        conn.execute(
            sa.update(OwnRow)
            .where(OwnRow.owner_id == owner_id, OwnRow.id == category_id)
            .values(name=name, counts_as=STAND_INS[counts_as])
        )
        if counts_as != CountsAs.SPENDING:
            unwatch_category(conn, owner_id, category_id)
        record_activity(conn, owner_id, Activity.OWN_CATEGORY_CHANGED, category_id)
    return CategoryUse(changed, found.transactions, found.rules)


def remove_category(
    conn: Connection, owner_id: UUID, category_id: UUID, agreed: int
) -> None:
    """Remove it with its choices and rules. One that is gone is fine.

    `agreed` has to be how many transactions are in it.
    """
    lock_ledger(conn, owner_id)
    found = _in_use(conn, owner_id, category_id)
    if found is None:
        return
    if found.transactions != agreed:
        raise RuleConflict
    # The database removes what refers to it.
    conn.execute(
        sa.delete(OwnRow).where(OwnRow.owner_id == owner_id, OwnRow.id == category_id)
    )
    record_activity(conn, owner_id, Activity.OWN_CATEGORY_REMOVED, category_id)


def _in_use(conn: Connection, owner_id: UUID, category_id: UUID) -> CategoryUse | None:
    uses = categories_in_use(conn, owner_id)
    return next((use for use in uses if use.category.id == category_id), None)


def _check_name(
    conn: Connection, owner_id: UUID, name: str, except_id: UUID | None = None
) -> None:
    key = conn.scalar(select(key_from(name))) or ""
    same = select(OwnRow.id).where(
        OwnRow.owner_id == owner_id,
        OwnRow.name_key == key,
        OwnRow.id.is_distinct_from(except_id),
    )
    if is_built_in(key) or conn.scalar(same):
        raise NameTaken("You already have a category with this name")
