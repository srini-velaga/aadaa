"""Posted USD cash flow that counts neither side of an owned transfer.

The rules and their reasons are in docs/adr/0007-cash-flow-and-transfers.md,
0019-leaving-transactions-out.md, 0037-keyword-rules.md, 0039-own-categories.md,
0040-automatic-labels.md and 0042-unlinked-cards.md.
"""

from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from itertools import islice
from uuid import UUID

from financial_core.accounts import (
    Account,
    AccountType,
    Money,
    continued_accounts,
)
from financial_core.ledger import Category, Transaction
from financial_core.unlinked_cards import (
    UnlinkedCard,
    find_unlinked_cards,
    with_answers,
)

MATCH_WINDOW = timedelta(days=6)
# Money can also arrive before the sending bank posts it, but not by as much.
EARLY_INFLOW = timedelta(days=3)
INTERNAL = frozenset({Category.TRANSFER, Category.CARD_PAYMENT})
# Many equal rows close together have a pair for every combination, which nobody could
# review and which would fill the memory. The newest pairs are listed.
MAX_PARTNERS = 20
MAX_REVIEW = 2000


@dataclass(frozen=True, slots=True)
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
    # Rows that also wait for a review, but with more pairs than review lists.
    unlisted: tuple[UUID, ...] = ()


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
    # Rows in one of the owner's own categories that does not count, and money from
    # other people, which is neither income nor a refund.
    not_counted: tuple[UUID, ...]
    # Rows the owner left out. They are in none of the lists above, but keep their
    # place in transfers, so that leaving one out never changes another row.
    left_out: tuple[UUID, ...]
    # Spending split by category, largest first. None is an uncategorized outflow, and
    # an ID is one of the owner's own.
    categories: tuple[tuple[Category | UUID | None, Money], ...]
    # Cards whose purchases are missing, in the whole ledger and not only the period.
    unlinked_cards: tuple[UnlinkedCard, ...]
    # The rows that each total adds up, oldest first.
    earned: tuple[Transaction, ...]
    spent: tuple[Transaction, ...]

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
    continued = continued_accounts(owned)
    rows: dict[UUID, Transaction] = {}
    for row in sorted(transactions, key=lambda row: (row.posted_on, row.id)):
        if row.owner_id != owner_id or row.account_id not in owned or row.id in rows:
            raise ValueError("Expected distinct transactions in the owner's accounts")
        # Money cannot move between the two, because they are one account.
        account_id = continued.get(row.account_id)
        rows[row.id] = replace(row, account_id=account_id) if account_id else row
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


class _OpenRows:
    """Rows without a match, found by what a partner of theirs must have."""

    def __init__(
        self,
        accounts: Mapping[UUID, Account],
        rows: Iterable[Transaction],
        category: Callable[[Transaction], Category | None],
    ) -> None:
        self._accounts = accounts
        self._category = category
        # By amount, then day, then category, then account. Days are numbers, since a
        # date near the first or last possible one has no neighbors to ask for.
        self._found: dict[
            Money, dict[int, dict[Category | None, dict[UUID, list[Transaction]]]]
        ] = {}
        for row in rows:
            if not row.pending:
                days = self._found.setdefault(row.amount, {})
                categories = days.setdefault(row.posted_on.toordinal(), {})
                by_account = categories.setdefault(category(row), {})
                by_account.setdefault(row.account_id, []).append(row)

    def partners(self, row: Transaction, *, strong: bool) -> Iterator[Transaction]:
        """Yield them one by one, so that a caller can stop at enough of them.

        Strong partners can match without the owner. The others wait for an answer.
        """
        negated = Money(row.amount.amount.copy_negate(), row.amount.currency)
        days = self._found.get(negated)
        if days is None or row.pending:
            return
        leaves = row.amount.amount < 0
        first, last = (
            (-EARLY_INFLOW, MATCH_WINDOW) if leaves else (-MATCH_WINDOW, EARLY_INFLOW)
        )
        for offset in range(first.days, last.days + 1):
            day = row.posted_on.toordinal() + offset
            for category, by_account in days.get(day, {}).items():
                mine = self._category(row)
                sides = (mine, category) if leaves else (category, mine)
                if not (_strong if strong else _possible)(*sides):
                    continue
                for account_id, found in by_account.items():
                    target = account_id if leaves else row.account_id
                    if account_id == row.account_id or (
                        strong
                        and Category.CARD_PAYMENT in sides
                        and self._accounts[target].kind != AccountType.CREDIT_CARD
                    ):
                        continue
                    yield from found


def _without_rules(row: Transaction) -> Category | None:
    return row.user_category or row.provider_category


def _with_rules(row: Transaction) -> Category | None:
    # One for spending or income says nothing about a pair. See ADR 0037.
    if row.user_category is None and row.rule_category in INTERNAL:
        return row.rule_category
    return _without_rules(row)


def _strong(leaving: Category | None, arriving: Category | None) -> bool:
    return leaving in INTERNAL and arriving in INTERNAL


def _possible(leaving: Category | None, arriving: Category | None) -> bool:
    return (
        leaving in INTERNAL
        or arriving in INTERNAL
        or (leaving is None and arriving in (None, Category.INCOME))
    )


def _pair(row: Transaction, partner: Transaction) -> TransferPair:
    if row.amount.amount < 0:
        return TransferPair(row.id, partner.id)
    return TransferPair(partner.id, row.id)


def _match(
    accounts: Mapping[UUID, Account],
    rows: Mapping[UUID, Transaction],
    decisions: Iterable[TransferDecision],
) -> TransferMatches:
    matched, contested, rejected, unapplied = _apply(rows, decisions)
    used = _count(matched)
    disputed = _count(contested)

    # An owner's own non-transfer category rules a row out.
    open_rows = {
        row.id: row
        for row in rows.values()
        if row.id not in used
        and row.amount.amount
        and (row.user_category is None or row.user_category in INTERNAL)
    }

    def some_pairs(
        among: _OpenRows, row: Transaction, most: int, *, strong: bool
    ) -> list[TransferPair]:
        pairs = (_pair(row, other) for other in among.partners(row, strong=strong))
        return list(islice((pair for pair in pairs if pair not in rejected), most))

    # Match only when neither row has another equally good partner or carries
    # conflicting answers from the owner.
    def match_only_partners(among: _OpenRows, *, rivals: bool) -> None:
        """With rivals, a partner that only could be one also prevents a match."""
        only = Counter(
            pairs[0]
            for row in open_rows.values()
            if row.id not in disputed
            and len(pairs := some_pairs(among, row, 2, strong=True)) == 1
            and not (rivals and some_pairs(among, row, 2, strong=False) != pairs)
        )
        for pair, sides in only.items():
            if sides == 2:
                matched.append(pair)
                del open_rows[pair.outflow_id], open_rows[pair.inflow_id]

    match_only_partners(
        _OpenRows(accounts, open_rows.values(), _without_rules), rivals=False
    )
    # Then what the owner's rules call a transfer. They come second, so that they never
    # undo a match, and rivals keep them from making another row count.
    if any(_with_rules(row) != _without_rules(row) for row in open_rows.values()):
        match_only_partners(
            _OpenRows(accounts, open_rows.values(), _with_rules), rivals=True
        )

    # Whatever else could be a transfer waits for the owner.
    among = _OpenRows(accounts, open_rows.values(), _with_rules)
    waiting: dict[UUID, list[TransferPair]] = {}
    crowded: set[UUID] = set()
    for row in open_rows.values():
        pairs = some_pairs(among, row, MAX_PARTNERS + 1, strong=False)
        if len(pairs) > MAX_PARTNERS:
            crowded.add(row.id)
        elif pairs:
            waiting[row.id] = pairs
    listed = {
        pair
        for pairs in waiting.values()
        for pair in pairs
        if pair.outflow_id not in crowded and pair.inflow_id not in crowded
    }

    order = {row_id: position for position, row_id in enumerate(rows)}

    def ordered(pairs: Iterable[TransferPair]) -> list[TransferPair]:
        return sorted(pairs, key=lambda p: (order[p.outflow_id], order[p.inflow_id]))

    review = {*contested, *ordered(listed)[-MAX_REVIEW:]}
    return TransferMatches(
        tuple(ordered(matched)),
        tuple(ordered(review)),
        tuple(unapplied),
        tuple(
            row_id
            for row_id in open_rows
            # A row with conflicting answers is reported with those already.
            if row_id not in disputed
            and (
                row_id in crowded
                or any(p not in review for p in waiting.get(row_id, ()))
            )
        ),
    )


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
    cards = find_unlinked_cards(
        owned,
        rows,
        [(pair.outflow_id, pair.inflow_id) for pair in transfers.matched],
        {*_count(transfers.review), *transfers.unlisted},
    )
    counted = {row.id: row for row in with_answers(rows.values(), cards)}
    return [_total(counted, transfers, cards, start, end) for start, end in periods]


def _total(
    rows: Mapping[UUID, Transaction],
    transfers: TransferMatches,
    cards: tuple[UnlinkedCard, ...],
    start: date | None,
    end: date | None,
) -> CashFlow:
    if start is not None and end is not None and start >= end:
        raise ValueError("Expected start before end")
    matched = _count(transfers.matched)
    in_review = {*_count(transfers.review), *transfers.unlisted}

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
    categories: dict[Category | UUID | None, Money] = {}
    pending: list[UUID] = []
    unsupported: list[UUID] = []
    one_sided: list[UUID] = []
    unclassified: list[UUID] = []
    not_counted: list[UUID] = []
    left_out: list[UUID] = []
    earned: list[Transaction] = []
    spent: list[Transaction] = []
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
            (not_counted if row.own_category else one_sided).append(row.id)
        elif (row.known_category is None and row.id in in_review) or (
            row.category is None and row.amount.amount > 0
        ):
            # A label is no answer to whether this is a transfer, so it still waits.
            unclassified.append(row.id)
        elif row.category == Category.RECEIVED_FROM_PEOPLE:
            not_counted.append(row.id)
        elif row.category == Category.INCOME:
            income += row.amount
            earned.append(row)
        else:
            # Refunds are inflows in a spending category, so they net off here.
            spending -= row.amount
            spent.append(row)
            shown = row.shown_category
            categories[shown] = categories.get(shown, zero) - row.amount
    return CashFlow(
        income=income,
        spending=spending,
        transfers=TransferMatches(
            touching(transfers.matched),
            touching(transfers.review),
            transfers.unapplied,
            tuple(row_id for row_id in transfers.unlisted if in_period(rows[row_id])),
        ),
        pending=tuple(pending),
        unsupported=tuple(unsupported),
        one_sided=tuple(one_sided),
        unclassified=tuple(unclassified),
        not_counted=tuple(not_counted),
        left_out=tuple(left_out),
        categories=tuple(
            sorted(categories.items(), key=lambda c: (-c[1].amount, str(c[0] or "")))
        ),
        unlinked_cards=cards,
        earned=tuple(earned),
        spent=tuple(spent),
    )
