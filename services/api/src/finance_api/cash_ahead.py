"""The next 30 days of each cash account, and what the owner plans. See ADR 0056."""

from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from financial_core.accounts import AccountType, Money
from financial_core.cash_ahead import (
    AccountAhead,
    CashAhead,
    Closing,
    Event,
    EventKind,
    PlannedPayment,
    PlanState,
    Reading,
    Withheld,
    cash_ahead,
)
from financial_core.connections import closing_day
from financial_core.ledger import Unsaved
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import Connection, and_, select

from database.balances import continued_accounts, latest_balances
from database.ledger import lock_ledger
from database.models import AccountRow
from database.planned_payments import (
    forget_planned,
    load_planned,
    remove_planned,
    save_planned,
)
from database.recurring import last_heard
from database.sync import gaps_around

from .accounts import NOT_FOUND, Access, Day, today
from .bill_schedules import _positive
from .connections import stale_balances
from .paydays import KnownIncome, known_income
from .recurring import _amount, _row
from .transactions import SIGN_IN, LedgerRow

router = APIRouter(prefix="/v1", responses={503: {"description": "Unavailable"}})
MAX_PLANNED = 100
FURTHEST = timedelta(days=366)
# Nobody needs one any more so long after it posted.
KEPT = timedelta(days=30)
# Money can leave what is owned, and not what is owed.
LEAVES = {kind.value for kind in AccountType if not kind.is_debt}
CONFLICT: dict[int | str, dict[str, Any]] = {
    409: {
        "description": (
            "An account is closed, not in USD or the same twice, money can't leave it, "
            "the day has passed or is too far ahead, or there are too many"
        )
    }
}


class PlannedChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    from_account_id: UUID
    to_account_id: UUID | None = Field(
        description=(
            "Where it goes, such as a card or savings. Null if that is not one of the "
            "owner's accounts."
        )
    )
    amount: Annotated[
        str,
        StringConstraints(pattern=r"^[0-9]{1,12}(\.[0-9]{1,2})?$"),
        AfterValidator(_positive),
        Field(description="In USD. A transaction of exactly this amount is it."),
    ]
    due_on: Day
    made_on: Day | None = Field(
        None,
        description=(
            "The first day on which it can post, to undo a change. Null is today, or "
            "stays if only the day is another one."
        ),
    )


class PlannedItem(BaseModel):
    id: UUID
    from_account_id: UUID
    to_account_id: UUID | None
    amount: str
    due_on: date
    made_on: date = Field(
        description=(
            "The first day on which it can post. That is when it was planned, or the "
            "day after if there already was a transaction like it."
        )
    )
    state: PlanState = Field(
        description=(
            "Late means that its day has passed. It counts as due today for 5 days, "
            "and then it is missed: it does not count, and the owner has to say what "
            "happened. Left means that the other account still waits for it."
        )
    )
    moved: bool = Field(
        description=(
            "Whether a transaction is it already, on either side. Then it can be "
            "removed, but not changed."
        )
    )


class ExpectedMovement(BaseModel):
    kind: EventKind
    id: UUID = Field(
        description=(
            "Of the pending transaction, recurring payment, payday or planned payment."
        )
    )
    name: str | None = Field(description="Null for a planned payment.")
    day: date = Field(description="The day on which it counts.")
    due_on: date = Field(
        description="The day it was expected. It is earlier when it is late."
    )
    late: bool
    amount: str = Field(description="Below zero when it leaves the account.")
    about: bool = Field(description="The amount is about what it will be.")
    other_account_id: UUID | None = Field(
        description="The other account of a planned payment."
    )


class ClosingBalance(BaseModel):
    day: date
    balance: str


class LatePay(BaseModel):
    id: UUID = Field(description="Of the payday.")
    name: str
    late_on: date
    amount: str


class AccountProjection(BaseModel):
    account_id: UUID
    balance: str | None = Field(description="The last one that is known.")
    balance_on: date | None
    withheld: Withheld | None = Field(
        description=(
            "Why there is no projection. A bank's balance can be 2 days old, and one "
            "that the owner typed in 7 days."
        )
    )
    today: str | None = Field(
        description="The balance and what posted after it. Null if it is withheld."
    )
    since: list[LedgerRow] = Field(description="What posted after the balance.")
    movements: list[ExpectedMovement] = Field(
        description=(
            "What is expected, soonest first, also without a recent balance. A day has "
            "no order within it."
        )
    )
    days: list[ClosingBalance] = Field(
        description="At the end of today and of each of the next 30 days."
    )
    lowest: ClosingBalance | None = Field(
        description="The first day with the lowest balance."
    )
    below_zero_on: date | None = Field(description="The first day below zero.")
    recovers_on: date | None = Field(
        description="The first day after it that is not below zero."
    )
    pending_in: list[LedgerRow] = Field(
        description="Money on its way in. It does not count until it posts."
    )
    late_pay: list[LatePay] = Field(description="It does not count until it posts.")
    unconfirmed_pay: list[str] = Field(
        description="Who seems to pay regularly. It does not count until confirmed."
    )
    incomplete: bool = Field(
        description=(
            "The bank's transactions may not all be here, so a payment can be missing "
            "or count twice."
        )
    )


class CashProjections(BaseModel):
    as_of: datetime = Field(description="When these were worked out.")
    currency: Literal["USD"] = "USD"
    until: date
    accounts: list[AccountProjection] = Field(
        description=(
            "Every open checking, savings and cash account, each on its own. Everyday "
            "spending is in none of them."
        )
    )
    planned: list[PlannedItem] = Field(
        description="What the owner planned and has not posted yet, soonest first."
    )


def _closing(closing: Closing | None) -> ClosingBalance | None:
    if closing is None:
        return None
    return ClosingBalance(day=closing.day, balance=_amount(closing.balance))


def _movement(event: Event) -> ExpectedMovement:
    return ExpectedMovement(
        kind=event.kind,
        id=event.id,
        name=event.name,
        day=event.day,
        due_on=event.due_on,
        late=event.late,
        amount=_amount(event.amount),
        about=event.about,
        other_account_id=event.other_account,
    )


def _projection(account: AccountAhead) -> AccountProjection:
    below, recovers = account.below_zero, account.recovers
    return AccountProjection(
        account_id=account.account_id,
        balance=_amount(account.balance) if account.balance else None,
        balance_on=account.as_of,
        withheld=account.withheld,
        today=_amount(account.today) if account.today else None,
        since=[_row(row) for row in account.since],
        movements=[_movement(event) for event in account.events],
        days=[
            ClosingBalance(day=c.day, balance=_amount(c.balance))
            for c in account.closings
        ],
        lowest=_closing(account.lowest),
        below_zero_on=below.day if below else None,
        recovers_on=recovers.day if recovers else None,
        pending_in=[_row(row) for row in account.pending_in],
        late_pay=[
            LatePay(
                id=pay.id,
                name=pay.name or "",
                late_on=pay.late_on,
                amount=_amount(pay.expected),
            )
            for pay in account.late_pay
            if pay.late_on
        ],
        unconfirmed_pay=[pay.name or "" for pay in account.unconfirmed],
        incomplete=account.incomplete,
    )


def _today() -> date:
    """The same calendar as that of the balances, see ADR 0017."""
    return closing_day(datetime.now(UTC))


def _readings(
    conn: Connection, owner_id: UUID, heard: dict[UUID, datetime | None]
) -> dict[UUID, Reading]:
    """The last balance of each account. One query, so that its day is its own."""
    stale = stale_balances(conn, owner_id)

    def ahead(account_id: UUID, read_at: datetime) -> bool:
        # A balance is saved before the transactions, which can fail to follow.
        if account_id not in heard:
            return False
        at = heard[account_id]
        return at is None or at < read_at

    last = latest_balances(owner_id, today()).subquery()
    rows = conn.execute(
        select(last, AccountRow.source).join(
            AccountRow,
            and_(
                AccountRow.owner_id == last.c.owner_id,
                AccountRow.id == last.c.account_id,
            ),
        )
    )
    return {
        row.account_id: Reading(
            None if row.amount is None else Money(row.amount, row.currency),
            row.as_of,
            linked=row.source != "manual",
            stale=row.account_id in stale,
            ahead=ahead(row.account_id, row.observed_at),
        )
        for row in rows
    }


@dataclass(frozen=True)
class KnownToday:
    """The ledger, the recurring payments and the expected income as of today."""

    income: KnownIncome
    heard: dict[UUID, datetime | None]
    gaps: list[Unsaved]


def known_today(conn: Connection, owner_id: UUID) -> KnownToday:
    # Asked first, so that a refresh in between can't hide that something is missing.
    heard = last_heard(conn, owner_id)
    found, gaps = gaps_around(conn, owner_id, lambda: known_income(conn, owner_id))
    found = replace(found, ledger=replace(found.ledger, day=_today()))
    return KnownToday(found, heard, gaps)


def project(
    conn: Connection, owner_id: UUID, known: KnownToday | None = None
) -> CashAhead:
    known = known or known_today(conn, owner_id)
    found, ledger = known.income, known.income.ledger
    return cash_ahead(
        ledger.accounts,
        ledger.ledger,
        ledger.current,
        found.current,
        load_planned(conn, owner_id),
        _readings(conn, owner_id, known.heard),
        ledger.day,
        gaps=known.gaps,
    )


def _answer(found: CashAhead) -> CashProjections:
    return CashProjections(
        as_of=datetime.now(UTC),
        until=found.until,
        accounts=[_projection(account) for account in found.accounts],
        planned=[
            PlannedItem(
                id=plan.id,
                from_account_id=plan.from_account,
                to_account_id=plan.to_account,
                amount=_amount(plan.amount),
                due_on=plan.due_on,
                made_on=plan.made_on,
                state=state,
                moved=plan.id in found.begun,
            )
            for plan, state in found.planned
        ],
    )


def _check(conn: Connection, owner_id: UUID, plan: PlannedPayment) -> None:
    rows = conn.execute(
        select(AccountRow.id, AccountRow.kind, AccountRow.currency)
        .add_columns(AccountRow.archived_at)
        .where(AccountRow.owner_id == owner_id)
    )
    known = {row.id: row for row in rows}
    named = [each for each in (plan.from_account, plan.to_account) if each]
    if not known.keys() >= set(named):
        raise HTTPException(404, "Account not found")
    if len(set(named)) < len(named):
        raise HTTPException(409, "Choose two different accounts")
    if any(known[each].archived_at for each in named):
        raise HTTPException(409, "An account is closed")
    if any(known[each].currency != "USD" for each in named):
        raise HTTPException(409, "An account is not in USD")
    if known[plan.from_account].kind not in LEAVES:
        raise HTTPException(409, "Money can't leave this account")
    # The owner's day can be the one before.
    first = _today() - timedelta(days=1)
    if not first <= plan.due_on <= first + FURTHEST:
        raise HTTPException(409, "Choose a day from today on, within a year")


def _same(
    conn: Connection,
    owner_id: UUID,
    stored: PlannedPayment,
    plan: PlannedPayment,
) -> bool:
    """Whether only the day changes, and not what is planned."""
    rows = conn.execute(continued_accounts(owner_id))
    goes_on = {row.old_id: row.new_id for row in rows}

    def what(each: PlannedPayment) -> tuple[Money, UUID, UUID | None]:
        start, end = each.from_account, each.to_account
        return each.amount, goes_on.get(start, start), end and goes_on.get(end, end)

    return what(stored) == what(plan)


@router.get("/cash-projections", responses=SIGN_IN)
def cash_projections(access: Access) -> CashProjections:
    """What each cash account will hold on each of the next 30 days.

    It adds only movements that have a date to the last balance: pending charges,
    recurring payments, confirmed paydays and what the owner planned.
    """
    return _answer(project(*access))


@router.put("/planned-payments/{plan_id}", responses=SIGN_IN | NOT_FOUND | CONFLICT)
def set_planned_payment(
    plan_id: UUID, body: PlannedChoice, access: Access
) -> CashProjections:
    """Plan a payment or a transfer, or change one. It never moves money.

    Create an ID for a new one and send the same one again when retrying. Returns all
    of the projections.
    """
    conn, owner_id = access
    now_on = _today()
    tomorrow = now_on + timedelta(days=1)
    lock_ledger(conn, owner_id)
    planned = load_planned(conn, owner_id)
    stored = next((plan for plan in planned if plan.id == plan_id), None)
    plan = PlannedPayment(
        id=plan_id,
        amount=Money(Decimal(body.amount), "USD"),
        due_on=body.due_on,
        from_account=body.from_account_id,
        to_account=body.to_account_id,
        # The owner's day can be the one before, and so can that of the transaction.
        made_on=min(body.made_on or now_on, tomorrow, body.due_on),
    )
    is_new = not body.made_on
    if stored:
        before = project(conn, owner_id)
        if is_new and _same(conn, owner_id, stored, plan):
            plan = replace(plan, made_on=min(stored.made_on, body.due_on))
            is_new = False
        if plan == stored:
            return _answer(before)
        # On another day, its own transaction would not be found any more.
        if plan_id in before.begun | before.done:
            raise HTTPException(409, "The money has moved already")
    _check(conn, owner_id, plan)
    if not stored and len(planned) >= MAX_PLANNED:
        found = project(conn, owner_id)
        if len(found.planned) >= MAX_PLANNED:
            raise HTTPException(409, "There are too many planned payments")
    save_planned(conn, owner_id, plan)
    found = project(conn, owner_id)
    if is_new and now_on < plan.due_on and plan_id in found.begun:
        # What is there already is something else.
        save_planned(conn, owner_id, replace(plan, made_on=tomorrow))
        found = project(conn, owner_id)
    # The transaction of one that is gone could be taken for one that never came.
    asked = {p.amount for p, state in found.planned if state == PlanState.MISSED}
    old = found.done & {
        p.id for p in planned if p.due_on < now_on - KEPT and p.amount not in asked
    }
    if old:
        forget_planned(conn, owner_id, old - {plan_id})
    return _answer(found)


@router.delete("/planned-payments/{plan_id}", responses=SIGN_IN)
def delete_planned_payment(plan_id: UUID, access: Access) -> CashProjections:
    """Remove a planned payment. One that is gone is fine. Transactions stay."""
    conn, owner_id = access
    lock_ledger(conn, owner_id)
    remove_planned(conn, owner_id, plan_id)
    return _answer(project(conn, owner_id))
