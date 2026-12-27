"""Checks on the generated demo history that need no database."""

from collections import Counter
from datetime import date
from decimal import Decimal
from itertools import groupby
from uuid import UUID

from financial_core.accounts import Account, Money, usd_net_worth
from financial_core.alerts import (
    AlertKind,
    CategoryAlert,
    PaycheckAlert,
    alerts,
    price_alerts,
)
from financial_core.cash_flow import cash_flow
from financial_core.ledger import Category, Transaction
from financial_core.recurring import recurring_payments

from database.demo import DEMO
from database.history import balances, transactions
from database.seed import ACCOUNTS

CHECKING, SAVINGS, CARD = (UUID(int=i) for i in (101, 102, 103))
OWNED = [a for a in ACCOUNTS if a.owner_id == DEMO]
ROWS = transactions()


def on(rows: list[Transaction], month: int) -> list[Transaction]:
    return [r for r in rows if r.posted_on.month == month]


def test_history_is_repeatable() -> None:
    assert transactions() == ROWS
    assert balances() == balances()
    assert len({row.id for row in ROWS}) == len(ROWS) > 200
    assert {row.owner_id for row in ROWS} == {DEMO}
    # Hosted rows were stored under this ID before the names became readable.
    assert ROWS[0].merchant == "Apartment rent"
    assert ROWS[0].id == UUID("e6d15952-a283-5b49-9eec-cd9ca013494b")
    # Every month of 2025 has income and spending, so no chart has an empty bar.
    assert {row.posted_on.year for row in ROWS} == {2025}
    for month in range(1, 13):
        categories = {row.category for row in on(ROWS, month)}
        assert {Category.INCOME, Category.GROCERIES, Category.TRANSFER} <= categories


def test_history_covers_each_kind_of_row() -> None:
    flow = cash_flow(DEMO, OWNED, ROWS)
    by_id = {row.id: row for row in ROWS}
    pairs = Counter(by_id[p.outflow_id].category for p in flow.transfers.matched)
    # Twelve monthly savings transfers less December's, plus three withdrawals.
    assert pairs == {Category.TRANSFER: 14, Category.CARD_PAYMENT: 12}
    assert not flow.transfers.review
    assert not (flow.one_sided or flow.unclassified or flow.unsupported)
    refunds = [
        r for r in ROWS if r.amount.amount > 0 and r.category == Category.SHOPPING
    ]
    assert len(refunds) == 2 and {r.account_id for r in refunds} == {CARD}
    pending = [by_id[i] for i in flow.pending]
    assert len(pending) == 3
    assert min(r.posted_on for r in pending) >= date(2025, 12, 30)
    assert flow.income == Money(Decimal(1300 * 24), "USD")


def test_balances_agree_with_the_ledger_and_the_seeded_accounts() -> None:
    kinds = {a.id: a.kind for a in OWNED}
    known = {(b.account_id, b.as_of): b.amount for b in balances()}
    days = sorted({day for _, day in known})
    assert days[0] == date(2024, 12, 31) and days[-1] == date(2025, 12, 31)
    assert len(days) == 13 and len(known) == 39
    # One month where the savings balance is unknown, not zero or carried over.
    gaps = [key for key, amount in known.items() if amount is None]
    assert gaps == [(SAVINGS, date(2025, 8, 31))]
    for account in (CHECKING, SAVINGS, CARD):
        sign = -1 if kinds[account].is_debt else 1
        opening = known[account, days[0]]
        assert opening is not None
        for day in days:
            amount = known[account, day]
            if amount is None:
                continue
            assert amount >= 0
            moved = sum(
                r.amount.amount
                for r in ROWS
                if r.account_id == account and not r.pending and r.posted_on <= day
            )
            assert amount == opening + sign * moved
        # The year ends at the balance the accounts are seeded with on Jan 1.
        assert known[account, days[-1]] == next(
            a.balance for a in OWNED if a.id == account
        )


def test_no_account_is_overdrawn_on_any_day() -> None:
    known = {(b.account_id, b.as_of): b.amount for b in balances()}
    for account in (CHECKING, SAVINGS):
        amount = known[account, date(2024, 12, 31)]
        assert amount is not None
        # On one day, what comes in can be there after what goes out.
        for _, same_day in groupby(ROWS, key=lambda r: r.posted_on):
            moves = [
                r.amount.amount
                for r in same_day
                if r.account_id == account and not r.pending
            ]
            assert amount + sum(m for m in moves if m < 0) >= 0
            amount += sum(moves)


def test_the_last_month_has_every_alert_that_needs_no_bank() -> None:
    """And no other, so that each new sample row keeps the demo's story."""
    today = max(row.posted_on for row in ROWS)
    payments = recurring_payments(DEMO, OWNED, ROWS, [], today)
    found = [*alerts(DEMO, OWNED, ROWS, [], today), *price_alerts(payments, today)]
    named = [
        (a.id.partition(":")[0], a.category, a.spent.amount, a.usual.amount)
        if isinstance(a, CategoryAlert)
        else ("paycheck", a.source, a.posted_on, a.amount.amount)
        if isinstance(a, PaycheckAlert)
        else ("price_rise", a.name, a.before.amount, a.amount.amount)
        for a in found
    ]
    assert named == [
        ("above_usual", "transport", Decimal("1043.35"), Decimal("75.15")),
        ("above_usual", "shopping", Decimal("151.95"), Decimal("42.30")),
        ("usual_reached", "groceries", Decimal("264.70"), Decimal("256.74")),
        ("paycheck", "Payroll", date(2025, 12, 31), Decimal(1300)),
        ("price_rise", "Streaming", Decimal("15.99"), Decimal("17.99")),
    ]
    # That of the sample's card is in test_sample_card.
    others = {AlertKind.BANK_SIGN_IN, AlertKind.NEW_QUARTER}
    assert {name[0] for name in named} == set(AlertKind) - others


def test_the_gap_is_reported_in_net_worth() -> None:
    def total(day: date) -> tuple[Money | None, tuple[UUID, ...]]:
        found = [
            Account(DEMO, b.account_id, kind, "USD", b.amount)
            for b in balances()
            for kind in [{a.id: a.kind for a in OWNED}[b.account_id]]
            if b.as_of == day
        ]
        result = usd_net_worth(DEMO, found)
        return result.total, result.unavailable

    assert total(date(2025, 12, 31)) == (Money(Decimal("3643.32"), "USD"), ())
    assert total(date(2025, 8, 31))[1] == (SAVINGS,)
