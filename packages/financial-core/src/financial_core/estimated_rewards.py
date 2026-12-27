"""About how much each credit card earned this year. See ADR 0047.

It is an estimate from the purchases and the card's rates, and is in no other total.
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, localcontext
from uuid import UUID

from financial_core.accounts import Account, Money
from financial_core.breakdown import ZERO, first_days
from financial_core.card_rewards import (
    DatedRate,
    LimitPeriod,
    RateKind,
    RateLimit,
    RewardCategory,
)
from financial_core.cash_flow import TransferDecision, cash_flow
from financial_core.ledger import Category, Transaction

_TRAVEL = RewardCategory.TRAVEL
_WATCHED = frozenset({RewardCategory.STREAMING, RewardCategory.ENTERTAINMENT})
_DINING = frozenset({RewardCategory.DINING})
_TRANSIT = frozenset({RewardCategory.TRANSIT})
_PHONE = frozenset({RewardCategory.INTERNET_AND_PHONE})
_UTILITIES = frozenset({RewardCategory.UTILITIES})
# Plaid's detailed codes, stored with a transaction since ADR 0028. Those that cards
# rarely count, such as bars, parking and superstores, earn the normal rate.
OF_DETAIL: Mapping[str, frozenset[RewardCategory]] = {
    "FOOD_AND_DRINK_COFFEE": _DINING,
    "FOOD_AND_DRINK_FAST_FOOD": _DINING,
    "FOOD_AND_DRINK_RESTAURANT": _DINING,
    "FOOD_AND_DRINK_OTHER_FOOD_AND_DRINK": _DINING,
    "FOOD_AND_DRINK_GROCERIES": frozenset({RewardCategory.GROCERIES}),
    "TRANSPORTATION_GAS": frozenset({RewardCategory.GAS}),
    "TRAVEL_FLIGHTS": frozenset({_TRAVEL, RewardCategory.FLIGHTS}),
    "TRAVEL_LODGING": frozenset({_TRAVEL, RewardCategory.HOTELS}),
    "TRAVEL_RENTAL_CARS": frozenset({_TRAVEL, RewardCategory.CAR_RENTALS}),
    "TRAVEL_OTHER_TRAVEL": frozenset({_TRAVEL}),
    "TRANSPORTATION_PUBLIC_TRANSIT": _TRANSIT,
    "TRANSPORTATION_TAXIS_AND_RIDE_SHARES": _TRANSIT,
    "ENTERTAINMENT_TV_AND_MOVIES": _WATCHED,
    "ENTERTAINMENT_MUSIC_AND_AUDIO": _WATCHED,
    "ENTERTAINMENT_SPORTING_EVENTS_AMUSEMENT_PARKS_AND_MUSEUMS": frozenset(
        {RewardCategory.ENTERTAINMENT}
    ),
    "MEDICAL_PHARMACIES_AND_SUPPLEMENTS": frozenset({RewardCategory.DRUGSTORES}),
    "HOME_IMPROVEMENT_HARDWARE": frozenset({RewardCategory.HOME_IMPROVEMENT}),
    "GENERAL_MERCHANDISE_OFFICE_SUPPLIES": frozenset({RewardCategory.OFFICE_SUPPLIES}),
    "RENT_AND_UTILITIES_INTERNET_AND_CABLE": _PHONE,
    "RENT_AND_UTILITIES_TELEPHONE": _PHONE,
    "RENT_AND_UTILITIES_GAS_AND_ELECTRICITY": _UTILITIES,
    "RENT_AND_UTILITIES_WATER": _UTILITIES,
    "RENT_AND_UTILITIES_SEWAGE_AND_WASTE_MANAGEMENT": _UTILITIES,
    "RENT_AND_UTILITIES_OTHER_UTILITIES": _UTILITIES,
}
# For what comes without a code, such as an upload. The others are wider than any rate.
_OF_CATEGORY: Mapping[Category | None, frozenset[RewardCategory]] = {
    Category.GROCERIES: frozenset({RewardCategory.GROCERIES}),
    Category.DINING: _DINING,
    Category.TRAVEL: frozenset({_TRAVEL}),
}
# Cash, loans and what a bank charges earn nothing.
_NO_PURCHASE = frozenset(
    {
        Category.FEES,
        Category.CASH_AND_CHECKS,
        Category.LOAN_PAYMENTS,
        Category.SENT_TO_PEOPLE,
        Category.UNLINKED_CARDS,
    }
)
_NO_PURCHASE_DETAILS = ("BANK_FEES", "LOAN_", "TRANSFER_", "INCOME")


@dataclass(frozen=True)
class AddedRate:
    """What the owner says that a card earns for some categories."""

    id: UUID
    rate: Decimal
    categories: frozenset[RewardCategory]
    # The first and the last day on which it counts. None is open.
    starts_on: date | None
    ends_on: date | None


@dataclass(frozen=True)
class HeldCard:
    account_id: UUID
    rates: tuple[DatedRate, ...]
    added: tuple[AddedRate, ...]


@dataclass(frozen=True)
class ListedEarnings:
    dated: DatedRate
    # None if we can't tell which purchases earn it, or know of no purchases at all.
    earned: Money | None


@dataclass(frozen=True)
class AddedEarnings:
    added: AddedRate
    limit: RateLimit | None
    earned: Money | None


@dataclass(frozen=True)
class CardRewards:
    account_id: UUID
    # The first day of this year from which transactions are known. None without any.
    since: date | None
    # The sum of what the rates earned. None if none of them can be used.
    earned: Money | None
    rates: tuple[ListedEarnings, ...]
    added: tuple[AddedEarnings, ...]


def reward_categories(row: Transaction) -> frozenset[RewardCategory]:
    """What a purchase is to a card. A card goes by the shop, so the source is asked."""
    if row.category_detail is not None:
        return OF_DETAIL.get(row.category_detail, frozenset())
    return _OF_CATEGORY.get(row.category, frozenset())


def card_rewards(
    owner_id: UUID,
    accounts: Iterable[Account],
    transactions: Iterable[Transaction],
    decisions: Iterable[TransferDecision],
    cards: Iterable[HeldCard],
    today: date,
) -> list[CardRewards]:
    """Estimate what each card earned in the calendar year of today.

    Pass the whole ledger. The purchases and refunds are those that count as spending.
    """
    accounts, transactions = list(accounts), list(transactions)
    start, end = date(today.year, 1, 1), date(today.year + 1, 1, 1)
    flow = cash_flow(owner_id, accounts, transactions, decisions, start=start, end=end)
    first = first_days(accounts, transactions)
    dollars = {a.id for a in accounts if a.currency == "USD"}
    bought: dict[UUID, list[Transaction]] = defaultdict(list)
    for row in flow.spent:
        if _earns(row):
            bought[row.account_id].append(row)
    found = []
    for card in cards:
        known = first.get(card.account_id) if card.account_id in dollars else None
        if known is not None and known >= end:
            known = None
        since = None if known is None else max(known, start)
        found.append(_estimate(card, bought[card.account_id], since, start, today))
    return found


def _earns(row: Transaction) -> bool:
    return row.category not in _NO_PURCHASE and not (
        row.category_detail or ""
    ).startswith(_NO_PURCHASE_DETAILS)


@dataclass(eq=False)
class _Rate:
    """One rate while the purchases are gone through."""

    percent: Decimal
    limit: RateLimit | None = None
    # The spending that counts toward the limit, by the start of its period. A rate
    # that was only reworded, or that the owner added for the list's, goes on with it.
    used: dict[date, Decimal] = field(default_factory=lambda: defaultdict(Decimal))
    spent: Decimal = Decimal(0)

    def period(self, day: date) -> date | None:
        return None if self.limit is None else _period_start(self.limit.period, day)

    def room(self, day: date) -> Decimal | None:
        if self.limit is None:
            return None
        used = self.used[_period_start(self.limit.period, day)]
        return max(self.limit.amount - used, Decimal(0))

    def add(self, amount: Decimal, day: date) -> None:
        self.spent += amount
        if (period := self.period(day)) is not None:
            self.used[period] += amount

    def earned(self) -> Money:
        # A percent, and as many points or miles for a dollar at one cent each.
        cents = (self.spent * self.percent / 100).quantize(
            Decimal("0.01"), ROUND_HALF_UP
        )
        return Money(cents, "USD")


def _period_start(period: LimitPeriod, day: date) -> date:
    size = {LimitPeriod.MONTH: 1, LimitPeriod.QUARTER: 3, LimitPeriod.YEAR: 12}[period]
    return date(day.year, (day.month - 1) // size * size + 1, 1)


def _estimate(
    card: HeldCard,
    rows: Sequence[Transaction],
    since: date | None,
    start: date,
    today: date,
) -> CardRewards:
    listed = [d for d in card.rates if _told(d, start, today)]
    added = [a for a in card.added if a.ends_on is None or a.ends_on >= start]
    # Exact for every amount that the database can hold in practice.
    with localcontext(prec=100):
        limits: dict[object, dict[date, Decimal]] = defaultdict(
            lambda: defaultdict(Decimal)
        )
        of_listed = {
            d: _Rate(d.rate.rate, d.rate.limit, limits[_shared_limit(d)])
            for d in listed
        }
        of_added = {}
        for own in added:
            source = _stands_for(own, listed)
            of_added[own.id] = (
                _Rate(own.rate)
                if source is None
                else _Rate(own.rate, source.rate.limit, limits[_shared_limit(source)])
            )
        _go_through(rows, of_listed, [(own, of_added[own.id]) for own in added])
        rates = tuple(
            ListedEarnings(
                d,
                of_listed[d].earned() if since is not None and _usable(d) else None,
            )
            for d in listed
        )
        owned = tuple(
            AddedEarnings(
                own,
                of_added[own.id].limit,
                of_added[own.id].earned() if since is not None else None,
            )
            for own in added
        )
    each = [*(r.earned for r in rates), *(a.earned for a in owned)]
    known = [earned for earned in each if earned is not None]
    return CardRewards(
        card.account_id, since, sum(known, ZERO) if known else None, rates, owned
    )


def _told(dated: DatedRate, start: date, today: date) -> bool:
    """Whether the card had this rate at any time from the start until today."""
    first, end = dated.starts_on or date.min, dated.ended_on or date.max
    return max(first, start) < end and first <= max(today, start)


def _usable(dated: DatedRate) -> bool:
    return dated.rate.label is None or bool(dated.rate.categories)


def _shared_limit(dated: DatedRate) -> object:
    return dated.rate.kind, dated.rate.categories


def _stands_for(own: AddedRate, listed: Iterable[DatedRate]) -> DatedRate | None:
    """The rotating or chosen rate whose categories the owner filled in, if any."""
    return next(
        (
            d
            for d in listed
            if d.rate.kind != RateKind.FIXED
            and d.rate.rate == own.rate
            and d.rate.limit is not None
        ),
        None,
    )


def _go_through(
    rows: Sequence[Transaction],
    listed: Mapping[DatedRate, _Rate],
    added: Sequence[tuple[AddedRate, _Rate]],
) -> None:
    """Share out each purchase over the rates that fit it, and take refunds back."""
    # What purchases of the same kinds left in each rate, while its limits lasted.
    left: dict[tuple[object, ...], Decimal] = defaultdict(Decimal)
    # For what no rate covers, so that a refund can come off that too.
    nothing = _Rate(Decimal(0))
    for row in sorted(rows, key=lambda r: (r.posted_on, r.amount.amount > 0)):
        day, kinds = row.posted_on, reward_categories(row)
        own = [
            rate
            for a, rate in added
            if a.categories & kinds
            and (a.starts_on or date.min) <= day <= (a.ends_on or date.max)
        ]
        of_list = [
            rate
            for d, rate in listed.items()
            if (d.rate.label is None or d.rate.categories & kinds)
            and (d.starts_on or date.min) <= day < (d.ended_on or date.max)
        ]
        # The owner's come first, whatever the list says.
        fitting = [
            *sorted(own, key=lambda rate: -rate.percent),
            *sorted(of_list, key=lambda rate: -rate.percent),
            nothing,
        ]
        # Until one of the limits begins again, a refund can belong to any purchase.
        lasting = tuple(rate.period(day) for rate in fitting)
        amount = -row.amount.amount
        if amount >= 0:
            for rate in fitting:
                room = rate.room(day)
                part = amount if room is None else min(amount, room)
                rate.add(part, day)
                left[id(rate), kinds, lasting] += part
                amount -= part
            continue
        # The last dollars of a purchase earned the least, so they go back first.
        for rate in reversed(fitting):
            part = min(-amount, left[id(rate), kinds, lasting])
            rate.add(-part, day)
            left[id(rate), kinds, lasting] -= part
            amount += part
        # For a purchase that we don't know or that had other rates.
        fitting[0].spent += amount
