"""One fixed year of synthetic activity for the demo owner.

Balances are worked out backwards from the seeded accounts, so each month-end
balance agrees with the posted rows and the year ends where the seed starts.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from uuid import NAMESPACE_URL, UUID, uuid5

from financial_core.accounts import Money
from financial_core.ledger import Category, Transaction
from sqlalchemy import Engine, text
from sqlalchemy.dialects.postgresql import insert

from database.demo import DEMO
from database.ledger import lock_ledger
from database.models import Observation, TransactionRow
from database.seed import ACCOUNTS

CHECKING, SAVINGS, CARD = UUID(int=101), UUID(int=102), UUID(int=103)
YEAR = 2025
# The savings balance was not reported for this day. Its rows are still known.
GAP = (SAVINGS, date(YEAR, 8, 31))
# What was owed on the card when the year began, paid off in January.
OPENING_DEBT = Decimal("611.35")

GROCERIES = ("68.42", "54.17", "81.06", "47.93", "73.58")
DINING = ("24.60", "38.15", "19.85", "42.30", "31.75", "27.40", "35.90")
FUEL = ("36.20", "41.75", "33.40")
POWER = "96.40 91.15 78.30 62.85 58.10 74.95 98.60 101.25 83.70 61.45 69.80 90.55"
# Purchases that happen once: month, day, merchant, amount and category.
EXTRAS = (
    (2, 14, "bookshop", "-32.50", Category.SHOPPING),
    (3, 8, "clothing", "-118.40", Category.SHOPPING),
    (3, 19, "clothing refund", "59.20", Category.SHOPPING),
    (4, 22, "dentist", "-85.00", Category.HEALTH),
    (6, 11, "airline", "-286.40", Category.TRAVEL),
    (7, 6, "hotel", "-214.75", Category.TRAVEL),
    (8, 9, "electronics", "-149.99", Category.SHOPPING),
    (8, 21, "electronics refund", "149.99", Category.SHOPPING),
    (10, 17, "pharmacy", "-22.15", Category.HEALTH),
    (12, 13, "gift shop", "-145.20", Category.SHOPPING),
)


@dataclass(frozen=True)
class Balance:
    account_id: UUID
    as_of: date
    amount: Decimal | None


def _row(
    account_id: UUID,
    posted_on: date,
    merchant: str,
    amount: Decimal,
    category: Category,
    pending: bool = False,
) -> Transaction:
    return Transaction(
        owner_id=DEMO,
        # Stored rows have this ID, so its text must not change with the name.
        id=uuid5(NAMESPACE_URL, f"{account_id}/{posted_on}/Synthetic {merchant}"),
        account_id=account_id,
        amount=Money(amount, "USD"),
        posted_on=posted_on,
        pending=pending,
        merchant=merchant.capitalize(),
        provider_category=category,
    )


def _purchases(month: int) -> Iterator[Transaction]:
    def buy(day: int, merchant: str, amount: str, category: Category) -> Transaction:
        return _row(CARD, date(YEAR, month, day), merchant, Decimal(amount), category)

    for i, day in enumerate((4, 11, 18, 25)):
        amount = GROCERIES[(month + i) % len(GROCERIES)]
        yield buy(day, "grocer", f"-{amount}", Category.GROCERIES)
    for i, day in enumerate((6, 13, 20, 27)):
        amount = DINING[(month * 3 + i) % len(DINING)]
        yield buy(day, "cafe", f"-{amount}", Category.DINING)
    for i, day in enumerate((8, 22)):
        amount = FUEL[(month + i) % len(FUEL)]
        yield buy(day, "fuel", f"-{amount}", Category.TRANSPORT)
    yield buy(10, "streaming", "-15.99", Category.ENTERTAINMENT)
    for extra_month, day, merchant, amount, category in EXTRAS:
        if extra_month == month:
            yield buy(day, merchant, amount, category)


def _move(
    source: UUID,
    target: UUID,
    left: date,
    days: int,
    merchant: str,
    amount: Decimal,
    category: Category,
) -> Iterator[Transaction]:
    """Money that leaves one account and reaches another a few days later."""
    arrived = left + timedelta(days=days)
    yield _row(source, left, merchant, amount.copy_negate(), category)
    yield _row(target, arrived, merchant, amount, category)


def transactions() -> list[Transaction]:
    rows: list[Transaction] = []
    owed = OPENING_DEBT
    for month, power in enumerate(POWER.split(), start=1):

        def bill(
            day: int, merchant: str, amount: str, category: Category, month: int = month
        ) -> Transaction:
            posted_on = date(YEAR, month, day)
            return _row(CHECKING, posted_on, merchant, Decimal(amount), category)

        rows += [
            bill(1, "payroll", "1300.00", Category.INCOME),
            bill(3, "apartment rent", "-1450.00", Category.HOUSING),
            bill(9, "power company", f"-{power}", Category.UTILITIES),
            bill(12, "internet", "-55.00", Category.UTILITIES),
            bill(15, "payroll", "1300.00", Category.INCOME),
        ]
        if month < 12:
            rows += _move(
                CHECKING,
                SAVINGS,
                date(YEAR, month, 16),
                1,
                "savings transfer",
                Decimal("300.00"),
                Category.TRANSFER,
            )
        rows += _move(
            CHECKING,
            CARD,
            date(YEAR, month, 24),
            2,
            "card payment",
            owed,
            Category.CARD_PAYMENT,
        )
        purchases = list(_purchases(month))
        rows += purchases
        owed = -sum((r.amount.amount for r in purchases), Decimal(0))
    # December spends the savings on one large bill.
    rows += _move(
        SAVINGS,
        CHECKING,
        date(YEAR, 12, 2),
        1,
        "savings withdrawal",
        Decimal("4500.00"),
        Category.TRANSFER,
    )
    rows += [
        _row(
            CHECKING,
            date(YEAR, 12, 5),
            "car repair",
            Decimal("-4120.00"),
            Category.TRANSPORT,
        ),
        _row(
            CARD,
            date(YEAR, 12, 30),
            "grocer",
            Decimal("-52.36"),
            Category.GROCERIES,
            True,
        ),
        _row(
            CARD, date(YEAR, 12, 31), "cafe", Decimal("-18.75"), Category.DINING, True
        ),
        _row(
            CHECKING,
            date(YEAR, 12, 31),
            "pharmacy",
            Decimal("-12.40"),
            Category.HEALTH,
            True,
        ),
    ]
    return sorted(rows, key=lambda row: (row.posted_on, row.id))


def balances() -> list[Balance]:
    """Month-end balances in the account's own sign, so a debt is positive."""
    posted = [row for row in transactions() if not row.pending]
    # The day before each month begins, then the last day of the year.
    days = [date(YEAR, month, 1) - timedelta(days=1) for month in range(1, 13)]
    days.append(date(YEAR, 12, 31))
    found = []
    for account in ACCOUNTS:
        if account.owner_id != DEMO or account.balance is None:
            continue
        sign = -1 if account.kind.is_debt else 1
        for day in days:
            later = sum(
                (
                    row.amount.amount
                    for row in posted
                    if row.account_id == account.id and row.posted_on > day
                ),
                Decimal(0),
            )
            amount = account.balance - sign * later
            missing = (account.id, day) == GAP
            found.append(Balance(account.id, day, None if missing else amount))
    return found


def seed_history(engine: Engine) -> None:
    """Add the history after the accounts. Rows already there are left alone."""
    with engine.begin() as conn:
        conn.execute(
            text("SELECT set_config('finance.owner_id', :owner, true)"),
            {"owner": str(DEMO)},
        )
        lock_ledger(conn, DEMO)
        conn.execute(
            insert(TransactionRow).on_conflict_do_nothing(),
            [
                {
                    "owner_id": row.owner_id,
                    "id": row.id,
                    "account_id": row.account_id,
                    "source_id": f"synthetic/{row.id}",
                    "currency": row.amount.currency,
                    "amount": row.amount.amount,
                    "posted_on": row.posted_on,
                    "pending": row.pending,
                    "merchant": row.merchant,
                    "provider_category": row.provider_category,
                }
                for row in transactions()
            ],
        )
        conn.execute(
            insert(Observation).on_conflict_do_nothing(),
            [
                {
                    "owner_id": DEMO,
                    "account_id": balance.account_id,
                    "currency": "USD",
                    "observed_at": datetime.combine(balance.as_of, time(12), UTC),
                    "as_of": balance.as_of,
                    "amount": balance.amount,
                }
                for balance in balances()
            ],
        )
