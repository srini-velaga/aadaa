"""How far ahead the lists of bills and pay go."""

import sys
from datetime import UTC, date, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from finance_api.paydays import _next_month
from finance_api.recurring import _answer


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


def test_next_month_is_that_of_the_estimate(monkeypatch: pytest.MonkeyPatch) -> None:
    # It is January already in the first time zones, but not yet for the ledger.
    class Clock(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> "Clock":
            return cls(2026, 12, 31, 20, tzinfo=UTC)

    for module in ("paydays", "accounts"):
        monkeypatch.setattr(sys.modules[f"finance_api.{module}"], "datetime", Clock)
    income: Any = SimpleNamespace(due=lambda *_: [])
    assert _next_month(income).month == date(2027, 1, 1)
