"""One fixed year of synthetic activity for the demo owner.

Every account has transactions and a known balance in every month, and nothing waits for
an answer, so the demo has no partial figures. In October a new job starts, and most of
the higher pay goes to the brokerage.

The last month has something for each kind of alert that needs no bank: a car repair and
gifts above the usual month, groceries that reach it early, a paycheck and a new price.
Change stored samples with database.update_samples.

Balances are worked out backwards from the seeded accounts, so each month-end
balance agrees with the posted rows and the year ends where the seed starts.
"""

from calendar import monthrange
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from uuid import NAMESPACE_URL, UUID, uuid5

from financial_core.accounts import AccountType, Money
from financial_core.ledger import Category, Transaction
from sqlalchemy import Connection, Engine, select, text
from sqlalchemy.dialects.postgresql import insert

from database.demo import DEMO
from database.ledger import lock_ledger
from database.models import AccountRow, Observation, TransactionRow
from database.seed import ACCOUNTS

# What the source ID of each stored sample row begins with.
SOURCE = "synthetic/"
CHECKING, SAVINGS, CARD = UUID(int=101), UUID(int=102), UUID(int=103)
VACATION, BROKERAGE = UUID(int=104), UUID(int=105)
YEAR = 2025
# What was owed on the card when the year began, paid off in January.
OPENING_DEBT = Decimal("611.35")
# The card's purchases of the last month add up to what the seed says is owed on it.
LAST = 12

GROCERIES = ("68.42", "54.17", "81.06", "47.93", "73.58")
DINING = ("24.60", "38.15", "19.85", "42.30", "31.75", "27.40", "35.90")
FUEL = ("36.20", "41.75", "33.40")
POWER = "96.40 91.15 78.30 62.85 58.10 74.95 98.60 101.25 83.70 61.45 69.80 90.55"
HOME = "41.20 36.75 28.40 52.10 44.95 33.60 47.25 38.90 45.70 31.85 49.30".split()
# What each job pays twice a month, and what then goes to the brokerage once a month.
OLD_JOB, NEW_JOB, NEW_JOB_FROM = ("1500.00", "275.00"), ("2400.00", "1800.00"), 10
# Before Christmas, one large shop and, below, gifts.
LAST_GROCERIES = ((4, "74.35"), (11, "68.90"), (18, "121.45"))
LAST_DINING = ((6, "36.40"), (13, "28.15"), (20, "41.25"), (23, "12.80"))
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
    (12, 13, "gift shop", "-96.45", Category.SHOPPING),
    (12, 19, "bookshop", "-55.50", Category.SHOPPING),
)
# Large bills: month, day, merchant, amount, category and what the savings gave for it
# a few days before. The last one takes all that was left.
EMERGENCIES = (
    (5, 14, "dental crown", "-860.00", Category.HEALTH, "900.00"),
    (9, 10, "veterinarian", "-1240.00", Category.HEALTH, "1500.00"),
    (12, 5, "car repair", "-965.40", Category.TRANSPORT, "1000.00"),
)
# The trip in June and July.
TRAVEL_MONEY = (6, 9, "500.00")
# What the demo calls a merchant, if that differs from the text in the ID of its rows.
MERCHANTS = {
    "apartment rent": "Cedar Apartments",
    "cafe": "Café",
    "car repair": "Oak Auto",
    "gift shop": "Market Square",
    "grocer": "Maple Market",
    "power company": "City Power",
}


@dataclass(frozen=True)
class Balance:
    account_id: UUID
    as_of: date
    amount: Decimal


def _row(
    account_id: UUID,
    posted_on: date,
    merchant: str,
    amount: Decimal,
    category: Category,
) -> Transaction:
    return Transaction(
        owner_id=DEMO,
        # Stored rows have this ID, so its text must not change with the name.
        id=uuid5(NAMESPACE_URL, f"{account_id}/{posted_on}/Synthetic {merchant}"),
        account_id=account_id,
        amount=Money(amount, "USD"),
        posted_on=posted_on,
        pending=False,
        merchant=MERCHANTS.get(merchant, merchant[:1].upper() + merchant[1:]),
        provider_category=category,
    )


def _purchases(month: int) -> Iterator[Transaction]:
    def buy(day: int, merchant: str, amount: str, category: Category) -> Transaction:
        return _row(CARD, date(YEAR, month, day), merchant, Decimal(amount), category)

    groceries: Iterable[tuple[int, str]] = (
        (day, GROCERIES[(month + i) % len(GROCERIES)])
        for i, day in enumerate((4, 11, 18, 25))
    )
    dining: Iterable[tuple[int, str]] = (
        (day, DINING[(month * 3 + i) % len(DINING)])
        for i, day in enumerate((6, 13, 20, 27))
    )
    if month == LAST:
        groceries, dining = LAST_GROCERIES, LAST_DINING
    else:
        yield buy(21, "home goods", f"-{HOME[month - 1]}", Category.SHOPPING)
    for day, amount in groceries:
        yield buy(day, "grocer", f"-{amount}", Category.GROCERIES)
    for day, amount in dining:
        yield buy(day, "cafe", f"-{amount}", Category.DINING)
    for i, day in enumerate((8, 22)):
        amount = FUEL[(month + i) % len(FUEL)]
        yield buy(day, "fuel", f"-{amount}", Category.TRANSPORT)
    price = "17.99" if month == LAST else "15.99"
    yield buy(10, "streaming", f"-{price}", Category.ENTERTAINMENT)
    yield buy(14, "music", "-10.99", Category.ENTERTAINMENT)
    for extra_month, day, merchant, amount, category in EXTRAS:
        if extra_month == month:
            yield buy(day, merchant, amount, category)


def _move(
    source: UUID,
    target: UUID,
    left: date,
    merchant: str,
    amount: Decimal,
    category: Category = Category.TRANSFER,
    days: int = 0,
) -> Iterator[Transaction]:
    """Money that leaves one account and reaches another, maybe a few days later."""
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

        new_job = month >= NEW_JOB_FROM
        pay, invested = NEW_JOB if new_job else OLD_JOB
        employer = "Willow Studio" if new_job else "Harbor Books"
        rows += [
            bill(3, "apartment rent", "-1450.00", Category.HOUSING),
            bill(9, "power company", f"-{power}", Category.UTILITIES),
            bill(12, "internet", "-55.00", Category.UTILITIES),
            bill(15, employer, pay, Category.INCOME),
            bill(17, "gym", "-35.00", Category.HEALTH),
            bill(20, "phone plan", "-45.00", Category.UTILITIES),
            bill(monthrange(YEAR, month)[1], employer, pay, Category.INCOME),
        ]
        moves = [(18, VACATION, "savings transfer", "150.00")]
        moves += [(19, BROKERAGE, "brokerage deposit", invested)]
        if month != LAST:
            moves += [(16, SAVINGS, "savings transfer", "300.00")]
        for day, target, name, amount in moves:
            moved_on = date(YEAR, month, day)
            rows += _move(CHECKING, target, moved_on, name, Decimal(amount))
        rows += _move(
            CHECKING,
            CARD,
            date(YEAR, month, 24),
            "card payment",
            owed,
            Category.CARD_PAYMENT,
            days=2,
        )
        purchases = list(_purchases(month))
        rows += purchases
        owed = -sum((r.amount.amount for r in purchases), Decimal(0))
    for month, day, merchant, amount, category, savings in EMERGENCIES:
        paid_on = date(YEAR, month, day)
        taken_on = paid_on - timedelta(days=2)
        rows += _move(
            SAVINGS, CHECKING, taken_on, "savings withdrawal", Decimal(savings)
        )
        rows.append(_row(CHECKING, paid_on, merchant, Decimal(amount), category))
    month, day, savings = TRAVEL_MONEY
    taken_on = date(YEAR, month, day)
    rows += _move(VACATION, CHECKING, taken_on, "savings withdrawal", Decimal(savings))
    return sorted(rows, key=lambda row: (row.posted_on, row.id))


def month_ends() -> list[date]:
    """The day before each month begins, then the last day of the year."""
    days = [date(YEAR, month, 1) - timedelta(days=1) for month in range(1, 13)]
    return [*days, date(YEAR, 12, 31)]


def balances() -> list[Balance]:
    """Balances in the account's own sign, so a debt is positive.

    There is one for each month end, and in the last month, which Overview can show day
    by day, one for each day on which something changed.
    """
    rows = transactions()
    found = []
    for account in ACCOUNTS:
        if account.owner_id != DEMO or account.balance is None:
            continue
        sign = -1 if account.kind.is_debt else 1
        mine = [row for row in rows if row.account_id == account.id]
        days = {row.posted_on for row in mine if row.posted_on.month == LAST}
        for day in sorted(days.union(month_ends())):
            later = sum(
                (row.amount.amount for row in mine if row.posted_on > day), Decimal(0)
            )
            found.append(Balance(account.id, day, account.balance - sign * later))
    return found


def stored_transactions() -> list[dict[str, object]]:
    return [
        {
            "owner_id": row.owner_id,
            "id": row.id,
            "account_id": row.account_id,
            "source_id": f"{SOURCE}{row.id}",
            "currency": row.amount.currency,
            "amount": row.amount.amount,
            "posted_on": row.posted_on,
            "pending": row.pending,
            "merchant": row.merchant,
            "provider_category": row.provider_category,
        }
        for row in transactions()
    ]


def stored_balances() -> list[dict[str, object]]:
    return [
        {
            "owner_id": DEMO,
            "account_id": balance.account_id,
            "currency": "USD",
            "observed_at": datetime.combine(balance.as_of, time(12), UTC),
            "as_of": balance.as_of,
            "amount": balance.amount,
        }
        for balance in balances()
    ]


def add_brokerage(conn: Connection) -> None:
    """Its deposits are part of the history. database.portfolio has its holdings."""
    conn.execute(
        insert(AccountRow)
        .values(
            owner_id=DEMO,
            id=BROKERAGE,
            name="Brokerage",
            kind=AccountType.INVESTMENT.value,
            currency="USD",
            source="synthetic",
        )
        .on_conflict_do_nothing(index_elements=["owner_id", "id"])
    )


def seed_history(engine: Engine) -> None:
    """Add the history after the accounts, unless there is one.

    An older sample stays as it is, because the two would add up to neither of them.
    """
    with engine.begin() as conn:
        conn.execute(
            text("SELECT set_config('finance.owner_id', :owner, true)"),
            {"owner": str(DEMO)},
        )
        lock_ledger(conn, DEMO)
        if conn.scalar(
            select(TransactionRow.id)
            .where(
                TransactionRow.owner_id == DEMO,
                TransactionRow.source_id.startswith(SOURCE),
            )
            .limit(1)
        ):
            return
        add_brokerage(conn)
        conn.execute(insert(TransactionRow), stored_transactions())
        conn.execute(insert(Observation).on_conflict_do_nothing(), stored_balances())
