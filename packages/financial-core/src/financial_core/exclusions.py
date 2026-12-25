"""Why a row is left out of income and spending, taken from the totals' own result."""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from financial_core.accounts import Account, AccountType
from financial_core.cash_flow import CashFlow, TransferDecision, cash_flow
from financial_core.ledger import Category, Transaction


class ExclusionKind(StrEnum):
    INTERNAL_TRANSFER = "internal_transfer"
    CARD_PAYMENT = "card_payment"
    PENDING = "pending"
    UNSUPPORTED_CURRENCY = "unsupported_currency"
    UNCATEGORIZED = "uncategorized"
    LEFT_OUT_BY_OWNER = "left_out_by_owner"


@dataclass(frozen=True)
class Exclusion:
    kind: ExclusionKind
    # The matched row's account. None for a transfer whose other side is not known.
    counterpart_account_id: UUID | None = None


def exclusions(
    owner_id: UUID,
    accounts: Iterable[Account],
    transactions: Iterable[Transaction],
    decisions: Iterable[TransferDecision] = (),
) -> dict[UUID, Exclusion]:
    """Explain every row that cash_flow does not count. Pass the whole ledger."""
    accounts, transactions = list(accounts), list(transactions)
    flow = cash_flow(owner_id, accounts, transactions, decisions)
    return explain(flow, accounts, transactions)


def explain(
    flow: CashFlow, accounts: Iterable[Account], transactions: Iterable[Transaction]
) -> dict[UUID, Exclusion]:
    """Do the same for a result of cash_flow. Pass everything that it was given."""
    cards = {a.id for a in accounts if a.kind == AccountType.CREDIT_CARD}
    rows = {row.id: row for row in transactions}
    found: dict[UUID, Exclusion] = {}
    for kind, row_ids in (
        (ExclusionKind.PENDING, flow.pending),
        (ExclusionKind.UNSUPPORTED_CURRENCY, flow.unsupported),
        (ExclusionKind.UNCATEGORIZED, flow.unclassified),
    ):
        found |= dict.fromkeys(row_ids, Exclusion(kind))
    for row_id in flow.one_sided:
        row = rows[row_id]
        reached_card = row.amount.amount > 0 and row.account_id in cards
        paid_card = reached_card or row.category == Category.CARD_PAYMENT
        found[row_id] = Exclusion(_transfer(paid_card))
    for pair in flow.transfers.matched:
        source = rows[pair.outflow_id].account_id
        target = rows[pair.inflow_id].account_id
        # Where the money arrived decides, whatever the provider called it.
        kind = _transfer(target in cards)
        found[pair.outflow_id] = Exclusion(kind, target)
        found[pair.inflow_id] = Exclusion(kind, source)
    # Last, because the owner's choice is the reason to show for a matched row too.
    return found | dict.fromkeys(
        flow.left_out, Exclusion(ExclusionKind.LEFT_OUT_BY_OWNER)
    )


def _transfer(paid_card: bool) -> ExclusionKind:
    if paid_card:
        return ExclusionKind.CARD_PAYMENT
    return ExclusionKind.INTERNAL_TRANSFER
