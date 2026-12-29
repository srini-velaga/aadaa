"""The totals of a filtered list agree with cash flow and explain every other row."""

from collections import Counter
from dataclasses import replace
from decimal import Decimal
from itertools import combinations
from uuid import UUID

from financial_core.accounts import Money
from financial_core.cash_flow import cash_flow
from financial_core.exclusions import ExclusionKind, explain
from financial_core.filtered_totals import FilteredTotals, filtered_totals
from financial_core.ledger import Category, Transaction
from test_exclusions import ACCOUNTS, CHECKING, DECISIONS, OWNER, ROWS, SAVINGS, row


def total(rows: list[Transaction], *shown: int, decided: bool = True) -> FilteredTotals:
    flow = cash_flow(OWNER, ACCOUNTS, rows, DECISIONS if decided else [])
    reasons = explain(flow, ACCOUNTS, rows)
    return filtered_totals(flow, reasons, {UUID(int=i) for i in shown})


def usd(amount: str) -> Money:
    return Money(Decimal(amount), "USD")


def test_a_filter_with_every_row_has_the_totals_of_cash_flow() -> None:
    flow = cash_flow(OWNER, ACCOUNTS, ROWS, DECISIONS)
    found = total(ROWS, *(r.id.int for r in ROWS))
    assert (found.income, found.spending, found.net) == (
        flow.income,
        flow.spending,
        flow.net,
    )
    assert found.matches == len(ROWS)
    assert found.counted == len(flow.earned) + len(flow.spent) == 5
    assert found.moves == len(flow.transfers.matched) == 4


def test_every_match_counts_or_has_a_reason() -> None:
    kinds = {
        i.int: e.kind
        for i, e in explain(
            cash_flow(OWNER, ACCOUNTS, ROWS, DECISIONS), ACCOUNTS, ROWS
        ).items()
    }
    for pair in combinations((r.id.int for r in ROWS), 2):
        found = total(ROWS, *pair)
        excluded = Counter(kinds[i] for i in pair if i in kinds)
        assert dict(found.excluded) == excluded
        assert found.counted == found.matches - excluded.total()


def test_refunds_lower_spending_and_do_not_become_income() -> None:
    refund = total(ROWS, 17, 18)
    assert (refund.income, refund.spending) == (usd("0"), usd("62.12"))
    assert refund.net == usd("-62.12")
    # Alone it makes spending negative, as it does in a month.
    assert total(ROWS, 18).spending == usd("-20.25")


def test_nothing_that_counts_is_not_zero() -> None:
    for shown in ((), (1, 2), (14,)):
        found = total(ROWS, *shown)
        assert found.matches == len(shown) and found.counted == 0
        assert found.income is found.spending is found.net is None
    # Rows that cancel out are a real zero.
    rows = [
        row(1, CHECKING, "-9", Category.DINING),
        row(2, CHECKING, "9", Category.DINING),
    ]
    assert total(rows, 1, 2, decided=False).spending == usd("0")


def test_a_move_needs_both_sides_among_the_matches() -> None:
    assert total(ROWS, 1, 2).moves == 1
    assert total(ROWS, 1).moves == total(ROWS, 1, 4).moves == 0
    # One that the owner left out is a row of its own.
    rows = [replace(r, left_out=True) if r.id.int == 1 else r for r in ROWS]
    found = total(rows, 1, 2)
    assert found.moves == 0
    assert dict(found.excluded) == {
        ExclusionKind.INTERNAL_TRANSFER: 1,
        ExclusionKind.LEFT_OUT_BY_OWNER: 1,
    }


def test_a_counted_match_that_may_be_a_transfer_is_reported() -> None:
    rows = [
        row(1, CHECKING, "-60", Category.SHOPPING),
        row(2, SAVINGS, "60", Category.TRANSFER),
        row(3, CHECKING, "-5", Category.DINING),
    ]
    found = total(rows, 1, 2, 3, decided=False)
    assert found.spending == usd("65")
    # Only the one that counts. The other side is left out with its own reason.
    assert found.may_be_transfers == 1
    assert total(rows, 2, 3, decided=False).may_be_transfers == 0
