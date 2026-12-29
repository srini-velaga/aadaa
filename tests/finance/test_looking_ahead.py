"""Next month's estimate and what was saved last month. See ADR 0045."""

from collections.abc import Collection, Iterable, Mapping
from dataclasses import replace
from datetime import date
from uuid import UUID

import pytest
from financial_core.accounts import Account, AccountType
from financial_core.cash_flow import TransferDecision, TransferPair, cash_flow
from financial_core.ledger import Category, Transaction
from financial_core.looking_ahead import LookingAhead, Saved, looking_ahead
from financial_core.recurring import due_payments, recurring_payments
from financial_core.schedules import Schedule
from test_breakdown import ACCOUNTS, CARD, CHECKING, OWNER, SAVINGS, row, usd

BROKER = UUID(int=104)
OWNED = [*ACCOUNTS, Account(OWNER, BROKER, AccountType.INVESTMENT, "USD", None)]
NOW = date(2026, 11, 21)
MONTHS = tuple(f"2026-{month:02}" for month in range(5, 11))
MOVED, FUN = Category.TRANSFER, Category.ENTERTAINMENT


def ahead(
    rows: Iterable[Transaction],
    today: date = NOW,
    *,
    accounts: Iterable[Account] = OWNED,
    decisions: Iterable[TransferDecision] = (),
    heard: Mapping[UUID, date] | None = None,
    dropped: Collection[UUID] = (),
    schedules: Collection[Schedule] = (),
) -> LookingAhead:
    return looking_ahead(
        OWNER,
        accounts,
        rows,
        decisions,
        today,
        heard=heard,
        dropped=dropped,
        schedules=schedules,
    )


def parts(found: LookingAhead) -> tuple[str, str, str]:
    """The estimate as its total, what is recurring and everything else."""
    assert found.expected is not None
    each = found.expected
    return str(each.total.amount), str(each.recurring.amount), str(each.other.amount)


def shops(
    *amounts: str, months: Iterable[str] = MONTHS, account: UUID = CARD
) -> list[Transaction]:
    """One purchase a month, each time somewhere else, and one of this month."""
    months = list(months)[-len(amounts) :]
    return [
        row(f"{month}-02", f"-{amount}", Category.SHOPPING, None, account)
        for month, amount in zip(months, amounts, strict=True)
    ] + [row("2026-11-02", "-7", Category.SHOPPING, None, account)]


def pays(
    *days: str, amount: str = "15.99", merchant: str = "Streamly"
) -> list[Transaction]:
    return [row(day, f"-{amount}", FUN, merchant) for day in days]


def monthly(amount: str = "15.99", merchant: str = "Streamly") -> list[Transaction]:
    days = [f"{month}-10" for month in (*MONTHS, "2026-11")]
    return pays(*days, amount=amount, merchant=merchant)


def move(
    day: str, amount: str, source: UUID, target: UUID, arrived: str | None = None
) -> list[Transaction]:
    return [
        row(day, f"-{amount}", MOVED, "Move", source),
        row(arrived or day, amount, MOVED, "Move", target),
    ]


def month_of(
    income: str = "3000", spending: str = "2000", *, month: str = "2026-10"
) -> list[Transaction]:
    return [
        row(f"{month}-01", income, Category.INCOME, "Employer", CHECKING),
        row(f"{month}-03", f"-{spending}", Category.HOUSING, None, CHECKING),
    ]


def saved(rows: Iterable[Transaction], today: date = NOW) -> Saved:
    found = ahead(rows, today).saved
    assert found is not None
    return found


def split(rows: Iterable[Transaction]) -> tuple[str, str]:
    """How much was moved and how much stayed in cash."""
    found = saved(rows)
    assert found.moved is not None and found.in_cash is not None
    return str(found.moved.amount), str(found.in_cash.amount)


# --- next month


def test_what_is_due_and_a_usual_month_of_the_rest() -> None:
    found = ahead([*monthly(), *shops("100", "110", "900", "130", "120", "140")])
    # Halfway between 120 and 130. The expensive July does not change it.
    assert parts(found) == ("140.99", "15.99", "125.00")
    assert found.next_month == date(2026, 12, 1)
    assert (found.full_months, found.ready_in) == (6, None)


def test_only_the_last_six_full_months_count() -> None:
    months = [f"2026-{month:02}" for month in range(1, 11)]
    rows = shops(*["9000"] * 4, *["100"] * 6, months=months)
    assert parts(ahead(rows)) == ("100.00", "0", "100.00")


def test_half_a_cent_is_rounded() -> None:
    assert parts(ahead(shops("100.01", "100.02", "100.02", "100.01")))[2] == "100.02"


def test_the_recurring_part_is_what_the_list_says_is_due() -> None:
    weekly = pays(
        "2026-11-03", "2026-11-10", "2026-11-17", amount="10", merchant="Pool"
    )
    rows = [*monthly(), *weekly, *shops("50", "50", "50")]
    found = recurring_payments(OWNER, OWNED, rows, (), NOW)
    due = due_payments(found, date(2026, 12, 1), date(2027, 1, 1))
    # The pool on December 1, 8, 15, 22 and 29.
    assert len(due) == 6
    total = sum((payment.expected.amount for _, payment in due), usd("0").amount)
    assert parts(ahead(rows)) == ("115.99", str(total), "50.00")


def test_a_yearly_payment_counts_only_in_its_month() -> None:
    rest = shops("100", "100", "100", "100")
    due = pays("2024-12-14", "2025-12-14", amount="139", merchant="Club")
    # This one was paid in October, so that month has nothing else that is unusual.
    other = pays("2025-10-14", "2026-10-14", amount="600", merchant="Insurer")
    assert parts(ahead([*due, *rest])) == ("239.00", "139", "100.00")
    assert parts(ahead([*other, *rest])) == ("100.00", "0", "100.00")
    # The months between two yearly payments don't have it either.
    assert parts(ahead([*due, *other, *rest])) == ("239.00", "139", "100.00")


def test_a_dropped_payment_belongs_to_the_rest() -> None:
    paid = monthly()
    rows = [*paid, *shops(*["100"] * 6)]
    assert parts(ahead(rows)) == ("115.99", "15.99", "100.00")
    assert parts(ahead(rows, dropped=[paid[0].id])) == ("115.99", "0", "115.99")


@pytest.mark.parametrize(("last", "if_dropped"), [(6, "100.00"), (8, "180.00")])
def test_a_payment_that_stopped_is_in_neither_part(last: int, if_dropped: str) -> None:
    # One is still listed as stopped, and the other ended too long ago for that.
    days = [f"2026-{month:02}-10" for month in range(1, last + 1)]
    gone = pays(*days, amount="80", merchant="Gym")
    rows = [*gone, *shops(*["100"] * 6)]
    listed = recurring_payments(OWNER, OWNED, rows, (), NOW, heard={CARD: NOW})
    assert [payment.stopped for payment in listed] == [True] * (last == 8)
    assert parts(ahead(rows, heard={CARD: NOW})) == ("100.00", "0", "100.00")
    # If the owner says that it is not recurring, it was ordinary spending. It is in two
    # or four of the last six months then.
    found = ahead(rows, heard={CARD: NOW}, dropped=[gone[0].id])
    assert parts(found) == (if_dropped, "0", if_dropped)


def test_a_payment_that_goes_on_in_another_way_is_not_counted_twice() -> None:
    old = pays("2026-05-10", "2026-06-10", "2026-07-10", amount="10")
    new = pays("2026-08-20", "2026-09-20", "2026-10-20", "2026-11-20", amount="45")
    found = ahead([*old, *new, *shops(*["100"] * 6)])
    assert parts(found) == ("145.00", "45", "100.00")


def test_without_news_everything_is_a_usual_month() -> None:
    # The last upload ends in July. Nothing is said about what is due.
    rows = [
        row(f"2026-{month:02}-{day}", amount, FUN, merchant)
        for month in range(3, 8)
        for day, amount, merchant in (
            ("02", "-15.99", "Streamly"),
            ("20", f"-{month * 10}", None),
        )
    ]
    assert parts(ahead(rows)) == ("65.99", "0", "65.99")


@pytest.mark.parametrize(
    ("first", "full_months", "ready_in"),
    [
        ("2026-11-03", 0, date(2027, 2, 1)),
        # November began too late to be full.
        ("2026-11-12", 0, date(2027, 3, 1)),
        ("2026-10-12", 0, date(2027, 2, 1)),
        ("2026-10-07", 1, date(2027, 1, 1)),
        ("2026-09-07", 2, date(2026, 12, 1)),
    ],
)
def test_it_takes_three_full_months(
    first: str, full_months: int, ready_in: date
) -> None:
    days = [first, "2026-10-20", "2026-11-19"]
    found = ahead([row(day, "-20") for day in days if day >= first])
    assert found.expected is None
    assert (found.full_months, found.ready_in) == (full_months, ready_in)


def test_the_estimate_is_ready_on_the_day_it_said() -> None:
    rows = [row(f"2026-{month:02}-05", "-20", None, None) for month in (9, 10, 11)]
    assert ahead(rows, date(2026, 11, 30)).ready_in == date(2026, 12, 1)
    found = ahead(rows, date(2026, 12, 1))
    assert parts(found)[2] == "20.00"
    assert found.next_month == date(2027, 1, 1)


def test_an_account_that_began_late_hides_the_months_before() -> None:
    old = shops(*["100"] * 6)
    late = [
        row(day, "-60", Category.DINING, None, CHECKING)
        for day in ("2026-09-20", "2026-10-20", "2026-11-04")
    ]
    found = ahead([*old, *late])
    assert found.expected is None
    # Only October. November will be the second, and December the third.
    assert (found.full_months, found.ready_in) == (1, date(2027, 1, 1))
    # It is the same on the first of the month, before that account was used again.
    assert ahead([*old, *late], date(2026, 12, 1)).full_months == 2
    # One that nothing is spent from hides none.
    pay = replace(late[0], amount=usd("60"), provider_category=Category.INCOME)
    assert ahead([*old, pay]).full_months == 6


def test_a_month_without_rows_is_not_full() -> None:
    months = ("2026-05", "2026-06", "2026-07", "2026-10")
    found = ahead(shops("300", "200", "100", "100", months=months))
    assert found.full_months == 4
    assert parts(found)[2] == "150.00"


def test_nobody_is_told_that_nothing_will_be_spent() -> None:
    interest = [
        row(f"{month}-28", "2", Category.INCOME, "Interest", SAVINGS)
        for month in MONTHS
    ]
    found = ahead(interest)
    assert (found.expected, found.full_months, found.ready_in) == (None, 0, None)
    empty = ahead([])
    assert (empty.expected, empty.full_months, empty.ready_in) == (None, 0, None)
    assert empty.saved is None


def test_refunds_never_make_the_rest_negative() -> None:
    rows = [
        *shops("10", "10", "10"),
        *(row(f"{month}-05", "50", Category.SHOPPING, None) for month in MONTHS[-3:]),
    ]
    assert parts(ahead(rows)) == ("0.00", "0", "0.00")


# --- saved


def test_saved_is_income_minus_spending_of_the_last_month() -> None:
    rows = [
        *month_of("3000", "2100.10"),
        row("2026-10-08", "-150.40"),
        row("2026-10-09", "50.50"),
        # Neither of these is in the last full month.
        row("2026-09-30", "-900"),
        row("2026-11-01", "-800"),
    ]
    found = saved(rows)
    flow = cash_flow(
        OWNER, OWNED, rows, (), start=date(2026, 10, 1), end=date(2026, 11, 1)
    )
    assert (found.income, found.spending) == (flow.income, flow.spending)
    assert found.month == date(2026, 10, 1)
    assert (found.amount, found.overspent) == (usd("800.00"), None)
    assert found.share is not None and round(float(found.share), 4) == 0.2667


def test_a_month_that_cost_more_has_nothing_saved() -> None:
    rows = [*month_of("1000", "1200"), *move("2026-10-09", "300", CHECKING, SAVINGS)]
    found = saved(rows)
    assert (found.amount, found.overspent) == (None, usd("200"))
    assert found.share is None and found.moved is None and found.in_cash is None


def test_a_month_that_came_out_even() -> None:
    found = saved(month_of("1000", "1000"))
    assert (found.amount, found.overspent) == (usd("0"), None)
    assert found.share == 0


def test_no_share_without_income() -> None:
    refund = [row("2026-10-02", "-1"), row("2026-10-03", "9")]
    found = saved(refund)
    assert (found.amount, found.share) == (usd("8"), None)


def test_what_was_moved_and_what_stayed_in_cash() -> None:
    rows = [
        *month_of(),
        *move("2026-10-09", "300", CHECKING, SAVINGS, "2026-10-10"),
        *move("2026-10-12", "250", CHECKING, BROKER),
        # Between savings and investments, nothing leaves cash.
        *move("2026-10-15", "120", SAVINGS, BROKER),
    ]
    assert split(rows) == ("550", "450")


def test_money_moved_back_is_taken_off() -> None:
    there = move("2026-10-09", "300", CHECKING, SAVINGS)
    assert split([*month_of(), *there]) == ("300", "700")
    back = move("2026-10-20", "100", SAVINGS, CHECKING)
    assert split([*month_of(), *there, *back]) == ("200", "800")
    # More came back than went, so all that was saved and more is in cash now.
    more = move("2026-10-22", "500", BROKER, CHECKING)
    assert split([*month_of(), *there, *back, *more]) == ("-300", "1300")


def test_more_can_be_moved_than_was_saved() -> None:
    there = move("2026-10-09", "1500", CHECKING, SAVINGS)
    assert split([*month_of(), *there]) == ("1500", "-500")


def test_a_move_belongs_to_the_day_it_left_or_reached_cash() -> None:
    rows = [
        *month_of(),
        *move("2026-10-31", "300", CHECKING, SAVINGS, "2026-11-02"),
        *move("2026-09-30", "70", CHECKING, SAVINGS, "2026-10-02"),
        *move("2026-10-30", "40", SAVINGS, CHECKING, "2026-11-01"),
        row("2026-09-01", "-1", account=CHECKING),
    ]
    assert split(rows) == ("300", "700")


@pytest.mark.parametrize(
    ("detail", "amount", "moved"),
    [
        ("TRANSFER_OUT_SAVINGS", "-200", "200"),
        ("TRANSFER_OUT_INVESTMENT_AND_RETIREMENT_FUNDS", "-200", "200"),
        ("TRANSFER_IN_SAVINGS", "200", "-200"),
        ("TRANSFER_IN_INVESTMENT_AND_RETIREMENT_FUNDS", "200", "-200"),
        ("TRANSFER_OUT_ACCOUNT_TRANSFER", "-200", "0"),
        (None, "-200", "0"),
    ],
)
def test_outside_accounts_count_only_if_the_bank_says_so(
    detail: str | None, amount: str, moved: str
) -> None:
    outside = replace(
        row("2026-10-09", amount, MOVED, "Outside", CHECKING), category_detail=detail
    )
    assert split([*month_of(), outside])[0] == moved


def test_a_transfer_is_counted_once_and_only_from_cash() -> None:
    code = "TRANSFER_OUT_SAVINGS"
    left, arrived = move("2026-10-09", "300", CHECKING, SAVINGS)
    left = replace(left, category_detail=code)
    assert split([*month_of(), left, arrived])[0] == "300"
    # From one savings account to another outside, nothing left cash.
    apart = replace(
        row("2026-10-09", "-300", MOVED, "Outside", SAVINGS), category_detail=code
    )
    assert split([*month_of(), apart])[0] == "0"
    # The bank was wrong, and it went to another account for cash.
    cash = Account(OWNER, UUID(int=105), AccountType.CASH, "USD", None)
    found = ahead(
        [*month_of(), left, replace(arrived, account_id=cash.id)],
        accounts=[*OWNED, cash],
    ).saved
    assert found is not None and found.moved == usd("0")


def test_what_the_owner_says_about_a_transfer_counts() -> None:
    code = "TRANSFER_OUT_SAVINGS"
    left, arrived = move("2026-10-09", "300", CHECKING, SAVINGS)
    left = replace(left, category_detail=code)
    # As spending, it lowers what was saved, and was not moved.
    spent = saved([*month_of(), replace(left, user_category=Category.OTHER)])
    assert (spent.amount, spent.moved) == (usd("700"), usd("0"))
    # An own category that counts as a transfer is still the bank's transfer.
    own = replace(left, user_category=MOVED, user_own_category=UUID(int=9))
    assert split([*month_of(), own])[0] == "300"
    for out in (
        [replace(left, left_out=True), arrived],
        [left, replace(arrived, left_out=True)],
        [replace(left, left_out=True)],
    ):
        assert split([*month_of(), *out])[0] == "0"
    # Two rows that the owner paired.
    pair = TransferPair(left.id, arrived.id)
    unnamed = [replace(r, provider_category=None) for r in (left, arrived)]
    found = ahead(
        [*month_of(), *unnamed], decisions=[TransferDecision(pair, True)]
    ).saved
    assert found is not None and found.moved == usd("300")


def test_pending_and_foreign_transfers_do_not_count() -> None:
    code = "TRANSFER_OUT_SAVINGS"
    waiting = row("2026-10-09", "-300", MOVED, "Outside", CHECKING, pending=True)
    euros = replace(
        waiting,
        id=UUID(int=9999),
        pending=False,
        amount=replace(usd("-5"), currency="EUR"),
    )
    rows = [replace(r, category_detail=code) for r in (waiting, euros)]
    assert split([*month_of(), *rows])[0] == "0"


def test_a_typed_in_account_goes_on_as_the_banks() -> None:
    typed = Account(
        OWNER, UUID(int=106), AccountType.SAVINGS, "USD", None, continued_by=SAVINGS
    )
    rows = [*month_of(), *move("2026-10-09", "300", CHECKING, typed.id)]
    found = ahead(rows, accounts=[*OWNED, typed]).saved
    assert found is not None and found.moved == usd("300")


def test_nothing_is_said_about_a_month_that_is_not_known() -> None:
    # The account was first used in the middle of October.
    late = [
        replace(r, posted_on=date(2026, 10, 14 + i)) for i, r in enumerate(month_of())
    ]
    assert ahead(late).saved is None
    # A card that is used now has no older rows, so October may lack some.
    assert ahead([*month_of(), row("2026-11-03", "-5")]).saved is None
    # October has no rows at all.
    assert ahead(month_of(month="2026-09")).saved is None


def test_a_month_can_lack_an_account() -> None:
    assert saved(month_of()).partial
    every = [
        row(f"{month}-05", "1", Category.INCOME, "Interest", account)
        for month in ("2026-10", "2026-11")
        for account in (CHECKING, CARD, SAVINGS, BROKER)
    ]
    assert not saved([*month_of(), *every]).partial


def test_another_owners_rows_are_refused() -> None:
    theirs = replace(row("2026-10-02", "-5"), owner_id=UUID(int=2))
    with pytest.raises(ValueError, match="owner's accounts"):
        ahead([*month_of(), theirs])
    account = Account(UUID(int=2), UUID(int=201), AccountType.CHECKING, "USD", None)
    with pytest.raises(ValueError, match="single owner"):
        ahead(month_of(), accounts=[*OWNED, account])


# --- what the estimate is made of


def history(found: LookingAhead) -> list[tuple[str, str, bool]]:
    assert found.expected is not None
    return [
        (f"{m.month:%Y-%m}", str(m.amount.amount), m.middle)
        for m in found.expected.months
    ]


def test_the_parts_are_the_sum_of_what_they_list() -> None:
    weekly = pays(
        "2026-11-03", "2026-11-10", "2026-11-17", amount="10", merchant="Pool"
    )
    rows = [*monthly(), *weekly, *shops("100", "110", "900", "130", "120", "140")]
    found = ahead(rows)
    assert found.expected is not None
    due = found.expected.due
    assert [f"{day} {payment.name}" for day, payment in due] == [
        "2026-12-01 Pool",
        "2026-12-08 Pool",
        "2026-12-10 Streamly",
        "2026-12-15 Pool",
        "2026-12-22 Pool",
        "2026-12-29 Pool",
    ]
    total = sum((payment.expected.amount for _, payment in due), usd("0").amount)
    assert total == found.expected.recurring.amount
    # Newest first, with the two in the middle of an even number.
    assert history(found) == [
        ("2026-10", "140", False),
        ("2026-09", "120", True),
        ("2026-08", "130", True),
        ("2026-07", "900", False),
        ("2026-06", "110", False),
        ("2026-05", "100", False),
    ]
    # A recurring payment is in no month of the rest.
    names = {r.merchant for m in found.expected.months for r in m.purchases}
    assert names == {None}


def test_one_month_is_the_middle_of_an_odd_number() -> None:
    found = ahead(shops("300", "100", "200"))
    assert [(month, middle) for month, _, middle in history(found)] == [
        ("2026-10", True),
        ("2026-09", False),
        ("2026-08", False),
    ]
    assert found.expected is not None and str(found.expected.other.amount) == "200.00"


def test_a_month_lists_its_categories_and_refunds() -> None:
    rows = [
        *shops("100", "100", "100"),
        row("2026-10-05", "-30", Category.DINING, None),
        row("2026-10-06", "150", Category.SHOPPING, None),
    ]
    found = ahead(rows)
    assert found.expected is not None
    october = found.expected.months[0]
    assert [(c, str(a.amount)) for c, a in october.categories] == [
        (Category.DINING, "30"),
        (Category.SHOPPING, "-50"),
    ]
    assert str(october.amount.amount) == "-20"
    assert sorted(str(r.amount.amount) for r in october.purchases) == [
        "-100",
        "-30",
        "150",
    ]
