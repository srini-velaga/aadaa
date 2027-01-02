"""List transactions and save the owner's answers. See ADRs 0007, 0009, 0019, 0042."""

from base64 import urlsafe_b64decode, urlsafe_b64encode
from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import asdict, astuple, dataclass
from datetime import UTC, date, datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Annotated, Any, Literal, Self
from unicodedata import combining, normalize
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from financial_core.accounts import Money
from financial_core.cash_flow import (
    CashFlow,
    TransferDecision,
    TransferPair,
    cash_flow,
)
from financial_core.exclusions import Exclusion, ExclusionKind, explain
from financial_core.filtered_totals import filtered_totals
from financial_core.ledger import Category, Transaction
from financial_core.unlinked_cards import UnlinkedCard, with_answers
from financial_core.watches import Watch
from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StrictBool,
    StringConstraints,
    ValidationInfo,
    WithJsonSchema,
    field_validator,
)
from sqlalchemy import Connection

from database.balances import accounts_on
from database.ledger import (
    UnknownCategory,
    answer_transfer,
    load_ledger,
    set_category,
    set_left_out,
)
from database.sync import load_ledger_and_gaps
from database.unlinked_cards import PaymentsChanged, count_card_payments
from database.watches import load_watches

from .accounts import NOT_FOUND, Access, Day, _names
from .demo import DemoAccess

router = APIRouter(prefix="/v1", responses={503: {"description": "Unavailable"}})
SIGN_IN: dict[int | str, dict[str, Any]] = {
    401: {"description": "Invalid session"},
    403: {"description": "MFA required"},
}


# A built-in category, or the ID of one that the owner added. See ADR 0039.
type AnyCategory = Category | UUID


class Status(StrEnum):
    POSTED = "posted"
    PENDING = "pending"


def _plain(text: str) -> str:
    """For a search: Café, CAFÉ and cafe are the same."""
    text = text.casefold()
    if text.isascii():
        return text
    return "".join(c for c in normalize("NFD", text) if not combining(c))


@dataclass(frozen=True, order=True)
class Position:
    """A place in the list. It names no owner, so it grants access to nothing."""

    pending: bool
    posted_on: date
    id: UUID

    @classmethod
    def of(cls, row: Transaction) -> Self:
        return cls(row.pending, row.posted_on, row.id)

    @classmethod
    def read(cls, cursor: object) -> Self:
        try:
            pending, day, row_id = urlsafe_b64decode(str(cursor)).decode().split("/")
            return cls(pending == "True", date.fromisoformat(day), UUID(row_id))
        except ValueError:
            raise ValueError("Use the next_cursor of an earlier page") from None

    def cursor(self) -> str:
        return urlsafe_b64encode("/".join(map(str, astuple(self))).encode()).decode()


class Filters(BaseModel):
    # Reject unknown names, so that a misspelled filter cannot return everything.
    model_config = ConfigDict(extra="forbid")
    account_id: UUID | None = None
    start: Day | None = Field(None, description="First date to include.")
    end: Day | None = Field(
        None, description="First date to leave out, after the range."
    )
    category: Category | Literal["uncategorized"] | UUID | None = Field(
        None,
        description="The category in effect, after overrides, rules and labels.",
    )
    watch: UUID | None = Field(
        None, description="Only what belongs to this one of GET /v1/watches."
    )
    status: Status | None = None
    search: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] = (
        Field(
            "",
            description="Part of the merchant name, without regard to case or accents.",
        )
    )

    @field_validator("end")
    @classmethod
    def _ordered(cls, end: date | None, info: ValidationInfo) -> date | None:
        start = info.data.get("start")
        if start is not None and end is not None and end < start:
            raise ValueError("The end date cannot be before the start date")
        return end

    def match(self, row: Transaction, move_name: str = "") -> bool:
        return (
            (self.account_id is None or row.account_id == self.account_id)
            and (self.start is None or row.posted_on >= self.start)
            and (self.end is None or row.posted_on < self.end)
            and (
                self.category is None
                or (row.shown_category or "uncategorized") == self.category
            )
            and (self.status is None or row.pending == (self.status == Status.PENDING))
            and (self._found_in(row.merchant or "") or self._found_in(move_name))
        )

    def _found_in(self, merchant: str) -> bool:
        """In the bank's own text, or without underscores, as the website shows it."""
        wanted, text = _plain(self.search), _plain(merchant)
        shown = " ".join(wanted.replace("_", " ").split())
        return wanted in text or (
            shown != "" and shown in " ".join(text.replace("_", " ").split())
        )

    def could_match(self, account_id: UUID | None, day: date | None) -> bool:
        """Whether something that could not be saved may belong in the results."""
        return (self.account_id is None or account_id == self.account_id) and (
            day is None
            or (
                (self.start is None or day >= self.start)
                and (self.end is None or day < self.end)
            )
        )


class PageFilters(Filters):
    cursor: Annotated[
        Position | None,
        BeforeValidator(Position.read),
        WithJsonSchema({"type": "string"}),
    ] = Field(None, description="The next_cursor of the page before.")
    limit: int = Field(50, ge=1, le=100)


class TransactionExclusion(BaseModel):
    kind: ExclusionKind
    counterpart_account_id: UUID | None = Field(
        description=(
            "The account on the other side of a matched transfer. Null when no "
            "matching row is known. A card payment without one may belong to a card "
            "that is not tracked, so do not say that its purchases are counted."
        )
    )


class LedgerRow(BaseModel):
    id: UUID
    account_id: UUID
    posted_on: date
    merchant: str | None
    amount: str = Field(description="Exact decimal string. Money out is negative.")
    currency: str


class TransferState(StrEnum):
    MATCHED = "matched"
    REVIEW = "review"
    SEPARATE = "separate"


State = Annotated[
    TransferState,
    Field(
        description=(
            "Matched counts as one move and not as income or spending. Review waits "
            "for the owner, also when two answers claim the same transaction. "
            "Separate is not a transfer."
        )
    ),
]
TransferAnswer = Annotated[
    bool | None,
    Field(
        description=(
            "What the owner answered: true for a transfer, false for none. Null "
            "without an answer, so that a match is automatic."
        )
    ),
]


class PossibleTransfer(BaseModel):
    outflow_id: UUID
    inflow_id: UUID
    other: LedgerRow = Field(description="The transaction on the other side.")
    state: State
    accepted: TransferAnswer


class UnlinkedCardPayments(BaseModel):
    payments: int = Field(
        description=(
            "How many payments to this card have no purchases behind them, this one "
            "included."
        )
    )
    counted: bool = Field(
        description="Whether the owner said that they count as spending."
    )
    linked: bool = Field(
        description=(
            "Whether the card is linked by now. Only payments from before its first "
            "transaction are left then."
        )
    )
    latest: bool = Field(
        description=(
            "Whether this is the newest one, so that a list asks once for each card."
        )
    )


class TransactionItem(BaseModel):
    id: UUID
    account_id: UUID
    merchant: str | None
    amount: str = Field(
        description=(
            "Exact decimal string. Money in is positive and money out is negative in "
            "every account, including debts."
        )
    )
    currency: str
    posted_on: date = Field(description="Provisional while the status is pending.")
    status: Status
    provider_category: Category | None = Field(
        description="What the source reported. Edits never change it."
    )
    category_override: AnyCategory | None = Field(
        description="What the owner chose for this one, which wins over the others."
    )
    rule_category: AnyCategory | None = Field(
        description=(
            "What one of the owner's rules sets, which wins over the original. Null "
            "when no rule applies here."
        )
    )
    rule_keyword: str | None = Field(
        description=(
            "The keyword of that rule. Null without a rule, for an older one for "
            "exactly this merchant name, and for a payment to a card that isn't linked."
        )
    )
    automatic_category: Category | None = Field(
        description=(
            "Our own label, only where the source reported no category. The owner's "
            "category and rules win over it."
        )
    )
    exclusion: TransactionExclusion | None = Field(
        description="Why income and spending leave this out. Null means it counts."
    )
    unlinked_card: UnlinkedCardPayments | None = Field(
        description=(
            "For a payment to a card whose purchases are missing here. Null for any "
            "other transaction, and where the description names no card."
        )
    )
    transfers: list[PossibleTransfer] = Field(
        description=(
            "Its match, the pairs to review, and every pair with an answer. An answer "
            "that no longer fits is separate, and can still be taken back."
        )
    )


class CategorizedTransaction(TransactionItem):
    others: list[TransactionItem] = Field(
        description=(
            "Every other transaction that the category can change, because it can "
            "match or part the two sides of a transfer."
        )
    )


class ExcludedMatches(BaseModel):
    kind: ExclusionKind
    count: int


Total = Annotated[
    str | None,
    Field(description="Exact decimal string. Null when no match counts."),
]


class MatchTotals(BaseModel):
    matches: int = Field(
        description=(
            "Every transaction that the filters find, on all pages. The two sides of a "
            "transfer are two."
        )
    )
    counted: int = Field(description="How many of them are in the totals.")
    moves: int = Field(
        description=(
            "Matched transfers with both sides among the matches, neither left out by "
            "the owner. A list can show each as one row."
        )
    )
    currency: Literal["USD"] = "USD"
    income: Total
    spending: Total = Field(
        description=(
            "Refunds lower it, so it can be negative. Null when no match counts."
        )
    )
    net: Total = Field(description="Income minus spending. Null when no match counts.")
    excluded: list[ExcludedMatches] = Field(
        description=(
            "Why the other matches are in no total, most first. With counted, they add "
            "up to all matches."
        )
    )
    may_be_transfers: int = Field(
        description=(
            "How many count for now and may still be one side of a transfer, because "
            "that question waits for the owner."
        )
    )


class TransactionPage(BaseModel):
    items: list[TransactionItem]
    next_cursor: str | None = Field(description="Null on the last page.")
    totals: MatchTotals = Field(
        description=(
            "Income and spending of everything that the filters find, by the rules of "
            "cash flow. The same on every page unless the ledger changed in between."
        )
    )


class UnsavedTransactions(BaseModel):
    account_id: UUID | None = Field(
        description="Null for a bank account that was not added here."
    )
    count: int


class OwnTransactionPage(TransactionPage):
    unsaved: list[UnsavedTransactions] = Field(
        description=(
            "Bank transactions that could not be saved, so the list is partial. One "
            "whose older version is in another account counts in both. Every page has "
            "them all. Only the account and date filters apply to them."
        )
    )


class CategoryChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: AnyCategory | None = Field(
        description=(
            "Null removes the override. Then one of the owner's rules, the original "
            "category or our own label is in effect."
        )
    )


class LeftOutChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    left_out: StrictBool = Field(
        description="True leaves it out of income and spending. False brings it back."
    )


class TransferChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    accepted: StrictBool | None = Field(
        description=(
            "True when it is the same money, moved. False when it is not a transfer. "
            "Null takes the answer back and returns to the automatic result."
        )
    )


class AnsweredTransfer(BaseModel):
    state: State
    transactions: list[TransactionItem] = Field(
        description="Every transaction that the answer can change, both sides included."
    )


class CardChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    counted: StrictBool = Field(
        description=(
            "True counts every payment to this card as spending while it isn't linked, "
            "also new ones. False takes that back."
        )
    )
    agreed_payments: int = Field(
        strict=True, ge=1, description="The number of payments that the owner has seen."
    )


class AnsweredCard(BaseModel):
    transactions: list[TransactionItem] = Field(
        description="Every payment that the answer is about."
    )


@dataclass(frozen=True)
class Ledger:
    """What the list needs to know about rows that may be outside the page."""

    account_ids: set[UUID]
    # Payments to a card that isn't linked have their category here.
    rows: list[Transaction]
    flow: CashFlow
    reasons: dict[UUID, Exclusion]
    # Each pair a row is in, with the other row and the owner's answer, if any.
    transfers: dict[
        UUID, list[tuple[TransferPair, Transaction, TransferState, bool | None]]
    ]
    cards: dict[UUID, UnlinkedCard]


def _ledger(
    conn: Connection,
    owner: UUID,
    rows: list[Transaction],
    decisions: list[TransferDecision],
    demo: bool = False,
) -> Ledger:
    # Why a row is excluded can depend on any other row, so pass the whole ledger
    # and not only a page. Accounts come second: one added in between is harmless,
    # but a row whose account is missing is not.
    accounts = accounts_on(conn, owner, datetime.now(UTC).date(), demo=demo)
    flow = cash_flow(owner, accounts, rows, decisions)
    return Ledger(
        {account.id for account in accounts},
        with_answers(rows, flow.unlinked_cards),
        flow,
        explain(flow, accounts, rows),
        _transfers(flow, rows, decisions),
        {row_id: card for card in flow.unlinked_cards for row_id in card.payments},
    )


def _state(flow: CashFlow, pair: TransferPair) -> TransferState:
    if pair in flow.transfers.matched:
        return TransferState.MATCHED
    if pair in flow.transfers.review:
        return TransferState.REVIEW
    return TransferState.SEPARATE


def _transfers(
    flow: CashFlow, rows: list[Transaction], decisions: list[TransferDecision]
) -> dict[UUID, list[tuple[TransferPair, Transaction, TransferState, bool | None]]]:
    """Every pair that a row is in, with the ones that count or wait first."""
    known = {row.id: row for row in rows}
    answers = {decision.pair: decision.accepted for decision in decisions}
    states = dict.fromkeys(flow.transfers.matched, TransferState.MATCHED)
    states |= dict.fromkeys(flow.transfers.review, TransferState.REVIEW)
    states |= dict.fromkeys(answers.keys() - states.keys(), TransferState.SEPARATE)
    found = defaultdict(list)
    for pair, state in states.items():
        # An answer can wait for a row that its source does not list at the moment.
        if pair.outflow_id not in known or pair.inflow_id not in known:
            continue
        outflow, inflow = known[pair.outflow_id], known[pair.inflow_id]
        answer = answers.get(pair)
        found[outflow.id].append((pair, inflow, state, answer))
        found[inflow.id].append((pair, outflow, state, answer))
    return found


def _item(row: Transaction, ledger: Ledger) -> TransactionItem:
    reason = ledger.reasons.get(row.id)
    card = ledger.cards.get(row.id)
    return TransactionItem(
        id=row.id,
        account_id=row.account_id,
        merchant=row.merchant,
        amount=format(row.amount.amount, "f"),
        currency=row.amount.currency,
        posted_on=row.posted_on,
        status=Status.PENDING if row.pending else Status.POSTED,
        provider_category=row.provider_category,
        category_override=row.user_own_category or row.user_category,
        rule_category=row.rule_own_category or row.rule_category,
        rule_keyword=row.rule_keyword,
        automatic_category=row.automatic_category,
        exclusion=TransactionExclusion(**asdict(reason)) if reason else None,
        unlinked_card=UnlinkedCardPayments(
            payments=len(card.payments),
            counted=card.counted,
            linked=card.linked,
            latest=card.latest == row.id,
        )
        if card
        else None,
        transfers=[
            PossibleTransfer(
                outflow_id=pair.outflow_id,
                inflow_id=pair.inflow_id,
                other=LedgerRow(
                    id=other.id,
                    account_id=other.account_id,
                    posted_on=other.posted_on,
                    merchant=other.merchant,
                    amount=format(other.amount.amount, "f"),
                    currency=other.amount.currency,
                ),
                state=state,
                accepted=accepted,
            )
            for pair, other, state, accepted in ledger.transfers.get(row.id, ())
        ],
    )


def _watch(
    conn: Connection, owner: UUID, filters: Filters, demo: bool = False
) -> Watch | None:
    if filters.watch is None:
        return None
    # The demo has none, and its database does not know the table.
    for watch in [] if demo else load_watches(conn, owner):
        if watch.id == filters.watch:
            return watch
    raise HTTPException(404, "Watch not found")


def _move_names(
    conn: Connection, owner: UUID, filters: Filters, ledger: Ledger, demo: bool = False
) -> dict[UUID, str]:
    """How the page can name each move, such as "To Savings"."""
    if not filters.search:
        return {}
    names = _names(conn, owner, demo=demo)
    moves = {}
    for row in ledger.rows:
        reason = ledger.reasons.get(row.id)
        own = names.get(row.account_id)
        other = (
            names.get(reason.counterpart_account_id)
            if reason and reason.counterpart_account_id
            else None
        )
        if own is None or other is None:
            continue
        moves[row.id] = (
            f"{own} to {other}"
            if row.amount.amount < 0
            else f"{other} to {own} from {other}"
        )
    return moves


def _found(
    filters: Filters,
    ledger: Ledger,
    watch: Watch | None = None,
    move_names: Mapping[UUID, str] = MappingProxyType({}),
) -> list[Transaction]:
    """Every row that matches, pending ones first, then the newest."""
    if filters.account_id is not None and filters.account_id not in ledger.account_ids:
        raise HTTPException(404, "Account not found")
    found = [
        row
        for row in ledger.rows
        if filters.match(row, move_names.get(row.id, ""))
        and (watch is None or watch.includes(row))
    ]
    return sorted(found, key=Position.of, reverse=True)


def _text(amount: Money | None) -> str | None:
    return None if amount is None else format(amount.amount, "f")


def _totals(ledger: Ledger, found: list[Transaction]) -> MatchTotals:
    totals = filtered_totals(ledger.flow, ledger.reasons, {row.id for row in found})
    return MatchTotals(
        matches=totals.matches,
        counted=totals.counted,
        moves=totals.moves,
        income=_text(totals.income),
        spending=_text(totals.spending),
        net=_text(totals.net),
        excluded=[
            ExcludedMatches(kind=kind, count=count) for kind, count in totals.excluded
        ],
        may_be_transfers=totals.may_be_transfers,
    )


def _page(
    conn: Connection,
    owner: UUID,
    filters: PageFilters,
    rows: list[Transaction],
    decisions: list[TransferDecision],
    demo: bool = False,
) -> TransactionPage:
    ledger = _ledger(conn, owner, rows, decisions, demo)
    matches = _found(
        filters,
        ledger,
        _watch(conn, owner, filters, demo),
        _move_names(conn, owner, filters, ledger, demo),
    )
    found = [
        row
        for row in matches
        if filters.cursor is None or Position.of(row) < filters.cursor
    ]
    shown = found[: filters.limit]
    return TransactionPage(
        items=[_item(row, ledger) for row in shown],
        next_cursor=Position.of(shown[-1]).cursor()
        if len(found) > len(shown)
        else None,
        totals=_totals(ledger, matches),
    )


def _same_size(ledger: Ledger, *row_ids: UUID) -> list[TransactionItem]:
    """Every row that a change to these can match or part, themselves included.

    Both sides of a pair have the same amount, so no other amount can change, however
    many rivals the two have and whichever rivals those have in turn. A payment that
    reaches a linked card, or no longer does, also changes the others to that card.
    """
    sizes = {row.amount.amount.copy_abs() for row in ledger.rows if row.id in row_ids}
    same = {row.id: row for row in ledger.rows if row.amount.amount.copy_abs() in sizes}
    cards = {row.card for row in same.values()} - {None}
    return [
        _item(row, ledger) for row in ledger.rows if row.id in same or row.card in cards
    ]


def _saved(
    conn: Connection, owner: UUID, row_id: UUID, saved: bool
) -> CategorizedTransaction:
    if not saved:
        raise HTTPException(404, "Transaction not found")
    rows, decisions = load_ledger(conn, owner)
    items = _same_size(_ledger(conn, owner, rows, decisions), row_id)
    [item] = (item for item in items if item.id == row_id)
    others = [item for item in items if item.id != row_id]
    return CategorizedTransaction(**dict(item), others=others)


@router.get("/transactions", responses=SIGN_IN | NOT_FOUND)
def transactions(
    access: Access, filters: Annotated[PageFilters, Query()]
) -> OwnTransactionPage:
    """List pending transactions, then posted ones, each with the newest first."""
    rows, decisions, gaps = load_ledger_and_gaps(*access)
    page = _page(*access, filters, rows, decisions)
    unsaved = Counter(
        account_id
        for gap in gaps
        for account_id in {
            place[0] for place in gap.places if filters.could_match(*place)
        }
    )
    return OwnTransactionPage(
        items=page.items,
        next_cursor=page.next_cursor,
        totals=page.totals,
        unsaved=[
            UnsavedTransactions(account_id=account_id, count=count)
            for account_id, count in sorted(
                unsaved.items(), key=lambda item: (item[0] is None, str(item[0]))
            )
        ],
    )


@router.put("/transactions/{transaction_id}/category", responses=SIGN_IN | NOT_FOUND)
def choose_category(
    transaction_id: UUID, body: CategoryChoice, access: Access
) -> CategorizedTransaction:
    """Save the owner's category, or remove it. The original is never changed.

    Repeating a save is safe. A 404 can mean that a newer version replaced the
    transaction, so reload then.
    """
    conn, owner = access
    try:
        saved = set_category(conn, owner, transaction_id, body.category)
    except UnknownCategory as error:
        raise HTTPException(422, str(error)) from None
    return _saved(conn, owner, transaction_id, saved)


@router.put("/transactions/{transaction_id}/left-out", responses=SIGN_IN | NOT_FOUND)
def choose_left_out(
    transaction_id: UUID, body: LeftOutChoice, access: Access
) -> TransactionItem:
    """Leave a transaction out of income and spending, or bring it back.

    It stays in the list with the exclusion left_out_by_owner. Balances, net worth
    and other transactions never change. Repeating a save is safe. A 404 can mean
    that a newer version replaced the transaction, so reload then.
    """
    conn, owner = access
    saved = set_left_out(conn, owner, transaction_id, body.left_out)
    return _saved(conn, owner, transaction_id, saved)


@router.put(
    "/transfers/{outflow_id}/{inflow_id}",
    responses=SIGN_IN
    | NOT_FOUND
    | {409: {"description": "The two are not equal and opposite, or one is pending"}},
)
def choose_transfer(
    outflow_id: UUID, inflow_id: UUID, body: TransferChoice, access: Access
) -> AnsweredTransfer:
    """Say whether two transactions are one move between the owner's own accounts.

    Works for a pair to review and for an automatic match. Income and spending can
    change, so read them again. Repeating a save is safe. A 404 can mean that a newer
    version replaced one of the two, so reload then.
    """
    conn, owner = access
    pair = TransferPair(outflow_id, inflow_id)
    if not answer_transfer(conn, owner, pair, body.accepted):
        raise HTTPException(404, "Transaction not found")
    rows, decisions = load_ledger(conn, owner)
    ledger = _ledger(conn, owner, rows, decisions)
    state = _state(ledger.flow, pair)
    unapplied = {decision.pair for decision in ledger.flow.transfers.unapplied}
    if body.accepted is not None and pair in unapplied and state != "review":
        # Raising takes back what was just saved.
        raise HTTPException(409, "These two transactions cannot be a transfer")
    if body.accepted is None and {outflow_id, inflow_id} <= {
        *ledger.flow.transfers.unlisted
    }:
        # Both wait again, in a group too large to list.
        state = TransferState.REVIEW
    return AnsweredTransfer(
        state=state, transactions=_same_size(ledger, outflow_id, inflow_id)
    )


@router.put(
    "/transactions/{transaction_id}/unlinked-card",
    responses=SIGN_IN
    | NOT_FOUND
    | {409: {"description": "Another number of payments would change now"}},
)
def choose_unlinked_card(
    transaction_id: UUID, body: CardChoice, access: Access
) -> AnsweredCard:
    """Count payments to a card that isn't linked as spending, or stop that.

    The answer is for every payment to the same card, before and after this one. Once
    the card is linked, only those from before its first transaction still count, so
    nothing counts twice. Income and spending can change, so read them again. Repeating
    a save is safe. After a 409 or a 404, read the transactions again.
    """
    conn, owner = access
    try:
        found = count_card_payments(
            conn, owner, transaction_id, body.counted, body.agreed_payments
        )
    except PaymentsChanged:
        raise HTTPException(
            409, "Another number of payments would change now"
        ) from None
    if found is None:
        raise HTTPException(404, "Transaction not found")
    ledger = _ledger(conn, owner, *load_ledger(conn, owner))
    payments = set(found)
    return AnsweredCard(
        transactions=[_item(row, ledger) for row in ledger.rows if row.id in payments]
    )


@router.get("/demo/transactions", responses=NOT_FOUND)
def demo_transactions(
    access: DemoAccess, filters: Annotated[PageFilters, Query()]
) -> TransactionPage:
    """List the synthetic owner's transactions. No sign-in, and nothing to save."""
    rows, decisions = load_ledger(*access, demo=True)
    return _page(*access, filters, rows, decisions, demo=True)
