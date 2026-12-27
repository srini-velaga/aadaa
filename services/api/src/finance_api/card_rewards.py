"""Which card each account is, and about how much it earned. See ADR 0047."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Literal, Self
from uuid import UUID

from fastapi import APIRouter, HTTPException
from financial_core.accounts import Account, AccountType
from financial_core.card_rewards import (
    LimitPeriod,
    RateKind,
    RateLimit,
    RewardCategory,
    RewardUnit,
)
from financial_core.estimated_rewards import (
    AddedRate,
    CardRewards,
    HeldCard,
    card_rewards,
)
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)
from sqlalchemy import Connection

from database import sample_card
from database.balances import RequestConflict, accounts_on
from database.ledger import load_ledger
from database.picked_cards import (
    Product,
    add_rate,
    all_products,
    held_cards,
    pick_card,
    remove_rate,
    take_pick_back,
)

from .accounts import NOT_FOUND, Access, Day, RequestId, _storable, today
from .demo import DemoAccess
from .overview import _text
from .storage import check_card_rates
from .transactions import SIGN_IN

router = APIRouter(
    prefix="/v1", responses=SIGN_IN | {503: {"description": "Unavailable"}}
)
demo_router = APIRouter(
    prefix="/v1/demo", responses={503: {"description": "Demo unavailable"}}
)
CONFLICT = {
    409: {
        "description": (
            "Not an open credit card, no card is picked, or the request ID was used"
        )
    }
}


def _percent(value: str) -> str:
    if not 0 < Decimal(value) <= 100:
        raise ValueError("A rate is above 0 and at most 100")
    return value


Rate = Annotated[
    str,
    StringConstraints(pattern=r"^[0-9]{1,3}(\.[0-9]{1,2})?$"),
    AfterValidator(_percent),
    Field(
        description=(
            "In percent, or in points or miles for each dollar, as the card's unit "
            "says. Above 0 and at most 100."
        )
    ),
]
Categories = Annotated[
    list[RewardCategory],
    Field(
        description="Kinds of purchases. Flights, hotels and car rentals are travel."
    ),
]
Earned = Annotated[
    str | None,
    Field(
        description=(
            "About how much in USD, with a point or a mile as one cent. Below zero "
            "when refunds were more than purchases."
        )
    ),
]


class CardProduct(BaseModel):
    id: str
    name: str
    issuer: str
    annual_fee: str | None = Field(
        description="The current one in USD. Null means unknown, never zero."
    )
    unit: RewardUnit = Field(
        description="What a rate of 3 is: 3% back, or 3 points or miles for a dollar."
    )
    listed: bool = Field(
        description="False once the list no longer has it. People may still hold it."
    )


class Limit(BaseModel):
    amount: str = Field(description="Spending in USD in each period.")
    period: LimitPeriod


class ListedRate(BaseModel):
    label: str | None = Field(
        description="In the list's own words. Null is the rate of everything else."
    )
    rate: str
    kind: RateKind = Field(
        description=(
            "For a rotating or a chosen one, the list doesn't say which categories "
            "count now. The owner can add them."
        )
    )
    categories: Categories
    limit: Limit | None = Field(
        description="Null without one, and for one that we can't read."
    )
    starts_on: date | None = Field(
        description="When we first saw a new rate. Null if the card came with it."
    )
    ended_on: date | None = Field(
        description="The first day on which it no longer counted. Null while it does."
    )
    earned: Earned = Field(
        description=(
            "Null if nothing tells which purchases earn this rate. They then count at "
            "the card's normal rate. Also null without any transactions."
        )
    )


class AddedCardRate(BaseModel):
    id: UUID
    rate: str
    categories: Categories
    limit: Limit | None = Field(
        description="That of the card's rotating or chosen rate, if this is as high."
    )
    starts_on: date | None = Field(description="The first day it counts. Null is open.")
    ends_on: date | None = Field(description="The last day it counts. Null is open.")
    earned: Earned


class RewardCard(BaseModel):
    account_id: UUID
    card: CardProduct | None = Field(description="Null until the owner picks it.")
    since: date | None = Field(
        description=(
            "The first day that the amounts include. After January 1 when earlier "
            "transactions are not known. Null without any, or without a card."
        )
    )
    earned: Earned = Field(
        description=(
            "The sum of what the rates earned. In no other total. Null if no rate can "
            "be used or nothing is known."
        )
    )
    rates: list[ListedRate] = Field(
        description="Every rate that the card had this year, the highest first."
    )
    added: list[AddedCardRate] = Field(
        description="What the owner added, without what ended before this year."
    )


class CardRewardsReport(BaseModel):
    as_of: datetime = Field(description="When these were worked out.")
    currency: Literal["USD"] = "USD"
    year: int = Field(description="The calendar year that the amounts are for.")
    cards: list[RewardCard] = Field(
        description="Every credit card account that is not archived."
    )


class PickedCard(BaseModel):
    model_config = ConfigDict(extra="forbid")
    card_id: Annotated[
        str,
        AfterValidator(_storable),
        Field(max_length=200, description="From the list of cards."),
    ]


class NewCardRate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: RequestId
    rate: Rate
    categories: Annotated[
        list[RewardCategory], Field(min_length=1, max_length=len(RewardCategory))
    ]
    starts_on: Day | None = Field(None, description="The first day it counts.")
    ends_on: Day | None = Field(None, description="The last day it counts.")

    @model_validator(mode="after")
    def _in_order(self) -> Self:
        if self.starts_on and self.ends_on and self.ends_on < self.starts_on:
            raise ValueError("The last day cannot be before the first")
        return self


def _number(value: Decimal) -> str:
    return format(value.normalize(), "f")


def _product(product: Product) -> CardProduct:
    fee = product.annual_fee
    return CardProduct(
        id=product.id,
        name=product.name,
        issuer=product.issuer,
        annual_fee=None if fee is None else _number(fee),
        unit=product.unit,
        listed=product.listed,
    )


def _limit(limit: RateLimit | None) -> Limit | None:
    if limit is None:
        return None
    return Limit(amount=_number(limit.amount), period=limit.period)


def _card(product: Product, found: CardRewards) -> RewardCard:
    return RewardCard(
        account_id=found.account_id,
        card=_product(product),
        since=found.since,
        earned=_text(found.earned),
        rates=[
            ListedRate(
                label=of.dated.rate.label,
                rate=_number(of.dated.rate.rate),
                kind=of.dated.rate.kind,
                categories=sorted(of.dated.rate.categories),
                limit=_limit(of.dated.rate.limit),
                starts_on=of.dated.starts_on,
                ended_on=of.dated.ended_on,
                earned=_text(of.earned),
            )
            for of in found.rates
        ],
        added=[
            AddedCardRate(
                id=of.added.id,
                rate=_number(of.added.rate),
                categories=sorted(of.added.categories),
                limit=_limit(of.limit),
                starts_on=of.added.starts_on,
                ends_on=of.added.ends_on,
                earned=_text(of.earned),
            )
            for of in found.added
        ],
    )


def _report(
    conn: Connection, owner_id: UUID, held: dict[UUID, tuple[Product, HeldCard]]
) -> tuple[list[Account], dict[UUID, RewardCard], int]:
    """The owner's accounts, and what each of the cards earned in this year."""
    accounts, day = accounts_on(conn, owner_id, today()), datetime.now(UTC).date()
    if not held:
        return accounts, {}, day.year
    ledger, decisions = load_ledger(conn, owner_id)
    cards = [card for _, card in held.values()]
    found = card_rewards(owner_id, accounts, ledger, decisions, cards, day)
    shown = {one.account_id: _card(held[one.account_id][0], one) for one in found}
    return accounts, shown, day.year


def _answer(
    accounts: list[Account], shown: dict[UUID, RewardCard], year: int
) -> CardRewardsReport:
    return CardRewardsReport(
        as_of=datetime.now(UTC),
        year=year,
        cards=[
            shown.get(a.id)
            or RewardCard(
                account_id=a.id, card=None, since=None, earned=None, rates=[], added=[]
            )
            for a in accounts
            if a.kind == AccountType.CREDIT_CARD and a.archived_at is None
        ],
    )


def _one(conn: Connection, owner_id: UUID, account_id: UUID) -> RewardCard:
    held = held_cards(conn, owner_id, account_id)
    return _report(conn, owner_id, held)[1][account_id]


def _open_card(conn: Connection, owner_id: UUID, account_id: UUID) -> None:
    """Refuse an account that is not the owner's, or not a credit card in use."""
    accounts = {a.id: a for a in accounts_on(conn, owner_id, today())}
    account = accounts.get(account_id)
    if account is None:
        raise HTTPException(404, "Account not found")
    if account.kind != AccountType.CREDIT_CARD or account.archived_at is not None:
        raise HTTPException(409, "Only a credit card that is not archived has rewards")


@router.get("/card-products")
def card_products(access: Access) -> list[CardProduct]:
    """List every card that can be picked, by name. The same for everyone.

    It has a few hundred, so search it where it is shown. Then what a person types
    stays with them. The screen has to name OpenCard DB and its license, CC BY 4.0.
    """
    conn, _ = access
    return [_product(product) for product in all_products(conn)]


@router.get("/card-rewards")
def rewards(access: Access) -> CardRewardsReport:
    """Estimate what each credit card earned this year, with every rate it has.

    The amounts are in no total of the overview or the cash flow.
    """
    conn, owner_id = access
    return _answer(*_report(conn, owner_id, held_cards(conn, owner_id)))


@demo_router.get("/card-rewards")
def demo_rewards(access: DemoAccess) -> CardRewardsReport:
    """The rewards of the synthetic owner's made-up card. No sign-in is needed."""
    conn, owner_id = access
    ledger, decisions = load_ledger(conn, owner_id, demo=True)
    accounts = accounts_on(conn, owner_id, today(), demo=True)
    # The sample ends on a fixed day, so that is its today.
    day = max((row.posted_on for row in ledger), default=today())
    held = [sample_card.HELD]
    found = card_rewards(owner_id, accounts, ledger, decisions, held, day)
    shown = {one.account_id: _card(sample_card.PRODUCT, one) for one in found}
    return _answer(accounts, shown, day.year)


@router.put("/accounts/{account_id}/card", responses=NOT_FOUND | CONFLICT)
def pick(account_id: UUID, body: PickedCard, access: Access) -> RewardCard:
    """Say which card an account is, or change it. Returns its rewards.

    What the owner added stays when they pick another card. Repeating it is safe.
    """
    _open_card(*access, account_id)
    if not pick_card(*access, account_id, body.card_id):
        raise HTTPException(404, "Card not found")
    return _one(*access, account_id)


@router.delete("/accounts/{account_id}/card", status_code=204)
def take_back(account_id: UUID, access: Access) -> None:
    """Forget which card an account is, and every rate that the owner added to it.

    An account without a card gives the same answer, so repeating it is safe.
    """
    take_pick_back(*access, account_id)


@router.post(
    "/accounts/{account_id}/card/rates",
    status_code=201,
    responses=NOT_FOUND | CONFLICT,
)
def add(account_id: UUID, body: NewCardRate, access: Access) -> RewardCard:
    """Say what the card earns for some categories. Returns its rewards.

    It counts before the card's own rates, also when it is lower. Use it for rotating
    or chosen categories, and for a rate that the list doesn't have. Pick the card
    first.
    """
    conn, owner_id = access
    _open_card(conn, owner_id, account_id)
    rate = AddedRate(
        body.request_id,
        Decimal(body.rate),
        frozenset(body.categories),
        body.starts_on,
        body.ends_on,
    )
    try:
        if not add_rate(conn, owner_id, account_id, rate):
            raise HTTPException(409, "Pick the card of this account first")
    except RequestConflict as error:
        raise HTTPException(409, str(error)) from None
    check_card_rates(conn, owner_id)
    return _one(conn, owner_id, account_id)


@router.delete("/accounts/{account_id}/card/rates/{rate_id}", status_code=204)
def remove(account_id: UUID, rate_id: UUID, access: Access) -> None:
    """Remove a rate that the owner added. One that is gone gives the same answer."""
    remove_rate(*access, account_id, rate_id)
