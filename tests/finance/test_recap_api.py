"""Until when the monthly review takes an account as known. See ADR 0052."""

from datetime import date
from uuid import UUID

from finance_api.recap import _known_days

CHECKING, CARD = UUID(int=1), UUID(int=2)
TODAY, MARCH = date(2026, 12, 29), date(2026, 3, 20)
HEARD = {CHECKING: TODAY, CARD: TODAY}


def test_an_account_that_its_bank_dropped() -> None:
    readings = {CHECKING: (TODAY, TODAY), CARD: (MARCH, TODAY)}
    known = {CHECKING: TODAY, CARD: MARCH}
    assert _known_days(HEARD, readings, ()) == (known, {CARD})


def test_a_bank_that_answers_with_old_data_is_quiet() -> None:
    readings = {CHECKING: (MARCH, MARCH), CARD: (MARCH, MARCH)}
    assert _known_days(HEARD, readings, ()) == (dict.fromkeys(HEARD, MARCH), set())


def test_without_a_balance_the_answer_counts() -> None:
    assert _known_days(HEARD, {}, ()) == (HEARD, set())


def test_a_bank_that_only_sends_balances_dropped_nothing() -> None:
    readings = dict.fromkeys(HEARD, (TODAY, TODAY))
    heard = dict.fromkeys(HEARD, MARCH)
    assert _known_days(heard, readings, ()) == (heard, set())
