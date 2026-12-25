"""Remember which category an owner always wants for a merchant. See ADR 0030.

A rule changes nothing that is stored. The ledger looks it up whenever it is read, so
removing the rule restores what was there before.
"""

from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

import sqlalchemy as sa
from financial_core.activity import Activity
from financial_core.ledger import SPENDING, Category
from sqlalchemy import Connection, select

from database.activity import record_activity
from database.ledger import lock_ledger, rule_applies, rule_may_change
from database.models import CategoryOverride, CategoryRule, TransactionRow


@dataclass(frozen=True)
class Rule:
    id: UUID
    merchant: str
    category: Category
    # How many current transactions have their category from it.
    transactions: int


@dataclass(frozen=True)
class RuleChange:
    """What a rule for one transaction's merchant would do."""

    merchant: str
    # The merchant's rule now, if it has one.
    rule_id: UUID | None
    rule_category: Category | None
    # How many current transactions would get another category than they have.
    transactions: int


class RuleConflict(Exception):
    """More or other transactions would change than the owner agreed to."""


# The ones that the owner did not give a category of their own.
_OPEN = ~sa.exists().where(
    CategoryOverride.owner_id == TransactionRow.owner_id,
    CategoryOverride.transaction_id == TransactionRow.id,
)


def load_rules(
    conn: Connection, owner_id: UUID, rule_id: UUID | None = None
) -> list[Rule]:
    query = (
        select(
            CategoryRule.id,
            CategoryRule.merchant,
            CategoryRule.category,
            sa.func.count(TransactionRow.id).label("transactions"),
        )
        .outerjoin(
            TransactionRow, sa.and_(rule_applies(), TransactionRow.current, _OPEN)
        )
        .where(CategoryRule.owner_id == owner_id)
        .group_by(CategoryRule.owner_id, CategoryRule.id)
        .order_by(CategoryRule.merchant_key)
    )
    if rule_id is not None:
        query = query.where(CategoryRule.id == rule_id)
    return [
        Rule(row.id, row.merchant, Category(row.category), row.transactions)
        for row in conn.execute(query)
    ]


def preview_rule(
    conn: Connection, owner_id: UUID, transaction_id: UUID, category: Category
) -> RuleChange | None:
    """Count what would change. None if the row is not current or names no merchant."""
    chosen = conn.execute(
        select(
            TransactionRow.merchant,
            TransactionRow.merchant_key,
            CategoryRule.id,
            CategoryRule.category,
        )
        .outerjoin(
            CategoryRule,
            sa.and_(
                CategoryRule.owner_id == TransactionRow.owner_id,
                CategoryRule.merchant_key == TransactionRow.merchant_key,
            ),
        )
        .where(
            TransactionRow.owner_id == owner_id,
            TransactionRow.id == transaction_id,
            TransactionRow.current,
            TransactionRow.merchant_key.is_not(None),
        )
    ).one_or_none()
    if chosen is None:
        return None
    now = sa.func.coalesce(CategoryRule.category, TransactionRow.provider_category)
    changed = conn.scalar(
        select(sa.func.count())
        .select_from(TransactionRow)
        .outerjoin(CategoryRule, rule_applies())
        .where(
            TransactionRow.owner_id == owner_id,
            TransactionRow.merchant_key == chosen.merchant_key,
            TransactionRow.current,
            rule_may_change(),
            _OPEN,
            now.is_distinct_from(category.value),
        )
    )
    return RuleChange(
        merchant=chosen.merchant,
        rule_id=chosen.id,
        rule_category=Category(chosen.category) if chosen.category else None,
        transactions=changed or 0,
    )


def save_rule(
    conn: Connection,
    owner_id: UUID,
    transaction_id: UUID,
    category: Category,
    agreed: int | None,
) -> Rule | None:
    """Always use a category for a transaction's merchant. None as in preview_rule.

    `agreed` is how many existing transactions the owner agreed to change. With None,
    they all stay as they are, and the rule is only for new ones.
    """
    if category not in SPENDING:
        raise ValueError("Expected a spending category")
    lock_ledger(conn, owner_id)
    change = preview_rule(conn, owner_id, transaction_id, category)
    if change is None:
        return None
    if agreed is None:
        if change.rule_category not in (None, category):
            # The transactions of the older rule cannot stay as they are without it.
            raise RuleConflict
    elif change.transactions not in (0, agreed):
        raise RuleConflict

    rule_id = change.rule_id or uuid4()
    if change.rule_id is None:
        conn.execute(
            sa.insert(CategoryRule).values(
                owner_id=owner_id,
                id=rule_id,
                merchant=change.merchant,
                category=category,
                # The lock came first, so this is later than every row it counted.
                only_after=sa.func.clock_timestamp() if agreed is None else None,
            )
        )
        record_activity(conn, owner_id, Activity.CATEGORY_RULE_SET, rule_id)
    elif agreed is not None:
        _update(conn, owner_id, rule_id, category=category, only_after=None)
    [saved] = load_rules(conn, owner_id, rule_id)
    return saved


def change_rule(
    conn: Connection, owner_id: UUID, rule_id: UUID, category: Category, agreed: int
) -> Rule | None:
    """Set another category, for the transactions that have theirs from this rule."""
    if category not in SPENDING:
        raise ValueError("Expected a spending category")
    lock_ledger(conn, owner_id)
    found = load_rules(conn, owner_id, rule_id)
    if not found:
        return None
    if found[0].category != category:
        if found[0].transactions != agreed:
            raise RuleConflict
        _update(conn, owner_id, rule_id, category=category)
    [saved] = load_rules(conn, owner_id, rule_id)
    return saved


def remove_rule(conn: Connection, owner_id: UUID, rule_id: UUID, agreed: int) -> None:
    """Forget a rule, for as many transactions as agreed. One that is gone is fine."""
    lock_ledger(conn, owner_id)
    found = load_rules(conn, owner_id, rule_id)
    if found and found[0].transactions != agreed:
        raise RuleConflict
    removed = conn.execute(
        sa.delete(CategoryRule).where(
            CategoryRule.owner_id == owner_id, CategoryRule.id == rule_id
        )
    )
    if removed.rowcount:
        record_activity(conn, owner_id, Activity.CATEGORY_RULE_REMOVED, rule_id)


def _update(conn: Connection, owner_id: UUID, rule_id: UUID, **values: Any) -> None:
    new = [getattr(CategoryRule, k).is_distinct_from(v) for k, v in values.items()]
    changed = conn.execute(
        sa.update(CategoryRule)
        .where(
            CategoryRule.owner_id == owner_id, CategoryRule.id == rule_id, sa.or_(*new)
        )
        .values(**values)
    )
    # Repeating a save changes nothing.
    if changed.rowcount:
        record_activity(conn, owner_id, Activity.CATEGORY_RULE_SET, rule_id)
