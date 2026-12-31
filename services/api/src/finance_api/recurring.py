"""Payments that come back, and those the owner dropped from them. See ADR 0044."""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from functools import cached_property
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from financial_core.accounts import Account, Money
from financial_core.breakdown import ZERO, month_shift
from financial_core.cash_flow import TransferDecision
from financial_core.connections import closing_day
from financial_core.ledger import Category, Transaction
from financial_core.recurring import (
    RecurringPayment,
    due_payments,
    recurring_payments,
)
from financial_core.rhythms import Rhythm
from financial_core.schedules import Schedule
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection

from database.balances import accounts_on
from database.bill_schedules import load_schedules
from database.ledger import load_ledger, lock_ledger
from database.recurring import (
    drop_payment,
    dropped_payments,
    heard_until,
    take_payment_back,
)

from .accounts import NOT_FOUND, Access, today
from .demo import DemoAccess
from .overview import _text
from .transactions import SIGN_IN, LedgerRow

router = APIRouter(prefix="/v1", responses={503: {"description": "Unavailable"}})
# A year of a monthly one.
MAX_LISTED = 12

PaymentId = Annotated[
    UUID,
    Field(
        description=(
            "Of its first transaction, or of its schedule. It stays the same as it "
            "goes on."
        )
    ),
]
HAS_SCHEDULE: dict[int | str, dict[str, Any]] = {
    409: {"description": "The payment has a schedule. Change or remove that instead"}
}


class DroppedChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dropped: Annotated[bool, Field(strict=True)]


class BillScheduleItem(BaseModel):
    """What the owner set. The payments that fit it are in the item that has this."""

    payments: list[UUID] = Field(description="The transactions that they picked.")
    all_payments: list[UUID] = Field(
        description="Every transaction of it, also those older than the newest 12."
    )
    not_payments: list[UUID] = Field(
        description="Those that seemed to fit, but do not belong to it."
    )
    due_on: date = Field(
        description=(
            "The next day that follows from it, also while it is stopped. Saving a "
            "schedule that was removed with this day brings it back."
        )
    )
    amount: str | None = Field(
        description="What the next one costs, if the owner said so."
    )
    stopped_on: date | None = Field(description="When the owner stopped it.")
    month_day: int = Field(
        description="The day of the month that is meant, also after a shorter one."
    )


class RecurringItem(BaseModel):
    id: PaymentId
    name: str = Field(description="From its newest transaction.")
    category: Category | UUID | None = Field(
        description=(
            "Of its newest transaction. Null is uncategorized. An ID is one of the "
            "owner's own categories."
        )
    )
    rhythm: Rhythm
    amount: str = Field(description="What the last one cost.")
    amount_before: str | None = Field(
        description="The old price, if the last one had a new one. Null otherwise."
    )
    varies: bool = Field(
        description="It usually costs something else each time, such as a power bill."
    )
    expected: str = Field(
        description=(
            "What the next one probably costs: the last price, or for a bill that "
            "varies, the middle one of the last six."
        )
    )
    last_on: date
    next_on: date | None = Field(
        description=(
            "The expected day. It can be a few days ago while the payment is late. "
            "Null when it seems to have stopped."
        )
    )
    stopped: bool = Field(
        description=(
            "It did not come when it was due. It is listed for 90 days, and always if "
            "it has a schedule."
        )
    )
    dropped: bool = Field(
        description="The owner said that it is not recurring. Always false in the demo."
    )
    a_month: str = Field(
        description=(
            "The expected cost spread over the months. The rhythm says if it is due "
            "less often than that."
        )
    )
    a_year: str
    transactions: list[LedgerRow] = Field(description="The newest 12, newest first.")
    schedule: BillScheduleItem | None = Field(
        description=(
            "Set when the owner said how often it comes. Then the ID is that of the "
            "schedule, and it can't be dropped. Always null in the demo."
        )
    )


class ExpectedPayment(BaseModel):
    id: PaymentId
    due_on: date
    amount: str


class RecurringPayments(BaseModel):
    as_of: datetime = Field(description="When these were worked out.")
    currency: Literal["USD"] = "USD"
    a_month: str = Field(
        description="What all of them cost, without those that stopped or were dropped."
    )
    a_year: str
    payments: list[RecurringItem] = Field(
        description=(
            "The most expensive first, with those that stopped or were dropped."
        )
    )
    upcoming: list[ExpectedPayment] = Field(
        description=(
            "What is expected until the end of next month, or for 30 days if that is "
            "later, soonest first. A weekly payment is in it several times. Nothing "
            "here is in any total of the cash flow."
        )
    )
    upcoming_from: date = Field(
        description=(
            "What was due before this day is late. It is today in the zone of the "
            "projected balances, and the last day of the demo."
        )
    )
    upcoming_until: date = Field(description="First day after these.")


def _amount(amount: Money) -> str:
    return _text(amount) or ""


def _sum(amounts: Iterable[Money]) -> Money:
    return sum(amounts, ZERO)


@dataclass(frozen=True)
class Known:
    """What the recurring payments of an owner are worked out from."""

    owner_id: UUID
    accounts: list[Account]
    ledger: list[Transaction]
    decisions: list[TransferDecision]
    day: date
    heard: dict[UUID, date]
    dropped: set[UUID]
    schedules: list[Schedule]

    @cached_property
    def current(self) -> list[RecurringPayment]:
        return self.payments(self.schedules)

    def payments(self, schedules: Iterable[Schedule]) -> list[RecurringPayment]:
        """What they would be with these schedules."""
        return recurring_payments(
            self.owner_id,
            self.accounts,
            self.ledger,
            self.decisions,
            self.day,
            last_day=today(),
            heard=self.heard,
            dropped=self.dropped,
            schedules=list(schedules),
        )


def known(conn: Connection, owner_id: UUID) -> Known:
    # Asked before the ledger is read, so that no bank seems to have left out a payment
    # that is stored in between.
    heard = heard_until(conn, owner_id)
    ledger, decisions = load_ledger(conn, owner_id)
    # A bank can take back a payment that was picked.
    ids = {row.id for row in ledger}
    schedules = [
        replace(s, chosen=s.chosen & ids, refused=s.refused & ids)
        for s in load_schedules(conn, owner_id)
    ]
    return Known(
        owner_id,
        accounts_on(conn, owner_id, today()),
        ledger,
        decisions,
        datetime.now(UTC).date(),
        heard,
        dropped_payments(conn, owner_id),
        schedules,
    )


def listed(conn: Connection, owner_id: UUID) -> RecurringPayments:
    found = known(conn, owner_id)
    return _answer(found.current, found.day)


def _row(row: Transaction) -> LedgerRow:
    return LedgerRow(
        id=row.id,
        account_id=row.account_id,
        posted_on=row.posted_on,
        merchant=row.merchant,
        amount=_amount(row.amount),
        currency=row.amount.currency,
    )


def _schedule(schedule: Schedule, payment: RecurringPayment) -> BillScheduleItem:
    return BillScheduleItem(
        payments=sorted(schedule.chosen),
        all_payments=sorted(schedule.chosen | {row.id for row in payment.payments}),
        not_payments=sorted(schedule.refused),
        due_on=payment.next_on or payment.following,
        amount=_text(schedule.amount),
        stopped_on=schedule.stopped_on,
        month_day=schedule.month_day or schedule.due_on.day,
    )


def _item(payment: RecurringPayment) -> RecurringItem:
    last = payment.payments[-1]
    return RecurringItem(
        id=payment.id,
        name=payment.name or "",
        category=payment.category,
        rhythm=payment.rhythm,
        amount=_amount(payment.amount),
        amount_before=_text(payment.before),
        varies=payment.varies,
        expected=_amount(payment.expected),
        last_on=last.posted_on,
        next_on=payment.next_on,
        stopped=payment.stopped,
        dropped=payment.dropped,
        a_month=_amount(payment.a_month),
        a_year=_amount(payment.a_year),
        transactions=[_row(r) for r in payment.payments[: -MAX_LISTED - 1 : -1]],
        schedule=_schedule(payment.schedule, payment) if payment.schedule else None,
    )


def _answer(
    found: list[RecurringPayment], day: date, start: date | None = None
) -> RecurringPayments:
    going = [p for p in found if not p.stopped and not p.dropped]
    # At the end of January, 30 days go beyond February.
    until = max(month_shift(day.replace(day=1), 2), day + timedelta(days=31))
    return RecurringPayments(
        as_of=datetime.now(UTC),
        # The sum of the amounts that the list shows, so that they add up.
        a_month=_amount(_sum(p.a_month for p in going)),
        a_year=_amount(_sum(p.a_year for p in going)),
        payments=[_item(payment) for payment in found],
        upcoming=[
            ExpectedPayment(
                id=payment.id, due_on=due_on, amount=_amount(payment.expected)
            )
            for due_on, payment in due_payments(going, date.min, until)
        ],
        # The day is that of the projected balances, which stand beside this list.
        upcoming_from=start or closing_day(datetime.now(UTC)),
        upcoming_until=until,
    )


@router.get("/recurring-payments", responses=SIGN_IN)
def recurring(access: Access) -> RecurringPayments:
    """List the payments that come back, what they cost and when they are due."""
    return listed(*access)


@router.put(
    "/recurring-payments/{payment_id}",
    responses=SIGN_IN | NOT_FOUND | HAS_SCHEDULE,
)
def choose_dropped(
    payment_id: UUID, body: DroppedChoice, access: Access
) -> RecurringPayments:
    """Say that a payment is not recurring, or take that back. Returns the list again.

    It stays in the list as dropped, and counts in no figure of it. Income, spending
    and the transactions never change. Repeating a save is safe. The ID of any of its
    transactions works too. After a 404, read the list again.
    """
    conn, owner_id = access
    # A sync that replaces one of its transactions waits until the choice is stored.
    lock_ledger(conn, owner_id)
    for payment in known(conn, owner_id).current:
        ids = {payment.id, *(row.id for row in payment.payments)}
        if payment_id in ids:
            if payment.schedule:
                raise HTTPException(409, "This payment has a schedule")
            if not body.dropped:
                take_payment_back(conn, owner_id, payment.dropped_by, payment.id)
            elif not payment.dropped:
                drop_payment(conn, owner_id, payment.id)
            return listed(conn, owner_id)
    raise HTTPException(404, "Recurring payment not found")


@router.get("/demo/recurring-payments")
def demo_recurring(access: DemoAccess) -> RecurringPayments:
    """The recurring payments of the synthetic owner. No sign-in is needed."""
    conn, owner_id = access
    ledger, decisions = load_ledger(conn, owner_id, demo=True)
    accounts = accounts_on(conn, owner_id, today(), demo=True)
    # The sample ends on a fixed day, so that is its today.
    day = max((row.posted_on for row in ledger), default=today())
    found = recurring_payments(owner_id, accounts, ledger, decisions, day)
    return _answer(found, day, day)
