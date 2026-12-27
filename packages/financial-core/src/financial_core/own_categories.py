"""Categories that an owner adds to the built-in ones. See ADR 0039."""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from financial_core.ledger import CATEGORY_NAMES, Category

MAX_NAME = 40
# What the app calls a transaction without a category.
UNCATEGORIZED = "Uncategorized"


class CountsAs(StrEnum):
    SPENDING = "spending"
    INCOME = "income"
    NOT_COUNTED = "not_counted"


# The built-in category that the totals and the matching of transfers use instead, so
# that an own one never needs a money rule of its own.
STAND_INS: Mapping[CountsAs, Category] = {
    CountsAs.SPENDING: Category.OTHER,
    CountsAs.INCOME: Category.INCOME,
    CountsAs.NOT_COUNTED: Category.TRANSFER,
}


@dataclass(frozen=True)
class OwnCategory:
    id: UUID
    name: str
    counts_as: CountsAs


def is_built_in(key: str) -> bool:
    """Whether the app itself uses this name, given in small letters."""
    return key in {name.lower() for name in (*CATEGORY_NAMES.values(), UNCATEGORIZED)}
