"""Who most of the spending in one period went to. See ADR 0041."""

from collections import defaultdict
from dataclasses import dataclass
from uuid import UUID

from financial_core.accounts import Money
from financial_core.breakdown import (
    ZERO,
    PeriodFlow,
    parties,
    spent_in,
    vendor_key,
    vendor_of,
)
from financial_core.ledger import Category, Transaction
from financial_core.recurring import NO_PAYEE
from financial_core.what_changed import name_from_all

MOST = 5


@dataclass(frozen=True)
class Merchant:
    name: str
    # Refunds lower it.
    amount: Money
    # Every transaction, with those that are not listed.
    count: int
    # The one with the most spending first. None is uncategorized.
    categories: tuple[Category | UUID | None, ...]
    # The newest first, at most as many as the breakdown lists for a vendor.
    transactions: tuple[Transaction, ...]


def top_merchants(period: PeriodFlow) -> list[Merchant]:
    """The largest ones. Text that names nobody, such as a check, is not one."""
    rows = [row for row in period.spent if row.shown_category not in NO_PAYEE]
    spent: dict[str | None, dict[Category | UUID | None, Money]] = defaultdict(dict)
    paid: dict[str | None, list[Transaction]] = defaultdict(list)
    for row in rows:
        paid[vendor_of(row)].append(row)
        by_category = spent[vendor_of(row)]
        category = row.shown_category
        by_category[category] = by_category.get(category, ZERO) + spent_in([row])
    found: list[Merchant] = []
    for party in parties(rows, (), spent_in, compared=False):
        if party.share.amount.amount <= 0 or len(found) == MOST:
            break
        key = vendor_key(party.name)
        name = name_from_all(paid[key][::-1])
        if name is None:
            continue
        by_category = spent[key]
        found.append(
            Merchant(
                name,
                party.share.amount,
                party.count,
                tuple(
                    sorted(
                        by_category,
                        key=lambda each: (-by_category[each].amount, str(each or "")),
                    )
                ),
                party.transactions,
            )
        )
    return found
