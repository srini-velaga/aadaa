"""An investment account's holdings and how they explain its reported value."""

from datetime import UTC, date, datetime, time
from decimal import Decimal
from fractions import Fraction
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from financial_core import accounts as core
from financial_core import investments
from pydantic import BaseModel, Field
from sqlalchemy import Connection, select

from database.balances import shown_balances
from database.holdings import load_holdings
from database.models import AccountRow, Observation

from .accounts import NOT_FOUND, Access
from .demo import DemoAccess
from .transactions import SIGN_IN

router = APIRouter(prefix="/v1", responses={503: {"description": "Unavailable"}})

SHARE = (
    "Decimal string rounded to six places. Part of the valued holdings, not of "
    "the account value. Null when their total is zero or negative. Negative for a "
    "short position or margin debt, so others can exceed 1."
)


class Price(BaseModel):
    amount: str
    currency: str


class HeldPosition(BaseModel):
    security_id: UUID
    name: str
    symbol: str | None = Field(description="Only a label. It can be reused.")
    quantity: str = Field(description="Exact decimal string. Negative when short.")
    price: Price | None = Field(description="Per single unit. Null when unknown.")
    value: Price | None = Field(description="Null when there is no price, never zero.")
    share: str | None = Field(description=SHARE)
    status: Literal["valued", "unpriced", "unsupported"] = Field(
        description=(
            "Only valued positions have a share. An unsupported one is priced in a "
            "currency other than the account's, and no exchange rate is assumed."
        )
    )


class HeldCash(BaseModel):
    amount: str = Field(description="In the account currency. Negative is owed.")
    share: str | None = Field(description=SHARE)


class ReportedHoldings(BaseModel):
    as_of: datetime = Field(description="When the holdings were true.")
    positions: list[HeldPosition]
    cash: HeldCash | None = Field(description="Null when it was not reported.")
    valued: str | None = Field(
        description=(
            "Cash and valued positions together, in the account currency. This "
            "explains the account value. Never add it to that value or use it instead."
        )
    )
    coverage: str | None = Field(
        description=(
            "valued divided by the account value, rounded to six places. Show it "
            "wherever shares are shown. Above 1 means that the two disagree. Null when "
            "the account value is missing, zero or negative, or valued is negative."
        )
    )


class AccountValue(BaseModel):
    amount: str | None = Field(description="Null means unknown, never zero.")
    as_of: date = Field(description="Calendar date the value applies to.")
    observed_at: datetime = Field(description="When this entry was saved.")


class AccountHoldings(BaseModel):
    account_id: UUID
    currency: str
    account_value: AccountValue | None = Field(
        description=(
            "The latest total the brokerage reported, the only figure that belongs in "
            "net worth. Null when none was ever saved. Its date can differ from the "
            "date of the holdings."
        )
    )
    holdings: ReportedHoldings | None = Field(
        description="Null when never fully reported, which is not the same as empty."
    )


def _decimal(value: Decimal) -> str:
    return format(value, "f")


def _price(value: core.Money | None) -> Price | None:
    if value is None:
        return None
    return Price(amount=_decimal(value.amount), currency=value.currency)


def _ratio(value: Fraction | None) -> str | None:
    return None if value is None else format(value, "z.6f")


def _holdings(
    snapshot: investments.HoldingsSnapshot,
    account_value: investments.AccountValue | None,
) -> ReportedHoldings:
    result = investments.allocate(snapshot, account_value)
    shares = {s.security.id if s.security else None: s.share for s in result.slices}
    unpriced = {p.security.id for p in result.unpriced}

    def position(held: investments.Position) -> HeldPosition:
        security = held.security
        status: Literal["valued", "unpriced", "unsupported"] = "unsupported"
        if security.id in shares:
            status = "valued"
        elif security.id in unpriced:
            status = "unpriced"
        return HeldPosition(
            security_id=security.id,
            name=security.name,
            symbol=security.symbol,
            quantity=_decimal(held.quantity),
            price=_price(held.price),
            value=_price(held.value),
            share=_ratio(shares.get(security.id)),
            status=status,
        )

    cash = None
    if snapshot.cash is not None:
        cash = HeldCash(
            amount=_decimal(snapshot.cash.amount), share=_ratio(shares[None])
        )
    return ReportedHoldings(
        as_of=result.as_of,
        positions=[position(held) for held in snapshot.positions],
        cash=cash,
        valued=None if result.valued is None else _decimal(result.valued.amount),
        coverage=_ratio(result.coverage),
    )


def _read(conn: Connection, owner: UUID, account_id: UUID) -> AccountHoldings:
    currency = conn.scalar(
        select(AccountRow.currency).where(
            AccountRow.owner_id == owner,
            AccountRow.id == account_id,
            AccountRow.kind == core.AccountType.INVESTMENT.value,
        )
    )
    if currency is None:
        raise HTTPException(404, "Investment account not found")
    entry = conn.execute(
        shown_balances(owner).where(Observation.account_id == account_id).limit(1)
    ).one_or_none()
    reported = value = None
    if entry is not None:
        amount = None if entry.amount is None else core.Money(entry.amount, currency)
        day = datetime.combine(entry.as_of, time(), UTC)
        value = investments.AccountValue(owner, account_id, day, amount)
        reported = AccountValue(
            amount=None if amount is None else _decimal(amount.amount),
            as_of=entry.as_of,
            observed_at=entry.observed_at,
        )
    snapshot = load_holdings(conn, owner, account_id)
    return AccountHoldings(
        account_id=account_id,
        currency=currency,
        account_value=reported,
        holdings=None if snapshot is None else _holdings(snapshot, value),
    )


@router.get("/accounts/{account_id}/holdings", responses=SIGN_IN | NOT_FOUND)
def holdings(account_id: UUID, access: Access) -> AccountHoldings:
    """Read an investment account's latest holdings. Other accounts return 404."""
    return _read(*access, account_id)


@router.get("/demo/accounts/{account_id}/holdings", responses=NOT_FOUND)
def demo_holdings(account_id: UUID, access: DemoAccess) -> AccountHoldings:
    """Read the same for the synthetic owner, without signing in."""
    return _read(*access, account_id)
