"""Rows from a file, and which of them the ledger may already hold. See ADR 0014."""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from uuid import UUID

from financial_core.accounts import Money
from financial_core.ledger import Transaction


@dataclass(frozen=True, kw_only=True)
class ImportRow:
    line: int  # Where the row starts in the file. The header is usually line 1.
    last_line: int  # Later than line when a quoted value spans several lines.
    posted_on: date
    amount: Money  # Inflows are positive, as in the ledger.
    merchant: str | None


@dataclass(frozen=True)
class Duplicate:
    """What a row may repeat: a stored transaction, or an earlier line of its file."""

    merchant: str | None
    transaction_id: UUID | None = None
    line: int | None = None


def find_duplicates(
    rows: Sequence[ImportRow], ledger: Iterable[Transaction]
) -> dict[int, Duplicate]:
    """Flag rows by line for the owner to decide. Identical purchases can be real.

    Pass the current rows of the same account. A stored row flags one incoming row
    with its date and amount, so a second identical purchase is not blamed on it.
    Merchants may differ, because one bank can word them differently in two files.
    """
    exact: dict[tuple[date, Money, str], list[Transaction]] = defaultdict(list)
    for stored in ledger:
        exact[stored.posted_on, stored.amount, _name(stored.merchant)].append(stored)
    found: dict[int, Duplicate] = {}
    for row in rows:
        if same := exact.get((row.posted_on, row.amount, _name(row.merchant))):
            match = same.pop()
            found[row.line] = Duplicate(match.merchant, transaction_id=match.id)
    similar: dict[tuple[date, Money], list[Transaction]] = defaultdict(list)
    for (day, amount, _), left in exact.items():
        similar[day, amount] += left
    first: dict[tuple[date, Money, str], ImportRow] = {}
    for row in rows:
        key = row.posted_on, row.amount, _name(row.merchant)
        earlier = first.setdefault(key, row)
        if row.line in found:
            continue
        if others := similar.get((row.posted_on, row.amount)):
            match = others.pop()
            found[row.line] = Duplicate(match.merchant, transaction_id=match.id)
        elif earlier is not row:
            found[row.line] = Duplicate(earlier.merchant, line=earlier.line)
    return found


def _name(merchant: str | None) -> str:
    return " ".join((merchant or "").split()).casefold()
