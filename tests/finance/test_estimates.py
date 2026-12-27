"""Balances from before a bank's first one, worked out from its transactions."""

from collections.abc import Iterable
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from random import Random
from uuid import UUID

import pytest
from financial_core.accounts import Account, AccountType
from financial_core.estimates import (
    Covers,
    EstimatedHistory,
    PostedTotal,
    estimate_balances,
    estimated_history,
)
from financial_core.overview import DatedBalance, net_worth_by_day

OWNER = UUID(int=1)
CHECKING, SAVINGS, CARD, BROKERAGE, LOAN, WALLET, TYPED, EURO = (
    UUID(int=i) for i in range(101, 109)
)
KINDS = {
    CHECKING: AccountType.CHECKING,
    SAVINGS: AccountType.SAVINGS,
    CARD: AccountType.CREDIT_CARD,
    BROKERAGE: AccountType.INVESTMENT,
    LOAN: AccountType.LOAN,
    WALLET: AccountType.CASH,
    TYPED: AccountType.CHECKING,
    EURO: AccountType.CHECKING,
}


def account(id: UUID) -> Account:
    return Account(OWNER, id, KINDS[id], "EUR" if id == EURO else "USD", None)


def dec(day: int) -> date:
    return date(2026, 12, day)


def balance(id: UUID, day: date, amount: str | None) -> DatedBalance:
    return DatedBalance(id, day, None if amount is None else Decimal(amount))


def posted(id: UUID, day: date, amount: str) -> PostedTotal:
    return PostedTotal(id, day, Decimal(amount))


def history(
    accounts: Iterable[Account | UUID],
    balances: Iterable[DatedBalance],
    rows: Iterable[PostedTotal],
    first: int = 1,
    last: int = 10,
) -> EstimatedHistory | None:
    """Every day from the first to the last. The first is only there to compare."""
    owned = [a if isinstance(a, Account) else account(a) for a in accounts]
    days = [dec(day) for day in range(first, last + 1)]
    return estimated_history(OWNER, owned, balances, rows, days)


def amounts(found: EstimatedHistory | None) -> list[str | None]:
    assert found is not None
    return [None if d.trend is None else str(d.trend.amount) for d in found.days]


def test_the_day_before_has_neither_what_came_in_nor_what_went_out() -> None:
    rows = [
        posted(CHECKING, dec(3), "-20.25"),
        posted(CHECKING, dec(5), "100"),
        posted(CHECKING, dec(7), "-30"),  # The first balance has this already.
        posted(CHECKING, dec(8), "-999"),  # Posted later.
    ]
    found = estimate_balances(
        [account(CHECKING)],
        [balance(CHECKING, dec(9), "1"), balance(CHECKING, dec(7), "500")],
        rows,
    )
    assert sorted((e.as_of, str(e.amount)) for e in found) == [
        (dec(3), "430"),
        (dec(5), "530"),
    ]


def test_a_purchase_raises_what_is_owed_and_a_payment_lowers_it() -> None:
    rows = [
        posted(CARD, dec(2), "-10"),
        posted(CARD, dec(4), "-60"),
        posted(CARD, dec(6), "200"),
    ]
    found = estimate_balances([account(CARD)], [balance(CARD, dec(7), "-50")], rows)
    # The card has a credit in the end. Before the payment 150 was owed, and before the
    # purchase 90.
    assert {e.as_of: e.amount for e in found} == {
        dec(6): Decimal(-50),
        dec(4): Decimal(150),
        dec(2): Decimal(90),
    }
    total = history([CARD], [balance(CARD, dec(7), "-50")], rows)
    assert amounts(total)[1:7] == ["-90", "-90", "-150", "-150", "50", "50"]


@pytest.mark.parametrize("seed", range(5))
def test_estimates_agree_with_balances_worked_out_forwards(seed: int) -> None:
    random = Random(seed)
    start = date(2026, 1, 1)
    rows: list[PostedTotal] = []
    balances: list[DatedBalance] = []
    for id in (CHECKING, CARD):
        amount = Decimal(random.randrange(-50_000, 50_000)) / 100
        for i in range(120):
            day = start + timedelta(days=i)
            if i == 0 or random.random() < 0.4:
                change = Decimal(random.randrange(-90_000, 90_000)) / 100
                rows.append(PostedTotal(id, day, change))
                amount += -change if id == CARD else change
            balances.append(DatedBalance(id, day, amount))
    days = [b.as_of for b in balances[:120]]
    accounts = [account(CHECKING), account(CARD)]
    truth = net_worth_by_day(OWNER, accounts, balances, days)
    late = [b for b in balances if b.as_of >= days[100]]
    found = estimated_history(OWNER, accounts, late, rows, days)
    assert found is not None
    assert [d.total for d in found.days] == [d.total for d in truth]
    assert [bool(d.estimated) for d in found.days] == [True] * 100 + [False] * 20
    assert (found.reported_from, found.covers) == (days[100], Covers.NET_WORTH)
    assert found.change.amount == found.days[-1].total - found.days[0].total  # type: ignore[operator]


def test_reported_balances_win_and_nothing_is_estimated_after_the_first() -> None:
    found = history(
        [CHECKING],
        [balance(CHECKING, dec(5), "70"), balance(CHECKING, dec(8), "10")],
        [posted(CHECKING, dec(day), "1") for day in range(2, 10)],
    )
    assert found is not None
    # The bank's own figures do not add up here, and stay as they are.
    assert amounts(found) == [
        None,
        *("67", "68", "69"),
        *("70", "70", "70"),
        *("10", "10", "10"),
    ]
    assert found.reported_from == dec(5)


def test_a_balance_that_the_bank_called_unknown_is_no_first_balance() -> None:
    found = history(
        [CHECKING],
        [balance(CHECKING, dec(4), None), balance(CHECKING, dec(6), "10")],
        [posted(CHECKING, dec(2), "1"), posted(CHECKING, dec(5), "3")],
    )
    assert amounts(found)[:6] == [None, "7", "7", "7", "10", "10"]


@pytest.mark.parametrize("id", [BROKERAGE, LOAN, WALLET, EURO])
def test_other_accounts_are_never_estimated(id: UUID) -> None:
    rows = [posted(id, dec(2), "5")]
    assert history([id], [balance(id, dec(6), "10")], rows) is None


def test_no_estimate_without_a_transaction_a_balance_or_a_day_that_needs_it() -> None:
    known = [balance(CHECKING, dec(6), "10")]
    rows = [posted(CHECKING, dec(2), "5")]
    assert history([CHECKING], known, []) is None
    assert history([CHECKING], [balance(CHECKING, dec(6), None)], rows) is None
    assert history([CHECKING], known, [posted(CHECKING, dec(6), "5")]) is None
    # The day before the range is only compared with, and nothing shows it.
    assert history([CHECKING], known, rows, first=5) is None
    assert history([CHECKING], known, rows, first=4) is not None


def test_investments_never_join_the_line() -> None:
    found = history(
        [CHECKING, CARD, BROKERAGE, LOAN],
        [
            balance(CHECKING, dec(6), "100"),
            balance(CARD, dec(6), "30"),
            balance(BROKERAGE, dec(6), "90000"),
            balance(LOAN, dec(7), "5000"),
        ],
        [posted(CHECKING, dec(1), "5"), posted(CARD, dec(1), "-5")],
    )
    assert found is not None
    assert amounts(found) == ["70"] * 10
    assert (found.covers, found.left_out) == (Covers.CASH_AND_CARDS, (BROKERAGE, LOAN))
    assert found.change.amount is not None and found.change.amount.amount == 0


def test_investments_with_a_known_past_are_part_of_net_worth() -> None:
    found = history(
        [CHECKING, BROKERAGE],
        [
            balance(CHECKING, dec(6), "100"),
            balance(BROKERAGE, dec(1), "900"),
            balance(BROKERAGE, dec(9), "950"),
        ],
        [posted(CHECKING, dec(1), "5")],
    )
    assert amounts(found) == ["1000"] * 8 + ["1050"] * 2
    assert found is not None
    assert (found.covers, found.left_out) == (Covers.NET_WORTH, ())


def test_an_account_without_a_past_does_not_cut_the_others() -> None:
    """Such as savings where nothing happened, or cash that was typed in today."""
    found = history(
        [CHECKING, SAVINGS, WALLET],
        [
            balance(CHECKING, dec(10), "100"),
            balance(SAVINGS, dec(9), "5000"),
            balance(WALLET, dec(1), "40"),
        ],
        [posted(CHECKING, dec(1), "5"), posted(CHECKING, dec(5), "10")],
    )
    assert found is not None
    assert amounts(found) == ["130"] * 4 + ["140"] * 6
    assert (found.covers, found.left_out) == (Covers.CASH_AND_CARDS, (SAVINGS,))


def test_a_later_start_is_not_a_change() -> None:
    found = history(
        [CHECKING, CARD],
        [balance(CHECKING, dec(9), "100"), balance(CARD, dec(8), "60")],
        [
            posted(CHECKING, dec(2), "5"),
            posted(CARD, dec(5), "-20"),
            posted(CARD, dec(7), "-10"),
        ],
    )
    assert found is not None
    assert amounts(found) == [
        None,
        *["100"] * 3,
        *["50"] * 2,
        *["40"] * 4,
    ]
    # It compares only from the day on which both have started.
    assert found.since is not None and found.since.day == dec(5)
    assert found.change.amount is not None and str(found.change.amount.amount) == "-10"
    assert found.since.estimated == {CHECKING, CARD}
    assert found.days[7].estimated == {CHECKING} and not found.days[8].estimated


def test_nothing_to_compare_with() -> None:
    found = history(
        [CHECKING],
        [balance(CHECKING, dec(5), "9"), balance(CHECKING, dec(9), None)],
        [posted(CHECKING, dec(2), "5")],
    )
    assert found is not None and amounts(found)[-2:] == [None, None]
    assert found.since is None and found.change.amount is None


def test_it_follows_the_accounts_that_count_in_the_end() -> None:
    """A closed account may be an earlier link to one that is open now."""
    closed = replace(account(SAVINGS), archived_at=datetime(2026, 12, 6, tzinfo=UTC))
    found = history(
        [CHECKING, closed],
        [balance(CHECKING, dec(6), "10"), balance(SAVINGS, dec(3), "10")],
        [posted(CHECKING, dec(1), "5"), posted(SAVINGS, dec(1), "5")],
    )
    assert amounts(found) == ["10"] * 10
    assert found is not None
    assert (found.covers, found.left_out) == (Covers.NET_WORTH, ())


def test_accounts_that_the_figures_never_count_do_not_change_what_it_covers() -> None:
    found = history(
        [CHECKING, EURO, BROKERAGE],
        [balance(CHECKING, dec(6), "10"), balance(EURO, dec(6), "7")],
        [posted(CHECKING, dec(1), "5")],
    )
    assert found is not None
    assert (found.covers, found.left_out) == (Covers.NET_WORTH, ())
    assert all(day.partial for day in found.days)


def test_what_was_typed_in_wins_over_an_estimate() -> None:
    typed = replace(
        account(TYPED),
        archived_at=datetime(2026, 12, 8, tzinfo=UTC),
        continued_by=CHECKING,
    )
    rows = [posted(CHECKING, dec(day), "1") for day in range(2, 8)]
    known = [balance(TYPED, dec(4), "50"), balance(CHECKING, dec(7), "20")]
    found = history([typed, CHECKING], known, rows)
    assert found is not None
    assert amounts(found) == [
        None,
        *("15", "16"),
        *("50", "50", "50"),
        *["20"] * 4,
    ]
    counted = [{CHECKING}] * 2 + [{TYPED}] * 3 + [{CHECKING}] * 4
    assert [set(day.included) for day in found.days[1:]] == counted
    assert [bool(day.estimated) for day in found.days[1:4]] == [True, True, False]
    # A typed-in balance that is unknown leaves room for an estimate.
    known.append(balance(TYPED, dec(6), None))
    assert amounts(history([typed, CHECKING], known, rows))[3:7] == [
        "50",
        "50",
        "19",
        "20",
    ]


def test_a_range_from_before_every_balance() -> None:
    found = history(
        [CHECKING], [balance(CHECKING, dec(20), "9")], [posted(CHECKING, dec(1), "5")]
    )
    assert amounts(found) == ["9"] * 10
    assert found is not None and found.reported_from == dec(20)


def test_rejects_ambiguous_input() -> None:
    known = [balance(CHECKING, dec(5), "1")]
    with pytest.raises(ValueError):
        estimate_balances(
            [account(CHECKING)], known, [posted(CHECKING, dec(1), "1")] * 2
        )
    with pytest.raises(ValueError):
        net_worth_by_day(OWNER, [account(CHECKING)], known, [dec(6)], known)
