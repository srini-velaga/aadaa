"""One synthetic brokerage account with month-end holdings for the demo owner.

The account value is made up to include an estimate for the unpriced note, as a
brokerage statement would, so the holdings explain most of it and not all.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from uuid import NAMESPACE_URL, UUID, uuid5

from financial_core.accounts import AccountType, Money
from financial_core.investments import HoldingsSnapshot, Position, Security
from sqlalchemy import Engine, text
from sqlalchemy.dialects.postgresql import insert

from database.demo import DEMO
from database.history import YEAR
from database.holdings import record_holdings
from database.models import AccountRow, Observation
from database.seed import OBSERVED

BROKERAGE = UUID(int=105)
BROKERAGE_NAME = "Brokerage"


def _security(name: str, symbol: str | None) -> Security:
    # Stored rows have this ID, so its text must not change with the name.
    key = uuid5(NAMESPACE_URL, f"{BROKERAGE}/Synthetic {name}")
    return Security(key, name.capitalize(), symbol)


STOCKS = _security("total market fund", "SYNTM")
BONDS = _security("bond fund", "SYNBD")
SOLD = _security("robotics company", "SYNRB")
UNPRICED = _security("private note", None)

# Month-end prices from December before the year to December.
STOCK_PRICES = (
    "112.40 115.10 113.85 108.20 107.35 112.90 117.60 "
    "119.45 121.80 125.15 127.30 126.75 129.20"
)
BOND_PRICES = (
    "48.10 48.25 48.70 48.65 48.90 48.55 49.05 49.00 49.40 49.75 49.90 50.05 49.95"
)
SOLD_PRICES = "61.20 64.75 59.90 52.30 55.45 63.10 68.85 71.20"
# The note has no price. This is only what the brokerage counts for it.
NOTE_ESTIMATE = Decimal("1500.00")
CASH = Decimal("640.25")


@dataclass(frozen=True)
class ReportedValue:
    as_of: date
    observed_at: datetime
    value: Money


def snapshots() -> list[HoldingsSnapshot]:
    stocks, bonds, sold = (
        [Decimal(price) for price in prices.split()]
        for prices in (STOCK_PRICES, BOND_PRICES, SOLD_PRICES)
    )
    days = [date(YEAR, month, 1) - timedelta(days=1) for month in range(1, 13)]
    days.append(date(YEAR, 12, 31))
    found = []
    for i, day in enumerate(days):
        positions = [
            Position(STOCKS, Decimal("84.125"), Money(stocks[i], "USD")),
            Position(BONDS, Decimal(60), Money(bonds[i], "USD")),
            Position(UNPRICED, Decimal(1), None),
        ]
        cash = CASH
        if i < len(sold):
            positions.append(Position(SOLD, Decimal(25), Money(sold[i], "USD")))
        else:
            # Sold in August at the last price above. The money stays as cash.
            cash += 25 * sold[-1]
        found.append(
            HoldingsSnapshot(
                owner_id=DEMO,
                account_id=BROKERAGE,
                as_of=datetime.combine(day, time(21), UTC),
                currency="USD",
                positions=tuple(positions),
                cash=Money(cash, "USD"),
                complete=True,
            )
        )
    return found


def values() -> list[ReportedValue]:
    """What the brokerage reported, in cents. New Year's Day repeats the last one."""
    found = []
    for snapshot in snapshots():
        total = NOTE_ESTIMATE + (snapshot.cash.amount if snapshot.cash else 0)
        for position in snapshot.positions:
            if position.value is not None:
                total += position.value.amount
        value = Money(total.quantize(Decimal("0.01")), "USD")
        found.append(ReportedValue(snapshot.as_of.date(), snapshot.as_of, value))
    found.append(ReportedValue(OBSERVED.date(), OBSERVED, found[-1].value))
    return found


def seed_portfolio(engine: Engine) -> None:
    """Add the account after the others. Rows already there are left alone."""
    with engine.begin() as conn:
        conn.execute(
            text("SELECT set_config('finance.owner_id', :owner, true)"),
            {"owner": str(DEMO)},
        )
        conn.execute(
            insert(AccountRow)
            .values(
                owner_id=DEMO,
                id=BROKERAGE,
                name=BROKERAGE_NAME,
                kind=AccountType.INVESTMENT.value,
                currency="USD",
                source="synthetic",
            )
            .on_conflict_do_nothing(index_elements=["owner_id", "id"])
        )
        conn.execute(
            insert(Observation).on_conflict_do_nothing(),
            [
                {
                    "owner_id": DEMO,
                    "account_id": BROKERAGE,
                    "currency": reported.value.currency,
                    "observed_at": reported.observed_at,
                    "as_of": reported.as_of,
                    "amount": reported.value.amount,
                }
                for reported in values()
            ],
        )
        for snapshot in snapshots():
            record_holdings(conn, snapshot)
