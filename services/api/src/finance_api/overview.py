"""Net worth and monthly cash flow with their gaps.

See ADRs 0007, 0011, 0019 and 0038.
"""

import re
from collections.abc import Collection, Iterable, Mapping
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from itertools import pairwise
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Query
from financial_core.accounts import Account, Money
from financial_core.cash_flow import TransferDecision, TransferPair
from financial_core.estimates import PostedTotal, estimated_history
from financial_core.ledger import Category, Transaction, Unsaved
from financial_core.overview import (
    DatedBalance,
    DayTotals,
    monthly_cash_flow,
    net_worth_by_day,
    net_worth_change,
    next_month,
)
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, WithJsonSchema
from sqlalchemy import Connection

from database.balances import (
    accounts_on,
    posted_in_bank_accounts,
    shown_balances,
)
from database.ledger import load_ledger
from database.linking import Copy, possible_copies
from database.sync import load_ledger_and_gaps, unsaved_transactions

from .accounts import Access, Day, _invalid, today
from .connections import stale_balances
from .demo import DemoAccess
from .transactions import SIGN_IN, LedgerRow, TransferAnswer

router = APIRouter(prefix="/v1", responses={503: {"description": "Unavailable"}})
EARLIEST = date(1900, 1, 1)
MAX_DAYS, MAX_MONTHS = 400, 120


def _first_day(value: object) -> date:
    if isinstance(value, str) and re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", value):
        if value >= f"{EARLIEST:%Y-%m}":
            return date.fromisoformat(value + "-01")
    raise ValueError("Use a calendar month written as YYYY-MM, from 1900 onwards")


Month = Annotated[
    date,
    BeforeValidator(_first_day),
    WithJsonSchema({"type": "string", "pattern": "^[0-9]{4}-(0[1-9]|1[0-2])$"}),
]


class OverviewRange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start: Day | None = Field(
        None,
        ge=EARLIEST,
        description=(
            "First date to include. Defaults to the start of the same month a year "
            "before the last date."
        ),
    )
    end: Day | None = Field(
        None,
        ge=EARLIEST,
        description=(
            "First date to leave out. Defaults to the day after the latest balance "
            "or archived account."
        ),
    )
    interval: Literal["day", "month"] = "month"


class CashFlowRange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start: Month | None = Field(
        None,
        description="First month to include. Defaults to 12 months before the end.",
    )
    end: Month | None = Field(
        None,
        description=(
            "First month to leave out. Defaults to the month after the latest "
            "transaction."
        ),
    )


Amount = Annotated[
    str | None, Field(description="Exact decimal string. Null means unknown, not zero.")
]


class Coverage(BaseModel):
    included: int = Field(description="Accounts that the figures include.")
    total: int = Field(description="Included, unavailable and unsupported accounts.")
    unavailable: list[UUID] = Field(description="Accounts without data to include.")
    unsupported: list[UUID] = Field(
        description="Accounts left out because they are not in this currency."
    )


class DataWarning(BaseModel):
    code: Literal[
        "missing_balances",
        "stale_balances",
        "possible_copies",
        "missing_transactions",
        "unsaved_transactions",
        "unsupported_currency",
        "unknown_periods",
        "change_unavailable",
        "percent_unavailable",
        "transactions_left_out",
        "left_out_by_owner",
        "transfers_to_review",
        "transfers_not_listed",
        "transfer_answers_not_applied",
    ]
    message: str
    account_ids: list[UUID] = []
    transaction_ids: list[UUID] = []


class Report(BaseModel):
    as_of: datetime = Field(description="When these figures were read.")
    currency: Literal["USD"] = "USD"
    coverage: Coverage
    warnings: list[DataWarning]


class PointChange(BaseModel):
    amount: Amount = Field(
        description="Null unless both days are known and total the same accounts."
    )
    percent: Amount = Field(
        description=(
            "Rounded to two decimals, so 12.5% is 12.50. Also null when the earlier "
            "total is zero or negative."
        )
    )


class Change(PointChange):
    since: date = Field(description="The day before the range starts.")
    baseline: Amount


class NetWorthPoint(BaseModel):
    period: str = Field(description="YYYY-MM for months and YYYY-MM-DD for days.")
    day: date = Field(description="The day this total applies to.")
    amount: Amount
    partial: bool = Field(
        description=(
            "True when an account is left out, or an included one has bank "
            "transactions that could not be saved."
        )
    )
    change: PointChange = Field(
        description=(
            "Change from the day of the entry before. The first entry is compared with "
            "the day before the range."
        )
    )
    change_to_end: PointChange = Field(
        description="Change from this day to the last in range."
    )


class EstimatedPointChange(PointChange):
    estimated: bool = Field(description="True when either of the two days is.")


class EstimatedPoint(NetWorthPoint):
    estimated: bool = Field(
        description="True when a balance in it is worked out from transactions."
    )
    change: EstimatedPointChange
    change_to_end: EstimatedPointChange


class EstimatedChange(EstimatedPointChange):
    since: date = Field(description="The first day that has the same accounts.")
    baseline: str


class EstimatedHistory(BaseModel):
    """The days before a bank's first balance, worked out from its transactions.

    It follows the accounts that count on the last day. Where the reported history has
    an amount, this one can differ, because it leaves other accounts out.
    """

    covers: Literal["net_worth", "cash_and_cards"] = Field(
        description=(
            "Cash minus cards when an account that is left out would start in the "
            "middle, such as investments. Name it so, and never net worth."
        )
    )
    left_out: list[UUID] = Field(
        description=(
            "Accounts that count on the last day and whose earlier balances are not "
            "known. No day here includes them."
        )
    )
    reported_from: date = Field(
        description="From this day on, every balance is a reported one."
    )
    change: EstimatedChange | None = Field(
        description="Null when no earlier day in range can be compared with the last."
    )
    history: list[EstimatedPoint] = Field(
        description=(
            "The same periods as the reported history. A change is null where an "
            "account starts, so draw no line across that."
        )
    )


class Overview(Report):
    day: date = Field(description="The day the totals apply to, the last in range.")
    oldest_balance: date | None = Field(
        description="Date of the oldest balance that is included."
    )
    net_worth: Amount
    assets: Amount
    debts: Amount = Field(description="Positive when money is owed.")
    change: Change
    interval: Literal["day", "month"]
    history: list[NetWorthPoint] = Field(description="From known balances only.")
    estimated_history: EstimatedHistory | None = Field(
        description=(
            "To show in place of the history. Null when no period in range has an "
            "estimate, and always in the demo."
        )
    )


class ExcludedRow(LedgerRow):
    reason: Literal[
        "pending",
        "unsupported_currency",
        "one_sided_transfer",
        "uncategorized",
        "not_counted_category",
        "left_out_by_owner",
    ]


class Transfer(BaseModel):
    outflow: LedgerRow
    inflow: LedgerRow
    accepted: TransferAnswer


class CategorySpending(BaseModel):
    category: Category | UUID | None = Field(
        description=(
            "Null is uncategorized spending. An ID is one of the owner's own "
            "categories."
        )
    )
    amount: str = Field(description="Negative when refunds exceed purchases.")


class Flow(BaseModel):
    income: Amount
    spending: Amount = Field(description="Positive when money is spent.")
    net: Amount


class MonthlyFlow(Flow):
    period: str = Field(description="YYYY-MM")
    partial: bool = Field(
        description=(
            "True when the month is unknown or unfinished, an account does not cover "
            "it, or a transaction in it was left out or could not be saved. The "
            "owner's own choice to leave one out does not count as a gap."
        )
    )


class CashFlow(Report):
    total: Flow
    months: list[MonthlyFlow]
    categories: list[CategorySpending] = Field(
        description="Spending in the whole range, largest first. Adds up to the total."
    )
    excluded: list[ExcludedRow] = Field(
        description="Transactions in the range that no total counts."
    )
    matched_transfers: list[Transfer] = Field(
        description="Moves between the owner's accounts, which no total counts."
    )
    transfers_to_review: list[Transfer] = Field(
        description=(
            "Possible transfers. A side with an income or spending category still "
            "counts until the owner accepts the match. One that is accepted already is "
            "back because another answer claims the same transaction."
        )
    )
    cards_to_review: int = Field(
        description=(
            "Cards that aren't linked and wait for an answer, in all of the history "
            "and not only this range. Their purchases are missing from spending."
        )
    )
    separate_transfers: list[Transfer] = Field(
        description=(
            "Pairs with an answer that are no transfer. The owner rejected them, or "
            "accepted them before one side changed."
        )
    )


def _text(amount: Money | None) -> str | None:
    if amount is None:
        return None
    # Negating a zero balance leaves a sign that would read as "-0.00".
    value = amount.amount if amount.amount else amount.amount.copy_abs()
    return format(value, "f")


def _percent(ratio: Fraction | None) -> str | None:
    if ratio is None:
        return None
    return format(Decimal(f"{round(ratio * 10_000)}E-2"), "f")


def _future(value: date | None) -> bool:
    return value is not None and value > today()


def _warn(
    code: str, items: Collection[object], one: str, many: str, **ids: Iterable[UUID]
) -> list[DataWarning]:
    """Warn about the items, if there are any, with their number in the message."""
    if not items:
        return []
    message = (one if len(items) == 1 else many).format(len(items))
    listed = {name: list(values) for name, values in ids.items()}
    return [DataWarning.model_validate({"code": code, "message": message, **listed})]


def _unsupported(account_ids: Collection[UUID]) -> list[DataWarning]:
    return _warn(
        "unsupported_currency",
        account_ids,
        "{} account is not in USD and is left out.",
        "{} accounts are not in USD and are left out.",
        account_ids=account_ids,
    )


def _possible_copies(copies: Collection[Copy]) -> list[DataWarning]:
    return _warn(
        "possible_copies",
        copies,
        "{} account is left out because it may be a copy of one you already have.",
        "{} accounts are left out because they may be copies of ones you already have.",
        account_ids=dict.fromkeys(i for copy in copies for i in copy.may_be),
    )


def _coverage(
    included: Collection[UUID],
    unavailable: Collection[UUID],
    unsupported: Collection[UUID],
) -> Coverage:
    return Coverage(
        included=len(included),
        total=len(included) + len(unavailable) + len(unsupported),
        unavailable=list(unavailable),
        unsupported=list(unsupported),
    )


def _periods(start: date, end: date, interval: str) -> dict[str, date]:
    """Each period's label and its last day inside the range."""
    if interval == "day":
        count = (end - start).days
        days = [start + timedelta(days=i) for i in range(count)]
        return {day.isoformat(): day for day in days}
    periods = {}
    first = start
    while first < end:
        after = next_month(first)
        periods[f"{first:%Y-%m}"] = min(after, end) - timedelta(days=1)
        first = after
    return periods


def _overview_range(
    query: OverviewRange, accounts: list[Account], balances: list[DatedBalance]
) -> tuple[date, date]:
    if _future(query.start):
        raise _invalid("query", "start", "The range cannot reach into the future")
    end = query.end
    if end is None:
        # The day an account was archived is the first that leaves it out. One that a
        # bank's account continues ends with a balance there.
        archived = [
            a.archived_at.astimezone(UTC).date()
            for a in accounts
            if a.archived_at and not a.continued_by
        ]
        dates = [b.as_of for b in balances] + archived
        latest = min(max(dates, default=datetime.now(UTC).date()), today())
        end = max(latest, query.start or EARLIEST) + timedelta(days=1)
    last = end - timedelta(days=1)
    if _future(last):
        raise _invalid("query", "end", "The range cannot reach into the future")
    start = query.start or date(max(last.year - 1, EARLIEST.year), last.month, 1)
    if end <= start:
        raise _invalid("query", "end", "The end date must be after the start date")
    if query.interval == "day" and (end - start).days > MAX_DAYS:
        raise _invalid("query", "interval", f"Use months above {MAX_DAYS} days")
    if (last.year - start.year) * 12 + last.month - start.month >= MAX_MONTHS:
        raise _invalid("query", "start", f"Use at most {MAX_MONTHS} months")
    return start, end


def _change(earlier: DayTotals, later: DayTotals) -> PointChange:
    change = net_worth_change(earlier, later)
    return PointChange(amount=_text(change.amount), percent=_percent(change.percent))


def _change_warning(before: DayTotals, now: DayTotals) -> list[DataWarning]:
    change = net_worth_change(before, now)
    if change.percent is not None:
        return []
    differ = sorted(before.included ^ now.included)
    if change.amount is not None:
        code = "percent_unavailable"
        reason = "The percentage is left out because net worth was zero or negative"
        message = f"{reason} at the start."
    elif differ:
        code = "change_unavailable"
        message = (
            "The change is left out because the start and the end of this range "
            "include different accounts."
        )
    else:
        code = "change_unavailable"
        message = (
            "The change is left out because a balance is missing at the start or the "
            "end of this range."
        )
    ids = differ if change.amount is None else []
    return _warn(code, [change], message, message, account_ids=ids)


def _estimated_change(earlier: DayTotals, later: DayTotals) -> EstimatedPointChange:
    return EstimatedPointChange(
        **_change(earlier, later).model_dump(),
        estimated=bool(earlier.estimated or later.estimated),
    )


def _estimated_history(
    owner: UUID,
    accounts: list[Account],
    balances: list[DatedBalance],
    posted: Collection[PostedTotal],
    since: date,
    periods: Mapping[str, date],
    gaps: Collection[UUID | None],
) -> EstimatedHistory | None:
    days = [since, *periods.values()]
    found = estimated_history(owner, accounts, balances, posted, days)
    if found is None:
        return None
    now, first, change = found.days[-1], found.since, None
    if first is not None and (baseline := _text(first.total)) is not None:
        compared = _estimated_change(first, now).model_dump()
        change = EstimatedChange(since=first.day, baseline=baseline, **compared)
    return EstimatedHistory(
        covers=found.covers.value,
        left_out=list(found.left_out),
        reported_from=found.reported_from,
        change=change,
        history=[
            EstimatedPoint(
                **_point(period, total, gaps),
                estimated=bool(total.estimated),
                change=_estimated_change(previous, total),
                change_to_end=_estimated_change(total, now),
            )
            for period, (previous, total) in zip(
                periods, pairwise(found.days), strict=True
            )
        ],
    )


def _point(
    period: str, total: DayTotals, gaps: Collection[UUID | None]
) -> dict[str, Any]:
    return {
        "period": period,
        "day": total.day,
        "amount": _text(total.trend),
        "partial": total.partial or not total.included.isdisjoint(gaps),
    }


def dated_balances(conn: Connection, owner: UUID) -> list[DatedBalance]:
    return [
        DatedBalance(row.account_id, row.as_of, row.amount)
        for row in conn.execute(shown_balances(owner))
    ]


def _overview(
    conn: Connection,
    owner: UUID,
    query: OverviewRange,
    stale: Mapping[UUID, date] | None = None,
    unsaved: Collection[Unsaved] = (),
    copies: Collection[Copy] = (),
    demo: bool = False,
) -> Overview:
    """Pass the day of the last reading for each account whose balance is stale."""
    as_of = datetime.now(UTC)
    # Accounts come second. One added in between is harmless, but a balance whose
    # account is missing is not.
    balances = dated_balances(conn, owner)
    accounts = accounts_on(conn, owner, today(), demo=demo)
    posted = [] if demo else posted_in_bank_accounts(conn, owner)
    start, end = _overview_range(query, accounts, balances)
    since = start - timedelta(days=1)
    periods = _periods(start, end, query.interval)
    before, *totals = net_worth_by_day(
        owner, accounts, balances, [since, *periods.values()]
    )
    now = totals[-1]
    # A range that ends before the last reading counts an earlier, settled balance.
    outdated = [
        account_id
        for account_id, last in (stale or {}).items()
        if account_id in now.included and last <= now.day
    ]
    # Balances do not depend on transactions, but no total may look complete then.
    gaps = {account_id for gap in unsaved for account_id, _ in gap.places}
    incomplete = sorted(now.included & gaps)
    history = [
        NetWorthPoint(
            **_point(period, total, gaps),
            change=_change(previous, total),
            change_to_end=_change(total, now),
        )
        for period, (previous, total) in zip(
            periods, pairwise([before, *totals]), strict=True
        )
    ]
    return Overview(
        as_of=as_of,
        coverage=_coverage(now.included, now.unavailable, now.unsupported),
        warnings=[
            *_warn(
                "missing_balances",
                now.unavailable,
                "{} account has no known balance and is left out.",
                "{} accounts have no known balance and are left out.",
                account_ids=now.unavailable,
            ),
            *_warn(
                "stale_balances",
                outdated,
                "{} account has not been updated recently. Its last balance counts.",
                "{} accounts have not been updated recently. Their last balances "
                "count.",
                account_ids=outdated,
            ),
            *_warn(
                "unsaved_transactions",
                incomplete,
                "{} account has bank transactions that could not be saved. Its balance "
                "comes from the bank and is included.",
                "{} accounts have bank transactions that could not be saved. Their "
                "balances come from the bank and are included.",
                account_ids=incomplete,
            ),
            *_possible_copies(copies),
            *_unsupported(now.unsupported),
            *_warn(
                "unknown_periods",
                [point for point in history if point.amount is None],
                "Net worth is unknown in {} period of this range.",
                "Net worth is unknown in {} periods of this range.",
            ),
            *_change_warning(before, now),
        ],
        day=now.day,
        oldest_balance=now.oldest_balance,
        net_worth=_text(now.total),
        assets=_text(now.assets),
        debts=_text(now.debts),
        change=Change(
            since=since,
            baseline=_text(before.trend),
            **_change(before, now).model_dump(),
        ),
        interval=query.interval,
        history=history,
        estimated_history=_estimated_history(
            owner, accounts, balances, posted, since, periods, gaps
        ),
    )


def _months(
    query: CashFlowRange, rows: list[Transaction], unsaved: Iterable[Unsaved]
) -> list[date]:
    if _future(query.start):
        raise _invalid("query", "start", "The range cannot reach into the future")
    end = query.end
    if end is None:
        dates = [row.posted_on for row in rows]
        dates += [day for gap in unsaved for _, day in gap.places if day]
        latest = min(max(dates, default=datetime.now(UTC).date()), today())
        end = next_month(max(latest, query.start or EARLIEST))
    if end > next_month(today()):
        raise _invalid("query", "end", "The range cannot reach into the future")
    start = query.start or max(date(end.year - 1, end.month, 1), EARLIEST)
    if end <= start:
        raise _invalid("query", "end", "The end month must be after the start month")
    months = [start]
    while (month := next_month(months[-1])) < end:
        months.append(month)
        if len(months) > MAX_MONTHS:
            raise _invalid("query", "start", f"Use at most {MAX_MONTHS} months")
    return months


def _cash_flow(
    conn: Connection,
    owner: UUID,
    query: CashFlowRange,
    ledger: list[Transaction],
    decisions: list[TransferDecision],
    unsaved: Collection[Unsaved] = (),
    copies: Collection[Copy] = (),
    demo: bool = False,
) -> CashFlow:
    as_of = datetime.now(UTC)
    accounts = accounts_on(conn, owner, today(), demo=demo)
    months = _months(query, ledger, unsaved)
    report = monthly_cash_flow(
        owner, accounts, ledger, decisions, months, as_of.date(), unsaved
    )
    incomplete = {
        account_id
        for gap in report.unsaved
        for account_id, _ in gap.places
        if account_id
    }
    finish = next_month(months[-1])
    # An account whose transactions in the range could not be saved does have some.
    unsaved_here = {
        account_id
        for gap in report.unsaved
        for account_id, day in gap.places
        if day is None or months[0] <= day < finish
    }
    silent = [i for i in report.unavailable if i not in unsaved_here]
    rows = {row.id: row for row in ledger}
    answers = {decision.pair: decision.accepted for decision in decisions}
    period = report.period

    def fields(row_id: UUID) -> dict[str, Any]:
        row = rows[row_id]
        return {
            "id": row.id,
            "account_id": row.account_id,
            "posted_on": row.posted_on,
            "merchant": row.merchant,
            "amount": _text(row.amount),
            "currency": row.amount.currency,
        }

    def transfers(pairs: Iterable[TransferPair]) -> list[Transfer]:
        return [
            Transfer(
                outflow=LedgerRow(**fields(pair.outflow_id)),
                inflow=LedgerRow(**fields(pair.inflow_id)),
                accepted=answers.get(pair),
            )
            for pair in pairs
        ]

    excluded = [
        ExcludedRow.model_validate({**fields(row_id), "reason": reason})
        for reason, row_ids in (
            ("pending", period.pending),
            ("unsupported_currency", period.unsupported),
            ("one_sided_transfer", period.one_sided),
            ("uncategorized", period.unclassified),
            ("not_counted_category", period.not_counted),
            ("left_out_by_owner", period.left_out),
        )
        for row_id in row_ids
    ]
    excluded.sort(key=lambda row: (row.posted_on, row.id), reverse=True)
    chosen = [row.id for row in excluded if row.reason == "left_out_by_owner"]
    # These two kinds do not count on purpose, so nothing is missing.
    settled = ("left_out_by_owner", "not_counted_category")
    uncounted = [row.id for row in excluded if row.reason not in settled]

    review = transfers(period.transfers.review)
    joined = {*period.transfers.matched, *period.transfers.review}
    separate = [
        pair
        for pair in answers
        if pair not in joined
        and pair.outflow_id in rows
        and pair.inflow_id in rows
        and any(
            months[0] <= rows[row_id].posted_on < finish
            for row_id in (pair.outflow_id, pair.inflow_id)
        )
    ]
    ignored = [
        row_id
        for answer in period.transfers.unapplied
        for row_id in (answer.pair.outflow_id, answer.pair.inflow_id)
        if row_id in rows and months[0] <= rows[row_id].posted_on < finish
    ]

    def flow(total: Any) -> dict[str, str | None]:
        return {
            name: None if total is None else _text(getattr(total, name))
            for name in ("income", "spending", "net")
        }

    return CashFlow(
        as_of=as_of,
        coverage=_coverage(report.included, report.unavailable, report.unsupported),
        warnings=[
            *_warn(
                "missing_transactions",
                silent,
                "{} account has no transactions in this range.",
                "{} accounts have no transactions in this range.",
                account_ids=silent,
            ),
            *_warn(
                "unsaved_transactions",
                report.unsaved,
                "{} bank transaction could not be saved, so these totals may be "
                "incomplete.",
                "{} bank transactions could not be saved, so these totals may be "
                "incomplete.",
                account_ids=sorted(incomplete),
            ),
            *_possible_copies(copies),
            *_unsupported(report.unsupported),
            *_warn(
                "unknown_periods",
                [month for month in report.months if month.flow is None],
                "Cash flow is unknown in {} month without posted USD transactions.",
                "Cash flow is unknown in {} months without posted USD transactions.",
            ),
            *_warn(
                "transactions_left_out",
                uncounted,
                "{} transaction is not counted as income or spending.",
                "{} transactions are not counted as income or spending.",
                transaction_ids=uncounted,
            ),
            *_warn(
                "left_out_by_owner",
                chosen,
                "You left {} transaction out of income and spending.",
                "You left {} transactions out of income and spending.",
                transaction_ids=chosen,
            ),
            *_warn(
                "transfers_to_review",
                review,
                "{} possible transfer needs a review and can change these totals.",
                "{} possible transfers need a review and can change these totals.",
                transaction_ids=dict.fromkeys(
                    row.id for pair in review for row in (pair.outflow, pair.inflow)
                ),
            ),
            *_warn(
                "transfers_not_listed",
                period.transfers.unlisted,
                "{} transaction has too many possible transfers to list them all. "
                "Choosing a category for it, other than transfer or card payment, "
                "settles it.",
                "{} transactions have too many possible transfers to list them all. "
                "Choosing a category for each, other than transfer or card payment, "
                "settles them.",
                transaction_ids=period.transfers.unlisted,
            ),
            *_warn(
                "transfer_answers_not_applied",
                ignored,
                "A saved transfer answer no longer fits its transactions.",
                "Some saved transfer answers no longer fit their transactions.",
                transaction_ids=dict.fromkeys(ignored),
            ),
        ],
        total=Flow(**flow(report.total)),
        months=[
            MonthlyFlow(
                period=f"{month.month:%Y-%m}", partial=month.partial, **flow(month.flow)
            )
            for month in report.months
        ],
        categories=[
            CategorySpending.model_validate(
                {"category": category, "amount": _text(amount)}
            )
            for category, amount in period.categories
        ],
        excluded=excluded,
        matched_transfers=transfers(period.transfers.matched),
        transfers_to_review=review,
        cards_to_review=0
        if demo
        else sum(not c.counted and not c.linked for c in period.unlinked_cards),
        separate_transfers=transfers(separate),
    )


@router.get("/overview", responses=SIGN_IN)
def overview(access: Access, query: Annotated[OverviewRange, Query()]) -> Overview:
    """Read net worth, its change and its history, with what they leave out."""
    unsaved = unsaved_transactions(*access).values()
    copies = possible_copies(*access)
    return _overview(*access, query, stale_balances(*access), unsaved, copies)


@router.get("/cash-flow", responses=SIGN_IN)
def cash_flow(access: Access, query: Annotated[CashFlowRange, Query()]) -> CashFlow:
    """Read income and spending by month and category, with what they leave out."""
    ledger, decisions, unsaved = load_ledger_and_gaps(*access)
    copies = possible_copies(*access)
    return _cash_flow(*access, query, ledger, decisions, unsaved, copies)


@router.get("/demo/overview")
def demo_overview(
    access: DemoAccess, query: Annotated[OverviewRange, Query()]
) -> Overview:
    """The overview of the synthetic owner. No sign-in is needed."""
    return _overview(*access, query, demo=True)


@router.get("/demo/cash-flow")
def demo_cash_flow(
    access: DemoAccess, query: Annotated[CashFlowRange, Query()]
) -> CashFlow:
    """The cash flow of the synthetic owner. No sign-in is needed."""
    ledger, decisions = load_ledger(*access, demo=True)
    return _cash_flow(*access, query, ledger, decisions, demo=True)
