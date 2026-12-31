"""Income that comes back, and the paydays that the owner confirmed. See ADR 0055."""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from functools import cached_property
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from financial_core.accounts import Money
from financial_core.ledger import Transaction
from financial_core.monthly_plan import month_after
from financial_core.paydays import (
    Calendar,
    ExpectedPay,
    Income,
    Payday,
    PaydayState,
    PayRhythm,
    SuggestedPay,
    calendar_on,
    candidates,
    expected_income,
    follow_payday,
    pattern,
    seems_to_vary,
)
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import Connection

from database.ledger import lock_ledger
from database.paydays import (
    dismiss_deposit,
    dismissed_deposits,
    load_paydays,
    remove_payday,
    save_payday,
    suggest_again,
)

from .accounts import NOT_FOUND, Access, Day, today
from .bill_schedules import Cost
from .recurring import MAX_LISTED, Known, _amount, _row, known
from .transactions import SIGN_IN, LedgerRow

router = APIRouter(prefix="/v1", responses={503: {"description": "Unavailable"}})
MAX_PICKED = 200
MAX_PAYDAYS = 50
MAX_SKIPPED = 60
MAX_SOURCES = 12
# After some skipped days, the next one of monthly pay is far ahead.
FURTHEST = timedelta(days=366)
CONFLICT: dict[int | str, dict[str, Any]] = {
    409: {
        "description": (
            "No picked deposit counts as income, one belongs to another payday or "
            "account, the next payday is not after them or too far ahead, or there "
            "are too many"
        )
    }
}
MONTH_DAYS = (
    "The days of the month that are meant: one for monthly pay, two for pay that comes "
    "twice a month, none for the others. 31 is the last day of any month."
)

Picked = Annotated[
    list[UUID],
    Field(min_length=1, max_length=MAX_PICKED, description="Deposits of this payday."),
]
Refused = Annotated[
    list[UUID],
    Field(
        max_length=MAX_PICKED,
        description="Deposits that would fit, but do not belong to it.",
    ),
]
MonthDays = Annotated[
    list[Annotated[int, Field(ge=1, le=31, strict=True)]], Field(max_length=2)
]


class PaydayChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    deposits: Picked
    not_deposits: Refused
    rhythm: PayRhythm
    next_on: Day = Field(description="The next payday. All later ones follow from it.")
    month_days: MonthDays = Field(description=MONTH_DAYS)
    varies: Annotated[bool, Field(strict=True)] = Field(
        description="It is another amount each time, so the middle one counts."
    )
    amount: Cost | None = Field(description="Null is the last amount.")
    paused_on: Day | None = Field(
        description="Set while nothing is expected. Its history stays."
    )
    skipped: Annotated[list[Day], Field(max_length=MAX_SKIPPED)] = Field(
        description="Expected days on which nothing will come."
    )

    @field_validator("paused_on")
    @classmethod
    def _not_later(cls, value: date | None) -> date | None:
        if value and value > today():
            raise ValueError("A payday can't be paused later")
        return value


class PaydayDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    payday_id: UUID | None = Field(
        None, description="Of the one that is being changed. Null for a new one."
    )
    # Some can be added to all that a payday has. A save keeps the newest ones.
    deposits: Annotated[list[UUID], Field(min_length=1, max_length=2 * MAX_PICKED)]
    not_deposits: Refused = []
    rhythm: PayRhythm | None = Field(None, description="Null asks for a suggestion.")
    next_on: Day | None = Field(None, description="Null asks for a suggestion.")
    month_days: MonthDays | None = Field(
        None,
        description=(
            f"{MONTH_DAYS} If the next day is on none of them, it takes the "
            "place of the closer one. Null asks for a suggestion."
        ),
    )
    varies: Annotated[bool, Field(strict=True)] | None = Field(
        None, description="Null asks for a suggestion."
    )
    amount: Cost | None = None


class DismissedChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dismissed: Annotated[bool, Field(strict=True)]


class PaydayItem(BaseModel):
    id: UUID
    account_id: UUID = Field(description="Where it arrives.")
    name: str = Field(description="From its newest deposit.")
    rhythm: PayRhythm
    month_days: list[int] = Field(description=MONTH_DAYS)
    varies: bool
    expected: str = Field(
        description=(
            "How much the next one probably is: the last amount or what the owner "
            "typed, or if it varies, the middle one of the last six. It is no income."
        )
    )
    state: PaydayState = Field(
        description=(
            "Late means that the day has passed without a deposit, and unknown that "
            "the account has had no news since then. Neither is counted on. It has "
            "stopped after two in a row did not come, or if its account is closed."
        )
    )
    next_on: date | None = Field(
        description="From today on. Null while it is paused or has stopped."
    )
    following: date = Field(
        description="The next day that follows from it, also while it is paused."
    )
    late_on: date | None = Field(
        description=(
            "The day that has passed without a deposit. On the day after it, the state "
            "is still expected, because it can be the same day where the owner is."
        )
    )
    amount: str | None = Field(
        description="What the owner typed, until a deposit arrives. Null otherwise."
    )
    typed_amount: str | None = Field(
        description=(
            "The same, also after a deposit arrived. Send it back to change something "
            "else, because it says which deposit was the first to fit."
        )
    )
    due_on: date = Field(description="The next day when it was saved.")
    paused_on: date | None
    skipped: list[date] = Field(description="Days that the owner left out.")
    open_skips: list[date] = Field(
        description="Those from today on that no deposit arrived for."
    )
    picked: list[UUID] = Field(description="The deposits that the owner picked.")
    not_deposits: list[UUID] = Field(
        description="Those that seemed to fit, but do not belong to it."
    )
    deposits: list[LedgerRow] = Field(description="The newest 12, newest first.")
    all_deposits: list[UUID] = Field(
        description="Every one that belongs to it, picked or found to fit."
    )


class PaydaySuggestion(BaseModel):
    account_id: UUID
    name: str = Field(description="From its newest deposit.")
    rhythm: PayRhythm
    other_rhythm: PayRhythm | None = Field(
        description="Another one that fits as well, so only the owner can tell."
    )
    next_on: date
    month_days: list[int] = Field(description=MONTH_DAYS)
    varies: bool
    expected: str
    deposits: list[LedgerRow] = Field(
        description="What it was found from, newest first."
    )
    not_deposits: list[UUID] = Field(
        description=(
            "Others of the same source, such as a bonus, that the next payday would "
            "take. Send them with a payday made from this."
        )
    )


class PayNextMonth(BaseModel):
    month: date = Field(description="The first day of the next calendar month.")
    amount: str = Field(description="Zero when nothing is expected in it.")
    about: bool = Field(description="One of them is another amount each time.")
    days: list[date] = Field(description="Each expected payday, soonest first.")


class Paydays(BaseModel):
    as_of: datetime = Field(description="When these were worked out.")
    currency: Literal["USD"] = "USD"
    paydays: list[PaydayItem] = Field(
        description=(
            "Those that the owner confirmed, the next one first. Nothing here is in "
            "any total of the cash flow."
        )
    )
    next_month: PayNextMonth = Field(
        description=(
            "What the confirmed paydays bring in the next calendar month, as the "
            "monthly plan counts them. Paused and stopped ones bring nothing."
        )
    )
    suggestions: list[PaydaySuggestion] = Field(
        description="Regular income that is not expected until the owner confirms it."
    )
    sources: list[LedgerRow] = Field(
        description=(
            "The newest deposit of up to 12 other sources of income, to set up a "
            "payday that was not found."
        )
    )


class DepositMatch(LedgerRow):
    picked: bool = Field(description="By the owner. The others were found to fit.")


class PaydayPreview(BaseModel):
    payday: PaydayItem = Field(
        description="As it would be in the list. Nothing is stored."
    )
    matches: list[DepositMatch] = Field(
        description="Every deposit that would belong to it, newest first."
    )
    others: list[LedgerRow] = Field(
        description="Other income in the same account, newest first."
    )


@dataclass(frozen=True)
class KnownIncome:
    """What the paydays of an owner are worked out from."""

    ledger: Known
    paydays: list[Payday]
    dismissed: set[UUID]

    @cached_property
    def current(self) -> Income:
        return self.income(self.paydays)

    def income(self, paydays: Iterable[Payday]) -> Income:
        """What it would be with these paydays."""
        return expected_income(
            self.ledger.owner_id,
            self.ledger.accounts,
            self.ledger.ledger,
            self.ledger.decisions,
            self.ledger.day,
            last_day=today(),
            heard=self.ledger.heard,
            paydays=paydays,
            dismissed=self.dismissed,
        )


def known_income(conn: Connection, owner_id: UUID) -> KnownIncome:
    ledger = known(conn, owner_id)
    # A bank can take back a deposit that was picked.
    ids = {row.id for row in ledger.ledger}
    paydays = [
        replace(p, chosen=p.chosen & ids, refused=p.refused & ids)
        for p in load_paydays(conn, owner_id)
    ]
    return KnownIncome(ledger, paydays, dismissed_deposits(conn, owner_id))


def _newest(rows: tuple[Transaction, ...]) -> list[LedgerRow]:
    return [_row(row) for row in rows[: -MAX_LISTED - 1 : -1]]


def _item(pay: ExpectedPay) -> PaydayItem:
    payday = pay.payday
    return PaydayItem(
        id=pay.id,
        account_id=pay.account_id,
        name=pay.name or "",
        rhythm=payday.calendar.rhythm,
        month_days=list(payday.calendar.month_days),
        varies=payday.varies,
        expected=_amount(pay.expected),
        state=pay.state,
        next_on=pay.next_on,
        following=pay.following,
        late_on=pay.late_on,
        amount=_amount(pay.typed) if pay.typed else None,
        typed_amount=_amount(payday.amount) if payday.amount else None,
        due_on=payday.calendar.due_on,
        paused_on=payday.paused_on,
        skipped=sorted(payday.skipped),
        open_skips=pay.open_skips,
        picked=sorted(payday.chosen),
        not_deposits=sorted(payday.refused),
        deposits=_newest(pay.deposits),
        all_deposits=sorted(row.id for row in pay.deposits),
    )


def _suggestion(pay: SuggestedPay) -> PaydaySuggestion:
    calendar = pay.pattern.calendar
    return PaydaySuggestion(
        account_id=pay.account_id,
        name=pay.name or "",
        rhythm=calendar.rhythm,
        other_rhythm=pay.other,
        next_on=calendar.due_on,
        month_days=list(calendar.month_days),
        varies=pay.pattern.varies,
        expected=_amount(pay.pattern.expected),
        deposits=_newest(pay.deposits),
        not_deposits=[row.id for row in pay.left_out][-MAX_PICKED:],
    )


def _next_month(income: Income) -> PayNextMonth:
    # The same month that the estimate is about.
    month = month_after(datetime.now(UTC).date())
    pay = income.due(month, month_after(month))
    total = sum((each.expected for _, each in pay), Money(Decimal(0), "USD"))
    return PayNextMonth(
        month=month,
        amount=_amount(total),
        about=any(each.payday.varies for _, each in pay),
        days=[day for day, _ in pay],
    )


def _answer(income: Income) -> Paydays:
    return Paydays(
        as_of=datetime.now(UTC),
        paydays=[_item(pay) for pay in income.paydays],
        next_month=_next_month(income),
        suggestions=[_suggestion(pay) for pay in income.suggested],
        sources=[_row(row) for row in income.sources[:MAX_SOURCES]],
    )


def _elsewhere(income: Income, payday_id: UUID | None) -> set[UUID]:
    """What belongs to the other paydays. One deposit is never in two."""
    return {
        row_id
        for pay in income.paydays
        if pay.id != payday_id
        for row_id in {*pay.payday.chosen, *(row.id for row in pay.deposits)}
    }


def _picked(
    found: KnownIncome,
    payday_id: UUID | None,
    picked: Iterable[UUID],
    other: Iterable[UUID],
) -> list[Transaction]:
    """The picked deposits that count as income, oldest first.

    Refuse what is not the owner's, or belongs to another payday or account.
    """
    chosen = set(picked)
    if not {row.id for row in found.ledger.ledger} >= {*chosen, *other}:
        raise HTTPException(404, "Transaction not found")
    if not _elsewhere(found.current, payday_id).isdisjoint(chosen):
        raise HTTPException(409, "A deposit belongs to another payday")
    rows = [row for row in found.current.earned if row.id in chosen]
    if not rows:
        raise HTTPException(409, "None of these deposits counts as income")
    if len({row.account_id for row in rows}) > 1:
        raise HTTPException(409, "These deposits went into different accounts")
    return rows


def _calendar(rhythm: PayRhythm, next_on: date, month_days: Iterable[int]) -> Calendar:
    try:
        return Calendar(rhythm, next_on, tuple(sorted(month_days)))
    except ValueError as error:
        raise HTTPException(422, f"{error}") from None


def _last_turn(found: KnownIncome) -> int:
    """Behind all others, so that a save takes no deposit that one of them has."""
    return 1 + max((payday.turn for payday in found.paydays), default=0)


def _check_day(next_on: date, picked: Iterable[Transaction]) -> None:
    last = max(row.posted_on for row in picked)
    if not last < next_on <= today() + FURTHEST:
        raise HTTPException(409, "The next payday has to be after the last one")


def _replaced(found: KnownIncome, payday: Payday) -> set[UUID]:
    """Paydays with one of these deposits that the owner can't see.

    None of their deposits counts any more, so they aren't listed.
    """
    shown = {pay.id for pay in found.current.paydays}
    return {
        other.id
        for other in found.paydays
        if other.id not in shown | {payday.id}
        and not other.chosen.isdisjoint(payday.chosen)
    }


def _with(found: KnownIncome, payday: Payday) -> Income:
    """The expected income with this payday beside the others that there are."""
    gone = _replaced(found, payday) | {payday.id}
    return found.income([*(p for p in found.paydays if p.id not in gone), payday])


@router.get("/paydays", responses=SIGN_IN)
def paydays(access: Access) -> Paydays:
    """List the confirmed paydays, and regular income that could be one."""
    return _answer(known_income(*access).current)


@router.post("/paydays/preview", responses=SIGN_IN | NOT_FOUND | CONFLICT)
def preview_payday(body: PaydayDraft, access: Access) -> PaydayPreview:
    """Show what a payday would do, without storing anything.

    What the draft leaves out is worked out from the picked deposits.
    """
    found = known_income(*access)
    day = found.ledger.day
    picked = _picked(found, body.payday_id, body.deposits, body.not_deposits)
    picked_ids = set(body.deposits)
    if body.next_on:
        _check_day(body.next_on, picked)
    guess = pattern(picked, day, body.rhythm)
    calendar = guess.calendar
    stored = next((p for p in found.paydays if p.id == body.payday_id), None)
    month_days: tuple[int, ...] = ()
    if stored and body.rhythm in (None, stored.calendar.rhythm):
        # It keeps the days that the owner set.
        calendar = follow_payday(stored, picked, day)
        month_days = calendar.month_days
    if body.next_on:
        month_days = tuple(sorted(body.month_days or month_days))
        try:
            calendar = calendar_on(calendar.rhythm, body.next_on, picked, month_days)
        except ValueError as error:
            raise HTTPException(422, f"{error}") from None
    _check_day(calendar.due_on, picked)
    payday = Payday(
        # A new one gets its ID when it is saved.
        id=body.payday_id or UUID(int=0),
        calendar=calendar,
        varies=guess.varies if body.varies is None else body.varies,
        chosen=frozenset(body.deposits),
        refused=frozenset(body.not_deposits) - set(body.deposits),
        amount=Money(Decimal(body.amount), "USD") if body.amount else None,
        skipped=frozenset(
            skipped
            for skipped in (stored.skipped if stored else ())
            if calendar.has(skipped) and (not body.next_on or skipped > body.next_on)
        ),
        turn=_last_turn(found),
    )
    pay = next(p for p in _with(found, payday).paydays if p.id == payday.id)
    # A save picks all that fit, so show it like that.
    if not body.next_on:
        calendar = replace(calendar, due_on=pay.late_on or pay.following)
    payday = replace(
        payday,
        calendar=calendar,
        chosen=payday.chosen | {row.id for row in pay.deposits},
        varies=seems_to_vary(pay.deposits) if body.varies is None else body.varies,
    )
    _check_day(calendar.due_on, pay.deposits)
    income = _with(found, payday)
    pay = next(p for p in income.paydays if p.id == payday.id)
    taken = {row.id for row in pay.deposits} | _elsewhere(income, payday.id)
    # The report has the rows of a typed-in account in the bank's one.
    own = {row.id: row for row in found.ledger.ledger}
    return PaydayPreview(
        payday=_item(pay),
        matches=[
            DepositMatch(**dict(_row(row)), picked=row.id in picked_ids)
            for row in reversed(pay.deposits)
        ],
        others=[
            _row(own[row.id]) for row in candidates(income, pay.account_id, taken, day)
        ],
    )


@router.put("/paydays/{payday_id}", responses=SIGN_IN | NOT_FOUND | CONFLICT)
def set_payday(payday_id: UUID, body: PaydayChoice, access: Access) -> Paydays:
    """Confirm when income is expected, or change that. Returns all of it.

    Create an ID for a new one and send the same one again when retrying. Transactions
    and income never change.
    """
    conn, owner_id = access
    # A sync that replaces a picked deposit waits until the choice is stored.
    lock_ledger(conn, owner_id)
    found = known_income(conn, owner_id)
    picked = _picked(found, payday_id, body.deposits, body.not_deposits)
    stored = next((p for p in found.paydays if p.id == payday_id), None)
    # A bank can move a deposit past the day. Then it can still be paused, for example.
    if not stored or (stored.calendar.due_on, stored.chosen) != (
        body.next_on,
        frozenset(body.deposits),
    ):
        _check_day(body.next_on, picked)
    calendar = _calendar(body.rhythm, body.next_on, body.month_days)
    payday = Payday(
        id=payday_id,
        calendar=calendar,
        varies=body.varies,
        chosen=frozenset(body.deposits),
        refused=frozenset(body.not_deposits) - set(body.deposits),
        amount=Money(Decimal(body.amount), "USD") if body.amount else None,
        paused_on=body.paused_on,
        # With another schedule, a skipped day can be no payday any more.
        skipped=frozenset(
            day
            for day in body.skipped
            if picked[-1].posted_on < day <= today() + 2 * FURTHEST
            and calendar.has(day)
        ),
        turn=_last_turn(found),
    )
    # The days up to the newest deposit don't matter any more.
    newest = next(
        pay.deposits[-1].posted_on
        for pay in _with(found, payday).paydays
        if pay.id == payday_id
    )
    payday = replace(payday, skipped=frozenset(d for d in payday.skipped if d > newest))
    # Those without a deposit that counts are not listed, so nobody can remove them.
    if not stored and len(found.current.paydays) >= MAX_PAYDAYS:
        raise HTTPException(409, "There are too many paydays")
    if stored and stored == replace(
        payday,
        turn=stored.turn,
        paused_on=stored.paused_on,
        skipped=stored.skipped,
    ):
        # The same deposits fit, so none of them goes to another payday.
        payday = replace(payday, turn=stored.turn)
    if payday == stored:
        return _answer(found.current)
    for other in _replaced(found, payday):
        remove_payday(conn, owner_id, other)
    save_payday(conn, owner_id, payday)
    return _answer(_with(found, payday))


@router.delete("/paydays/{payday_id}", responses=SIGN_IN)
def delete_payday(payday_id: UUID, access: Access) -> Paydays:
    """Remove a payday. Its deposits stay, and can make a suggestion again.

    One that is gone is fine. Returns all of the expected income.
    """
    conn, owner_id = access
    lock_ledger(conn, owner_id)
    remove_payday(conn, owner_id, payday_id)
    return _answer(known_income(conn, owner_id).current)


@router.put("/payday-suggestions/{deposit_id}", responses=SIGN_IN | NOT_FOUND)
def choose_dismissed(
    deposit_id: UUID, body: DismissedChoice, access: Access
) -> Paydays:
    """Suggest no payday for the source and account of this deposit, or do so again.

    Repeating a save is safe. Returns all of the expected income.
    """
    conn, owner_id = access
    lock_ledger(conn, owner_id)
    found = known_income(conn, owner_id)
    like = found.current.like(deposit_id)
    if not like:
        raise HTTPException(404, "Deposit not found")
    if not body.dismissed:
        suggest_again(conn, owner_id, like)
    elif like.isdisjoint(found.dismissed):
        dismiss_deposit(conn, owner_id, deposit_id)
    else:
        return _answer(found.current)
    return _answer(known_income(conn, owner_id).current)
