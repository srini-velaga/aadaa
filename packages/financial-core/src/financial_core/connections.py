"""When a bank's data is out of date, and how often to ask again.

The numbers are defaults that the owner can change here. See
docs/adr/0017-balance-snapshots.md for the reasons.
"""

from datetime import date, datetime, timedelta
from enum import StrEnum
from zoneinfo import ZoneInfo

from financial_core.accounts import AccountType


class ConnectionState(StrEnum):
    ACTIVE = "active"
    # Every retry failed. Only the owner starts it again.
    PAUSED = "paused"
    # Only a new sign-in at the institution helps.
    REAUTH_REQUIRED = "reauth_required"
    # The owner withdrew consent. The provider has not confirmed yet that access ended.
    DISCONNECTING = "disconnecting"
    # Access ended for good. The institution must be linked as new.
    DISCONNECTED = "disconnected"


class HoldingsState(StrEnum):
    """How the last attempt to fetch a connection's holdings went."""

    UPDATED = "updated"
    # At least one account kept its earlier holdings.
    FAILED = "failed"
    # The institution shares none, or the owner did not share them there.
    UNSUPPORTED = "unsupported"


# How many banks a person can link for free, ever. See docs/adr/0029-free-bank-links.md.
# A lower number disconnects nobody.
FREE_BANK_LINKS = 3
# How many bank sign-ins that Plaid finished can end without a link, ever. Plaid may
# count each, although it is removed there again.
UNUSED_SIGN_INS = 5

# What a stored consent calls the holdings. Without it they are never fetched.
INVESTMENTS = "investments"

# The states in which the worker still has something to do.
SCHEDULED = (ConnectionState.ACTIVE, ConnectionState.DISCONNECTING)

# The age at which a balance gets a warning. It still counts in every total.
_BANK, _INVESTMENT, _LOAN = timedelta(days=2), timedelta(days=4), timedelta(days=7)
FRESH_FOR = {
    AccountType.CHECKING: _BANK,
    AccountType.SAVINGS: _BANK,
    AccountType.CASH: _BANK,
    AccountType.CREDIT_CARD: _BANK,
    # Markets close for up to three days around a holiday weekend.
    AccountType.INVESTMENT: _INVESTMENT,
    AccountType.OTHER_ASSET: _LOAN,
    AccountType.LOAN: _LOAN,
    AccountType.MORTGAGE: _LOAN,
    AccountType.OTHER_DEBT: _LOAN,
}

# Twice a day, so that one missed run does not leave a day without a snapshot.
REFRESH_EVERY = timedelta(hours=12)
# The wait after each failure in a row, about a week in total.
RETRY_DELAYS = (
    timedelta(minutes=15),
    timedelta(hours=1),
    timedelta(hours=4),
    timedelta(hours=12),
    *[timedelta(days=1)] * 6,
)
LONGEST_WAIT = timedelta(days=1)
# Failures in a row that need somebody's attention. The fifth comes after 17 hours, so
# a short outage stays quiet and an alert still comes before a balance is stale.
TROUBLE_AFTER = 5

CLOSING_ZONE = ZoneInfo("America/New_York")


def closing_day(source_at: datetime) -> date:
    """The day whose closing balance a reading can be."""
    if source_at.utcoffset() is None:
        raise ValueError("Expected a timezone-aware time")
    return source_at.astimezone(CLOSING_ZONE).date()


def is_stale(kind: AccountType, source_at: datetime, now: datetime) -> bool:
    return now - source_at > FRESH_FOR[kind]


def retry_delay(failures: int, asked: timedelta | None = None) -> timedelta | None:
    """How long to wait after this many failures in a row. None means stop trying.

    The provider can ask for a longer wait, up to a day.
    """
    if failures > len(RETRY_DELAYS):
        return None
    delay = RETRY_DELAYS[failures - 1]
    return delay if asked is None else min(max(delay, asked), LONGEST_WAIT)
