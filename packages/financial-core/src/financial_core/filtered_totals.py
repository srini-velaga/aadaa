"""Income and spending of the transactions that a filter finds. See ADR 0007."""

from collections import Counter
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from financial_core.accounts import Money
from financial_core.cash_flow import CashFlow
from financial_core.exclusions import Exclusion, ExclusionKind

ZERO = Money(Decimal(0), "USD")


@dataclass(frozen=True)
class FilteredTotals:
    # Every row, so that both sides of a move are two.
    matches: int
    counted: int
    # Matched transfers with both sides among the matches, which a list shows as one.
    moves: int
    # None when no match counts. Refunds lower the spending, also below zero.
    income: Money | None
    spending: Money | None
    # Why the other matches do not count, most first.
    excluded: tuple[tuple[ExclusionKind, int], ...]
    # Matches that count for now, and also wait for an answer about a transfer.
    may_be_transfers: int

    @property
    def net(self) -> Money | None:
        if self.income is None or self.spending is None:
            return None
        return self.income - self.spending


def filtered_totals(
    flow: CashFlow, reasons: Mapping[UUID, Exclusion], matches: Collection[UUID]
) -> FilteredTotals:
    """Total the matches with the rules of cash_flow, which decided about each row.

    Pass the flow of the whole ledger without a period, and what explain says about it.
    Whether a row counts can depend on rows that do not match.
    """
    matches = set(matches)
    earned = [row for row in flow.earned if row.id in matches]
    spent = [row for row in flow.spent if row.id in matches]
    counted = {row.id for row in (*earned, *spent)}
    excluded = Counter(reasons[i].kind for i in matches - counted)
    left_out = set(flow.left_out)
    waiting = {
        row_id
        for pair in flow.transfers.review
        for row_id in (pair.outflow_id, pair.inflow_id)
    }.union(flow.transfers.unlisted)
    return FilteredTotals(
        matches=len(matches),
        counted=len(counted),
        moves=sum(
            sides <= matches and sides.isdisjoint(left_out)
            for pair in flow.transfers.matched
            for sides in [{pair.outflow_id, pair.inflow_id}]
        ),
        income=sum((row.amount for row in earned), ZERO) if counted else None,
        # Refunds are inflows, so they lower it.
        spending=sum((ZERO - row.amount for row in spent), ZERO) if counted else None,
        excluded=tuple(sorted(excluded.items(), key=lambda e: (-e[1], e[0]))),
        may_be_transfers=len(counted & waiting),
    )
