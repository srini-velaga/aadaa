from collections.abc import Iterable
from datetime import UTC, date, datetime
from decimal import Decimal
from fractions import Fraction
from uuid import UUID

import pytest
from financial_core.accounts import Account, AccountType, Money
from financial_core.cash_flow import TransferDecision, TransferPair
from financial_core.ledger import Category, Transaction, Unsaved
from financial_core.overview import (
    DatedBalance,
    DayTotals,
    monthly_cash_flow,
    net_worth_by_day,
    net_worth_change,
)

OWNER, OTHER = UUID(int=1), UUID(int=2)
CHECKING, BROKERAGE, CARD, EURO = (UUID(int=i) for i in (101, 102, 103, 104))
KINDS = {
    CHECKING: AccountType.CHECKING,
    BROKERAGE: AccountType.INVESTMENT,
    CARD: AccountType.CREDIT_CARD,
    EURO: AccountType.SAVINGS,
}
JAN, FEB, MAR = (date(2026, month, 1) for month in (1, 2, 3))


def account(account_id: UUID, archived: datetime | None = None) -> Account:
    currency = "EUR" if account_id == EURO else "USD"
    return Account(OWNER, account_id, KINDS[account_id], currency, None, archived)


def balance(account_id: UUID, day: date, amount: str | None) -> DatedBalance:
    return DatedBalance(account_id, day, None if amount is None else Decimal(amount))


def usd(amount: str) -> Money:
    return Money(Decimal(amount), "USD")


def on(
    day: date, accounts: Iterable[Account], balances: Iterable[DatedBalance]
) -> DayTotals:
    (totals,) = net_worth_by_day(OWNER, accounts, balances, [day])
    return totals


def test_assets_less_debts() -> None:
    totals = on(
        JAN,
        [account(CHECKING), account(BROKERAGE), account(CARD)],
        [
            balance(CHECKING, JAN, "1000"),
            balance(BROKERAGE, JAN, "500"),
            balance(CARD, JAN, "200"),
        ],
    )
    assert (totals.total, totals.assets, totals.debts) == (
        usd("1300"),
        usd("1500"),
        usd("200"),
    )
    assert not totals.partial and not totals.gaps


def test_overdraft_and_card_credit_keep_their_side() -> None:
    totals = on(
        JAN,
        [account(CHECKING), account(CARD)],
        [balance(CHECKING, JAN, "-50.25"), balance(CARD, JAN, "-5.20")],
    )
    assert (totals.total, totals.assets, totals.debts) == (
        usd("-45.05"),
        usd("-50.25"),
        usd("-5.20"),
    )


def test_a_side_is_zero_only_when_nothing_on_it_was_left_out() -> None:
    known = [balance(CHECKING, JAN, "10")]
    alone = on(JAN, [account(CHECKING)], known)
    assert alone.debts == usd("0")
    missing_card = on(JAN, [account(CHECKING), account(CARD)], known)
    assert missing_card.assets == missing_card.total == usd("10")
    assert missing_card.debts is None and missing_card.unavailable == (CARD,)
    euro = on(
        JAN,
        [account(CARD), account(EURO)],
        [balance(CARD, JAN, "10"), balance(EURO, JAN, "5")],
    )
    assert euro.assets is None and euro.unsupported == (EURO,)
    nothing = on(JAN, [], [])
    assert nothing.total is nothing.assets is nothing.debts is None


def test_unknown_before_the_first_balance_and_during_a_gap() -> None:
    accounts = [account(CHECKING), account(BROKERAGE)]
    days = [date(2026, 1, day) for day in (1, 2, 3, 4, 5, 6)]
    totals = net_worth_by_day(
        OWNER,
        accounts,
        [
            balance(BROKERAGE, days[3], "500"),
            balance(CHECKING, days[1], "0"),
            balance(CHECKING, days[4], None),
            balance(CHECKING, days[5], "20"),
        ],
        days,
    )
    # A measured zero is known. Nothing is known before it.
    assert [t.trend for t in totals] == [
        None,
        usd("0"),
        usd("0"),
        usd("500"),
        None,
        usd("520"),
    ]
    assert [t.partial for t in totals] == [True, True, True, False, True, False]
    # The subtotal without checking would read as a loss, so the trend leaves it out.
    assert totals[4].total == usd("500") and totals[4].gaps == (CHECKING,)
    assert totals[3].oldest_balance == days[1]


def test_never_known_account_does_not_hide_the_trend() -> None:
    totals = on(
        FEB,
        [account(CHECKING), account(CARD)],
        [balance(CHECKING, JAN, "10"), balance(CARD, JAN, None)],
    )
    assert totals.trend == usd("10") and totals.partial and not totals.gaps


def test_an_account_counts_until_the_day_it_was_archived() -> None:
    accounts = [account(CHECKING), account(CARD, datetime(2026, 1, 3, 1, tzinfo=UTC))]
    before, after = net_worth_by_day(
        OWNER,
        accounts,
        [balance(CHECKING, JAN, "10"), balance(CARD, JAN, "4")],
        [date(2026, 1, 2), date(2026, 1, 3)],
    )
    assert before.total == usd("6") and after.total == usd("10")
    assert not after.partial and after.debts == usd("0")
    # The totals cover different accounts, so their difference is not a change.
    assert net_worth_change(before, after).amount is None


@pytest.mark.parametrize(
    ("earlier", "later", "amount", "percent"),
    [
        ("200", "250", "50", Fraction(1, 4)),
        ("300", "200", "-100", Fraction(-1, 3)),
        ("0", "250", "250", None),
        ("-100", "50", "150", None),
        (None, "250", None, None),
        ("200", None, None, None),
    ],
)
def test_change(
    earlier: str | None, later: str | None, amount: str | None, percent: Fraction | None
) -> None:
    first, last = net_worth_by_day(
        OWNER,
        [account(CHECKING)],
        [balance(CHECKING, JAN, earlier), balance(CHECKING, FEB, later)],
        [JAN, FEB],
    )
    change = net_worth_change(first, last)
    assert change.amount == (None if amount is None else usd(amount))
    assert change.percent == percent


def test_no_change_when_an_account_was_added() -> None:
    first, last = net_worth_by_day(
        OWNER,
        [account(CHECKING), account(BROKERAGE)],
        [balance(CHECKING, JAN, "100"), balance(BROKERAGE, FEB, "900")],
        [JAN, FEB],
    )
    assert first.total == usd("100") and last.total == usd("1000")
    change = net_worth_change(first, last)
    assert change.amount is None and change.percent is None


def test_rejects_ambiguous_input() -> None:
    one = [account(CHECKING)]
    entry = balance(CHECKING, JAN, "1")
    for accounts, balances, days in (
        (one, [entry, entry], [JAN]),
        (one, [balance(CARD, JAN, "1")], [JAN]),
        (one * 2, [entry], [JAN]),
        (one, [entry], [FEB, JAN]),
        ([Account(OTHER, CHECKING, AccountType.CHECKING, "USD", None)], [], [JAN]),
    ):
        with pytest.raises(ValueError):
            net_worth_by_day(OWNER, accounts, balances, days)


ROWS = iter(range(1000, 10_000))


def row(
    amount: str,
    day: date,
    category: Category | None = Category.GROCERIES,
    account_id: UUID = CHECKING,
    pending: bool = False,
    left_out: bool = False,
) -> Transaction:
    return Transaction(
        owner_id=OWNER,
        id=UUID(int=next(ROWS)),
        account_id=account_id,
        amount=Money(Decimal(amount), "EUR" if account_id == EURO else "USD"),
        posted_on=day,
        pending=pending,
        merchant=None,
        provider_category=category,
        left_out=left_out,
    )


def test_months_and_categories() -> None:
    rows = [
        row("1000", JAN, Category.INCOME),
        row("-75", JAN, Category.DINING),
        row("-20", FEB, Category.DINING),
        row("50", FEB, Category.GROCERIES),
        row("-5", FEB, None),
    ]
    report = monthly_cash_flow(OWNER, [account(CHECKING)], rows, (), [JAN, FEB], MAR)
    january, february = report.months
    assert january.flow and february.flow
    assert (january.flow.income, january.flow.spending, january.flow.net) == (
        usd("1000"),
        usd("75"),
        usd("925"),
    )
    assert february.flow.net == usd("25") and not february.partial
    assert report.total is not None and report.total.net == usd("950")
    # A refund larger than its purchases stays negative, and the parts add up.
    assert report.total.categories == (
        (Category.DINING, usd("95")),
        (None, usd("5")),
        (Category.GROCERIES, usd("-50")),
    )


def test_months_without_posted_dollars_are_unknown() -> None:
    dec = date(2025, 12, 1)
    rows = [
        row("-10", JAN),
        row("-10", MAR),
        row("-10", FEB, pending=True),
        row("-10", FEB, account_id=EURO),
    ]
    accounts = [account(CHECKING), account(EURO)]
    report = monthly_cash_flow(OWNER, accounts, rows, (), [dec, JAN, FEB, MAR], MAR)
    assert [month.flow is None for month in report.months] == [True, False, True, False]
    assert report.total is not None and report.total.spending == usd("20")
    assert monthly_cash_flow(OWNER, accounts, [], (), [JAN], MAR).total is None


def test_partial_months() -> None:
    transfer = row("-30", FEB, Category.TRANSFER)
    rows = [
        row("-10", JAN),
        row("-10", FEB),
        row("-10", MAR),
        row("-10", JAN, account_id=CARD),
        row("-10", MAR, account_id=CARD),
    ]
    accounts = [account(CHECKING), account(CARD)]
    months = [JAN, FEB, MAR]

    def partial(
        rows: list[Transaction], accounts: list[Account], today: date
    ) -> list[bool]:
        report = monthly_cash_flow(OWNER, accounts, rows, (), months, today)
        return [month.partial for month in report.months]

    # A quiet month between two active ones is covered.
    assert partial(rows, accounts, date(2026, 4, 1)) == [False, False, False]
    # The month still in progress is not finished.
    assert partial(rows, accounts, date(2026, 3, 31)) == [False, False, True]
    # Rows left out of the totals, and accounts that stop reporting.
    late = date(2026, 4, 1)
    assert partial([*rows, transfer], accounts, late) == [False, True, False]
    assert partial(rows[:-1], accounts, late) == [False, True, True]
    assert partial(rows, [*accounts, account(BROKERAGE)], late) == [True] * 3
    archived = [*accounts, account(BROKERAGE, datetime(2026, 1, 1, tzinfo=UTC))]
    assert partial(rows, archived, late) == [False] * 3
    # The owner's own choice leaves no gap, whatever the row was.
    chosen = [
        row("-30", FEB, category, pending=pending, left_out=True)
        for category in (Category.DINING, Category.TRANSFER, None)
        for pending in (True, False)
    ]
    assert partial([*rows, *chosen], accounts, late) == [False] * 3


def test_a_month_with_only_left_out_rows_is_zero_and_not_unknown() -> None:
    """The account did report that month, and the owner chose what counts."""
    rows = [row("-10", JAN), row("-10", FEB, left_out=True)]
    report = monthly_cash_flow(OWNER, [account(CHECKING)], rows, (), [JAN, FEB], MAR)
    january, february = report.months
    assert february.flow and february.flow.spending == usd("0")
    assert not february.partial and report.included == (CHECKING,)
    assert report.total is not None and report.total.spending == usd("10")


def test_archiving_later_keeps_earlier_gaps() -> None:
    rows = [row("-10", month) for month in (JAN, FEB, MAR)]
    rows.append(row("-10", JAN, account_id=CARD))
    months = [JAN, FEB, MAR]

    def report(archived: datetime | None) -> list[bool]:
        accounts = [account(CHECKING), account(CARD, archived)]
        today = date(2026, 5, 1)
        found = monthly_cash_flow(OWNER, accounts, rows, (), months, today)
        return [month.partial for month in found.months]

    assert report(None) == [False, True, True]
    assert report(datetime(2026, 4, 1, tzinfo=UTC)) == [False, True, True]
    assert report(datetime(2026, 3, 1, tzinfo=UTC)) == [False, True, False]
    assert report(datetime(2026, 2, 1, tzinfo=UTC)) == [False, False, False]


def test_months_with_unsaved_transactions_are_partial() -> None:
    rows = [row("-10", month) for month in (JAN, FEB, MAR)]
    rows += [row("-10", month, account_id=CARD) for month in (JAN, FEB)]
    # The card was archived before March, so nothing of it is expected then.
    archived = datetime(2026, 2, 20, tzinfo=UTC)
    accounts = [account(CHECKING), account(CARD, archived)]

    def partial(*unsaved: Unsaved) -> tuple[list[bool], int]:
        found = monthly_cash_flow(
            OWNER, accounts, rows, (), [JAN, FEB, MAR], date(2026, 5, 1), unsaved
        )
        return [month.partial for month in found.months], len(found.unsaved)

    def gap(*places: tuple[UUID | None, date | None]) -> Unsaved:
        return Unsaved(frozenset(places))

    before, after = date(2025, 12, 25), date(2026, 4, 7)
    assert partial() == ([False, False, False], 0)
    assert partial(gap((CHECKING, date(2026, 2, 20)))) == ([False, True, False], 1)
    assert partial(gap((CHECKING, before)), gap((None, after))) == (
        [False, False, False],
        0,
    )
    # The other side of its transfer can be six days away, and is counted without it.
    assert partial(gap((CHECKING, date(2026, 2, 6)))) == ([True, True, False], 1)
    assert partial(gap((CHECKING, date(2026, 1, 26)))) == ([True, True, False], 1)
    assert partial(gap((CHECKING, date(2025, 12, 26)))) == ([True, False, False], 1)
    # An older version is still counted, so its month may be wrong as well.
    moved = gap((CHECKING, date(2026, 3, 15)), (CARD, date(2026, 1, 15)))
    assert partial(moved) == ([True, False, True], 1)
    # Without a date, it can belong to any month in which its account was open.
    assert partial(gap((CHECKING, None))) == ([True, True, True], 1)
    assert partial(gap((None, None))) == ([True, True, True], 1)
    assert partial(gap((CARD, None))) == ([True, True, False], 1)
    # The card's last transaction could be a transfer that arrives in March.
    late = [account(CHECKING), account(CARD, datetime(2026, 2, 27, tzinfo=UTC))]
    accounts[:] = late
    assert partial(gap((CARD, None))) == ([True, True, True], 1)
    # A bank can send a placeholder for a date.
    for day in (date.min, date.max):
        assert partial(gap((CHECKING, day))) == ([False, False, False], 0)


def test_unsaved_changes_reach_the_transfers_that_the_owner_accepted() -> None:
    rows = [
        row("-10", month, account_id=account_id, category=Category.DINING)
        for month in (JAN, FEB, MAR)
        for account_id in (CHECKING, CARD)
    ]
    sent = row("-100", date(2026, 1, 15))
    received = row("100", date(2026, 3, 15), account_id=CARD)
    other = row("-100", date(2026, 2, 15))
    accounts = [account(CHECKING), account(CARD)]
    rows += [sent, received, other]

    def partial(months: list[date], *accepted: TransferPair) -> tuple[list[bool], int]:
        decisions = [TransferDecision(pair, True) for pair in accepted]
        gap = Unsaved(frozenset({(CHECKING, sent.posted_on)}), frozenset({sent.id}))
        found = monthly_cash_flow(
            OWNER, accounts, rows, decisions, months, date(2026, 5, 1), [gap]
        )
        return [month.partial for month in found.months], len(found.unsaved)

    pair = TransferPair(sent.id, received.id)
    assert partial([MAR], pair) == ([True], 1)
    assert partial([MAR]) == ([False], 0)
    # Two acceptances compete for one row. Without the first, the second applies.
    assert partial([FEB], pair, TransferPair(other.id, received.id)) == ([True], 1)


def test_accounts_without_transactions_are_listed() -> None:
    accounts = [account(i) for i in (CHECKING, BROKERAGE, CARD, EURO)]
    rows = [
        row("-10", JAN),
        row("-10", MAR, account_id=CARD),
        row("-1", FEB, account_id=EURO),
    ]
    report = monthly_cash_flow(OWNER, accounts, rows, (), [JAN, FEB], MAR)
    assert report.included == (CHECKING,)
    assert report.unavailable == (BROKERAGE, CARD)
    assert report.unsupported == (EURO,)
