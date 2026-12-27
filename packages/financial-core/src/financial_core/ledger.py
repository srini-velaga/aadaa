"""Owner-scoped ledger rows. Inflows are positive and outflows are negative."""

from collections.abc import Mapping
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
    # Money in that is neither income nor a move of one's own. See ADR 0040.
    RECEIVED_FROM_PEOPLE = "received_from_people"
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
    SENT_TO_PEOPLE = "sent_to_people"
    CASH_AND_CHECKS = "cash_and_checks"
    LOAN_PAYMENTS = "loan_payments"
    # Payments to a card that isn't linked, once the owner counts them. See ADR 0042.
    UNLINKED_CARDS = "unlinked_cards"
    OTHER = "other"


# How the app writes them. The owner's own categories may not repeat one, see ADR 0039.
CATEGORY_NAMES: Mapping[Category, str] = {
    Category.INCOME: "Income",
    Category.TRANSFER: "Transfer",
    Category.CARD_PAYMENT: "Card payment",
    Category.RECEIVED_FROM_PEOPLE: "Received from people",
    Category.HOUSING: "Housing",
    Category.UTILITIES: "Utilities",
    Category.GROCERIES: "Groceries",
    Category.DINING: "Dining",
    Category.TRANSPORT: "Transport",
    Category.SHOPPING: "Shopping",
    Category.HEALTH: "Health",
    Category.ENTERTAINMENT: "Entertainment",
    Category.TRAVEL: "Travel",
    Category.FEES: "Fees",
    Category.SENT_TO_PEOPLE: "Sent to people",
    Category.CASH_AND_CHECKS: "Cash and checks",
    Category.LOAN_PAYMENTS: "Loan payments",
    Category.UNLINKED_CARDS: "Unlinked cards",
    Category.OTHER: "Other",
}

# What a rule may replace. It never changes what the source calls income, a transfer or
# a card payment. See ADR 0037. An answer about a card is the one exception.
SPENDING = frozenset(Category) - {
    Category.INCOME,
    Category.TRANSFER,
    Category.CARD_PAYMENT,
    Category.RECEIVED_FROM_PEOPLE,
    Category.UNLINKED_CARDS,
}

# Only the owner or an automatic label gives these. No source reports them.
LABELS = frozenset(
    {
        Category.RECEIVED_FROM_PEOPLE,
        Category.SENT_TO_PEOPLE,
        Category.CASH_AND_CHECKS,
        Category.LOAN_PAYMENTS,
        Category.UNLINKED_CARDS,
    }
)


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
    # From the owner's rule that applies here, or None without one.
    rule_category: Category | None = None
    # The keyword of that rule, as the owner wrote it. None if it is for a merchant.
    rule_keyword: str | None = None
    # Our own label, only for a row that its source did not name. See ADR 0040.
    automatic_category: Category | None = None
    # The owner keeps this row out of income and spending. See ADR 0019.
    left_out: bool = False
    # Set where the owner or their rule chose one of the owner's own categories. The
    # category beside it is then the built-in one that it counts as. See ADR 0039.
    user_own_category: UUID | None = None
    rule_own_category: UUID | None = None
    # Only for what its source calls a card payment: the card, as far as the description
    # names it, and whether the owner counts payments to it while it isn't linked.
    # Which of them do count depends on the whole ledger. See ADR 0042.
    card: str | None = None
    card_counts: bool = False
    # The source's own finer category, in its words. It only tells where a transfer
    # went, see ADR 0045, and what an automatic label is, see ADR 0040.
    category_detail: str | None = None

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
        for category in (
            self.provider_category,
            self.user_category,
            self.rule_category,
            self.automatic_category,
        ):
            if category is not None and not isinstance(category, Category):
                raise TypeError("Expected Category")
        if self.rule_category == Category.UNLINKED_CARDS:
            if self.card is None:
                raise ValueError("Expected a card payment")
        elif self.rule_category is not None and (
            self.provider_category not in SPENDING | {None}
        ):
            raise ValueError("Expected no rule to change this original category")
        if self.card is not None and self.provider_category != Category.CARD_PAYMENT:
            raise ValueError("Expected no card beside another original category")
        if self.automatic_category is not None and self.provider_category is not None:
            raise ValueError("Expected no label beside an original category")
        if (self.user_own_category and self.user_category is None) or (
            self.rule_own_category and self.rule_category is None
        ):
            raise ValueError("Expected what the owner's own category counts as")

    @property
    def category(self) -> Category | None:
        """The one in effect. Our own label comes last.

        This is what the totals use. For one of the owner's own categories, it is the
        built-in one that it counts as.
        """
        return self.known_category or self.automatic_category

    @property
    def known_category(self) -> Category | None:
        """The owner's choice for this row wins, then their rule, then the provider."""
        if self.user_category is not None:
            return self.user_category
        if self.rule_category is not None:
            return self.rule_category
        return self.provider_category

    @property
    def own_category(self) -> UUID | None:
        """The owner's own category in effect, if it is one of those."""
        if self.user_category is not None:
            return self.user_own_category
        return self.rule_own_category

    @property
    def shown_category(self) -> Category | UUID | None:
        """The category in effect as the owner knows it, to name, filter and group."""
        return self.own_category or self.category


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
