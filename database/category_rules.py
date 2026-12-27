"""Remember which category an owner always wants for a keyword. See ADRs 0030 and 0037.

A rule changes nothing that is stored. The ledger looks it up whenever it is read, so
removing the rule restores what was there before.
"""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID, uuid4

import sqlalchemy as sa
from financial_core.accounts import Money
from financial_core.activity import Activity
from financial_core.category_rules import (
    CategoryRule,
    RuleBook,
    party,
    suggested_keyword,
)
from financial_core.ledger import SPENDING, Category
from sqlalchemy import Connection, Row, select

from database.activity import record_activity
from database.ledger import (
    counts,
    label_for,
    load_rules,
    lock_ledger,
    set_category,
    stored_category,
)
from database.models import CategoryOverride, TransactionRow, key_from
from database.models import CategoryRule as RuleRow
from database.unlinked_cards import counted_payments


@dataclass(frozen=True)
class RuleUse:
    rule: CategoryRule
    # How many current transactions have their category from it.
    transactions: int


@dataclass(frozen=True)
class Match:
    """A current transaction whose description contains the keyword."""

    id: UUID
    merchant: str
    amount: Money
    posted_on: date
    # The category to show, now and if the rule were saved for past ones too.
    before: Category | UUID | None
    after: Category | UUID | None


@dataclass(frozen=True)
class RuleChange:
    """What a rule for a keyword would do."""

    keyword: str
    # The rule that the keyword has now, if any.
    rule: CategoryRule | None
    # The newest first.
    matches: tuple[Match, ...]
    # One description for each person or merchant that the matches seem to name.
    parties: tuple[str, ...]

    @property
    def changes(self) -> int:
        return sum(match.before != match.after for match in self.matches)


class RuleConflict(Exception):
    """More or other transactions would change than the owner agreed to."""


class KeywordMissing(ValueError):
    """The transaction that the owner started from does not contain the keyword."""


def _rows(
    conn: Connection,
    owner_id: UUID,
    *conditions: sa.ColumnElement[bool],
    described: bool = True,
) -> Iterable[Row[Any]]:
    """Current transactions with the owner's choice, only those with a description."""
    if described:
        conditions += (TransactionRow.merchant_key.is_not(None),)
    return conn.execute(
        select(
            TransactionRow.id,
            TransactionRow.merchant,
            TransactionRow.merchant_key,
            TransactionRow.known_since,
            TransactionRow.provider_category,
            TransactionRow.category_detail,
            TransactionRow.category_confidence,
            TransactionRow.amount,
            TransactionRow.currency,
            TransactionRow.posted_on,
            CategoryOverride.category.label("user_category"),
            CategoryOverride.own_category_id,
        )
        .outerjoin(
            CategoryOverride,
            sa.and_(
                CategoryOverride.owner_id == TransactionRow.owner_id,
                CategoryOverride.transaction_id == TransactionRow.id,
            ),
        )
        .where(
            TransactionRow.owner_id == owner_id,
            counts(owner_id),
            *conditions,
        )
        .order_by(TransactionRow.posted_on.desc(), TransactionRow.id.desc())
    ).all()


def _contains(key: str) -> sa.ColumnElement[bool]:
    return sa.func.strpos(TransactionRow.merchant_key, key) > 0


def _rule_for(book: RuleBook, row: Row[Any]) -> CategoryRule | None:
    original = row.provider_category
    return book.rule_for(
        row.merchant_key, row.known_since, Category(original) if original else None
    )


def _category(book: RuleBook, row: Row[Any]) -> Category | UUID | None:
    """The category in effect, as Transaction.shown_category has it."""
    if row.user_category:
        own: UUID | None = row.own_category_id
        return own or Category(row.user_category)
    if rule := _rule_for(book, row):
        return rule.shown_category
    return Category(row.provider_category) if row.provider_category else label_for(row)


def rules_in_use(conn: Connection, owner_id: UUID) -> list[RuleUse]:
    """Every rule in alphabetical order."""
    rules = load_rules(conn, owner_id)
    book = RuleBook(rules)
    used = Counter(
        rule.id
        for row in (_rows(conn, owner_id) if rules else ())
        if not row.user_category and (rule := _rule_for(book, row))
    )
    if book.counted_cards:
        payments = counted_payments(conn, owner_id)
        used.update({rule.id: payments[rule.key] for rule in rules if rule.for_card})
    return [
        RuleUse(rule, used[rule.id])
        for rule in sorted(rules, key=lambda rule: (rule.key, rule.whole))
    ]


def own_categories_in_use(conn: Connection, owner_id: UUID) -> Counter[UUID]:
    """How many current transactions are in each of the owner's own categories."""
    book = RuleBook(load_rules(conn, owner_id))
    # One without a description follows no rule, but can have a choice of its own.
    shown = (_category(book, row) for row in _rows(conn, owner_id, described=False))
    return Counter(category for category in shown if isinstance(category, UUID))


def _in_use(conn: Connection, owner_id: UUID, rule_id: UUID) -> RuleUse | None:
    uses = rules_in_use(conn, owner_id)
    return next((use for use in uses if use.rule.id == rule_id), None)


def preview_rule(
    conn: Connection,
    owner_id: UUID,
    transaction_id: UUID,
    category: Category | UUID,
    keyword: str | None = None,
) -> RuleChange | None:
    """Find what would change. None if the row is not current or has no description.

    Without a keyword, one is suggested from the description. The transaction itself
    always gets the category, see save_rule.
    """
    [*chosen] = _rows(conn, owner_id, TransactionRow.id == transaction_id)
    if not chosen:
        return None
    if keyword is None:
        keyword = suggested_keyword(chosen[0].merchant)
    key = conn.scalar(select(key_from(keyword)))
    if not key or key not in chosen[0].merchant_key:
        raise KeywordMissing("The description does not contain this keyword")

    stored = stored_category(conn, owner_id, category)
    rules = load_rules(conn, owner_id)
    now = RuleBook(rules)
    same = next(
        (r for r in rules if r.key == key and not (r.whole or r.for_card)), None
    )
    then = RuleBook(
        [
            *(rule for rule in rules if rule is not same),
            CategoryRule(
                id=uuid4(),
                written=keyword,
                key=key,
                whole=False,
                category=stored["category"],
                only_after=None,
                own_category=stored["own_category_id"],
            ),
        ]
    )
    matches: list[Match] = []
    parties: dict[str, str] = {}
    for row in _rows(conn, owner_id, _contains(key)):
        parties.setdefault(party(row.merchant_key), row.merchant)
        after = category if row.id == transaction_id else _category(then, row)
        matches.append(
            Match(
                id=row.id,
                merchant=row.merchant,
                amount=Money(row.amount, row.currency),
                posted_on=row.posted_on,
                before=_category(now, row),
                after=after,
            )
        )
    return RuleChange(keyword, same, tuple(matches), tuple(parties.values()))


def save_rule(
    conn: Connection,
    owner_id: UUID,
    transaction_id: UUID,
    category: Category | UUID,
    keyword: str,
    agreed: int | None,
) -> RuleUse | None:
    """Always use a category for a keyword in this transaction. None as in preview_rule.

    `agreed` is how many existing transactions the owner agreed to change. With None,
    all but this one stay as they are, and the rule is only for new ones.

    This one always gets the category. Where the rule cannot give it, such as when it is
    only for new ones, it is saved as the owner's choice for this transaction alone.
    """
    lock_ledger(conn, owner_id)
    change = preview_rule(conn, owner_id, transaction_id, category, keyword)
    if change is None:
        return None
    if agreed is None:
        if change.rule and change.rule.shown_category != category:
            # The transactions of the older rule cannot stay as they are without it.
            raise RuleConflict
    elif change.changes not in (0, agreed):
        raise RuleConflict

    rule_id = change.rule.id if change.rule else uuid4()
    chosen = stored_category(conn, owner_id, category)
    if change.rule is None:
        conn.execute(
            sa.insert(RuleRow).values(
                owner_id=owner_id,
                id=rule_id,
                keyword=keyword,
                **chosen,
                # The lock came first, so this is later than every row it counted.
                only_after=sa.func.clock_timestamp() if agreed is None else None,
            )
        )
        record_activity(conn, owner_id, Activity.CATEGORY_RULE_SET, rule_id)
    elif agreed is not None:
        _update(conn, owner_id, rule_id, **chosen, only_after=None)

    [row] = _rows(conn, owner_id, TransactionRow.id == transaction_id)
    if _category(RuleBook(load_rules(conn, owner_id)), row) != category:
        set_category(conn, owner_id, transaction_id, category)
    return _in_use(conn, owner_id, rule_id)


def change_rule(
    conn: Connection,
    owner_id: UUID,
    rule_id: UUID,
    category: Category | UUID,
    agreed: int,
) -> RuleUse | None:
    """Set another category, for the transactions that have theirs from this rule.

    Raises ValueError for a merchant's rule with any but a built-in spending category,
    and for the answer about a card, which can only be removed.
    """
    lock_ledger(conn, owner_id)
    found = _in_use(conn, owner_id, rule_id)
    if found is None:
        return None
    if found.rule.for_card:
        raise ValueError("Expected a rule for a keyword or a merchant")
    if found.rule.whole and category not in SPENDING:
        raise ValueError("Expected a spending category for this rule")
    if found.rule.shown_category != category:
        if found.transactions != agreed:
            raise RuleConflict
        _update(conn, owner_id, rule_id, **stored_category(conn, owner_id, category))
    return _in_use(conn, owner_id, rule_id)


def remove_rule(conn: Connection, owner_id: UUID, rule_id: UUID, agreed: int) -> None:
    """Forget a rule, for as many transactions as agreed. One that is gone is fine."""
    lock_ledger(conn, owner_id)
    found = _in_use(conn, owner_id, rule_id)
    if found and found.transactions != agreed:
        raise RuleConflict
    removed = conn.execute(
        sa.delete(RuleRow).where(RuleRow.owner_id == owner_id, RuleRow.id == rule_id)
    )
    if removed.rowcount:
        record_activity(conn, owner_id, Activity.CATEGORY_RULE_REMOVED, rule_id)


def _update(conn: Connection, owner_id: UUID, rule_id: UUID, **values: Any) -> None:
    new = [getattr(RuleRow, k).is_distinct_from(v) for k, v in values.items()]
    changed = conn.execute(
        sa.update(RuleRow)
        .where(RuleRow.owner_id == owner_id, RuleRow.id == rule_id, sa.or_(*new))
        .values(**values)
    )
    # Repeating a save changes nothing.
    if changed.rowcount:
        record_activity(conn, owner_id, Activity.CATEGORY_RULE_SET, rule_id)
