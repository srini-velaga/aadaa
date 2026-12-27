"""What a credit card earns, and for which purchases. See ADR 0046.

A card list describes each rate in free text. What the text means is worked out here
each time it is read, so better words need no update of what is stored.
"""

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum


class RewardUnit(StrEnum):
    """What a rate of 3 means: 3% back, or 3 points or miles for each dollar."""

    PERCENT = "percent"
    POINTS = "points"
    MILES = "miles"


class RewardCategory(StrEnum):
    """Kinds of purchases that a bank's detailed category can tell apart."""

    DINING = "dining"
    GROCERIES = "groceries"
    GAS = "gas"
    # All travel. Flights, hotels and rental cars are also part of it.
    TRAVEL = "travel"
    FLIGHTS = "flights"
    HOTELS = "hotels"
    CAR_RENTALS = "car_rentals"
    TRANSIT = "transit"
    STREAMING = "streaming"
    DRUGSTORES = "drugstores"
    HOME_IMPROVEMENT = "home_improvement"
    OFFICE_SUPPLIES = "office_supplies"
    INTERNET_AND_PHONE = "internet_and_phone"
    UTILITIES = "utilities"
    ENTERTAINMENT = "entertainment"


class RateKind(StrEnum):
    FIXED = "fixed"
    # The bank names new categories each quarter. The card list doesn't say which.
    ROTATING = "rotating"
    # The person picks the category at the bank. The card list doesn't know it either.
    CHOSEN = "chosen"


class LimitPeriod(StrEnum):
    MONTH = "month"
    QUARTER = "quarter"
    YEAR = "year"


@dataclass(frozen=True)
class RateLimit:
    """The rate counts for this much spending in each period, in USD."""

    amount: Decimal
    period: LimitPeriod


@dataclass(frozen=True, kw_only=True)
class CardRate:
    """One rate in the words of the card list. Without a label, it is the base rate."""

    label: str | None
    rate: Decimal
    limit_amount: Decimal | None = None
    limit_currency: str | None = None
    limit_period: str | None = None

    @property
    def kind(self) -> RateKind:
        text = (self.label or "").lower()
        if _CHOSEN.search(text):
            return RateKind.CHOSEN
        return RateKind.ROTATING if _ROTATING.search(text) else RateKind.FIXED

    @property
    def limited(self) -> bool:
        """Whether the list gives a limit, also one that we cannot read."""
        parts = (self.limit_amount, self.limit_currency, self.limit_period)
        return any(part is not None for part in parts)

    @property
    def limit(self) -> RateLimit | None:
        """The limit, or None if there is none or if we cannot read it."""
        words = (self.limit_period or "").lower().replace("_", " ")
        for period, pattern in _PERIODS.items():
            if pattern.match(words) and self.limit_currency == "USD":
                if self.limit_amount is not None:
                    return RateLimit(self.limit_amount, period)
        return None

    @property
    def categories(self) -> frozenset[RewardCategory]:
        """The categories that earn this rate. Empty if it can't be matched.

        Only whole phrases that we know count. The estimate may be too low, but a rate
        for one shop or a bank's own travel site must never cover a whole category.
        """
        if self.label is None or self.kind != RateKind.FIXED:
            return frozenset()
        if self.limited and self.limit is None:
            return frozenset()
        text = _INTRO.sub("", self.label.lower().replace("&", " and "))
        text = _DIRECT.sub(" ", text)
        # Nothing would apply a limit that only the words give and not the data.
        if _CONDITION.search(text) or ("$" in text and not self.limited):
            return frozenset()
        if any(not _explains(inside) for inside in _BRACKETS.findall(text)):
            return frozenset()
        text = _DETAILS.sub(" ", text)
        found = set()
        for part in _SEPARATORS.split(text):
            phrase = " ".join(_FILLER.sub(" ", part).split())
            found |= {c for c, known in _PHRASES.items() if known.fullmatch(phrase)}
        return frozenset(found)


@dataclass(frozen=True, kw_only=True)
class ListedCard:
    """A card as the card list describes it. None means that the list doesn't say."""

    id: str
    name: str
    issuer: str
    annual_fee: Decimal | None  # In USD.
    unit: RewardUnit
    rates: frozenset[CardRate]


@dataclass(frozen=True)
class DatedRate:
    rate: CardRate
    # The day on which we first saw it. None if the card had it from the beginning.
    starts_on: date | None
    # The first day on which it no longer counts. None while it does.
    ended_on: date | None


def _explains(inside: str) -> bool:
    """Whether brackets only give examples, exceptions, a limit or a list.

    Anything else may say which purchases count, so then the rate can't be matched.
    """
    return bool(_EXPLAINS.match(inside)) or not _FILLER.sub(" ", inside).strip()


_CHOSEN = re.compile(
    r"\b(choose|choice|chosen|selected|self-select)\b.*categor"
    r"|categor.*\b(choose|choice|chosen|selected)\b"
)
_ROTATING = re.compile(r"\brotating\b|\bquarterly\b.*\bcategories\b")
_PERIODS = {
    LimitPeriod.MONTH: re.compile(r"(month|monthly|(calendar|billing) (month|cycle))$"),
    LimitPeriod.QUARTER: re.compile(r"(calendar )?quarter(ly)?$"),
    # Some add words such as "year, combined with gas". A card's own year is not known,
    # so the calendar's stands in for it.
    LimitPeriod.YEAR: re.compile(
        r"(per )?(calendar |(account )?anniversary |account )?year(ly)?\b"
    ),
}
# "3X points on", "5% cash back on", "Earn 3 points per $1 spent on".
_INTRO = re.compile(
    r"^(earn )?\d[\d.]*[x%]?( card)?( points| miles| rewards| cash back| back)?"
    r"( per \$1 spent)? (on|at) "
)
# Paid to the airline or hotel itself, as nearly all are, so this limits nothing.
_DIRECT = re.compile(
    r"\b(booked|purchased|made) (with the hotel|direct(ly)?"
    r"( (with|from) (the |an? )?(airlines?|hotels?|restaurants?|travel merchants))?)\b"
    r"( or (through|via) [a-z ]+ travel\b)?"
)
# The rate depends on where, when or how someone pays, or on what else they do.
_CONDITION = re.compile(
    r"\b(booked|bookings|reserv\w+|prepaid|pre-paid|through|via|with|when|if|using"
    r"|app|portal|travel center|members?|new cardmembers|status|first (year|\d+ months)"
    r"|nights?|weekends?|((mon|tues|wednes|thurs|fri|satur|sun)|week)days?|only"
    r"|whichever|top|adaptive|the most|aaa)\b|\.com\b"
)
# What is included, excluded or only an example.
_BRACKETS = re.compile(r"\(([^)]*)\)")
_EXPLAINS = re.compile(r"incl|excl|e\.g\.|first |up to |combined\b|any other time|.*,")
_DETAILS = re.compile(
    r"\([^)]*\)|\b(including|incl\.|excluding|excludes|such as|e\.g\.)[^;]*"
)
_SEPARATORS = re.compile(r"[,;/]|\band\b|\bor\b|\bas well as\b")
_FILLER = re.compile(
    r"\bu\.s\.|[^\w\s'-]|\b(all|other|any|eligible|qualifying|combined|popular"
    r"|worldwide|purchases?|merchants?)\b"
)
_PHRASES = {
    category: re.compile(pattern)
    for category, pattern in {
        RewardCategory.DINING: r"dining( out| at restaurants)?|(at )?restaurants?"
        r"|fast food|takeout",
        RewardCategory.GROCERIES: r"groceries|grocery( stores?)?|supermarkets?",
        RewardCategory.GAS: r"gas( stations?)?|fuel",
        RewardCategory.TRAVEL: r"travel",
        RewardCategory.FLIGHTS: r"flights?|airfare|airlines?( tickets)?"
        r"|(commercial )?air( travel)?",
        RewardCategory.HOTELS: r"hotels?( stays| accommodations)?",
        RewardCategory.CAR_RENTALS: r"car rentals?( agencies)?|rental cars",
        RewardCategory.TRANSIT: r"(local |public )?transit|commuting"
        r"|public transportation|ride ?shares?( services)?|taxis|taxicabs",
        RewardCategory.STREAMING: r"(select )?streaming( services| subscriptions)?",
        RewardCategory.DRUGSTORES: r"drug ?stores?|pharmacy|pharmacies",
        RewardCategory.HOME_IMPROVEMENT: r"home improvement( stores)?",
        RewardCategory.OFFICE_SUPPLIES: r"office supply stores?|office supplies",
        RewardCategory.INTERNET_AND_PHONE: r"internet|cable( tv)?"
        r"|phone (services|plans?|plan services)|(most )?cell phone service providers"
        r"|mobile phone( service)?|wireless telephone services?",
        RewardCategory.UTILITIES: r"utilities|utility",
        RewardCategory.ENTERTAINMENT: r"entertainment",
    }.items()
}
