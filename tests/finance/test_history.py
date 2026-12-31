"""Checks on the generated demo history that need no database."""

from collections import Counter
from datetime import date
from decimal import Decimal
from itertools import groupby, pairwise
from uuid import UUID

from financial_core.accounts import Account, AccountType, Money
from financial_core.alerts import (
    AlertKind,
    CategoryAlert,
    PaycheckAlert,
    alerts,
    price_alerts,
)
from financial_core.cash_flow import cash_flow
from financial_core.ledger import Category, Transaction
from financial_core.overview import (
    DatedBalance,
    monthly_cash_flow,
    net_worth_by_day,
    net_worth_change,
)
from financial_core.recurring import recurring_payments

from database.demo import DEMO
from database.history import (
    BROKERAGE,
    CARD,
    CHECKING,
    SAVINGS,
    VACATION,
    balances,
    month_ends,
    transactions,
)
from database.portfolio import values
from database.seed import ACCOUNTS, OBSERVED

OWNED = [
    *(a for a in ACCOUNTS if a.owner_id == DEMO),
    Account(DEMO, BROKERAGE, AccountType.INVESTMENT, "USD", None),
]
ROWS = transactions()
# Everything that the demo knows about its balances.
KNOWN = [
    *(DatedBalance(b.account_id, b.as_of, b.amount) for b in balances()),
    *(DatedBalance(BROKERAGE, v.as_of, v.value.amount) for v in values()),
    *(
        DatedBalance(a.id, OBSERVED.date(), a.balance)
        for a in ACCOUNTS
        if a.owner_id == DEMO
    ),
]
MONTHS = [date(2025, month, 1) for month in range(1, 13)]


def usd(amount: str) -> Money:
    return Money(Decimal(amount), "USD")


def on(rows: list[Transaction], month: int) -> list[Transaction]:
    return [r for r in rows if r.posted_on.month == month]


def test_history_is_repeatable() -> None:
    assert transactions() == ROWS
    assert balances() == balances()
    assert len({row.id for row in ROWS}) == len(ROWS) > 300
    assert {row.owner_id for row in ROWS} == {DEMO}
    # Hosted rows were stored under this ID before the names became readable.
    assert ROWS[0].merchant == "Cedar Apartments"
    assert ROWS[0].id == UUID("e6d15952-a283-5b49-9eec-cd9ca013494b")
    # Every month of 2025 has income and spending, so no chart has an empty bar.
    assert {row.posted_on.year for row in ROWS} == {2025}
    for month in range(1, 13):
        categories = {row.category for row in on(ROWS, month)}
        assert {Category.INCOME, Category.GROCERIES, Category.TRANSFER} <= categories


def test_every_month_is_known_in_full() -> None:
    report = monthly_cash_flow(DEMO, OWNED, ROWS, [], MONTHS, OBSERVED.date())
    assert len(report.included) == len(OWNED) == 5
    assert not (report.unavailable or report.unsupported or report.unsaved)
    assert not any(month.partial for month in report.months)
    december = report.months[-1].flow
    assert december is not None
    assert december.income == usd("4800.00")
    assert december.spending == usd("3283.13")
    assert december.net == usd("1516.87")


def test_every_transfer_has_both_sides() -> None:
    flow = cash_flow(DEMO, OWNED, ROWS)
    by_id = {row.id: row for row in ROWS}
    pairs = Counter(
        (by_id[p.outflow_id].account_id, by_id[p.inflow_id].account_id)
        for p in flow.transfers.matched
    )
    assert pairs == {
        (CHECKING, CARD): 12,
        (CHECKING, SAVINGS): 11,
        (CHECKING, VACATION): 12,
        (CHECKING, BROKERAGE): 12,
        (SAVINGS, CHECKING): 3,
        (VACATION, CHECKING): 1,
    }
    assert not flow.transfers.review
    assert not (flow.pending or flow.one_sided or flow.unclassified)
    # The card payment of December is no spending.
    (payment,) = [
        p
        for p in flow.transfers.matched
        if by_id[p.inflow_id].posted_on == date(2025, 12, 26)
    ]
    assert by_id[payment.inflow_id].amount == usd("528.67")
    refunds = [
        r for r in ROWS if r.amount.amount > 0 and r.category == Category.SHOPPING
    ]
    assert len(refunds) == 2 and {r.account_id for r in refunds} == {CARD}
    (cafe,) = [r for r in ROWS if r.posted_on == date(2025, 12, 23)]
    assert (cafe.merchant, cafe.amount, cafe.category) == (
        "Café",
        usd("-12.80"),
        Category.DINING,
    )


def test_balances_agree_with_the_ledger_and_the_seeded_accounts() -> None:
    kinds = {a.id: a.kind for a in OWNED}
    known = {(b.account_id, b.as_of): b.amount for b in balances()}
    assert len(month_ends()) == 13
    for account in (CHECKING, SAVINGS, VACATION, CARD):
        sign = -1 if kinds[account].is_debt else 1
        days = [day for id_, day in known if id_ == account]
        assert {*month_ends()} <= {*days}
        # The last month is known on every day that changed a balance.
        assert {r.posted_on for r in on(ROWS, 12) if r.account_id == account} <= {*days}
        for day in days:
            moved = sum(
                r.amount.amount
                for r in ROWS
                if r.account_id == account and r.posted_on <= day
            )
            assert known[account, day] >= 0
            assert known[account, day] == known[account, days[0]] + sign * moved
        # The year ends at the balance the accounts are seeded with on Jan 1.
        assert known[account, date(2025, 12, 31)] == next(
            a.balance for a in OWNED if a.id == account
        )


def test_net_worth_compares_on_every_day() -> None:
    ends = [*month_ends(), OBSERVED.date()]
    totals = net_worth_by_day(DEMO, OWNED, KNOWN, ends)
    assert {len(t.included) for t in totals} == {5}
    assert not any(t.partial for t in totals)
    assert totals[-1].total == usd("26929.52")
    assert all(net_worth_change(a, b).amount for a, b in pairwise(totals[:-1]))
    # What was kept and what the funds gained explain all of the change.
    kept = cash_flow(DEMO, OWNED, ROWS).net
    invested = sum(r.amount.amount for r in ROWS if r.account_id == BROKERAGE)
    worth = [v.value.amount for v in values()]
    gained = worth[-1] - worth[0] - invested
    assert totals[0].total is not None and totals[-1].total is not None
    change = totals[-1].total - totals[0].total
    assert change.amount == kept.amount + gained


def test_no_account_is_overdrawn_on_any_day() -> None:
    known = {(b.account_id, b.as_of): b.amount for b in balances()}
    for account in (CHECKING, SAVINGS, VACATION):
        amount = known[account, date(2024, 12, 31)]
        # On one day, what comes in can be there after what goes out.
        for _, same_day in groupby(ROWS, key=lambda r: r.posted_on):
            moves = [r.amount.amount for r in same_day if r.account_id == account]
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
        ("paycheck", "Willow Studio", date(2025, 12, 31), Decimal(2400)),
        ("price_rise", "Streaming", Decimal("15.99"), Decimal("17.99")),
    ]
    # That of the sample's card is in test_sample_card.
    others = {AlertKind.BANK_SIGN_IN, AlertKind.NEW_QUARTER}
    assert {name[0] for name in named} == set(AlertKind) - others
