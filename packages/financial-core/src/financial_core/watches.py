"""Spending that an owner watches: merchants, categories or both. See ADR 0059."""

import json
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from functools import cached_property
from hashlib import sha256
from uuid import UUID

from financial_core.accounts import Money
from financial_core.breakdown import (
    PeriodFlow,
    Share,
    spent_in,
    vendor_key,
    vendor_of,
)
from financial_core.ledger import SPENDING, Category, Transaction

MAX_NAME = 40
# Of merchants and categories in one watch.
MAX_MEMBERS = 30
WATCHABLE = SPENDING | {Category.UNLINKED_CARDS}


@dataclass(frozen=True)
class Watch:
    id: UUID
    name: str
    # In USD for one month. None only shows what was spent.
    target: Decimal | None
    # As a transaction wrote them. Another spelling of the same vendor counts too.
    merchants: tuple[str, ...]
    categories: tuple[Category | UUID, ...]

    @cached_property
    def vendors(self) -> frozenset[str]:
        found = (vendor_key(merchant) for merchant in self.merchants)
        return frozenset(key for key in found if key)

    @property
    def version(self) -> str:
        """Another one after every change, so that one never undoes another unseen."""
        target = None if self.target is None else f"{self.target.normalize():f}"
        said = [
            self.name,
            target,
            self.merchants,
            [str(one) for one in self.categories],
        ]
        return sha256(json.dumps(said).encode()).hexdigest()[:16]

    def includes(self, row: Transaction) -> bool:
        """Whether it belongs, also when both its vendor and its category do."""
        if row.shown_category in self.categories:
            return True
        # The breakdown groups these by card, which is not a merchant.
        if row.shown_category == Category.UNLINKED_CARDS:
            return False
        return vendor_of(row) in self.vendors


def watched(period: PeriodFlow, watch: Watch) -> Share | None:
    """What was spent in the period, by the rules of the breakdown, and before it.

    None when nothing is known about the period, or nothing is left in the watch. That
    is not zero.
    """
    if period.spending is None or not (watch.merchants or watch.categories):
        return None

    def of(rows: Iterable[Transaction]) -> Money:
        return spent_in(row for row in rows if watch.includes(row))

    compared = period.spending_before is not None
    return Share(of(period.spent), of(period.spent_before) if compared else None)
