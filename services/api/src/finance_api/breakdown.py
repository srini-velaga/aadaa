"""Cash flow by category, period and vendor, with its change. See ADR 0041."""

from datetime import UTC, date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query
from financial_core.breakdown import (
    Interval,
    PeriodFlow,
    Share,
    breakdown,
    vendor_key,
    vendors,
)
from financial_core.ledger import SPENDING, Category, Transaction
from financial_core.merchants import MOST, top_merchants
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import Connection

from database.balances import accounts_on
from database.ledger import load_ledger
from database.sync import load_ledger_and_gaps

from .accounts import Access, today
from .demo import DemoAccess
from .overview import Amount, Flow, _text
from .transactions import SIGN_IN, LedgerRow

router = APIRouter(prefix="/v1", responses={503: {"description": "Unavailable"}})
PERIOD = "^[0-9]{4}(-(0[1-9]|1[0-2]|Q[1-4]))?$"


class BreakdownQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    interval: Interval = Interval.MONTH


class PeriodQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    period: str = Field(
        pattern=PERIOD, description="As the breakdown names it: 2026-03, 2026-Q1, 2026."
    )

    @property
    def interval(self) -> Interval:
        if "Q" in self.period:
            return Interval.QUARTER
        return Interval.MONTH if "-" in self.period else Interval.YEAR


class VendorsQuery(PeriodQuery):
    category: Category | Literal["uncategorized"] | UUID = Field(
        description="One that counts as spending, or the ID of one of the owner's own."
    )

    @field_validator("category")
    @classmethod
    def _spending(cls, category: Category | str | UUID) -> Category | str | UUID:
        counts = SPENDING | {Category.UNLINKED_CARDS}
        if isinstance(category, Category) and category not in counts:
            raise ValueError("Use a category that counts as spending")
        return category


class Compared(BaseModel):
    amount: str = Field(description="Negative when refunds exceed purchases.")
    before: Amount = Field(
        description="In the period before. Null when the two cannot be compared."
    )
    change: Amount = Field(description="Positive when more was spent than before.")


class SpentCategory(Compared):
    category: Category | UUID | None = Field(
        description=(
            "Null is uncategorized spending. An ID is one of the owner's own "
            "categories."
        )
    )


class IncomeSource(BaseModel):
    name: str | None
    amount: str = Field(description="Negative when more was taken back than paid.")


class Before(BaseModel):
    period: str
    end: date = Field(
        description=(
            "First day that the comparison leaves out. Within the period before while "
            "this one has not ended, so that both have the same days."
        )
    )
    spending: str
    change: str = Field(description="Positive when more was spent than before.")
    income: Amount = Field(
        description=(
            "In the same days. Null when an account with income begins too late to "
            "compare the two."
        )
    )
    income_change: Amount = Field(description="Positive when more came in.")
    net_change: Amount = Field(description="Positive when more was left over.")


class LateAccount(BaseModel):
    account_id: UUID
    first: date = Field(description="The day of its first posted transaction.")


class BreakdownPeriod(Flow):
    period: str = Field(description="YYYY-MM, YYYY-Q1 to YYYY-Q4, or YYYY.")
    start: date
    end: date = Field(description="First day after the period.")
    partial: bool = Field(
        description="True when one of its months is partial in the cash flow report."
    )
    sources: list[IncomeSource] = Field(description="Adds up to the income.")
    categories: list[SpentCategory] = Field(
        description=(
            "Largest first. Adds up to the spending. One that only the period before "
            "has is listed with zero."
        )
    )
    before: Before | None = Field(
        description=(
            "Null for the first period, after one without transactions, and when an "
            "account's transactions begin too late to compare the two."
        )
    )
    late: list[LateAccount] = Field(
        description=(
            "Accounts with income or spending in it that begin more than a week into "
            "it. What they had before is unknown, so its net is not what was kept."
        )
    )


class Breakdown(BaseModel):
    as_of: datetime = Field(description="When these figures were read.")
    currency: Literal["USD"] = "USD"
    interval: Interval
    periods: list[BreakdownPeriod] = Field(
        description=(
            "Oldest first, up to the latest with a transaction. At most 120 months."
        )
    )


class SpentVendor(Compared):
    name: str | None = Field(description="From its newest transaction.")
    key: str | None = Field(
        description=(
            "The same for every name of one merchant, as in GET /v1/watches. Null "
            "for a card that isn't linked and for one without a name."
        )
    )
    count: int = Field(description="Its transactions in both periods.")
    transactions: list[LedgerRow] = Field(
        description=(
            "The newest 50. Those before the start belong to the period before, and "
            "are here only when the two are compared."
        )
    )


class Vendors(BaseModel):
    as_of: datetime = Field(description="When these figures were read.")
    currency: Literal["USD"] = "USD"
    period: str
    start: date | None = Field(
        description="Null when the breakdown has no such period."
    )
    vendors: list[SpentVendor] = Field(
        description="Largest first. Adds up to the category in the breakdown."
    )


def _compared(share: Share) -> dict[str, str | None]:
    return {
        "amount": _text(share.amount),
        "before": _text(share.before),
        "change": _text(share.change),
    }


class Merchant(BaseModel):
    name: str
    amount: str = Field(description="Refunds lower it.")
    count: int = Field(description="Every transaction, with those not listed.")
    categories: list[Category | UUID | None] = Field(
        description="The one with the most spending first. Null is uncategorized."
    )
    transactions: list[LedgerRow] = Field(description="The newest first, at most 50.")


class Merchants(BaseModel):
    as_of: datetime
    currency: Literal["USD"] = "USD"
    period: str
    merchants: list[Merchant] = Field(
        description=(
            f"The {MOST} with the most spending, the largest first. Checks, cash, "
            "payments to a card that isn't linked and text that names nobody are left "
            "out."
        )
    )


def _own(access: tuple[Connection, UUID], interval: Interval) -> list[PeriodFlow]:
    ledger, decisions, unsaved = load_ledger_and_gaps(*access)
    accounts, day = accounts_on(*access, today()), datetime.now(UTC).date()
    return breakdown(
        access[1],
        accounts,
        ledger,
        decisions,
        interval,
        day,
        unsaved,
        last_day=today(),
    )


def _sample(access: tuple[Connection, UUID], interval: Interval) -> list[PeriodFlow]:
    ledger, decisions = load_ledger(*access, demo=True)
    accounts = accounts_on(*access, today(), demo=True)
    day = datetime.now(UTC).date()
    return breakdown(
        access[1], accounts, ledger, decisions, interval, day, last_day=today()
    )


def _before(period: PeriodFlow, earlier: PeriodFlow | None) -> Before | None:
    spent, was = period.spending, period.spending_before
    if earlier is None or spent is None or was is None or not period.compared_until:
        return None
    income, received = period.income, period.income_before
    more = None if income is None or received is None else income - received
    return Before.model_validate(
        {
            "period": earlier.label,
            "end": period.compared_until,
            "spending": _text(was),
            "change": _text(spent - was),
            "income": _text(received),
            "income_change": _text(more),
            "net_change": None if more is None else _text(more - (spent - was)),
        }
    )


def _breakdown(interval: Interval, periods: list[PeriodFlow]) -> Breakdown:
    def shown(period: PeriodFlow, earlier: PeriodFlow | None) -> BreakdownPeriod:
        income, spent = period.income, period.spending
        net = None if income is None or spent is None else income - spent
        return BreakdownPeriod(
            period=period.label,
            start=period.start,
            end=period.end,
            partial=period.partial,
            income=_text(income),
            spending=_text(spent),
            net=_text(net),
            sources=[
                IncomeSource.model_validate({"name": name, "amount": _text(amount)})
                for name, amount in period.sources
            ],
            categories=[
                SpentCategory.model_validate({"category": category, **_compared(share)})
                for category, share in period.categories
            ],
            before=_before(period, earlier),
            late=[
                LateAccount(account_id=account_id, first=first)
                for account_id, first in period.late
            ],
        )

    return Breakdown(
        as_of=datetime.now(UTC),
        interval=interval,
        periods=[
            shown(period, earlier)
            for period, earlier in zip(periods, [None, *periods], strict=False)
        ],
    )


def _rows(transactions: tuple[Transaction, ...]) -> list[LedgerRow]:
    return [
        LedgerRow.model_validate(
            {
                "id": row.id,
                "account_id": row.account_id,
                "posted_on": row.posted_on,
                "merchant": row.merchant,
                "amount": _text(row.amount),
                "currency": row.amount.currency,
            }
        )
        for row in transactions
    ]


def _merchants(query: PeriodQuery, periods: list[PeriodFlow]) -> Merchants:
    period = next((p for p in periods if p.label == query.period), None)
    return Merchants(
        as_of=datetime.now(UTC),
        period=query.period,
        merchants=[
            Merchant(
                name=merchant.name,
                amount=str(_text(merchant.amount)),
                count=merchant.count,
                categories=list(merchant.categories),
                transactions=_rows(merchant.transactions),
            )
            for merchant in (top_merchants(period) if period else [])
        ],
    )


def _vendors(query: VendorsQuery, periods: list[PeriodFlow]) -> Vendors:
    period = next((p for p in periods if p.label == query.period), None)
    category = None if query.category == "uncategorized" else query.category
    return Vendors(
        as_of=datetime.now(UTC),
        period=query.period,
        start=period.start if period else None,
        vendors=[
            SpentVendor.model_validate(
                {
                    "name": vendor.name,
                    "key": None
                    if category == Category.UNLINKED_CARDS
                    else vendor_key(vendor.name),
                    "count": vendor.count,
                    **_compared(vendor.share),
                    "transactions": _rows(vendor.transactions),
                }
            )
            for vendor in (vendors(period, category) if period else [])
        ],
    )


@router.get("/cash-flow/breakdown", responses=SIGN_IN)
def cash_flow_breakdown(
    access: Access, query: Annotated[BreakdownQuery, Query()]
) -> Breakdown:
    """Read where money came from and went, with the change from the period before."""
    return _breakdown(query.interval, _own(access, query.interval))


@router.get("/cash-flow/vendors", responses=SIGN_IN)
def cash_flow_vendors(
    access: Access, query: Annotated[VendorsQuery, Query()]
) -> Vendors:
    """Read who the spending of one category went to in one period."""
    return _vendors(query, _own(access, query.interval))


@router.get("/cash-flow/merchants", responses=SIGN_IN)
def cash_flow_merchants(
    access: Access, query: Annotated[PeriodQuery, Query()]
) -> Merchants:
    """Read who most of the spending in one period went to."""
    return _merchants(query, _own(access, query.interval))


@router.get("/demo/cash-flow/breakdown")
def demo_cash_flow_breakdown(
    access: DemoAccess, query: Annotated[BreakdownQuery, Query()]
) -> Breakdown:
    """The breakdown of the synthetic owner. No sign-in is needed."""
    return _breakdown(query.interval, _sample(access, query.interval))


@router.get("/demo/cash-flow/vendors")
def demo_cash_flow_vendors(
    access: DemoAccess, query: Annotated[VendorsQuery, Query()]
) -> Vendors:
    """The vendors of the synthetic owner. No sign-in is needed."""
    return _vendors(query, _sample(access, query.interval))


@router.get("/demo/cash-flow/merchants")
def demo_cash_flow_merchants(
    access: DemoAccess, query: Annotated[PeriodQuery, Query()]
) -> Merchants:
    """The merchants of the synthetic owner. No sign-in is needed."""
    return _merchants(query, _sample(access, query.interval))
