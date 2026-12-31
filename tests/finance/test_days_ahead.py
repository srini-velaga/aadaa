"""How far ahead the lists of bills and pay go."""

import sys
from datetime import UTC, date, datetime
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from finance_api.paydays import _next_month
from finance_api.recurring import _answer, listed


@pytest.mark.parametrize(
    ("day", "until"),
    [
        (date(2027, 1, 28), date(2027, 3, 1)),
        # 30 days go beyond the end of February.
        (date(2027, 1, 31), date(2027, 3, 3)),
        (date(2028, 1, 31), date(2028, 3, 2)),
        (date(2027, 12, 31), date(2028, 2, 1)),
    ],
)
def test_bills_are_listed_for_30_days_at_least(day: date, until: date) -> None:
    assert _answer([], day).upcoming_until == until


def at(monkeypatch: pytest.MonkeyPatch, now: datetime, *modules: str) -> None:
    class Clock(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> "Clock":
            return cls(*now.timetuple()[:5], tzinfo=UTC)

    for module in modules:
        monkeypatch.setattr(sys.modules[f"finance_api.{module}"], "datetime", Clock)


def test_a_bill_is_not_late_on_the_evening_of_its_day(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # It is still December 31 in New York.
    at(monkeypatch, datetime(2027, 1, 1, 1), "recurring")
    found = SimpleNamespace(current=[], day=date(2027, 1, 1))
    monkeypatch.setattr(sys.modules["finance_api.recurring"], "known", lambda *_: found)
    conn: Any = None
    answer = listed(conn, uuid4())
    assert answer.upcoming_from == date(2026, 12, 31)
    assert answer.upcoming_until == date(2027, 3, 1)


def test_next_month_is_that_of_the_estimate(monkeypatch: pytest.MonkeyPatch) -> None:
    # It is January already in the first time zones, but not yet for the ledger.
    at(monkeypatch, datetime(2026, 12, 31, 20), "paydays", "accounts")
    income: Any = SimpleNamespace(due=lambda *_: [])
    assert _next_month(income).month == date(2027, 1, 1)
