"""What investment accounts hold and how that explains their reported values.

One account in ADR 0010, and all of them together in ADR 0061.
"""

from dataclasses import replace
from datetime import UTC, date, datetime, time
from decimal import Decimal
from fractions import Fraction
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from financial_core import accounts as core
from financial_core import investments
from pydantic import BaseModel, Field
from sqlalchemy import Connection, Row, select

from database.balances import accounts_on, latest_balances, shown_balances
from database.holdings import load_all_holdings, load_holdings
from database.models import AccountRow, Observation

from .accounts import NOT_FOUND, Access, today
from .demo import DemoAccess
from .transactions import SIGN_IN

router = APIRouter(prefix="/v1", responses={503: {"description": "Unavailable"}})

SHARE = (
    "Decimal string rounded to six places. Part of the valued holdings, not of "
    "the account value. Null when their total is zero or negative. Negative for a "
    "short position or margin debt, so others can exceed 1."
)

_Status = Literal["valued", "unpriced", "unsupported"]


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
    status: _Status = Field(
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


def _account_value(entry: Row[Any]) -> AccountValue:
    return AccountValue(
        amount=None if entry.amount is None else _decimal(entry.amount),
        as_of=entry.as_of,
        observed_at=entry.observed_at,
    )


def _holdings(
    snapshot: investments.HoldingsSnapshot,
    account_value: investments.AccountValue | None,
) -> ReportedHoldings:
    result = investments.allocate(snapshot, account_value)
    shares = {s.security.id if s.security else None: s.share for s in result.slices}
    unpriced = {p.security.id for p in result.unpriced}

    def position(held: investments.Position) -> HeldPosition:
        security = held.security
        status: _Status = "unsupported"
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
        reported = _account_value(entry)
    snapshot = load_holdings(conn, owner, account_id)
    return AccountHoldings(
        account_id=account_id,
        currency=currency,
        account_value=reported,
        holdings=None if snapshot is None else _holdings(snapshot, value),
    )


class PortfolioAccount(BaseModel):
    account_id: UUID
    name: str
    institution_name: str | None
    currency: str
    account_value: AccountValue | None = Field(
        description="As in the account's own holdings, in its own currency."
    )
    holdings_as_of: datetime | None = Field(
        description="Null when its holdings were never fully reported."
    )
    status: Literal["counted", "no_value", "unsupported"] = Field(
        description=(
            "Whether the portfolio's value includes it. Nothing of an unsupported one "
            "is included, because it is in another currency. The holdings of one "
            "without a value are listed all the same."
        )
    )


class PositionPart(BaseModel):
    account_id: UUID
    as_of: datetime = Field(description="When this account's holdings were true.")
    quantity: str
    price: Price | None
    value: Price | None


class PortfolioPosition(HeldPosition):
    """The same security in one or more accounts.

    One security has several rows when a sum could misstate it: positions without a
    price, in another currency or below zero stay apart from the others.
    """

    price: Price | None = Field(
        description="Null when unknown, and when the accounts have different prices."
    )
    parts: list[PositionPart] = Field(description="At least one, for each account.")


class CashPart(BaseModel):
    account_id: UUID
    as_of: datetime
    amount: str


class PortfolioCash(HeldCash):
    parts: list[CashPart]


class Portfolio(BaseModel):
    currency: Literal["USD"] = "USD"
    value: str | None = Field(
        description=(
            "Every active investment account's latest reported value once, where it is "
            "known and in this currency. Null when none is. The accounts say what is "
            "missing."
        )
    )
    accounts: list[PortfolioAccount]
    positions: list[PortfolioPosition]
    cash: PortfolioCash | None = Field(description="Null when no account reported it.")
    cash_unavailable: list[UUID] = Field(
        description="Accounts whose holdings came without cash."
    )
    valued: str | None = Field(
        description=(
            "Cash and valued positions together, which the shares are of. This "
            "explains the value. Never add it to that value or use it instead."
        )
    )
    coverage: str | None = Field(
        description=(
            "valued divided by the value, rounded to six places. Null when an "
            "account's value is missing, the value is zero or negative, or valued is "
            "negative."
        )
    )


def _status(position: investments.CombinedPosition) -> _Status:
    if position.value is None:
        return "unpriced"
    return "valued" if position.value.currency == "USD" else "unsupported"


def _portfolio(conn: Connection, owner: UUID, *, demo: bool = False) -> Portfolio:
    day = today()
    accounts = [
        account
        for account in accounts_on(conn, owner, day, demo=demo)
        if account.kind == core.AccountType.INVESTMENT and account.archived_at is None
    ]
    entries = {row.account_id: row for row in conn.execute(latest_balances(owner, day))}
    labels = {
        row.id: row
        for row in conn.execute(
            select(AccountRow.id, AccountRow.name, AccountRow.institution_name).where(
                AccountRow.owner_id == owner
            )
        )
    }
    # Every balance is from the one statement that also tells its time. An account that
    # was removed since the first statement is not part of it any more.
    accounts = [
        replace(
            account,
            balance=entries[account.id].amount if account.id in entries else None,
        )
        for account in accounts
        if account.id in labels
    ]
    snapshots = load_all_holdings(conn, owner, [account.id for account in accounts])
    result = investments.combine_holdings(owner, accounts, snapshots.values())

    def shown(account: core.Account) -> PortfolioAccount:
        entry, snapshot = entries.get(account.id), snapshots.get(account.id)
        status: Literal["counted", "no_value", "unsupported"] = "counted"
        if account.currency != "USD":
            status = "unsupported"
        elif account.balance is None:
            status = "no_value"
        return PortfolioAccount(
            account_id=account.id,
            name=labels[account.id].name,
            institution_name=labels[account.id].institution_name,
            currency=account.currency,
            account_value=None if entry is None else _account_value(entry),
            holdings_as_of=None if snapshot is None else snapshot.as_of,
            status=status,
        )

    cash = None
    if result.cash_total is not None:
        cash = PortfolioCash(
            amount=_decimal(result.cash_total.amount),
            share=_ratio(result.cash_share),
            parts=[
                CashPart(
                    account_id=part.account_id,
                    as_of=part.as_of,
                    amount=_decimal(part.cash.amount),
                )
                for part in result.cash
            ],
        )
    total = result.reported.total
    return Portfolio(
        value=None if total is None else _decimal(total.amount),
        accounts=[shown(account) for account in accounts],
        positions=[
            PortfolioPosition(
                security_id=held.security.id,
                name=held.security.name,
                symbol=held.security.symbol,
                quantity=_decimal(held.quantity),
                price=_price(held.price),
                value=_price(held.value),
                share=_ratio(held.share),
                status=_status(held),
                parts=[
                    PositionPart(
                        account_id=part.account_id,
                        as_of=part.as_of,
                        quantity=_decimal(part.position.quantity),
                        price=_price(part.position.price),
                        value=_price(part.position.value),
                    )
                    for part in held.parts
                ],
            )
            for held in result.positions
        ],
        cash=cash,
        cash_unavailable=list(result.cash_unavailable),
        valued=None if result.valued is None else _decimal(result.valued.amount),
        coverage=_ratio(result.coverage),
    )


@router.get("/accounts/{account_id}/holdings", responses=SIGN_IN | NOT_FOUND)
def holdings(account_id: UUID, access: Access) -> AccountHoldings:
    """Read an investment account's latest holdings. Other accounts return 404."""
    return _read(*access, account_id)


@router.get("/demo/accounts/{account_id}/holdings", responses=NOT_FOUND)
def demo_holdings(account_id: UUID, access: DemoAccess) -> AccountHoldings:
    """Read the same for the synthetic owner, without signing in."""
    return _read(*access, account_id)


@router.get("/portfolio", responses=SIGN_IN)
def portfolio(access: Access) -> Portfolio:
    """Read all active investment accounts together, in USD."""
    return _portfolio(*access)


@router.get("/demo/portfolio")
def demo_portfolio(access: DemoAccess) -> Portfolio:
    """Read the same for the synthetic owner, without signing in."""
    return _portfolio(*access, demo=True)
