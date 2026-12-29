"""A short review of each finished month. See ADR 0052."""

from collections.abc import Collection, Iterable, Mapping
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter
from financial_core.accounts import Money
from financial_core.breakdown import Interval
from financial_core.ledger import Category, Transaction
from financial_core.recap import MonthRecap, NetWorthMonth, RecapChange, month_recaps
from financial_core.what_changed import (
    MOST,
    WORTH_SAYING,
    ChangePart,
    Party,
    WhatChanged,
)
from pydantic import BaseModel, Field

from database import sample_card
from database.balances import accounts_on
from database.ledger import load_ledger
from database.linking import Copy, possible_copies
from database.picked_cards import held_cards
from database.recurring import heard_until, linked_without_answer
from database.refresh import last_readings
from database.sync import load_ledger_and_gaps

from .accounts import Access, today
from .breakdown import SpentCategory, _compared
from .demo import DemoAccess
from .overview import (
    Amount,
    DataWarning,
    _percent,
    _possible_copies,
    _text,
    dated_balances,
)
from .transactions import SIGN_IN, LedgerRow

router = APIRouter(prefix="/v1", responses={503: {"description": "Unavailable"}})
# How much older than the others an account's last day is when its bank dropped it.
UNLISTED_AFTER = timedelta(days=7)
Month = Annotated[str, Field(description="YYYY-MM, as the cash flow breakdown has it.")]


class ChangeParty(BaseModel):
    """The payer or merchant that made up at least half of a change."""

    name: str
    change: str = Field(description="In the direction of the whole change.")
    rest: str = Field(description="What everyone else changed by.")
    alone: bool = Field(description="Whether nobody else changed.")


class ChangeHeadline(BaseModel):
    part: ChangePart
    category: Category | UUID | None = Field(
        description="Only for spending, where null is uncategorized."
    )
    change: str = Field(description="Positive when this month has more.")
    party: ChangeParty | None = Field(
        description="Null when nobody made up half of it, or some have no name."
    )


class ChangedSource(BaseModel):
    name: str | None = Field(description="From its newest transaction.")
    amount: str = Field(description="Negative when more was taken back than paid.")
    before: str = Field(description="In the month before.")
    change: str = Field(description="Positive when more came in than before.")


class ChangedCategory(SpentCategory):
    party: ChangeParty | None


class ChangeParts(BaseModel):
    threshold: str = Field(description="The smallest change that is a headline.")
    headlines: list[ChangeHeadline] = Field(
        description=(
            f"Up to {MOST} changes that reach the threshold, the largest first. What "
            "was kept is left out when another change is about all of it."
        )
    )
    sources: list[ChangedSource] = Field(description="Adds up to the income.")
    categories: list[ChangedCategory] = Field(description="Adds up to the spending.")


class Change(BaseModel):
    """Positive when this month has more than the one before."""

    income: str
    spending: str
    kept: str
    parts: ChangeParts | None = Field(
        description="Where it came from, as in the cash flow breakdown."
    )


class NetWorthMove(BaseModel):
    change: str
    since: date = Field(description="The last day of the month before.")
    day: date = Field(description="The last day of this month.")
    oldest_balance: date | None = Field(
        description=(
            "The date of the oldest balance behind either day. Null when none is older "
            "than its day."
        )
    )
    partial: bool = Field(
        description=(
            "Whether an account is in neither day, because its balance is not known "
            "there or is in another currency."
        )
    )


class Recap(BaseModel):
    month: Month
    income: str = Field(description="What is known of it.")
    spending: str = Field(description="What is known of it.")
    kept: Amount = Field(
        description=(
            "Income minus spending. Negative when the month cost more. Null when an "
            "account is not known for all of the month."
        )
    )
    percent: Amount = Field(
        description=(
            "What was kept of the income, rounded to two decimals, so 12.5% is 12.50. "
            "Null without income, when the month cost more, and when the month is not "
            "complete or can still change."
        )
    )
    missing: list[UUID] = Field(
        description="The accounts that are not known from its start to its end."
    )
    unsaved: bool = Field(
        description=(
            "Whether a bank transaction that could not be saved may be missing."
        )
    )
    undecided: bool = Field(
        description=(
            "Whether transactions of it are pending or need a category or an answer, "
            "or an account may be a copy, so that its amounts can still change."
        )
    )
    one_sided: list[LedgerRow] = Field(
        description=(
            "Transfers with only one side here, the newest first. They are in neither "
            "total."
        )
    )
    other_currencies: bool = Field(
        description="Whether transactions in another currency are left out of it."
    )
    change: Change | None = Field(
        description=(
            "From the month before. Null unless both months are complete, and for the "
            "oldest of the twelve."
        )
    )
    net_worth: NetWorthMove | None = Field(
        description=(
            "From reported balances only, and never part of what was kept. Null "
            "unless both days have balances of the same accounts."
        )
    )
    rewards: Amount = Field(
        description=(
            "About how much the cards with rewards earned. In no other total. Null "
            "without such a card, and when an account is not known for all of the "
            "month."
        )
    )


class Recaps(BaseModel):
    as_of: datetime = Field(description="When these were worked out.")
    currency: Literal["USD"] = "USD"
    warnings: list[DataWarning] = Field(
        description="Accounts that are left out because they may be copies."
    )
    months: list[Recap] = Field(
        description=(
            "Up to twelve finished months that have transactions, the newest first. "
            "Empty until there is one."
        )
    )


def _known(amount: Money) -> str:
    return _text(amount) or ""


def _party(party: Party | None) -> ChangeParty | None:
    if party is None:
        return None
    return ChangeParty(
        name=party.name,
        change=_known(party.change),
        rest=_known(party.rest),
        alone=party.alone,
    )


def _parts(parts: WhatChanged) -> ChangeParts:
    return ChangeParts(
        threshold=str(WORTH_SAYING),
        headlines=[
            ChangeHeadline(
                part=headline.part,
                category=headline.category,
                change=_known(headline.change),
                party=_party(headline.party),
            )
            for headline in parts.headlines
        ],
        sources=[
            ChangedSource.model_validate({"name": name, **_compared(share)})
            for name, share in parts.sources
        ],
        categories=[
            ChangedCategory.model_validate(
                {
                    "category": found.category,
                    "party": _party(found.party),
                    **_compared(found.share),
                }
            )
            for found in parts.categories
        ],
    )


def _change(change: RecapChange) -> Change:
    return Change(
        income=_known(change.income),
        spending=_known(change.spending),
        kept=_known(change.kept),
        parts=_parts(change.parts) if change.parts else None,
    )


def _net_worth(move: NetWorthMonth) -> NetWorthMove:
    return NetWorthMove(
        change=_known(move.change),
        since=move.since,
        day=move.day,
        oldest_balance=move.oldest_balance,
        partial=move.partial,
    )


def _recap(month: MonthRecap, rows: Mapping[UUID, Transaction]) -> Recap:
    return Recap(
        month=Interval.MONTH.label(month.month),
        income=_known(month.income),
        spending=_known(month.spending),
        kept=_text(month.kept),
        percent=_percent(month.share),
        missing=list(month.missing),
        unsaved=month.unsaved,
        undecided=month.undecided,
        one_sided=[
            LedgerRow(
                id=row.id,
                account_id=row.account_id,
                posted_on=row.posted_on,
                merchant=row.merchant,
                amount=_known(row.amount),
                currency=row.amount.currency,
            )
            for row in sorted(
                (rows[row_id] for row_id in month.one_sided),
                key=lambda row: (row.posted_on, row.id),
                reverse=True,
            )
        ],
        other_currencies=month.other_currencies,
        change=_change(month.change) if month.change else None,
        net_worth=_net_worth(month.net_worth) if month.net_worth else None,
        rewards=_text(month.rewards),
    )


def _answer(
    months: list[MonthRecap],
    ledger: Iterable[Transaction],
    copies: Collection[Copy] = (),
) -> Recaps:
    rows = {row.id: row for row in ledger}
    return Recaps(
        as_of=datetime.now(UTC),
        warnings=_possible_copies(copies),
        months=[_recap(month, rows) for month in months],
    )


def _known_days(
    heard: Mapping[UUID, date],
    readings: Mapping[UUID, tuple[date, date]],
    ledger: Iterable[Transaction],
) -> tuple[dict[UUID, date], set[UUID]]:
    """Until when each account is known, and which ones their bank stopped listing.

    An answer can be older than the day on which we got it, and need not have every
    account. The last balance or transaction shows what it had. Only a newer balance of
    another account shows that the bank dropped this one, and is not just quiet.
    """
    seen = {account_id: last for account_id, (last, _) in readings.items()}
    for row in ledger:
        if row.account_id in seen and not row.pending:
            seen[row.account_id] = max(seen[row.account_id], row.posted_on)
    known = {i: min(day, seen.get(i, day)) for i, day in heard.items()}
    unlisted = {
        account_id
        for account_id, (_, newest) in readings.items()
        if account_id in known and seen[account_id] < newest - UNLISTED_AFTER
    }
    return known, unlisted


@router.get("/recaps", responses=SIGN_IN)
def recaps(access: Access) -> Recaps:
    """Review each finished month: what came in, what was spent and what was kept."""
    # Asked before the ledger is read, so that no day counts as known too early.
    # A bank that never answered is known until its accounts were linked.
    heard = heard_until(*access) | linked_without_answer(*access)
    ledger, decisions, unsaved = load_ledger_and_gaps(*access)
    heard, unlisted = _known_days(heard, last_readings(*access), ledger)
    # Accounts come after the balances, as for the overview.
    balances = dated_balances(*access)
    copies = possible_copies(*access)
    return _answer(
        month_recaps(
            access[1],
            accounts_on(*access, today()),
            ledger,
            decisions,
            balances,
            datetime.now(UTC).date(),
            unsaved,
            heard=heard,
            unlisted=unlisted,
            cards=[card for _, card in held_cards(*access).values()],
            copies=bool(copies),
        ),
        ledger,
        copies,
    )


@router.get("/demo/recaps")
def demo_recaps(access: DemoAccess) -> Recaps:
    """The same for the synthetic owner. No sign-in is needed."""
    ledger, decisions = load_ledger(*access, demo=True)
    balances = dated_balances(*access)
    accounts = accounts_on(*access, today(), demo=True)
    # The sample ends with a month, so its today is the day after.
    last = max((row.posted_on for row in ledger), default=today())
    day = last + timedelta(days=1)
    return _answer(
        month_recaps(
            access[1],
            accounts,
            ledger,
            decisions,
            balances,
            day,
            # The sample has all that there is.
            heard={account.id: day for account in accounts},
            cards=[sample_card.HELD],
        ),
        ledger,
    )
