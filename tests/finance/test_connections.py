"""When a bank's data is old, which day it closes and when to try again."""

from datetime import UTC, date, datetime, timedelta

import pytest
from financial_core.accounts import AccountType
from financial_core.connections import (
    FRESH_FOR,
    RETRY_DELAYS,
    closing_day,
    is_stale,
    retry_delay,
)

NOW = datetime(2026, 11, 6, 14, 30, tzinfo=UTC)


def test_every_account_type_has_a_freshness_target() -> None:
    assert FRESH_FOR.keys() == set(AccountType)


@pytest.mark.parametrize("kind", AccountType)
def test_a_balance_is_stale_only_after_its_target(kind: AccountType) -> None:
    limit = NOW - FRESH_FOR[kind]
    assert not is_stale(kind, limit, NOW)
    assert is_stale(kind, limit - timedelta(seconds=1), NOW)


@pytest.mark.parametrize(
    ("source_at", "day"),
    [
        # The evening in New York is already the next day in UTC.
        ("2026-11-07T04:59:59+00:00", 6),
        ("2026-11-07T05:00:00+00:00", 7),
        # Daylight saving time moves midnight by an hour.
        ("2026-10-07T03:59:59+00:00", 6),
        ("2026-10-07T04:00:00+00:00", 7),
        ("2026-11-06T23:30:00-08:00", 7),
    ],
)
def test_a_day_closes_at_midnight_in_new_york(source_at: str, day: int) -> None:
    assert closing_day(datetime.fromisoformat(source_at)).day == day


def test_a_time_without_a_zone_has_no_day() -> None:
    with pytest.raises(ValueError, match="timezone"):
        closing_day(datetime(2026, 11, 6))
    assert closing_day(NOW) == date(2026, 11, 6)


def test_retries_slow_down_and_then_stop() -> None:
    delays = [retry_delay(n) for n in range(1, len(RETRY_DELAYS) + 1)]
    assert delays == sorted(RETRY_DELAYS)
    assert retry_delay(len(RETRY_DELAYS) + 1) is None
    # A week of trying covers a long weekend at the bank.
    total = sum(RETRY_DELAYS, timedelta())
    assert timedelta(days=5) < total < timedelta(days=8)


@pytest.mark.parametrize(
    ("asked", "expected"),
    [
        (timedelta(seconds=1), RETRY_DELAYS[0]),
        (timedelta(hours=2), timedelta(hours=2)),
        # A provider cannot postpone a connection for good.
        (timedelta.max, timedelta(days=1)),
    ],
)
def test_a_provider_can_ask_for_a_longer_wait(
    asked: timedelta, expected: timedelta
) -> None:
    assert retry_delay(1, asked) == expected
    assert retry_delay(len(RETRY_DELAYS) + 1, asked) is None
