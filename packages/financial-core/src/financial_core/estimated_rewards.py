"""About how much each credit card earned this year. See ADR 0047.

It is an estimate from the purchases and the card's rates, and is in no other total.
"""

from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, localcontext
from uuid import UUID

from financial_core.accounts import Account, Money, continued_accounts
from financial_core.breakdown import ZERO, first_days, month_shift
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
    bought = _bought(owner_id, accounts, transactions, decisions, today.year)
    first = first_days(accounts, transactions)
    dollars = {a.id for a in accounts if a.currency == "USD"}
    found = []
    for card in cards:
        known = first.get(card.account_id) if card.account_id in dollars else None
        if known is not None and known >= end:
            known = None
        since = None if known is None else max(known, start)
        found.append(_estimate(card, bought[card.account_id], since, start, today))
    return found


def rewards_by_month(
    owner_id: UUID,
    accounts: Iterable[Account],
    transactions: Iterable[Transaction],
    decisions: Iterable[TransferDecision],
    cards: Iterable[HeldCard],
    months: Collection[date],
) -> dict[date, Money]:
    """What all of the cards earned in each month, given as its first day.

    It is what a year's estimate grew by in that month, so the months of a year add up
    to card_rewards on its last day. A refund can make a month negative. Months in
    which nothing is known of any card are left out.
    """
    accounts, transactions = list(accounts), list(transactions)
    # What was bought with a typed-in card that goes on as a bank's account is filed
    # under the bank's.
    continued = continued_accounts({a.id: a for a in accounts})
    cards = [card for card in cards if card.account_id not in continued]
    decisions = list(decisions)
    first = first_days(accounts, transactions)
    dollars = {a.id for a in accounts if a.currency == "USD"}
    bought = {
        year: _bought(owner_id, accounts, transactions, decisions, year)
        for year in ({month.year for month in months} if cards else ())
    }

    def until(card: HeldCard, year: int, end: date) -> Money | None:
        """What it earned in this year before that day."""
        known = first.get(card.account_id) if card.account_id in dollars else None
        if known is None or known >= end:
            return None
        start, last = date(year, 1, 1), end - timedelta(days=1)
        rows = [r for r in bought[year][card.account_id] if r.posted_on < end]
        return _estimate(card, rows, max(known, start), start, last).earned

    found: dict[date, Money] = {}
    for month in months:
        for card in cards:
            earned = until(card, month.year, month_shift(month, 1))
            if earned is not None:
                before = until(card, month.year, month) if month.month > 1 else None
                found[month] = found.get(month, ZERO) + earned - (before or ZERO)
    return found


def _bought(
    owner_id: UUID,
    accounts: Iterable[Account],
    transactions: Iterable[Transaction],
    decisions: Iterable[TransferDecision],
    year: int,
) -> dict[UUID, list[Transaction]]:
    """The purchases and refunds of each account that can earn something."""
    start, end = date(year, 1, 1), date(year + 1, 1, 1)
    flow = cash_flow(owner_id, accounts, transactions, decisions, start=start, end=end)
    bought: dict[UUID, list[Transaction]] = defaultdict(list)
    for row in flow.spent:
        if _earns(row):
            bought[row.account_id].append(row)
    return bought


def _earns(row: Transaction) -> bool:
    return row.category not in _NO_PURCHASE and not (
        row.category_detail or ""
    ).startswith(_NO_PURCHASE_DETAILS)


# What was spent since each month, quarter and year began.
_Used = dict[tuple[LimitPeriod, date], Decimal]


@dataclass(eq=False)
class _Rate:
    """One rate while the purchases are gone through."""

    percent: Decimal
    # The list's rates that can limit it, each on its own days, with the spending that
    # counts toward the limit. A rate that was only reworded, or that the owner added
    # for the list's, goes on with the same spending.
    limited_by: Sequence[tuple[DatedRate, _Used]] = ()
    spent: Decimal = Decimal(0)

    def limit(self, day: date) -> RateLimit | None:
        found = self._limit(day)
        return found[0] if found else None

    def room(self, day: date) -> Decimal | None:
        found = self._limit(day)
        if found is None:
            return None
        limit, used = found
        spent = used[limit.period, _period_start(limit.period, day)]
        return max(limit.amount - spent, Decimal(0))

    def add(self, amount: Decimal, day: date) -> None:
        self.spent += amount
        if (found := self._limit(day)) is not None:
            for period in LimitPeriod:
                found[1][period, _period_start(period, day)] += amount

    def earned(self) -> Money:
        # A percent, and as many points or miles for a dollar at one cent each.
        cents = (self.spent * self.percent / 100).quantize(
            Decimal("0.01"), ROUND_HALF_UP
        )
        return Money(cents, "USD")

    def _limit(self, day: date) -> tuple[RateLimit, _Used] | None:
        for dated, used in self.limited_by:
            if counts(dated, day) and dated.rate.limit is not None:
                return dated.rate.limit, used
        return None


@dataclass(eq=False)
class _Part:
    """What refunds left of a purchase, or of the part of it that earned one rate."""

    rate: _Rate
    amount: Decimal
    day: date
    # All rates that fitted that day, and how long the limits last that led to this one.
    fitting: Sequence[_Rate]
    periods: frozenset[LimitPeriod]

    @property
    def rates_after(self) -> int:
        """How many rates were left to try. The last dollars have the fewest."""
        return len(self.fitting) - self.fitting.index(self.rate)

    def lasts(self, day: date) -> bool:
        """Whether none of the limits began again by this day."""
        return all(
            _period_start(period, self.day) == _period_start(period, day)
            for period in self.periods
        )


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
        used = _used(listed)
        of_listed = {d: _Rate(d.rate.rate, [(d, used[d])]) for d in listed}
        of_added = {
            own.id: _Rate(
                own.rate,
                [(d, used[d]) for d in listed if stands_for(own, d)],
            )
            for own in added
        }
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
                of_added[own.id].limit(_newest_day(own, today)),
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


def _used(listed: Iterable[DatedRate]) -> dict[DatedRate, _Used]:
    """Room to count spending in. A rate goes on with that of the one it replaced."""
    found: dict[DatedRate, _Used] = {}
    # The newest of each line of rates that replaced each other.
    newest: list[DatedRate] = []
    for new in sorted(listed, key=lambda d: d.starts_on or date.min):
        replaced = [old for old in newest if _replaced(old, new)]
        if replaced:
            old = max(replaced, key=lambda old: _likeness(old, new))
            newest.remove(old)
            found[new] = found[old]
        else:
            found[new] = defaultdict(Decimal)
        newest.append(new)
    return found


def _replaced(old: DatedRate, new: DatedRate) -> bool:
    """Whether one is for the same as the other and began when that one was over."""
    return (
        (old.rate.label is None) == (new.rate.label is None)
        and old.rate.kind == new.rate.kind
        and old.rate.categories == new.rate.categories
        and (old.ended_on or date.max) <= (new.starts_on or date.min)
    )


def _likeness(old: DatedRate, new: DatedRate) -> tuple[bool, bool, bool, date]:
    """Tells which one was replaced if a card had two for the same."""
    return (
        old.rate.label == new.rate.label,
        old.rate.rate == new.rate.rate,
        old.rate.limit_period == new.rate.limit_period,
        old.ended_on or date.max,
    )


def stands_for(own: AddedRate, dated: DatedRate) -> bool:
    """Whether the owner filled in the categories of this rotating or chosen rate."""
    return dated.rate.kind != RateKind.FIXED and dated.rate.rate == own.rate


def _newest_day(own: AddedRate, today: date) -> date:
    """Today, or the nearest day on which the added rate counts."""
    return max(min(today, own.ends_on or date.max), own.starts_on or date.min)


def counts(dated: DatedRate, day: date) -> bool:
    return (dated.starts_on or date.min) <= day < (dated.ended_on or date.max)


def _go_through(
    rows: Sequence[Transaction],
    listed: Mapping[DatedRate, _Rate],
    added: Sequence[tuple[AddedRate, _Rate]],
) -> None:
    """Share out each purchase over the rates that fit it, and take refunds back."""
    # Purchases of the same kinds, for the refunds that come later.
    bought: dict[frozenset[RewardCategory], list[_Part]] = defaultdict(list)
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
            if (d.rate.label is None or d.rate.categories & kinds) and counts(d, day)
        ]
        # The owner's come first, whatever the list says.
        fitting = [
            *sorted(own, key=lambda rate: -rate.percent),
            *sorted(of_list, key=lambda rate: -rate.percent),
            nothing,
        ]
        amount = -row.amount.amount
        if amount >= 0:
            periods: frozenset[LimitPeriod] = frozenset()
            for rate in fitting:
                if (limit := rate.limit(day)) is not None:
                    periods |= {limit.period}
                room = rate.room(day)
                part = amount if room is None else min(amount, room)
                if part:
                    rate.add(part, day)
                    bought[kinds].append(_Part(rate, part, day, fitting, periods))
                    amount -= part
            continue
        # Until one of its limits begins again, a refund can belong to any purchase. One
        # with the same rates is likelier. Its last dollars go back first, to the rate
        # and the limit that they counted for.
        for known in sorted(
            (p for p in bought[kinds] if p.lasts(day)),
            key=lambda p: (p.fitting != fitting, p.rates_after),
        ):
            part = min(-amount, known.amount)
            known.rate.add(-part, known.day)
            known.amount -= part
            amount += part
        # For a purchase that we don't know, or whose limit is over.
        fitting[0].spent += amount
