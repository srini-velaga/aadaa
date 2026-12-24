"""Owner-scoped ledger rows. Inflows are positive and outflows are negative."""

from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from uuid import UUID

from financial_core.accounts import Money


class Category(StrEnum):
    """Provider adapters map their own taxonomy onto these values."""

    INCOME = "income"
    TRANSFER = "transfer"
    CARD_PAYMENT = "card_payment"
    # Every other category is spending.
    HOUSING = "housing"
    UTILITIES = "utilities"
    GROCERIES = "groceries"
    DINING = "dining"
    TRANSPORT = "transport"
    SHOPPING = "shopping"
    HEALTH = "health"
    ENTERTAINMENT = "entertainment"
    TRAVEL = "travel"
    FEES = "fees"
    OTHER = "other"


@dataclass(frozen=True, kw_only=True)
class Transaction:
    owner_id: UUID
    id: UUID
    account_id: UUID
    amount: Money
    posted_on: date  # The provider's provisional date while pending.
    pending: bool
    merchant: str | None
    provider_category: Category | None
    user_category: Category | None = None
    # The owner keeps this row out of income and spending. See ADR 0019.
    left_out: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.amount, Money):
            raise TypeError("Expected Money")
        # A datetime is a date subclass but does not compare with one.
        if not isinstance(self.posted_on, date) or isinstance(self.posted_on, datetime):
            raise TypeError("Expected a calendar date")
        if not isinstance(self.pending, bool):
            raise TypeError("Expected a known pending state")
        if not isinstance(self.left_out, bool):
            raise TypeError("Expected whether the owner left it out")
        for category in (self.provider_category, self.user_category):
            if category is not None and not isinstance(category, Category):
                raise TypeError("Expected Category")

    @property
    def category(self) -> Category | None:
        """The owner's choice wins, whatever the provider later reports."""
        if self.user_category is not None:
            return self.user_category
        return self.provider_category


@dataclass(frozen=True)
class Unsaved:
    """A transaction that a bank listed and that could not be stored.

    Its places are the accounts and dates where the ledger may be wrong: its own, and
    that of an older version which is still stored. The account is None when the ledger
    cannot hold it. The date is None when it is pending or unknown.
    """

    places: frozenset[tuple[UUID | None, date | None]]
    # The IDs of its older versions that are still stored.
    stored: frozenset[UUID] = frozenset()
