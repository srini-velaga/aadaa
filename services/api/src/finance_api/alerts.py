"""What stands out in the owner's money, and what they have read. See ADR 0043."""

from collections.abc import Iterable
from datetime import UTC, date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter
from financial_core.alerts import (
    AlertKind,
    BankAlert,
    CategoryAlert,
    PaycheckAlert,
    PriceAlert,
    QuarterAlert,
    alerts,
    bank_alert,
    price_alerts,
    quarter_alerts,
)
from financial_core.card_rewards import RewardUnit
from financial_core.connections import ConnectionState
from financial_core.estimated_rewards import HeldCard
from financial_core.ledger import Category
from financial_core.recurring import recurring_payments
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection

from database import sample_card
from database.alerts import forget_read, mark_read, read_alerts
from database.balances import accounts_on
from database.bill_schedules import load_schedules
from database.ledger import load_ledger
from database.picked_cards import Product, held_cards
from database.recurring import dropped_payments, heard_until
from database.refresh import connections
from database.sync import load_ledger_and_gaps

from .accounts import Access, today
from .card_rewards import _number
from .demo import DemoAccess
from .overview import _text
from .recurring import PaymentId
from .transactions import SIGN_IN

router = APIRouter(prefix="/v1", responses={503: {"description": "Unavailable"}})
AlertId = Annotated[
    str,
    Field(
        min_length=1,
        max_length=100,
        description="Stays the same for as long as the alert says the same thing.",
    ),
]
Period = Annotated[
    str, Field(description="YYYY-MM, a month of the cash flow breakdown.")
]


class ReadAlert(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # In the body, because addresses end up in the logs of the host.
    id: AlertId


class _Alert(BaseModel):
    id: AlertId
    read: bool = Field(description="Always false in the demo, which stores nothing.")


class SignInAlert(_Alert):
    kind: Literal[AlertKind.BANK_SIGN_IN] = Field(
        description="A bank sends nothing until the owner signs in there again."
    )
    connection_id: UUID
    institution_name: str | None


class SpendingAlert(_Alert):
    kind: Literal[AlertKind.ABOVE_USUAL, AlertKind.USUAL_REACHED] = Field(
        description=(
            "Above usual: clearly more than in a usual month. Usual reached: as much "
            "as in a usual month, with a week or more left. A category has one of them."
        )
    )
    category: Category | UUID = Field(
        description="An ID is one of the owner's own categories."
    )
    period: Period
    spent: str = Field(description="In this month so far.")
    usual: str = Field(
        description=(
            "The middle one of the last six full months, or of at least three. Zero "
            "for a category that most of them don't have."
        )
    )
    over: str = Field(description="How much more was spent than usual.")


class IncomeAlert(_Alert):
    kind: Literal[AlertKind.PAYCHECK] = Field(
        description="From a source that paid before, for a week."
    )
    transaction_id: UUID
    source: str
    posted_on: date
    period: Period
    amount: str


class PriceRiseAlert(_Alert):
    kind: Literal[AlertKind.PRICE_RISE] = Field(
        description=(
            "A recurring payment that usually costs the same went up by $1 or more. "
            "Told for a month."
        )
    )
    payment_id: PaymentId = Field(
        description="The ID that this payment has now in the recurring payments."
    )
    name: str
    category: Category | UUID | None = Field(
        description=(
            "Null is uncategorized. An ID is one of the owner's own categories."
        )
    )
    posted_on: date = Field(description="When the new price was first paid.")
    amount_before: str
    amount: str
    rise: str = Field(description="How much more it costs each time.")


class NewQuarterAlert(_Alert):
    kind: Literal[AlertKind.NEW_QUARTER] = Field(
        description=(
            "New bonus categories of a card that the owner picked. Told from two weeks "
            "before a quarter until it ends, or until the owner adds a category for it."
        )
    )
    account_id: UUID
    card: str = Field(description="The name of the card.")
    unit: RewardUnit
    rate: str = Field(
        description=(
            "In percent, or in points or miles for each dollar, as the unit says. Use "
            "it and the two days for the category that the owner adds."
        )
    )
    starts_on: date = Field(description="The first day of the quarter.")
    ends_on: date = Field(description="The last day of the quarter.")


class Alerts(BaseModel):
    as_of: datetime = Field(description="When these were worked out.")
    currency: Literal["USD"] = "USD"
    alerts: list[
        Annotated[
            SignInAlert
            | SpendingAlert
            | IncomeAlert
            | PriceRiseAlert
            | NewQuarterAlert,
            Field(discriminator="kind"),
        ]
    ] = Field(description="The most important first, with those that were read.")


type _Found = BankAlert | CategoryAlert | PaycheckAlert | PriceAlert | QuarterAlert
type _Item = (
    SignInAlert | SpendingAlert | IncomeAlert | PriceRiseAlert | NewQuarterAlert
)


def _quarters(
    held: Iterable[tuple[Product, HeldCard]], day: date
) -> list[QuarterAlert]:
    """What the picked cards have to tell, the newest quarter first."""
    found = [
        alert
        for product, card in held
        for alert in quarter_alerts(card, product.id, product.name, product.unit, day)
    ]
    return sorted(found, key=lambda a: (-a.starts_on.toordinal(), -a.rate, a.id))


def _own(conn: Connection, owner_id: UUID) -> list[_Found]:
    # Before the ledger, as in the list of recurring payments.
    heard = heard_until(conn, owner_id)
    ledger, decisions, unsaved = load_ledger_and_gaps(conn, owner_id)
    accounts, day = accounts_on(conn, owner_id, today()), datetime.now(UTC).date()
    banks = [
        bank_alert(
            row.id,
            row.institution_name,
            ConnectionState(row.state),
            row.last_success_at,
        )
        for row in conn.execute(connections(owner_id))
    ]
    recurring = recurring_payments(
        owner_id,
        accounts,
        ledger,
        decisions,
        day,
        last_day=today(),
        heard=heard,
        dropped=dropped_payments(conn, owner_id),
        schedules=load_schedules(conn, owner_id),
    )
    in_use = {account.id for account in accounts if account.archived_at is None}
    held = held_cards(conn, owner_id)
    return [
        *(bank for bank in banks if bank),
        *alerts(owner_id, accounts, ledger, decisions, day, unsaved, last_day=today()),
        *price_alerts(recurring, day),
        *_quarters((held[account] for account in held.keys() & in_use), day),
    ]


def _sample(conn: Connection, owner_id: UUID) -> list[_Found]:
    ledger, decisions = load_ledger(conn, owner_id, demo=True)
    accounts = accounts_on(conn, owner_id, today(), demo=True)
    # The sample ends on a fixed day, so that is its today.
    day = max((row.posted_on for row in ledger), default=today())
    recurring = recurring_payments(owner_id, accounts, ledger, decisions, day)
    return [
        *alerts(owner_id, accounts, ledger, decisions, day),
        *price_alerts(recurring, day),
        *_quarters([(sample_card.PRODUCT, sample_card.HELD)], day),
    ]


def _item(alert: _Found, read: bool) -> _Item:
    match alert:
        case BankAlert():
            return SignInAlert(
                id=alert.id,
                read=read,
                kind=AlertKind.BANK_SIGN_IN,
                connection_id=alert.connection_id,
                institution_name=alert.institution_name,
            )
        case CategoryAlert():
            return SpendingAlert.model_validate(
                {
                    "id": alert.id,
                    "read": read,
                    "kind": alert.kind,
                    "category": alert.category,
                    "period": alert.period,
                    "spent": _text(alert.spent),
                    "usual": _text(alert.usual),
                    "over": _text(alert.over),
                }
            )
        case PaycheckAlert():
            return IncomeAlert.model_validate(
                {
                    "id": alert.id,
                    "read": read,
                    "kind": AlertKind.PAYCHECK,
                    "transaction_id": alert.transaction_id,
                    "source": alert.source,
                    "posted_on": alert.posted_on,
                    "period": alert.period,
                    "amount": _text(alert.amount),
                }
            )
        case PriceAlert():
            return PriceRiseAlert.model_validate(
                {
                    "id": alert.id,
                    "read": read,
                    "kind": AlertKind.PRICE_RISE,
                    "payment_id": alert.payment_id,
                    "name": alert.name,
                    "category": alert.category,
                    "posted_on": alert.posted_on,
                    "amount_before": _text(alert.before),
                    "amount": _text(alert.amount),
                    "rise": _text(alert.rise),
                }
            )
        case QuarterAlert():
            return NewQuarterAlert(
                id=alert.id,
                read=read,
                kind=AlertKind.NEW_QUARTER,
                account_id=alert.account_id,
                card=alert.card,
                unit=alert.unit,
                rate=_number(alert.rate),
                starts_on=alert.starts_on,
                ends_on=alert.ends_on,
            )


def _answer(found: list[_Found], read: set[str]) -> Alerts:
    return Alerts(
        as_of=datetime.now(UTC),
        alerts=[_item(alert, alert.id in read) for alert in found],
    )


@router.get("/alerts", responses=SIGN_IN)
def current_alerts(access: Access) -> Alerts:
    """List what stands out now."""
    return _answer(_own(*access), read_alerts(*access))


@router.post("/alerts/read", responses=SIGN_IN)
def read_alert(body: ReadAlert, access: Access) -> Alerts:
    """Mark one as read, and list all of them again.

    Repeating it is safe. One that is gone by now is not stored.
    """
    found = _own(*access)
    current = {alert.id for alert in found}
    if body.id in current:
        mark_read(*access, body.id, current)
    return _answer(found, read_alerts(*access))


@router.post("/alerts/reset", responses=SIGN_IN)
def bring_alerts_back(access: Access) -> Alerts:
    """Mark every alert as not read, and list all of them again."""
    forget_read(*access)
    return _answer(_own(*access), set())


@router.get("/demo/alerts")
def demo_alerts(access: DemoAccess) -> Alerts:
    """The alerts of the synthetic owner. No sign-in is needed."""
    return _answer(_sample(*access), set())
