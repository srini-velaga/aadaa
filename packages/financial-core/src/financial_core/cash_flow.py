"""Posted USD cash flow that counts neither side of an owned transfer.

The rules and their reasons are in docs/adr/0007-cash-flow-and-transfers.md and
0019-leaving-transactions-out.md.
"""

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

from financial_core.accounts import Account, AccountType, Money
from financial_core.ledger import Category, Transaction

MATCH_WINDOW = timedelta(days=6)
# Money can also arrive before the sending bank posts it, but not by as much.
EARLY_INFLOW = timedelta(days=3)
INTERNAL = frozenset({Category.TRANSFER, Category.CARD_PAYMENT})


@dataclass(frozen=True)
class TransferPair:
    outflow_id: UUID
    inflow_id: UUID


@dataclass(frozen=True)
class TransferDecision:
    """The owner's current answer for one pair. Rejecting it reverses a match."""

    pair: TransferPair
    accepted: bool


@dataclass(frozen=True)
class TransferMatches:
    matched: tuple[TransferPair, ...]
    review: tuple[TransferPair, ...]
    # Decisions whose rows are missing, pending or no longer opposite, and
    # acceptances that compete for the same row.
    unapplied: tuple[TransferDecision, ...]


@dataclass(frozen=True)
class CashFlow:
    income: Money
    spending: Money
    transfers: TransferMatches
    # Row IDs left out of both totals, apart from matched transfers.
    pending: tuple[UUID, ...]
    unsupported: tuple[UUID, ...]
    one_sided: tuple[UUID, ...]
    unclassified: tuple[UUID, ...]
    # Rows the owner left out. They are in none of the lists above, but keep their
    # place in transfers, so that leaving one out never changes another row.
    left_out: tuple[UUID, ...]
    # Spending split by category, largest first. None is an uncategorized outflow.
    categories: tuple[tuple[Category | None, Money], ...]

    @property
    def net(self) -> Money:
        return self.income - self.spending


def _ledger(
    owner_id: UUID, accounts: Iterable[Account], transactions: Iterable[Transaction]
) -> tuple[dict[UUID, Account], dict[UUID, Transaction]]:
    owned: dict[UUID, Account] = {}
    for account in accounts:
        if account.owner_id != owner_id or account.id in owned:
            raise ValueError("Expected distinct accounts for a single owner")
        owned[account.id] = account
    rows: dict[UUID, Transaction] = {}
    for row in sorted(transactions, key=lambda row: (row.posted_on, row.id)):
        if row.owner_id != owner_id or row.account_id not in owned or row.id in rows:
            raise ValueError("Expected distinct transactions in the owner's accounts")
        rows[row.id] = row
    return owned, rows


def _count(pairs: Iterable[TransferPair]) -> Counter[UUID]:
    return Counter(i for pair in pairs for i in (pair.outflow_id, pair.inflow_id))


def _opposite(outflow: Transaction, inflow: Transaction) -> bool:
    return (
        not outflow.pending
        and not inflow.pending
        and outflow.account_id != inflow.account_id
        and outflow.amount.currency == inflow.amount.currency
        and outflow.amount.amount < 0
        and outflow.amount.amount == inflow.amount.amount.copy_negate()
    )


def _apply(
    rows: Mapping[UUID, Transaction], decisions: Iterable[TransferDecision]
) -> tuple[
    list[TransferPair], list[TransferPair], set[TransferPair], list[TransferDecision]
]:
    current: list[TransferDecision] = []
    unapplied: list[TransferDecision] = []
    decided: set[TransferPair] = set()
    for decision in decisions:
        pair = decision.pair
        if pair in decided:
            raise ValueError("Expected one decision per pair")
        decided.add(pair)
        outflow, inflow = rows.get(pair.outflow_id), rows.get(pair.inflow_id)
        if outflow is None or inflow is None or not _opposite(outflow, inflow):
            unapplied.append(decision)
        else:
            current.append(decision)

    # A late row can make two acceptances overlap, so report them, never raise.
    claims = _count(d.pair for d in current if d.accepted)
    accepted: list[TransferPair] = []
    contested: list[TransferPair] = []
    rejected: set[TransferPair] = set()
    for decision in current:
        pair = decision.pair
        if not decision.accepted:
            rejected.add(pair)
        elif claims[pair.outflow_id] == claims[pair.inflow_id] == 1:
            accepted.append(pair)
        else:
            contested.append(pair)
            unapplied.append(decision)
    return accepted, contested, rejected, unapplied


def _match(
    accounts: Mapping[UUID, Account],
    rows: Mapping[UUID, Transaction],
    decisions: Iterable[TransferDecision],
) -> TransferMatches:
    matched, contested, rejected, unapplied = _apply(rows, decisions)
    used = _count(matched)
    disputed = _count(contested)

    # An owner's own non-transfer category rules a row out.
    open_rows = [
        row
        for row in rows.values()
        if row.id not in used
        and (row.user_category is None or row.user_category in INTERNAL)
    ]
    inflows: dict[Money, list[Transaction]] = defaultdict(list)
    for row in open_rows:
        if row.amount.amount > 0:
            inflows[row.amount].append(row)

    strong: list[TransferPair] = []
    weak: list[TransferPair] = []
    for outflow in open_rows:
        if outflow.amount.amount >= 0:
            continue
        negated = Money(outflow.amount.amount.copy_negate(), outflow.amount.currency)
        for inflow in inflows.get(negated, ()):
            pair = TransferPair(outflow.id, inflow.id)
            if (
                pair in rejected
                or inflow.posted_on - outflow.posted_on > MATCH_WINDOW
                or outflow.posted_on - inflow.posted_on > EARLY_INFLOW
                or not _opposite(outflow, inflow)
            ):
                continue
            # A rule for a merchant says nothing about this pair. See ADR 0030.
            leaving, arriving = (
                row.user_category or row.provider_category for row in (outflow, inflow)
            )
            categories = {leaving, arriving}
            to_card = accounts[inflow.account_id].kind == AccountType.CREDIT_CARD
            if categories <= INTERNAL and (
                to_card or Category.CARD_PAYMENT not in categories
            ):
                strong.append(pair)
            elif categories & INTERNAL or (
                leaving is None and arriving in (None, Category.INCOME)
            ):
                weak.append(pair)

    # Match only when neither row has another equally good partner or carries
    # conflicting answers from the owner.
    partners = _count(strong)
    review = set(contested)
    for pair in strong:
        row_ids = (pair.outflow_id, pair.inflow_id)
        if all(partners[i] == 1 and i not in disputed for i in row_ids):
            matched.append(pair)
        else:
            review.add(pair)
    used = _count(matched)
    review.update(
        pair
        for pair in weak
        if pair.outflow_id not in used and pair.inflow_id not in used
    )

    order = {row_id: position for position, row_id in enumerate(rows)}

    def ordered(pairs: Iterable[TransferPair]) -> tuple[TransferPair, ...]:
        return tuple(
            sorted(pairs, key=lambda p: (order[p.outflow_id], order[p.inflow_id]))
        )

    return TransferMatches(ordered(matched), ordered(review), tuple(unapplied))


def match_transfers(
    owner_id: UUID,
    accounts: Iterable[Account],
    transactions: Iterable[Transaction],
    decisions: Iterable[TransferDecision] = (),
) -> TransferMatches:
    """Pair opposite posted rows across one owner's accounts.

    Amount alone is never enough. An automatic match also needs a transfer
    category on both rows, nearby dates and no rival candidate.
    """
    return _match(*_ledger(owner_id, accounts, transactions), decisions)


def cash_flow(
    owner_id: UUID,
    accounts: Iterable[Account],
    transactions: Iterable[Transaction],
    decisions: Iterable[TransferDecision] = (),
    *,
    start: date | None = None,
    end: date | None = None,
) -> CashFlow:
    """Sum posted USD rows from start up to, but not including, end.

    Pass the whole ledger, or rows from at least 3 * MATCH_WINDOW either side of
    the period and both rows of every decided pair. A row's match depends on its
    partner, on that partner's other candidates and on their rivals in turn.
    Matched and review pairs are reported when either row falls in the period.
    Zero totals do not prove that the period was covered by an account.
    """
    (flow,) = cash_flows(owner_id, accounts, transactions, decisions, [(start, end)])
    return flow


def cash_flows(
    owner_id: UUID,
    accounts: Iterable[Account],
    transactions: Iterable[Transaction],
    decisions: Iterable[TransferDecision],
    periods: Iterable[tuple[date | None, date | None]],
) -> list[CashFlow]:
    """Match transfers once, then sum each period as cash_flow does."""
    owned, rows = _ledger(owner_id, accounts, transactions)
    transfers = _match(owned, rows, decisions)
    return [_total(rows, transfers, start, end) for start, end in periods]


def _total(
    rows: Mapping[UUID, Transaction],
    transfers: TransferMatches,
    start: date | None,
    end: date | None,
) -> CashFlow:
    if start is not None and end is not None and start >= end:
        raise ValueError("Expected start before end")
    matched = _count(transfers.matched)
    in_review = _count(transfers.review)

    def in_period(row: Transaction) -> bool:
        return (start is None or row.posted_on >= start) and (
            end is None or row.posted_on < end
        )

    def touching(pairs: tuple[TransferPair, ...]) -> tuple[TransferPair, ...]:
        return tuple(
            pair
            for pair in pairs
            if in_period(rows[pair.outflow_id]) or in_period(rows[pair.inflow_id])
        )

    zero = Money(Decimal(0), "USD")
    income = spending = zero
    categories: dict[Category | None, Money] = {}
    pending: list[UUID] = []
    unsupported: list[UUID] = []
    one_sided: list[UUID] = []
    unclassified: list[UUID] = []
    left_out: list[UUID] = []
    for row in rows.values():
        if not in_period(row):
            continue
        if row.left_out:
            left_out.append(row.id)
        elif row.pending:
            pending.append(row.id)
        elif row.amount.currency != "USD":
            unsupported.append(row.id)
        elif row.id in matched:
            continue
        elif row.category in INTERNAL:
            one_sided.append(row.id)
        elif row.category is None and (row.amount.amount > 0 or row.id in in_review):
            unclassified.append(row.id)
        elif row.category == Category.INCOME:
            income += row.amount
        else:
            # Refunds are inflows in a spending category, so they net off here.
            spending -= row.amount
            categories[row.category] = categories.get(row.category, zero) - row.amount
    return CashFlow(
        income=income,
        spending=spending,
        transfers=TransferMatches(
            touching(transfers.matched),
            touching(transfers.review),
            transfers.unapplied,
        ),
        pending=tuple(pending),
        unsupported=tuple(unsupported),
        one_sided=tuple(one_sided),
        unclassified=tuple(unclassified),
        left_out=tuple(left_out),
        categories=tuple(
            sorted(categories.items(), key=lambda c: (-c[1].amount, c[0] or ""))
        ),
    )
