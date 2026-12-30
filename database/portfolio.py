"""One synthetic brokerage account with month-end holdings for the demo owner.

Every holding has a price. What the account is worth is its holdings and its cash, and
each deposit of database.history buys more of the three funds at the month's last price.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from decimal import Decimal
from uuid import NAMESPACE_URL, uuid5

from financial_core.accounts import Money
from financial_core.investments import HoldingsSnapshot, Position, Security
from sqlalchemy import Engine, select, text
from sqlalchemy.dialects.postgresql import insert

from database.demo import DEMO
from database.history import (
    BROKERAGE,
    LAST,
    NEW_JOB_FROM,
    add_brokerage,
    month_ends,
    transactions,
)
from database.holdings import record_holdings
from database.models import HoldingSnapshotRow, Observation
from database.seed import OBSERVED


def _security(key: str, name: str, symbol: str) -> Security:
    # Stored rows have this ID, so its text must not change with the name.
    return Security(uuid5(NAMESPACE_URL, f"{BROKERAGE}/Synthetic {key}"), name, symbol)


@dataclass(frozen=True)
class _Fund:
    security: Security
    # At the end of the year, and how many were bought in each month of the two jobs.
    held: int
    bought: tuple[int, int]
    # Month-end prices from December before the year to December.
    prices: str


STOCKS = _security("total market fund", "US stocks", "SYNTM")
WORLD = _security("international fund", "International stocks", "SYNIN")
BONDS = _security("bond fund", "Bonds", "SYNBD")
FUNDS = (
    _Fund(
        STOCKS,
        105,
        (1, 10),
        "88.40 90.10 89.35 85.20 84.75 88.60 91.90 "
        "93.40 94.85 96.70 98.15 98.60 100.00",
    ),
    _Fund(
        WORLD,
        70,
        (2, 7),
        "52.80 53.60 54.10 53.25 54.40 55.70 56.90 56.35 57.60 58.45 58.90 59.20 60.00",
    ),
    _Fund(
        BONDS,
        40,
        (1, 6),
        "58.20 58.35 58.70 58.60 58.85 58.50 59.05 59.00 59.35 59.60 59.75 59.90 60.00",
    ),
)
# Left at the end of the year.
CASH = Decimal("686.20")


@dataclass(frozen=True)
class ReportedValue:
    as_of: date
    observed_at: datetime
    value: Money


def _deposits(month: int) -> Decimal:
    return sum(
        (
            row.amount.amount
            for row in transactions()
            if row.account_id == BROKERAGE and row.posted_on.month == month
        ),
        Decimal(0),
    )


def snapshots() -> list[HoldingsSnapshot]:
    """Work back from the end of the year, as the balances of the other accounts do."""
    held = {fund.security: fund.held for fund in FUNDS}
    cash = CASH
    found = []
    for month, day in reversed(list(enumerate(month_ends()))):
        prices = {f.security: Decimal(f.prices.split()[month]) for f in FUNDS}
        found.append(
            HoldingsSnapshot(
                owner_id=DEMO,
                account_id=BROKERAGE,
                as_of=datetime.combine(day, time(21), UTC),
                currency="USD",
                positions=tuple(
                    Position(security, Decimal(held[security]), Money(price, "USD"))
                    for security, price in prices.items()
                ),
                cash=Money(cash, "USD"),
                complete=True,
            )
        )
        if month:
            cash -= _deposits(month)
            for fund in FUNDS:
                bought = fund.bought[month >= NEW_JOB_FROM]
                held[fund.security] -= bought
                cash += bought * prices[fund.security]
    return found[::-1]


def values() -> list[ReportedValue]:
    """What the brokerage reported. New Year's Day repeats the last one.

    The last month also has the day of its deposit, because Overview can show that month
    day by day, and the money would seem lost until the end of it.
    """
    found = []
    for snapshot in snapshots():
        total = snapshot.cash or Money(Decimal(0), "USD")
        for position in snapshot.positions:
            if position.value is not None:
                total += position.value
        found.append(ReportedValue(snapshot.as_of.date(), snapshot.as_of, total))
    value = found[-2].value
    for row in transactions():
        if row.account_id == BROKERAGE and row.posted_on.month == LAST:
            value += row.amount
            at = datetime.combine(row.posted_on, time(21), UTC)
            found.insert(-1, ReportedValue(row.posted_on, at, value))
    found.append(ReportedValue(OBSERVED.date(), OBSERVED, found[-1].value))
    return found


def stored_values() -> list[dict[str, object]]:
    return [
        {
            "owner_id": DEMO,
            "account_id": BROKERAGE,
            "currency": reported.value.currency,
            "observed_at": reported.observed_at,
            "as_of": reported.as_of,
            "amount": reported.value.amount,
        }
        for reported in values()
    ]


def seed_portfolio(engine: Engine) -> None:
    """Add the values and the holdings, unless there are some.

    They may be of an older version, which database.update_samples replaces.
    """
    with engine.begin() as conn:
        conn.execute(
            text("SELECT set_config('finance.owner_id', :owner, true)"),
            {"owner": str(DEMO)},
        )
        held = select(HoldingSnapshotRow.as_of).where(
            HoldingSnapshotRow.owner_id == DEMO,
            HoldingSnapshotRow.account_id == BROKERAGE,
        )
        if conn.scalar(held.limit(1)):
            return
        add_brokerage(conn)
        conn.execute(insert(Observation).on_conflict_do_nothing(), stored_values())
        for snapshot in snapshots():
            record_holdings(conn, snapshot)
