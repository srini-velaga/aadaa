"""A short review of each finished month. See ADR 0052."""

from collections.abc import Iterable, Mapping
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from fractions import Fraction
from uuid import UUID

import pytest
from financial_core.accounts import Account, AccountType, Money
from financial_core.breakdown import Interval, breakdown
from financial_core.card_rewards import CardRate, DatedRate
from financial_core.estimated_rewards import HeldCard, card_rewards, rewards_by_month
from financial_core.ledger import Category, Transaction, Unsaved
from financial_core.looking_ahead import looking_ahead
from financial_core.overview import DatedBalance
from financial_core.recap import MonthRecap, month_recaps
from test_breakdown import ACCOUNTS, CARD, CHECKING, OWNER, SAVINGS, row, usd

NOW = date(2027, 1, 9)
NOW_AT = datetime(2027, 1, 9, tzinfo=UTC)
HEARD = {CHECKING: NOW, CARD: NOW}
PAY, RENT = Category.INCOME, Category.HOUSING
RATE = CardRate(
    label=None,
    rate=Decimal(1),
    limit_amount=None,
    limit_currency=None,
    limit_period=None,
)
ONE_PERCENT = HeldCard(CARD, (DatedRate(RATE, None, None),), ())


def month(name: str, income: str = "8000", spending: str = "6160") -> list[Transaction]:
    """Paid on the first, with the rent and one purchase on the card."""
    return [
        row(f"{name}-01", income, PAY, "Employer", CHECKING),
        row(f"{name}-02", "-1500", RENT, "Landlord", CHECKING),
        row(f"{name}-03", str(1500 - Decimal(spending))),
    ]


YEAR = [*month("2026-10"), *month("2026-11", "7700", "6280"), *month("2026-12")]


def recaps(
    rows: Iterable[Transaction],
    today: date = NOW,
    *,
    balances: Iterable[DatedBalance] = (),
    unsaved: Iterable[Unsaved] = (),
    heard: Mapping[UUID, date] = HEARD,
    accounts: Iterable[Account] = ACCOUNTS,
    cards: Iterable[HeldCard] = (),
) -> list[MonthRecap]:
    return month_recaps(
        OWNER, accounts, rows, (), balances, today, unsaved, heard=heard, cards=cards
    )


def balance(day: str, amount: str | None, account: UUID = CHECKING) -> DatedBalance:
    known = None if amount is None else Decimal(amount)
    return DatedBalance(account, date.fromisoformat(day), known)


def test_december_in_review() -> None:
    balances = [balance("2026-11-30", "5000"), balance("2026-12-31", "6920")]
    december, november, october = recaps(YEAR, balances=balances)
    assert december.month == date(2026, 12, 1)
    assert (december.income, december.spending) == (usd("8000"), usd("6160"))
    assert (december.kept, december.share) == (usd("1840"), Fraction(23, 100))
    # Net worth is not what was kept.
    assert december.net_worth is not None
    assert december.net_worth.change == usd("1920")
    assert (december.net_worth.since, december.net_worth.day) == (
        date(2026, 11, 30),
        date(2026, 12, 31),
    )
    # $300 more income and $120 less spending are $420 more kept.
    assert december.change is not None and november.change is not None
    assert december.change.income == usd("300")
    assert december.change.spending == usd("-120")
    assert december.change.kept == usd("420")
    assert november.change.kept == usd("-420")
    assert october.change is None and october.net_worth is None


def test_it_agrees_with_the_breakdown_and_with_what_was_saved() -> None:
    rows = [*YEAR, row("2026-12-20", "40.10"), row("2026-12-21", "-3.35")]
    found = recaps(rows)[0]
    period = breakdown(OWNER, ACCOUNTS, rows, (), Interval.MONTH, NOW)[-1]
    assert (found.income, found.spending) == (period.income, period.spending)
    saved = looking_ahead(OWNER, ACCOUNTS, rows, (), NOW).saved
    assert saved is not None
    assert (found.kept, found.share) == (saved.amount, saved.share)


def test_the_month_is_over_with_its_last_day() -> None:
    on = {CHECKING: date(2026, 12, 31), CARD: date(2026, 12, 31)}
    assert recaps(YEAR, date(2026, 12, 31), heard=on)[0].month == date(2026, 11, 1)
    on = {CHECKING: date(2027, 1, 1), CARD: date(2027, 1, 1)}
    assert recaps(YEAR, date(2027, 1, 1), heard=on)[0].month == date(2026, 12, 1)


@pytest.mark.parametrize(
    ("income", "spending", "kept", "share"),
    [
        ("0", "1500", "-1500", None),
        # Pay that was taken back.
        ("-200", "1500", "-1700", None),
        ("1000", "1500", "-500", None),
        ("1500", "1500", "0", Fraction(0)),
    ],
)
def test_a_percentage_needs_income_and_something_kept(
    income: str, spending: str, kept: str, share: Fraction | None
) -> None:
    found = recaps([*month("2026-11"), *month("2026-12", income, spending)])[0]
    assert (found.kept, found.share) == (usd(kept), share)


def test_a_month_that_a_bank_has_not_finished_is_not_judged() -> None:
    late = HEARD | {CARD: date(2026, 12, 20)}
    december, november, _ = recaps(YEAR, heard=late, cards=[ONE_PERCENT])
    assert december.missing == (CARD,)
    assert (december.kept, december.share, december.change) == (None, None, None)
    assert december.rewards is None
    # What is known is still there, and the month before is not touched.
    assert december.income == usd("8000")
    assert (november.missing, november.kept) == ((), usd("1420"))


def test_a_card_that_went_quiet_leaves_every_month_since_unknown() -> None:
    rows = [r for r in YEAR if r.account_id == CHECKING or r.posted_on.month == 10]
    quiet = HEARD | {CARD: date(2026, 10, 20)}
    assert [r.missing for r in recaps(rows, heard=quiet)] == [(CARD,)] * 3
    # The bank answers, so the card wasn't used.
    assert [r.missing for r in recaps(rows)] == [()] * 3


def test_a_card_that_went_quiet_long_ago_still_counts() -> None:
    names = [f"2025-{m:02}" for m in range(3, 13)]
    names += [f"2026-{m:02}" for m in range(1, 13)]
    rows = [r for name in names for r in month(name) if r.account_id == CHECKING]
    rows.append(row("2025-04-03", "-20"))
    quiet = HEARD | {CARD: date(2025, 4, 20)}
    assert {r.missing for r in recaps(rows, heard=quiet)} == {(CARD,)}
    # Savings only ever had transfers, so nothing is missing without its news.
    moved = [row("2025-04-03", "20", Category.TRANSFER, account=SAVINGS)]
    quiet = HEARD | {SAVINGS: date(2025, 4, 20)}
    assert {r.missing for r in recaps([*rows, *moved], heard=quiet)} == {()}


def test_a_card_without_any_transaction() -> None:
    """Its bank stopped before it sent any, or has none to tell about."""
    rows = [r for r in YEAR if r.account_id == CHECKING]
    stopped = HEARD | {CARD: date(2026, 11, 20)}
    assert [r.missing for r in recaps(rows, heard=stopped)] == [(CARD,), (CARD,), ()]
    assert [r.missing for r in recaps(rows)] == [()] * 3
    # A payment that arrived shows nothing of what was bought either.
    arrived = row("2026-10-03", "20", Category.CARD_PAYMENT)
    found = recaps([*rows, arrived], heard=stopped)
    assert [r.missing for r in found] == [(CARD,), (CARD,), ()]


def test_transfers_with_one_side_are_told_apart() -> None:
    sent = row("2026-12-20", "-900", Category.TRANSFER, account=CHECKING)
    found = recaps([*YEAR, sent])
    assert [r.one_sided for r in found] == [(sent.id,), (), ()]
    assert (found[0].kept, found[0].share) == (usd("1840"), Fraction(23, 100))


def test_a_payment_from_before_the_history_of_its_card() -> None:
    """The bank sends less of the card, so what the payment was for is missing."""
    rows = [r for r in YEAR if r.account_id == CHECKING or r.posted_on.month == 12]
    october, december = (
        replace(
            row(f"2026-{n}-20", "-900", Category.CARD_PAYMENT, account=CHECKING),
            card="synthetic card",
        )
        for n in (10, 12)
    )
    arrived = row("2026-12-21", "900", Category.CARD_PAYMENT)
    found = recaps([*rows, october, december, arrived])
    assert [r.missing for r in found] == [(), (CARD,), (CARD,)]
    assert (found[0].kept, found[2].kept) == (usd("1840"), None)
    # Nothing shows a payment in October then. November is next to its first month.
    found = recaps([*rows, december, arrived])
    assert [r.missing for r in found] == [(), (CARD,), ()]


def test_a_payment_is_mostly_for_the_month_before() -> None:
    rows = [r for n in range(8, 13) for r in month(f"2026-{n:02}")]
    rows = [r for r in rows if r.account_id == CHECKING or r.posted_on.month == 12]
    paid = Category.CARD_PAYMENT
    october, december = (
        replace(row(day, "-900", paid, account=CHECKING), card="synthetic card")
        for day in ("2026-10-05", "2026-12-20")
    )
    found = recaps([*rows, october, december, row("2026-12-21", "900", paid)])
    assert [r.missing for r in found] == [(), (CARD,), (CARD,), (CARD,), ()]


def test_two_cards_can_share_the_name_in_their_payments() -> None:
    """The first one has its history here, so the payment without one is the other's."""
    second = Account(OWNER, UUID(int=9), AccountType.CREDIT_CARD, "USD", None)
    bought = [
        replace(row(f"2026-12-{day}", amount), account_id=second.id)
        for day, amount in (("01", "-5"), ("21", "700"))
    ]
    paid = Category.CARD_PAYMENT
    payments = [
        replace(row(day, amount, paid, account=CHECKING), card="synthetic card")
        for day, amount in (
            ("2026-10-09", "-300"),
            ("2026-10-20", "-900"),
            ("2026-12-20", "-700"),
        )
    ]
    bought[1] = replace(bought[1], rule_category=paid)
    found = recaps(
        [*YEAR, *payments, *bought, row("2026-10-10", "300", paid)],
        accounts=[*ACCOUNTS, second],
        heard=HEARD | {second.id: NOW},
    )
    assert found[2].missing == (second.id,)


def test_a_hole_between_the_file_and_the_bank() -> None:
    new = Account(OWNER, UUID(int=9), AccountType.CREDIT_CARD, "USD", None)
    accounts = [new] + [
        replace(a, archived_at=NOW_AT, continued_by=new.id) if a.id == CARD else a
        for a in ACCOUNTS
    ]
    rows = [r for n in range(8, 13) for r in month(f"2026-{n:02}")]
    rows = [r for r in rows if r.account_id == CHECKING or r.posted_on.month != 10]
    rows = [
        replace(r, account_id=new.id)
        if r.account_id == CARD and r.posted_on.month > 10
        else r
        for r in rows
    ]
    heard = {CHECKING: NOW, new.id: NOW}
    found = recaps(rows, accounts=accounts, heard=heard)
    assert [r.missing for r in found] == [(), (), (new.id,), (new.id,), ()]
    # The file reached the end of September.
    found = recaps([*rows, row("2026-09-28", "-5")], accounts=accounts, heard=heard)
    assert [r.missing for r in found] == [(), (), (new.id,), (), ()]
    # The bank has sent nothing yet.
    typed = [r for r in rows if r.account_id != new.id]
    found = recaps(typed, accounts=accounts, heard=heard)
    assert [r.missing for r in found] == [(new.id,)] * 4 + [()]
    # Until the new account is closed.
    accounts[0] = replace(new, archived_at=datetime(2026, 11, 9, tzinfo=UTC))
    found = recaps(typed, accounts=accounts, heard=heard)
    assert [r.missing for r in found] == [(), *[(new.id,)] * 3, ()]
    accounts[0] = new
    # The bank goes on where the file ended, in the middle of a month.
    whole = [
        row("2026-10-14", "-5"),
        replace(row("2026-10-16", "-5"), account_id=new.id),
    ]
    found = recaps([*rows, *whole], accounts=accounts, heard=heard)
    assert [r.missing for r in found] == [()] * 5


def test_a_hole_in_savings_with_only_transfers_hides_nothing() -> None:
    new = Account(OWNER, UUID(int=9), AccountType.SAVINGS, "USD", None)
    accounts = [new] + [
        replace(a, archived_at=NOW_AT, continued_by=new.id) if a.id == SAVINGS else a
        for a in ACCOUNTS
    ]
    moved = row("2026-10-03", "20", Category.TRANSFER, account=SAVINGS)
    after = replace(moved, id=UUID(int=9999), posted_on=NOW, account_id=new.id)
    found = recaps(
        [*YEAR, moved, after], accounts=accounts, heard=HEARD | {new.id: NOW}
    )
    assert [r.missing for r in found] == [()] * 3


def test_another_currency_hides_the_percentage_and_the_comparisons() -> None:
    rent = replace(row("2026-11-05", "-2000", RENT), amount=Money(Decimal(-9), "EUR"))
    december, november, _ = recaps([*YEAR, rent])
    assert (november.other_currencies, november.share) == (True, None)
    assert (november.kept, november.change) == (usd("1420"), None)
    assert (december.other_currencies, december.share) == (False, Fraction(23, 100))
    assert december.change is None


def test_an_uploaded_account_has_to_reach_the_last_week() -> None:
    bank = {CARD: NOW}
    assert recaps(YEAR, heard=bank)[0].missing == (CHECKING,)
    rows = [*YEAR, row("2026-12-25", "-1", account=CHECKING)]
    assert recaps(rows, heard=bank)[0].missing == ()
    closed = [
        replace(a, archived_at=datetime(2026, 12, 9, tzinfo=UTC))
        if a.id == CHECKING
        else a
        for a in ACCOUNTS
    ]
    assert recaps(YEAR, heard=bank, accounts=closed)[0].missing == ()


def test_a_file_is_waited_for_while_the_usual_pace_has_it() -> None:
    """A month without its upload is not a month without its spending."""
    rows = [r for n in range(3, 13) for r in month(f"2026-{n:02}")]
    rows += [row(day, "-90", account=SAVINGS) for day in ("2026-03-02", "2026-05-04")]
    found = {r.month.month: r.missing for r in recaps(rows)}
    assert [n for n in found if found[n]] == [11, 10, 9, 8, 7, 6, 5]


def test_a_forgotten_file_between_two_others() -> None:
    rows = [r for r in YEAR if r.account_id == CHECKING or r.posted_on.month != 11]
    rows.append(row("2026-12-28", "-5"))
    found = recaps(rows, heard={CHECKING: NOW})
    assert [r.missing for r in found] == [(), (CARD,), ()]
    # It is there after all.
    rows.append(row("2026-11-20", "-5"))
    found = recaps(rows, heard={CHECKING: NOW})
    assert [r.missing for r in found] == [()] * 3


def test_closing_an_account_from_a_file_does_not_complete_it() -> None:
    rows = [r for r in YEAR if r.account_id == CHECKING or r.posted_on.month == 10]
    closed = [
        replace(a, archived_at=datetime(2026, 12, 29, tzinfo=UTC))
        if a.id == CARD
        else a
        for a in ACCOUNTS
    ]
    found = recaps(rows, heard={CHECKING: NOW}, accounts=closed)
    assert [r.missing for r in found] == [(CARD,)] * 3
    # A month that its file had finished stays known.
    rows.append(row("2026-10-28", "-5"))
    found = recaps(rows, heard={CHECKING: NOW}, accounts=closed)
    assert [r.missing for r in found] == [(CARD,), (CARD,), ()]


def test_a_forgotten_file_before_the_bank() -> None:
    new = Account(OWNER, UUID(int=9), AccountType.CREDIT_CARD, "USD", None)
    accounts = [new] + [
        replace(a, archived_at=NOW_AT, continued_by=new.id) if a.id == CARD else a
        for a in ACCOUNTS
    ]
    rows = [r for n in range(8, 13) for r in month(f"2026-{n:02}")]
    rows = [r for r in rows if r.account_id == CHECKING or r.posted_on.month != 9]
    rows.append(row("2026-10-30", "-5"))
    rows = [
        replace(r, account_id=new.id)
        if r.account_id == CARD and r.posted_on.month > 10
        else r
        for r in rows
    ]
    found = recaps(rows, accounts=accounts, heard={CHECKING: NOW, new.id: NOW})
    assert [r.missing for r in found] == [(), (), (), (new.id,), ()]


def test_a_file_that_outlived_its_bank() -> None:
    new = Account(OWNER, UUID(int=9), AccountType.CREDIT_CARD, "USD", None)
    accounts = [new] + [
        replace(a, archived_at=NOW_AT, continued_by=new.id) if a.id == CARD else a
        for a in ACCOUNTS
    ]
    rows = [r for n in range(10, 13) for r in month(f"2026-{n}")]
    rows.append(row("2026-12-28", "-5"))
    heard = {CHECKING: NOW, new.id: date(2026, 11, 15)}
    found = recaps(rows, accounts=accounts, heard=heard)
    assert [r.missing for r in found] == [(), (), ()]


def test_closing_a_quiet_card_does_not_complete_the_months_before() -> None:
    rows = [r for r in YEAR if r.account_id == CHECKING or r.posted_on.month == 10]
    closed = [
        replace(a, archived_at=datetime(2026, 12, 9, tzinfo=UTC)) if a.id == CARD else a
        for a in ACCOUNTS
    ]
    quiet = HEARD | {CARD: date(2026, 10, 20)}
    found = recaps(rows, heard=quiet, accounts=closed)
    assert [r.missing for r in found] == [(CARD,)] * 3
    # The bank answered until shortly before.
    late = HEARD | {CARD: date(2026, 12, 7)}
    found = recaps(rows, heard=late, accounts=closed)
    assert [r.missing for r in found] == [()] * 3
    # Also when a month ended in between.
    late = HEARD | {CARD: date(2026, 11, 30)}
    soon = [
        replace(a, archived_at=datetime(2026, 12, 2, tzinfo=UTC)) if a.id == CARD else a
        for a in ACCOUNTS
    ]
    found = recaps(rows, heard=late, accounts=soon)
    assert [r.missing for r in found] == [()] * 3
    # The months after the one in which it was closed are known.
    closed = [
        replace(a, archived_at=datetime(2026, 11, 9, tzinfo=UTC)) if a.id == CARD else a
        for a in ACCOUNTS
    ]
    found = recaps(rows, heard=quiet, accounts=closed)
    assert [r.missing for r in found] == [(), (CARD,), (CARD,)]


def test_a_card_that_its_bank_stopped_listing_is_waited_for_a_while() -> None:
    """It can't be closed here while the bank is connected."""
    rows = [r for n in range(1, 13) for r in month(f"2026-{n:02}")]
    rows = [r for r in rows if r.account_id == CHECKING or r.posted_on.month < 4]
    found = month_recaps(
        OWNER,
        ACCOUNTS,
        rows,
        (),
        (),
        NOW,
        heard=HEARD | {CARD: date(2026, 3, 20)},
        unlisted={CARD},
    )
    unknown = [r.month.month for r in found if r.missing]
    assert unknown == [9, 8, 7, 6, 5, 4, 3]


def test_an_open_question_hides_the_percentage() -> None:
    pending = replace(row("2026-12-30", "-4"), pending=True)
    unsorted = row("2026-12-30", "4", None)
    for extra in (pending, unsorted):
        found = recaps([*YEAR, extra])
        assert [r.undecided for r in found] == [True, False, False]
        assert (found[0].kept, found[0].share) == (usd("1840"), None)
        # What is known can still be compared, and the page says that it can change.
        assert found[0].change is not None


def test_a_payment_to_a_card_that_is_not_linked_hides_the_percentage() -> None:
    payment = replace(
        row("2026-12-20", "-900", Category.CARD_PAYMENT, account=CHECKING),
        card="store card",
    )
    december, november, _ = recaps([*YEAR, payment])
    assert (december.undecided, december.kept) == (True, usd("1840"))
    assert (december.share, november.undecided) == (None, False)
    # The owner said that it stands for what was bought.
    counted = recaps([*YEAR, replace(payment, card_counts=True)])[0]
    assert (counted.undecided, counted.kept) == (False, usd("940"))


def test_an_account_that_may_be_a_copy_hides_every_percentage() -> None:
    found = month_recaps(OWNER, ACCOUNTS, YEAR, (), (), NOW, heard=HEARD, copies=True)
    assert {(r.undecided, r.share) for r in found} == {(True, None)}


def test_a_typed_in_card_that_goes_on_as_the_banks_earns_nothing_itself() -> None:
    new = Account(OWNER, UUID(int=9), AccountType.CREDIT_CARD, "USD", None)
    accounts = [new] + [
        replace(a, archived_at=NOW_AT, continued_by=new.id) if a.id == CARD else a
        for a in ACCOUNTS
    ]
    months = [date(2026, 12, 1)]
    cards = [ONE_PERCENT]
    assert rewards_by_month(OWNER, accounts, YEAR, (), cards, months) == {}


def test_an_account_that_began_in_the_month_hides_what_was_kept() -> None:
    new = row("2027-01-02", "-5", account=SAVINGS)
    december, november, _ = recaps([*YEAR, new], heard=HEARD | {SAVINGS: NOW})
    # Its December may have been like its January.
    assert (december.missing, november.missing) == ((SAVINGS,), ())
    assert december.change is None


def test_an_unsaved_transaction_hides_the_percentage_and_the_comparisons() -> None:
    gap = Unsaved(frozenset({(CARD, date(2026, 11, 14))}))
    december, november, _ = recaps(YEAR, unsaved=[gap])
    assert (november.unsaved, november.share, november.change) == (True, None, None)
    assert november.kept == usd("1420")
    assert (december.unsaved, december.share) == (False, Fraction(23, 100))
    assert december.change is None


def test_net_worth_needs_the_same_accounts_on_both_days() -> None:
    both = [balance("2026-11-30", "10"), balance("2026-12-30", "30")]
    found = recaps(YEAR, balances=both)[0].net_worth
    assert found is not None
    assert (found.change, found.oldest_balance) == (usd("20"), date(2026, 12, 30))
    # An old balance on the first day counts too, and an up-to-date one is not old.
    late = [balance("2026-06-03", "10"), balance("2026-12-31", "30")]
    found = recaps(YEAR, balances=late)[0].net_worth
    assert found is not None and found.oldest_balance == date(2026, 6, 3)
    fresh = [balance("2026-11-30", "10"), balance("2026-12-31", "30")]
    found = recaps(YEAR, balances=fresh)[0].net_worth
    assert found is not None and found.oldest_balance is None
    # An account that starts in between would look like money earned.
    new = balance("2026-12-15", "900", SAVINGS)
    assert recaps(YEAR, balances=[*both, new])[0].net_worth is None
    # Without a balance on either day it is left out, and the change says so.
    assert [
        m.net_worth.partial for m in recaps(YEAR, balances=both) if m.net_worth
    ] == [True]
    gone = balance("2026-12-31", None)
    assert recaps(YEAR, balances=[*both, gone])[0].net_worth is None


def test_months_without_transactions_are_left_out_and_not_compared() -> None:
    rows = [*month("2026-10"), *month("2026-12")]
    found = recaps(rows)
    assert [r.month.month for r in found] == [12, 10]
    assert found[0].change is None
    assert recaps([]) == []
    # The first month is not over yet.
    assert recaps(month("2027-01")) == []


def test_only_the_last_twelve_months_are_listed() -> None:
    names = [f"2025-{m:02}" for m in range(9, 13)]
    names += [f"2026-{m:02}" for m in range(1, 13)]
    found = recaps([r for name in names for r in month(name)])
    assert [f"{r.month:%Y-%m}" for r in found] == names[:3:-1]
    # What the oldest would be compared with is not in the list.
    assert found[-1].change is None and found[-2].change is not None


def test_a_late_correction_changes_the_month_it_belongs_to() -> None:
    found = recaps([*YEAR, row("2026-12-28", "160")])[0]
    assert (found.spending, found.kept) == (usd("6000"), usd("2000"))


def test_the_rewards_of_the_months_add_up_to_the_year() -> None:
    rows = [
        row("2026-01-01", "-0.49"),
        row("2026-02-05", "-100.49"),
        # Most of an earlier purchase comes back.
        row("2026-03-05", "90"),
        row("2026-04-05", "-33.33"),
    ]
    months = [date(2026, m, 1) for m in range(1, 13)]
    args = OWNER, ACCOUNTS, rows, (), [ONE_PERCENT]
    earned = rewards_by_month(*args, months)
    assert earned[date(2026, 3, 1)] == usd("-0.90")
    (whole,) = card_rewards(*args, date(2026, 12, 31))
    assert sum(earned.values(), usd("0")) == whole.earned
    # A card without transactions by then tells nothing.
    assert rewards_by_month(*args, [date(2025, 12, 1)]) == {}
    assert recaps(YEAR, cards=[ONE_PERCENT])[0].rewards == usd("46.60")
    assert recaps(YEAR)[0].rewards is None
