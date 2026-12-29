"""Bills whose schedule the owner sets. See ADR 0048."""

from collections.abc import Iterable, Sequence
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, HTTPException
from financial_core.accounts import Money
from financial_core.cash_flow import cash_flow
from financial_core.ledger import Transaction
from financial_core.recurring import RecurringPayment
from financial_core.rhythms import Rhythm
from financial_core.schedules import (
    Schedule,
    candidates,
    change_rhythm,
    differ,
    follow,
    suggestion,
)
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
)

from database.bill_schedules import remove_schedule, save_schedule
from database.ledger import lock_ledger

from .accounts import NOT_FOUND, Access, Day, today
from .recurring import (
    Known,
    RecurringItem,
    RecurringPayments,
    _answer,
    _item,
    _row,
    known,
)
from .recurring import listed as recurring_list
from .transactions import SIGN_IN, LedgerRow

router = APIRouter(prefix="/v1", responses={503: {"description": "Unavailable"}})
MAX_PICKED = 200
MAX_SCHEDULES = 100
# A yearly bill that was just paid is due in a year.
FURTHEST = timedelta(days=400)
CONFLICT: dict[int | str, dict[str, Any]] = {
    409: {
        "description": (
            "No picked payment counts as spending, one belongs to another schedule, "
            "the next one is not after them or too far ahead, or there are too many "
            "schedules"
        )
    }
}


def _positive(value: str) -> str:
    if not Decimal(value):
        raise ValueError("A bill costs more than nothing")
    return value


Cost = Annotated[
    str,
    StringConstraints(pattern=r"^[0-9]{1,12}(\.[0-9]{1,2})?$"),
    AfterValidator(_positive),
    Field(
        description=(
            "What the next one costs in USD. It counts until a payment arrives after "
            "the save."
        )
    ),
]
Picked = Annotated[
    list[UUID],
    Field(min_length=1, max_length=MAX_PICKED, description="Payments of this bill."),
]
Refused = Annotated[
    list[UUID],
    Field(
        max_length=MAX_PICKED,
        description="Payments that would fit, but do not belong to it.",
    ),
]


MonthDay = Annotated[
    int,
    Field(
        ge=1,
        le=31,
        description=(
            "The day that is meant if the next one is expected on the last day of a "
            "shorter month. Null looks at the picked payments."
        ),
    ),
]


class BillSchedule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    payments: Picked
    not_payments: Refused
    rhythm: Rhythm
    next_on: Day = Field(
        description=("When the next one is expected. All later days follow from it.")
    )
    varies: Annotated[bool, Field(strict=True)] = Field(
        description="It costs something else each time, so the middle one counts."
    )
    amount: Cost | None = Field(description="Null is the last price.")
    stopped_on: Day | None = Field(
        description=("Expect nothing after this day. Its history until then stays.")
    )
    month_day: MonthDay | None = None

    @field_validator("stopped_on")
    @classmethod
    def _not_later(cls, value: date | None) -> date | None:
        if value and value > today():
            raise ValueError("A bill can't stop later")
        return value


class BillDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schedule_id: UUID | None = Field(
        None, description="Of the one that is being changed. Null for a new one."
    )
    # Some can be added to all that a schedule has. A save keeps the newest ones.
    payments: Annotated[list[UUID], Field(min_length=1, max_length=2 * MAX_PICKED)]
    not_payments: Refused = []
    rhythm: Rhythm | None = Field(None, description="Null asks for a suggestion.")
    next_on: Day | None = Field(None, description="Null asks for a suggestion.")
    varies: Annotated[bool, Field(strict=True)] | None = Field(
        None, description="Null asks for a suggestion."
    )
    amount: Cost | None = None
    month_day: MonthDay | None = None


class BillMatch(LedgerRow):
    picked: bool = Field(description="By the owner. The others were found to fit.")


class BillPreview(BaseModel):
    payment: RecurringItem = Field(
        description="As it would be in the list. Nothing is stored."
    )
    matches: list[BillMatch] = Field(
        description="Every payment that would belong to it, newest first."
    )
    others: list[LedgerRow] = Field(
        description=(
            "Payments that could belong to it but don't, newest first, also those that "
            "the owner took out. For housing, utilities and loans, that is every one "
            "of the category."
        )
    )


def _picked(
    found: Known,
    schedule_id: UUID | None,
    picked: Iterable[UUID],
    other: Iterable[UUID],
) -> list[Transaction]:
    """The picked rows. Refuse what is not the owner's or belongs to another bill."""
    rows = {row.id: row for row in found.ledger}
    picked = list(picked)
    if not rows.keys() >= {*picked, *other}:
        raise HTTPException(404, "Transaction not found")
    if not _elsewhere(found.current, schedule_id).isdisjoint(picked):
        raise HTTPException(409, "A payment belongs to another schedule")
    return [rows[row_id] for row_id in picked]


def _elsewhere(
    payments: Iterable[RecurringPayment], schedule_id: UUID | None
) -> set[UUID]:
    """What belongs to the other schedules. One payment is never in two bills."""
    return {
        row_id
        for payment in payments
        if payment.schedule and payment.id != schedule_id
        for row_id in {*payment.schedule.chosen, *(row.id for row in payment.payments)}
    }


def _replaced(found: Known, schedule: Schedule) -> set[UUID]:
    """Schedules with one of these payments that the owner can't see.

    None of their payments counts any more, such as after a refund, so they aren't
    listed.
    """
    shown = {payment.id for payment in found.current}
    return {
        other.id
        for other in found.schedules
        if other.id not in shown | {schedule.id}
        and not other.chosen.isdisjoint(schedule.chosen)
    }


def _with(found: Known, schedule: Schedule) -> list[RecurringPayment]:
    """The recurring payments with this schedule beside the others that there are."""
    gone = _replaced(found, schedule) | {schedule.id}
    others = [s for s in found.schedules if s.id not in gone]
    payments = found.payments([*others, schedule])
    if all(payment.id != schedule.id for payment in payments):
        raise HTTPException(409, "None of these payments counts as spending")
    return payments


def _last_turn(found: Known) -> int:
    """Behind all others, so that a save takes no payment that one of them has."""
    return 1 + max((schedule.turn for schedule in found.schedules), default=0)


def _check_day(next_on: date, picked: Sequence[Transaction]) -> None:
    last = max(row.posted_on for row in picked)
    if not last < next_on <= today() + FURTHEST:
        raise HTTPException(409, "The next one has to be after the last one")


@router.post("/bill-schedules/preview", responses=SIGN_IN | NOT_FOUND | CONFLICT)
def preview_schedule(body: BillDraft, access: Access) -> BillPreview:
    """Show what a schedule would do, without storing anything.

    What the draft leaves out is worked out from the picked payments.
    """
    found = known(*access)
    picked = _picked(found, body.schedule_id, body.payments, body.not_payments)
    picked_ids = set(body.payments)
    guess = suggestion(picked, found.day)
    if body.rhythm and body.rhythm != guess.rhythm:
        guess = suggestion(picked, found.day, body.rhythm)
    next_on, month_day = body.next_on or guess.due_on, body.month_day
    stored = next((s for s in found.schedules if s.id == body.schedule_id), None)
    if stored and not body.next_on:
        if body.rhythm in (None, stored.rhythm):
            next_on, month_day = follow(stored, picked, found.day)
        else:
            next_on, month_day = change_rhythm(stored, body.rhythm, picked, found.day)
    _check_day(next_on, picked)
    schedule = Schedule(
        # A new one gets its ID when it is saved.
        id=body.schedule_id or UUID(int=0),
        rhythm=body.rhythm or (stored.rhythm if stored else guess.rhythm),
        due_on=next_on,
        varies=guess.varies if body.varies is None else body.varies,
        chosen=frozenset(body.payments),
        turn=_last_turn(found),
        refused=frozenset(body.not_payments) - set(body.payments),
        amount=Money(Decimal(body.amount), "USD") if body.amount else None,
        month_day=month_day,
    )
    payment = next(p for p in _with(found, schedule) if p.id == schedule.id)
    # A save picks all that fit, so show it like that.
    schedule = replace(
        schedule,
        chosen=schedule.chosen | {row.id for row in payment.payments},
        varies=differ(payment.payments) if body.varies is None else body.varies,
    )
    if not body.next_on and payment.schedule:
        schedule = replace(
            schedule,
            due_on=payment.next_on or payment.following,
            month_day=payment.schedule.month_day,
        )
    _check_day(schedule.due_on, payment.payments)
    payments = _with(found, schedule)
    payment = next(p for p in payments if p.id == schedule.id)
    spent = cash_flow(
        found.owner_id,
        found.accounts,
        found.ledger,
        found.decisions,
        end=today() + timedelta(days=1),
    ).spent
    taken = {row.id for row in payment.payments}
    taken |= _elsewhere(payments, schedule.id)
    return BillPreview(
        payment=_item(payment),
        matches=[
            BillMatch(**dict(_row(row)), picked=row.id in picked_ids)
            for row in reversed(payment.payments)
        ],
        others=[_row(row) for row in candidates(picked, spent, taken, found.day)],
    )


@router.put("/bill-schedules/{schedule_id}", responses=SIGN_IN | NOT_FOUND | CONFLICT)
def set_schedule(
    schedule_id: UUID, body: BillSchedule, access: Access
) -> RecurringPayments:
    """Say how often a bill comes, or change that. Returns the recurring payments.

    Create an ID for a new one and send the same one again when retrying. It takes the
    place of what is found automatically. Transactions, income and spending never
    change.
    """
    conn, owner_id = access
    # A sync that replaces a picked payment waits until the choice is stored.
    lock_ledger(conn, owner_id)
    found = known(conn, owner_id)
    picked = _picked(found, schedule_id, body.payments, body.not_payments)
    _check_day(body.next_on, picked)
    schedule = Schedule(
        id=schedule_id,
        rhythm=body.rhythm,
        due_on=body.next_on,
        varies=body.varies,
        chosen=frozenset(body.payments),
        turn=_last_turn(found),
        refused=frozenset(body.not_payments) - set(body.payments),
        amount=Money(Decimal(body.amount), "USD") if body.amount else None,
        stopped_on=body.stopped_on,
        month_day=body.month_day,
    )
    stored = next((s for s in found.schedules if s.id == schedule_id), None)
    # A retry keeps its turn.
    if not stored or stored != replace(schedule, turn=stored.turn):
        if not stored and len(found.schedules) >= MAX_SCHEDULES:
            raise HTTPException(409, "There are too many schedules")
        payments = _with(found, schedule)
        for other in _replaced(found, schedule):
            remove_schedule(conn, owner_id, other)
        save_schedule(conn, owner_id, schedule)
        return _answer(payments, found.day)
    return _answer(found.current, found.day)


@router.delete("/bill-schedules/{schedule_id}", responses=SIGN_IN)
def delete_schedule(schedule_id: UUID, access: Access) -> RecurringPayments:
    """Remove a schedule. Its payments are looked at automatically again.

    One that is gone is fine. Returns the recurring payments.
    """
    conn, owner_id = access
    lock_ledger(conn, owner_id)
    remove_schedule(conn, owner_id, schedule_id)
    return recurring_list(conn, owner_id)
