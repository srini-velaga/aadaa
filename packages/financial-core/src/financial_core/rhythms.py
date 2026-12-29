"""How often something comes back. See ADR 0044."""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum

from financial_core.breakdown import month_shift

# Banks can report a payment this much later than it usually comes.
LATE = timedelta(days=5)


class Rhythm(StrEnum):
    WEEKLY = "weekly"
    EVERY_TWO_WEEKS = "every_two_weeks"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    TWICE_A_YEAR = "twice_a_year"
    YEARLY = "yearly"

    @property
    def a_year(self) -> int:
        return RULES[self].a_year

    @property
    def late(self) -> timedelta:
        """How long after the expected day it has not come."""
        return RULES[self].slack + LATE

    def after(self, day: date, times: int = 1) -> date:
        """The same day of the week or month, some times later."""
        rule = RULES[self]
        if rule.months:
            return month_shift(day, rule.months * times)
        return day + timedelta(days=rule.days * times)


@dataclass(frozen=True)
class Rule:
    a_year: int
    # How far from the expected day it can come.
    slack: timedelta
    # How many payments a merchant can have each time before it is more like a shop.
    most: Decimal
    months: int = 0
    days: int = 0


RULES = {
    Rhythm.WEEKLY: Rule(52, timedelta(days=2), Decimal("1.25"), days=7),
    Rhythm.EVERY_TWO_WEEKS: Rule(26, timedelta(days=3), Decimal("1.25"), days=14),
    Rhythm.MONTHLY: Rule(12, timedelta(days=5), Decimal(3), months=1),
    Rhythm.QUARTERLY: Rule(4, timedelta(days=10), Decimal(2), months=3),
    Rhythm.TWICE_A_YEAR: Rule(2, timedelta(days=10), Decimal(2), months=6),
    Rhythm.YEARLY: Rule(1, timedelta(days=10), Decimal(2), months=12),
}
