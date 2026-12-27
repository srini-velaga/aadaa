"""What Overview tells the owner without being asked. See ADR 0043.

An alert is worked out whenever it is read. Only which ones the owner has read is
stored, by the ID, which stays the same for as long as the alert says the same thing.
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from statistics import median
from uuid import UUID, uuid5

from financial_core.accounts import Account, Money
from financial_core.breakdown import (
    FIRST_DAYS,
    ZERO,
    Interval,
    PeriodFlow,
    breakdown,
    first_days,
    vendor_key,
)
from financial_core.cash_flow import TransferDecision
from financial_core.connections import ConnectionState
from financial_core.ledger import Category, Transaction, Unsaved

# The usual month is the middle one of these, if enough of them are full.
USUAL_MONTHS = 6
NEEDED_MONTHS = 3
# Above usual means at least this much, and at least this share of the usual month.
ABOVE = Decimal(50)
ABOVE_SHARE = Decimal("0.2")
# A category that reaches its usual month is told when this much of the month is left,
# and when at least that share of it usually comes later. A bill never does.
LEFT = timedelta(days=7)
# A paycheck is told this long. The source must have paid before, but not on nearly the
# same day, because pay can be split.
TOLD = timedelta(days=7)
APART = timedelta(days=5)
REGULAR = timedelta(days=45)
# What comes from one source on two days in a row is one paycheck, and so is less than
# half of what came at most this long before.
NEXT_DAY = timedelta(days=1)
SPLIT = timedelta(days=3)
SMALLEST_PAY = Decimal(100)
# Names that say what it is. The first that is found decides, so the short ones, which
# can mean something else, come last.
_NAMES = (
    (re.compile(r"\b(payroll|salary|wages)\b"), True),
    (re.compile(r"\b(interest|intrst|dividend)"), False),
    (re.compile(r"\b(pensions?|dir(ect)? dep(osit)?)\b"), True),
    (re.compile(r"\bint\b(?!')|\bdiv\b(?! of\b)"), False),
)
CENT = Decimal("0.01")


class AlertKind(StrEnum):
    BANK_SIGN_IN = "bank_sign_in"
    ABOVE_USUAL = "above_usual"
    USUAL_REACHED = "usual_reached"
    PAYCHECK = "paycheck"


@dataclass(frozen=True)
class CategoryAlert:
    id: str
    kind: AlertKind
    category: Category | UUID
    # The month, as the breakdown names it.
    period: str
    spent: Money
    usual: Money

    @property
    def over(self) -> Money:
        return self.spent - self.usual


@dataclass(frozen=True)
class PaycheckAlert:
    id: str
    transaction_id: UUID
    source: str
    posted_on: date
    # The month, as the breakdown names it.
    period: str
    amount: Money


@dataclass(frozen=True)
class BankAlert:
    id: str
    connection_id: UUID
    institution_name: str | None


type Alert = CategoryAlert | PaycheckAlert


def bank_alert(
    connection_id: UUID,
    institution_name: str | None,
    state: ConnectionState,
    last_success_at: datetime | None,
) -> BankAlert | None:
    """Tell about a bank that only the owner can repair, by signing in there again."""
    if state != ConnectionState.REAUTH_REQUIRED:
        return None
    # A bank that worked in between is a new alert, even if the last one was read.
    since = last_success_at.isoformat() if last_success_at else "never"
    return BankAlert(
        f"{AlertKind.BANK_SIGN_IN}:{connection_id}:{since}",
        connection_id,
        institution_name,
    )


def alerts(
    owner_id: UUID,
    accounts: Iterable[Account],
    transactions: Iterable[Transaction],
    decisions: Iterable[TransferDecision],
    today: date,
    unsaved: Iterable[Unsaved] = (),
    *,
    last_day: date | None = None,
) -> list[Alert]:
    """Tell what stands out in the ledger, the largest difference first.

    Takes the same as the breakdown and uses its amounts, so that both agree.
    """
    accounts, transactions = list(accounts), list(transactions)
    months = breakdown(
        owner_id,
        accounts,
        transactions,
        decisions,
        Interval.MONTH,
        today,
        unsaved,
        last_day=last_day,
    )
    if not months:
        return []
    first = first_days(accounts, transactions)
    found: list[CategoryAlert] = []
    # A row can already be from tomorrow, in a month that has not begun here.
    now = next((month for month in months if month.start <= today < month.end), None)
    if now:
        earlier = months[: months.index(now)][::-1]
        # Without a category, there is nothing to compare it with.
        for category in {c for row in now.spent if (c := row.shown_category)}:
            alert = _category_alert(category, now, earlier, first)
            if alert:
                found.append(alert)
    found.sort(key=lambda a: (-a.over.amount, a.id))
    # Those above usual come first, however little the others are over it.
    found.sort(key=lambda a: a.kind != AlertKind.ABOVE_USUAL)
    return [*found, *_paychecks(months, today)]


def _in(month: PeriodFlow, category: Category | UUID) -> list[Transaction]:
    return [row for row in month.spent if row.shown_category == category]


def _spent(rows: Iterable[Transaction]) -> Decimal:
    return sum((ZERO - row.amount for row in rows), ZERO).amount


def _early(
    rows: Iterable[Transaction],
    usual: Decimal,
    month_end: date,
    full: Iterable[Iterable[Transaction]],
) -> bool:
    """Whether they added up to the usual month while much of it was still to come."""
    spent: dict[date, Decimal] = {}
    for row in rows:
        spent[row.posted_on] = spent.get(row.posted_on, Decimal(0)) - row.amount.amount
    # The day since which it has been reached. A refund can take it back in between.
    since, total = None, Decimal(0)
    for day in sorted(spent):
        total += spent[day]
        since = None if total < usual else since or day
    if since is None or month_end - since <= LEFT:
        return False
    later = [_spent(r for r in month if r.posted_on.day > since.day) for month in full]
    return median(later) >= usual * ABOVE_SHARE


def usual_month(full: Iterable[Decimal]) -> Decimal:
    """The middle one of what the last six full months cost. It is never below zero."""
    return max(median(full), Decimal(0)).quantize(CENT, ROUND_HALF_UP)


def _category_alert(
    category: Category | UUID,
    now: PeriodFlow,
    earlier: Sequence[PeriodFlow],
    first: dict[UUID, date],
) -> CategoryAlert | None:
    """Compare it with the full months among the earlier ones, the newest first."""
    rows = _in(now, category)
    full: list[list[Transaction]] = []
    for month in earlier:
        before = _in(month, category)
        late = month.start + FIRST_DAYS
        # What an account that began later was used for before is not known. It would
        # make the usual month too small.
        if month.spending is not None and all(
            first[row.account_id] < late for row in (*rows, *before)
        ):
            full.append(before)
        if len(full) == USUAL_MONTHS:
            break
    if len(full) < NEEDED_MONTHS:
        return None
    usual = usual_month(_spent(month) for month in full)
    spent = _spent(rows)
    if not usual:
        # More than ever, or no news. Without an earlier use, it can be a new label.
        used = [_spent(found) for month in earlier if (found := _in(month, category))]
        if not used or spent <= max(used):
            return None
    over = spent - usual
    if over >= max(ABOVE, usual * ABOVE_SHARE):
        kind = AlertKind.ABOVE_USUAL
    elif usual >= ABOVE and over >= 0 and _early(rows, usual, now.end, full):
        kind = AlertKind.USUAL_REACHED
    else:
        return None
    return CategoryAlert(
        id=f"{kind}:{category}:{now.label}",
        kind=kind,
        category=category,
        period=now.label,
        spent=Money(spent, "USD"),
        usual=Money(usual, "USD"),
    )


def _kept(rows: Iterable[Transaction]) -> list[Transaction]:
    """What came in, without what the same source took back later."""
    kept: list[Transaction] = []
    for row in sorted(rows, key=lambda r: (r.posted_on, -r.amount.amount)):
        if row.amount.amount > 0:
            kept.append(row)
            continue
        undone = [r for r in kept if r.amount.amount == -row.amount.amount]
        if undone:
            kept.remove(undone[-1])
    return kept


def _is_pay(name: str) -> bool:
    text = name.casefold()
    return next((is_pay for word, is_pay in _NAMES if word.search(text)), True)


def _paychecks(months: Sequence[PeriodFlow], today: date) -> list[PaycheckAlert]:
    """The newest of each source that pays regularly, the newest source first."""
    paid: dict[str, list[Transaction]] = {}
    for month in months[-3:]:
        for row in month.earned:
            key = vendor_key(row.merchant)
            if key and _is_pay(row.merchant or ""):
                paid.setdefault(key, []).append(row)
    found = []
    for source, same in paid.items():
        rows = [row for row in _kept(same) if row.amount.amount >= SMALLEST_PAY]
        if not rows:
            continue
        newest = max(rows, key=lambda row: (row.posted_on, row.amount.amount, row.id))
        whole = [
            row
            for row in rows
            if newest.posted_on - row.posted_on <= SPLIT
            and row.amount.amount > 2 * newest.amount.amount
        ]
        near = max(whole, key=lambda row: row.amount.amount, default=newest).posted_on
        parts = [row for row in rows if abs(row.posted_on - near) <= NEXT_DAY]
        newest = max(parts, key=lambda row: (row.amount.amount, row.posted_on))
        day, began = newest.posted_on, min(row.posted_on for row in parts)
        if today - day > TOLD or not any(
            APART <= day - row.posted_on <= REGULAR for row in rows
        ):
            continue
        found.append(
            PaycheckAlert(
                # Not the transaction, because the other half can come later. The code
                # stands for the source without naming it.
                id=f"{AlertKind.PAYCHECK}:{uuid5(newest.owner_id, source)}:{began}",
                transaction_id=newest.id,
                source=newest.merchant or "",
                posted_on=day,
                period=Interval.MONTH.label(day),
                amount=newest.amount,
            )
        )
    return sorted(found, key=lambda a: (a.posted_on, a.id), reverse=True)
