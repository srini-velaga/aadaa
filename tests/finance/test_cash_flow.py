import time
from collections.abc import Sequence
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from itertools import combinations, permutations, product
from uuid import UUID

import pytest
from financial_core.accounts import Account, AccountType, Money
from financial_core.cash_flow import (
    MATCH_WINDOW,
    MAX_PARTNERS,
    MAX_REVIEW,
    CashFlow,
    TransferDecision,
    TransferPair,
    cash_flow,
    match_transfers,
)
from financial_core.ledger import Category, Transaction

OWNER = UUID(int=1)
CHECKING = Account(OWNER, UUID(int=101), AccountType.CHECKING, "USD", None)
SAVINGS = Account(OWNER, UUID(int=102), AccountType.SAVINGS, "USD", None)
CARD = Account(OWNER, UUID(int=103), AccountType.CREDIT_CARD, "USD", None)
ACCOUNTS = (CHECKING, SAVINGS, CARD)
DAY = date(2026, 3, 10)

SHOPPING = Category.SHOPPING
INCOME = Category.INCOME
TRANSFER = Category.TRANSFER
CARD_PAYMENT = Category.CARD_PAYMENT


def row(
    i: int,
    account: Account,
    amount: str,
    category: Category | None = None,
    *,
    day: int = 0,
    override: Category | None = None,
    pending: bool = False,
    currency: str = "USD",
    left_out: bool = False,
    rule: Category | None = None,
    label: Category | None = None,
) -> Transaction:
    return Transaction(
        owner_id=OWNER,
        id=UUID(int=i),
        account_id=account.id,
        amount=Money(Decimal(amount), currency),
        posted_on=DAY + timedelta(days=day),
        pending=pending,
        merchant="Synthetic merchant",
        provider_category=category,
        user_category=override,
        rule_category=rule,
        automatic_category=label,
        left_out=left_out,
    )


def pair(outflow: int, inflow: int) -> TransferPair:
    return TransferPair(UUID(int=outflow), UUID(int=inflow))


def ids(*values: int) -> tuple[UUID, ...]:
    return tuple(UUID(int=i) for i in values)


def flow(
    rows: Sequence[Transaction], decisions: Sequence[TransferDecision] = ()
) -> CashFlow:
    return cash_flow(OWNER, ACCOUNTS, rows, decisions)


def assert_totals(result: CashFlow, income: str, spending: str) -> None:
    assert result.income == Money(Decimal(income), "USD")
    assert result.spending == Money(Decimal(spending), "USD")


def test_card_payment_is_not_spending_and_refund_reduces_it() -> None:
    rows = [
        row(1, CARD, "-75", SHOPPING),
        row(2, CHECKING, "-75", CARD_PAYMENT, day=2),
        row(3, CARD, "75", CARD_PAYMENT, day=3),
    ]
    result = flow(rows)
    assert_totals(result, "0", "75")
    assert result.transfers.matched == (pair(2, 3),)
    assert result.one_sided == ()

    assert_totals(flow([*rows, row(4, CARD, "20", SHOPPING, day=5)]), "0", "55")


def test_refund_equal_to_the_payment_does_not_confuse_the_match() -> None:
    result = flow(
        [
            row(1, CARD, "-75", SHOPPING),
            row(2, CHECKING, "-75", CARD_PAYMENT),
            row(3, CARD, "75", CARD_PAYMENT),
            row(4, CARD, "75", SHOPPING),
        ]
    )
    assert_totals(result, "0", "0")
    assert result.transfers.matched == (pair(2, 3),)
    assert result.transfers.review == ()


def test_owned_transfer_adds_nothing() -> None:
    result = flow(
        [
            row(1, CHECKING, "2000", INCOME),
            row(2, CHECKING, "-500", TRANSFER),
            row(3, SAVINGS, "500.00", TRANSFER, day=1),
        ]
    )
    assert_totals(result, "2000", "0")
    assert result.transfers.matched == (pair(2, 3),)


def test_income_reversal_reduces_income() -> None:
    result = flow(
        [row(1, CHECKING, "2000", INCOME), row(2, CHECKING, "-150", INCOME, day=1)]
    )
    assert_totals(result, "1850", "0")


def test_amount_alone_never_matches() -> None:
    result = flow([row(1, CARD, "-75", SHOPPING), row(2, CHECKING, "75", INCOME)])
    assert_totals(result, "75", "75")
    assert result.transfers.matched == ()
    assert result.transfers.review == ()


@pytest.mark.parametrize(
    "inflow",
    [
        row(2, CHECKING, "500", TRANSFER),  # same account
        row(2, SAVINGS, "500.01", TRANSFER),  # other amount
        row(2, SAVINGS, "500", TRANSFER, day=7),  # outside the window
        row(2, SAVINGS, "500", TRANSFER, day=-4),
        row(2, SAVINGS, "500", TRANSFER, pending=True),
        row(2, SAVINGS, "500", TRANSFER, currency="EUR"),
        row(2, SAVINGS, "500", TRANSFER, override=INCOME),  # owner ruled it out
    ],
)
def test_no_candidate(inflow: Transaction) -> None:
    result = flow([row(1, CHECKING, "-500", TRANSFER), inflow])
    assert result.transfers.matched == ()
    assert result.transfers.review == ()
    assert UUID(int=1) in result.one_sided


@pytest.mark.parametrize("day", [-3, 6])
def test_window_is_inclusive(day: int) -> None:
    rows = [
        row(1, CHECKING, "-500", TRANSFER),
        row(2, SAVINGS, "500", TRANSFER, day=day),
    ]
    assert flow(rows).transfers.matched == (pair(1, 2),)


def test_ambiguous_pairs_wait_for_review_in_any_input_order() -> None:
    rows = [
        row(1, CHECKING, "-500", TRANSFER),
        row(2, SAVINGS, "500", TRANSFER),
        row(3, SAVINGS, "500", TRANSFER, day=1),
    ]
    for ordering in permutations(rows):
        result = flow(ordering)
        assert_totals(result, "0", "0")
        assert result.transfers.matched == ()
        assert result.transfers.review == (pair(1, 2), pair(1, 3))
        assert result.one_sided == ids(1, 2, 3)


def test_missing_categories_go_to_review_and_stay_out_of_totals() -> None:
    result = flow([row(1, CHECKING, "-500"), row(2, SAVINGS, "500")])
    assert_totals(result, "0", "0")
    assert result.transfers.review == (pair(1, 2),)
    assert result.unclassified == ids(1, 2)


@pytest.mark.parametrize(
    "rows",
    [
        [
            row(1, CHECKING, "-500", TRANSFER),
            row(2, SAVINGS, "500", TRANSFER),
            row(3, SAVINGS, "500", TRANSFER, day=20),
        ],
        [
            row(1, CHECKING, "-500", TRANSFER),
            row(2, SAVINGS, "500", INCOME),
            row(3, SAVINGS, "500", INCOME),
            row(4, CARD, "500", TRANSFER),
        ],
    ],
)
def test_competing_acceptances_never_match_automatically(
    rows: list[Transaction],
) -> None:
    decisions = [TransferDecision(pair(1, i), accepted=True) for i in (2, 3)]
    result = flow(rows, decisions)
    assert result.transfers.matched == ()
    assert result.transfers.unapplied == tuple(decisions)
    assert {pair(1, 2), pair(1, 3)} <= set(result.transfers.review)


@pytest.mark.parametrize("lag", [0, 1, 2, 3])
def test_weekly_transfers_match_their_own_week(lag: int) -> None:
    rows = []
    for week in range(4):
        rows += [
            row(10 + week, CHECKING, "-50", TRANSFER, day=7 * week),
            row(20 + week, SAVINGS, "50", TRANSFER, day=7 * week + lag),
        ]
    matched = flow(rows).transfers.matched
    assert matched == tuple(pair(10 + week, 20 + week) for week in range(4))


def test_uncategorized_outflow_stays_in_review_beside_ambiguous_partners() -> None:
    rows = [
        row(1, CHECKING, "-500", TRANSFER),
        row(2, SAVINGS, "500", TRANSFER),
        row(3, SAVINGS, "500", TRANSFER),
        row(4, CHECKING, "-500"),
    ]
    result = flow(rows)
    assert_totals(result, "0", "0")
    assert result.unclassified == ids(4)
    assert set(result.transfers.review) == {
        pair(1, 2),
        pair(1, 3),
        pair(4, 2),
        pair(4, 3),
    }

    # Once the only partner is matched elsewhere, the row is ordinary spending.
    result = flow([rows[0], rows[1], rows[3]])
    assert_totals(result, "0", "500")
    assert result.transfers.review == ()


def test_a_rule_for_a_merchant_leaves_every_pair_as_it_was() -> None:
    for inflow in (None, INCOME, TRANSFER, SHOPPING):
        rows = [row(1, CHECKING, "-50"), row(2, SAVINGS, "50", inflow)]
        before = flow(rows)
        rows[0] = row(1, CHECKING, "-50", rule=Category.HOUSING)
        after = flow(rows)
        assert after.transfers == before.transfers
        # The money out has a category now, so it counts until the owner answers.
        assert after.spending.amount - before.spending.amount == (
            0 if inflow == SHOPPING else 50
        )
        accepted = [TransferDecision(pair(1, 2), accepted=True)]
        assert_totals(flow(rows, accepted), "0", "0")


def test_contradicting_provider_category_goes_to_review() -> None:
    result = flow([row(1, CHECKING, "-500", TRANSFER), row(2, SAVINGS, "500", INCOME)])
    assert_totals(result, "500", "0")
    assert result.transfers.review == (pair(1, 2),)


def test_uncategorized_outflow_opposite_income_goes_to_review() -> None:
    result = flow([row(1, CHECKING, "-500"), row(2, SAVINGS, "500", INCOME, day=1)])
    assert_totals(result, "500", "0")
    assert result.transfers.review == (pair(1, 2),)
    assert result.unclassified == ids(1)


def test_card_payment_must_land_on_a_card_to_match() -> None:
    result = flow(
        [row(1, CHECKING, "-500", CARD_PAYMENT), row(2, SAVINGS, "500", TRANSFER)]
    )
    assert result.transfers.matched == ()
    assert result.transfers.review == (pair(1, 2),)


def test_uncategorized_rows() -> None:
    result = flow([row(1, CHECKING, "-12.50"), row(2, CHECKING, "30")])
    assert_totals(result, "0", "12.50")
    assert result.unclassified == ids(2)


def test_reversing_a_match_sticks_and_can_be_undone() -> None:
    rows = [
        row(1, CHECKING, "-500", TRANSFER),
        row(2, SAVINGS, "500", TRANSFER),
    ]
    reversed_ = TransferDecision(pair(1, 2), accepted=False)
    result = flow(rows, [reversed_])
    assert result.transfers.matched == ()
    assert result.transfers.review == ()
    assert result.one_sided == ids(1, 2)

    # Recategorizing the separated rows puts them back into the totals.
    recategorized = [
        row(1, CHECKING, "-500", TRANSFER, override=SHOPPING),
        row(2, SAVINGS, "500", TRANSFER, override=INCOME),
    ]
    assert_totals(flow(recategorized, [reversed_]), "500", "500")

    assert flow(rows).transfers.matched == (pair(1, 2),)


def test_decisions_resolve_ambiguity() -> None:
    rows = [
        row(1, CHECKING, "-500", TRANSFER),
        row(2, SAVINGS, "500", TRANSFER),
        row(3, SAVINGS, "500", TRANSFER, day=1),
    ]
    for decision in (
        TransferDecision(pair(1, 3), accepted=True),
        TransferDecision(pair(1, 2), accepted=False),
    ):
        result = flow(rows, [decision])
        assert result.transfers.matched == (pair(1, 3),)
        assert result.transfers.review == ()
        assert result.one_sided == ids(2)


def test_owner_can_accept_a_pair_the_rules_would_not_suggest() -> None:
    rows = [
        row(1, CHECKING, "-500", SHOPPING),
        row(2, SAVINGS, "500", INCOME, day=20),
    ]
    assert_totals(flow(rows), "500", "500")
    result = flow(rows, [TransferDecision(pair(1, 2), accepted=True)])
    assert_totals(result, "0", "0")
    assert result.transfers.matched == (pair(1, 2),)


def test_decision_survives_edits_that_keep_the_rows_opposite() -> None:
    rows = [row(1, CHECKING, "-20", SHOPPING), row(2, SAVINGS, "20", INCOME, day=60)]
    result = flow(rows, [TransferDecision(pair(1, 2), accepted=True)])
    assert result.transfers.matched == (pair(1, 2),)
    assert result.transfers.unapplied == ()


@pytest.mark.parametrize(
    "inflow",
    [
        None,
        row(2, SAVINGS, "499", TRANSFER),
        row(2, SAVINGS, "500", TRANSFER, pending=True),
        row(2, SAVINGS, "500", TRANSFER, currency="EUR"),
        row(2, CHECKING, "500", TRANSFER),
    ],
)
@pytest.mark.parametrize("accepted", [True, False])
def test_outdated_decision_is_reported_not_applied(
    inflow: Transaction | None, accepted: bool
) -> None:
    rows = [row(1, CHECKING, "-500", TRANSFER), *([inflow] if inflow else [])]
    decision = TransferDecision(pair(1, 2), accepted)
    result = flow(rows, [decision])
    assert result.transfers.matched == ()
    assert result.transfers.unapplied == (decision,)


def test_contradictory_answers_for_one_pair_are_rejected() -> None:
    with pytest.raises(ValueError):
        flow([], [TransferDecision(pair(1, 2), answer) for answer in (True, False)])


def test_competing_acceptances_are_reported_once_a_late_row_posts() -> None:
    decisions = [TransferDecision(pair(1, i), accepted=True) for i in (2, 3)]

    def rows(pending: bool) -> list[Transaction]:
        return [
            row(1, CHECKING, "-500", TRANSFER),
            row(2, SAVINGS, "500", TRANSFER, pending=pending),
            row(3, SAVINGS, "500", TRANSFER),
        ]

    before = flow(rows(pending=True), decisions)
    assert before.transfers.matched == (pair(1, 3),)
    assert before.transfers.unapplied == (decisions[0],)

    after = flow(rows(pending=False), decisions)
    assert_totals(after, "0", "0")
    assert after.transfers.matched == ()
    assert after.transfers.review == (pair(1, 2), pair(1, 3))
    assert after.transfers.unapplied == tuple(decisions)


def test_pending_and_other_currencies_are_reported() -> None:
    result = flow(
        [
            row(1, CARD, "-10", SHOPPING),
            row(2, CARD, "-99", SHOPPING, pending=True),
            row(3, CARD, "-40", SHOPPING, currency="EUR"),
            row(4, CHECKING, "-60", TRANSFER, currency="EUR"),
            row(5, SAVINGS, "60", TRANSFER, currency="EUR"),
        ]
    )
    assert_totals(result, "0", "10")
    assert result.pending == ids(2)
    assert result.unsupported == ids(3, 4, 5)


@pytest.mark.parametrize("account, amount", [(CHECKING, "-300"), (CARD, "300")])
def test_one_sided_card_payment(account: Account, amount: str) -> None:
    result = flow([row(1, account, amount, CARD_PAYMENT)])
    assert_totals(result, "0", "0")
    assert result.one_sided == ids(1)


def test_owner_can_count_a_payment_to_an_untracked_card() -> None:
    result = flow([row(1, CHECKING, "-300", CARD_PAYMENT, override=Category.OTHER)])
    assert_totals(result, "0", "300")
    assert result.one_sided == ()


def test_period_keeps_transfers_that_cross_its_edge() -> None:
    rows = [
        row(1, CHECKING, "-500", TRANSFER, day=-1),
        row(2, SAVINGS, "500", TRANSFER),
        row(3, CARD, "-10", SHOPPING),
        row(4, CARD, "-20", SHOPPING, day=30),
        row(5, CARD, "-40", SHOPPING, pending=True, day=30),
        row(6, CHECKING, "-7", TRANSFER, day=40),
        row(7, SAVINGS, "7", TRANSFER, day=40),
    ]
    result = cash_flow(OWNER, ACCOUNTS, rows, start=DAY, end=DAY + timedelta(days=30))
    assert_totals(result, "0", "10")
    assert result.transfers.matched == (pair(1, 2),)
    assert result.one_sided == ()
    assert result.pending == ()
    with pytest.raises(ValueError):
        cash_flow(OWNER, ACCOUNTS, rows, start=DAY, end=DAY)


def test_documented_margin_gives_the_same_answer_as_the_whole_ledger() -> None:
    chain = [
        row(1, SAVINGS, "500"),
        row(2, CHECKING, "-500", TRANSFER, day=-6),
        row(3, SAVINGS, "500", TRANSFER, day=-9),
        row(4, CHECKING, "-500", TRANSFER, day=-15),
        row(5, SAVINGS, "500", TRANSFER, day=-19),
    ]
    loaded = [r for r in chain if r.posted_on >= DAY - 3 * MATCH_WINDOW]
    assert len(loaded) == 4
    whole = cash_flow(OWNER, ACCOUNTS, chain, start=DAY)
    assert whole.unclassified == ids(1)
    assert cash_flow(OWNER, ACCOUNTS, loaded, start=DAY) == whole


def test_exact_totals() -> None:
    big = "10000000000000000000000000000.10"
    rows = [row(1, CARD, f"-{big}", SHOPPING), row(2, CARD, "-0.20", SHOPPING)]
    assert_totals(flow(rows), "0", "10000000000000000000000000000.30")


def test_owner_isolation_and_distinct_rows() -> None:
    rows = [row(1, CHECKING, "-5", SHOPPING)]
    other = UUID(int=2)
    foreign = Account(other, UUID(int=104), AccountType.SAVINGS, "USD", None)
    for owner, accounts, transactions in (
        (other, ACCOUNTS, rows),
        (OWNER, (*ACCOUNTS, foreign), rows),
        (OWNER, (SAVINGS,), rows),  # account not supplied
        (OWNER, (*ACCOUNTS, CHECKING), rows),
        (OWNER, ACCOUNTS, rows * 2),
        (other, (foreign,), rows),
    ):
        with pytest.raises(ValueError):
            match_transfers(owner, accounts, transactions)


def test_rows_the_owner_left_out_count_in_no_total() -> None:
    result = flow(
        [
            row(1, CHECKING, "2000", INCOME),
            row(2, CHECKING, "500", INCOME, left_out=True),
            row(3, CARD, "-75", SHOPPING),
            row(4, CARD, "-40", Category.DINING, left_out=True),
            row(5, CARD, "20", SHOPPING, left_out=True),
            row(6, CARD, "-9", None, left_out=True),
        ]
    )
    assert_totals(result, "2000", "75")
    assert result.categories == ((SHOPPING, Money(Decimal(75), "USD")),)
    assert result.left_out == ids(2, 4, 5, 6)


def test_a_left_out_row_has_no_other_reason() -> None:
    """Otherwise the same row would be counted twice in what the totals miss."""
    result = flow(
        [
            row(1, CHECKING, "-1", SHOPPING, pending=True, left_out=True),
            row(2, CHECKING, "-2", SHOPPING, currency="EUR", left_out=True),
            row(3, CHECKING, "-3", TRANSFER, left_out=True),
            row(4, CHECKING, "4", None, left_out=True),
        ]
    )
    assert result.left_out == ids(1, 2, 3, 4)
    assert not (result.pending or result.unsupported)
    assert not (result.one_sided or result.unclassified)


@pytest.mark.parametrize("left_out", [1, 2])
def test_leaving_out_one_side_keeps_the_other_uncounted(left_out: int) -> None:
    """Without its partner, an accepted row would start to count as income."""
    rows = [
        row(1, CHECKING, "-60", Category.OTHER, left_out=left_out == 1),
        row(2, SAVINGS, "60", INCOME, left_out=left_out == 2),
    ]
    result = flow(rows, [TransferDecision(pair(1, 2), True)])
    assert_totals(result, "0", "0")
    assert result.transfers.matched == (pair(1, 2),)
    assert not result.transfers.unapplied
    assert result.left_out == ids(left_out)


@pytest.mark.parametrize("category", [None, TRANSFER])
def test_a_row_with_too_many_partners_waits_without_a_list(
    category: Category | None,
) -> None:
    inflow = row(1, SAVINGS, "5", category)
    outflows = [row(i, CHECKING, "-5", category) for i in range(2, 3 + MAX_PARTNERS)]

    few = cash_flow(OWNER, ACCOUNTS, [inflow, *outflows[1:]])
    assert len(few.transfers.review) == MAX_PARTNERS
    assert not few.transfers.unlisted

    many = cash_flow(OWNER, ACCOUNTS, [inflow, *outflows])
    assert not many.transfers.matched and not many.transfers.review
    # The other side of each pair waits as well, although it has a single partner.
    assert set(many.transfers.unlisted) == {inflow.id, *(o.id for o in outflows)}
    # None of them is taken for spending or income, just as with a list.
    assert many.spending == many.income == Money(Decimal(0), "USD")
    waiting = many.unclassified if category is None else many.one_sided
    assert set(waiting) == set(many.transfers.unlisted)


def test_an_unlisted_row_can_still_be_settled() -> None:
    rows = [row(1, SAVINGS, "5")]
    rows += [row(i, CHECKING, "-5") for i in range(2, 3 + MAX_PARTNERS)]
    accepted = TransferDecision(pair(2, 1), True)
    flow = cash_flow(OWNER, ACCOUNTS, rows, [accepted])
    assert flow.transfers.matched == (pair(2, 1),)
    assert not flow.transfers.unlisted
    assert flow.spending == Money(Decimal(5 * MAX_PARTNERS), "USD")


def test_a_clear_match_does_not_depend_on_weaker_partners() -> None:
    rows = [row(1, CHECKING, "-5", TRANSFER), row(2, SAVINGS, "5", TRANSFER)]
    rows += [row(i, CARD, "5", SHOPPING) for i in range(3, 4 + MAX_PARTNERS)]
    flow = cash_flow(OWNER, ACCOUNTS, rows)
    assert flow.transfers.matched == (pair(1, 2),)
    assert not flow.transfers.review and not flow.transfers.unlisted


def test_unlisted_rows_belong_to_their_period() -> None:
    rows = [row(1, SAVINGS, "5", day=1)]
    rows += [row(i, CHECKING, "-5") for i in range(2, 3 + MAX_PARTNERS)]
    flow = cash_flow(OWNER, ACCOUNTS, rows, start=DAY + timedelta(days=1))
    assert flow.transfers.unlisted == (UUID(int=1),)


def test_conflicting_answers_are_not_also_unlisted() -> None:
    rows = [row(1, SAVINGS, "5")]
    rows += [row(i, CHECKING, "-5") for i in range(2, 4 + MAX_PARTNERS)]
    both = [TransferDecision(pair(i, 1), True) for i in (2, 3)]
    transfers = flow(rows, both).transfers
    assert transfers.review == (pair(2, 1), pair(3, 1))
    assert transfers.unapplied == tuple(both)
    assert not {*ids(1, 2, 3)} & {*transfers.unlisted}
    assert len(transfers.unlisted) == MAX_PARTNERS


@pytest.mark.parametrize("day", [date.min, date.max])
def test_the_first_and_last_possible_days_can_match(day: date) -> None:
    rows = [
        replace(row(i, account, amount, TRANSFER), posted_on=day)
        for i, account, amount in ((1, CHECKING, "-5"), (2, SAVINGS, "5"))
    ]
    assert flow(rows).transfers.matched == (pair(1, 2),)


def test_the_newest_pairs_are_listed() -> None:
    # Each week has pairs of its own.
    rows = []
    for week in range(MAX_REVIEW // 4 + 1):
        i, day = 4 * week, 10 * week
        rows += [row(i + n, CHECKING, "-5", day=day) for n in (1, 2)]
        rows += [row(i + n, SAVINGS, "5", day=day) for n in (3, 4)]
    found = match_transfers(OWNER, ACCOUNTS, rows)
    assert len(found.review) == MAX_REVIEW
    assert set(found.unlisted) == {UUID(int=n) for n in (1, 2, 3, 4)}


@pytest.mark.parametrize("category", [None, TRANSFER, INCOME])
def test_many_equal_rows_take_little_time(category: Category | None) -> None:
    rows = [
        row(i, SAVINGS if i % 2 else CHECKING, "5" if i % 2 else "-5", category)
        for i in range(1, 10_001)
    ]
    started = time.process_time()
    flow = cash_flow(OWNER, ACCOUNTS, rows)
    # Every combination would be 25 million pairs, which takes minutes.
    assert time.process_time() - started < 10
    assert not flow.transfers.matched and not flow.transfers.review


def test_a_rule_that_marks_both_sides_matches_them() -> None:
    rows = [
        row(1, CARD, "-75", SHOPPING),
        row(2, CHECKING, "-75", rule=CARD_PAYMENT),
        row(3, CARD, "75", rule=CARD_PAYMENT, day=1),
    ]
    result = flow(rows)
    assert_totals(result, "0", "75")
    assert result.transfers.matched == (pair(2, 3),)
    assert result.transfers.review == ()
    # A payment that reaches no card is not one.
    result = flow([rows[1], row(3, SAVINGS, "75", CARD_PAYMENT)])
    assert result.transfers.review == (pair(2, 3),)
    assert_totals(result, "0", "0")


def test_own_categories_split_spending_and_count_like_the_built_in_ones() -> None:
    pets, trips = UUID(int=901), UUID(int=902)
    rows = [
        row(1, CHECKING, "-5", rule=Category.OTHER),
        replace(row(2, CHECKING, "-7", rule=Category.OTHER), rule_own_category=pets),
        replace(
            row(3, CARD, "2", override=Category.OTHER, rule=INCOME),
            user_own_category=pets,
        ),
        replace(row(4, CHECKING, "-9", override=TRANSFER), user_own_category=trips),
    ]
    result = flow(rows)
    assert_totals(result, "0", "10")
    # Equal amounts have a fixed order, too.
    assert [(name, amount.amount) for name, amount in result.categories] == [
        (pets, Decimal(5)),
        (Category.OTHER, Decimal(5)),
    ]
    assert (result.not_counted, result.one_sided) == (ids(4), ())


def test_money_moved_by_a_rule_waits_with_the_side_that_still_counts() -> None:
    """Else the same dollar is income when it is earned and again when it is moved."""
    before = [
        row(1, CHECKING, "2000", INCOME),
        row(2, CHECKING, "-500", SHOPPING, day=1),
        row(3, SAVINGS, "500", INCOME, day=1),
    ]
    assert flow(before).transfers.review == ()
    result = flow([before[0], replace(before[1], rule_category=TRANSFER), before[2]])
    assert result.transfers.review == (pair(2, 3),)
    result = flow(
        [before[0], replace(before[1], rule_category=TRANSFER), before[2]],
        [TransferDecision(pair(2, 3), True)],
    )
    assert_totals(result, "2000", "0")


def test_a_rule_never_undoes_a_match_of_the_bank() -> None:
    bank = [row(1, CHECKING, "-500", TRANSFER), row(2, SAVINGS, "500", TRANSFER)]
    for rival in (
        row(3, SAVINGS, "500", rule=TRANSFER),
        row(3, CARD, "-500", rule=TRANSFER),
    ):
        result = flow([*bank, rival])
        assert result.transfers.matched == (pair(1, 2),)
        assert result.one_sided == ids(3)


def test_a_match_by_a_rule_never_makes_another_row_count() -> None:
    """The one without a category may be the other side, so nothing is matched."""
    rows = [
        row(1, CHECKING, "-75"),
        row(2, CARD, "75"),
        row(3, SAVINGS, "-75", TRANSFER),
    ]
    before = flow(rows)
    assert before.unclassified == ids(1, 2)
    result = flow([rows[0], replace(rows[1], rule_category=CARD_PAYMENT), rows[2]])
    assert_totals(result, "0", "0")
    assert result.transfers.matched == ()
    assert result.transfers.review == (pair(1, 2), pair(3, 2))
    assert result.unclassified == ids(1)


def test_a_rule_to_transfer_never_makes_any_other_row_count() -> None:
    """Every small ledger, with and without the rule."""
    choices = (None, TRANSFER, CARD_PAYMENT, SHOPPING, INCOME)
    places = ((CHECKING, "-5"), (SAVINGS, "-5"), (CARD, "5"), (SAVINGS, "5"))

    def counted(result: CashFlow, rows: Sequence[Transaction]) -> set[UUID]:
        matched = {
            i for p in result.transfers.matched for i in (p.outflow_id, p.inflow_id)
        }
        return {
            r.id
            for r in rows
            if r.id not in {*matched, *result.one_sided, *result.unclassified}
        }

    for categories in product(choices, repeat=len(places)):
        rows = [
            row(i, account, amount, category)
            for i, ((account, amount), category) in enumerate(
                zip(places, categories, strict=True), 1
            )
        ]
        before = counted(flow(rows), rows)
        free = [i for i, c in enumerate(categories) if c in (None, SHOPPING)]
        for size in range(1, len(free) + 1):
            for chosen in combinations(free, size):
                for to in (TRANSFER, CARD_PAYMENT):
                    ruled = [
                        replace(r, rule_category=to) if i in chosen else r
                        for i, r in enumerate(rows)
                    ]
                    after = counted(flow(ruled), ruled)
                    assert after <= before - {rows[i].id for i in chosen}


def test_a_rule_to_income_counts_money_in_and_leaves_spending() -> None:
    result = flow([row(1, CARD, "-40", SHOPPING), row(2, CARD, "25", rule=INCOME)])
    assert_totals(result, "25", "40")


LABELS = (None, INCOME, Category.SENT_TO_PEOPLE, Category.RECEIVED_FROM_PEOPLE)


def test_money_sent_to_people_is_spending_as_it_was_without_a_label() -> None:
    sent = Category.SENT_TO_PEOPLE
    flow = cash_flow(OWNER, ACCOUNTS, [row(1, CHECKING, "-40", label=sent)])
    assert flow.spending.amount == Decimal(40)
    assert flow.categories == ((sent, Money(Decimal(40), "USD")),)


def test_money_received_from_people_is_kept_apart() -> None:
    received = Category.RECEIVED_FROM_PEOPLE
    rows = [
        row(1, CHECKING, "1000", INCOME),
        row(2, CHECKING, "40", label=received),
        row(3, CHECKING, "30", override=received),
        row(4, CHECKING, "20", rule=received),
    ]
    flow = cash_flow(OWNER, ACCOUNTS, rows)
    assert (flow.income.amount, flow.spending.amount) == (Decimal(1000), Decimal(0))
    assert flow.not_counted == ids(2, 3, 4)
    # It has a name, so nobody has to look at it.
    assert flow.unclassified == ()


def test_a_label_can_make_a_cash_redemption_income() -> None:
    flow = cash_flow(OWNER, ACCOUNTS, [row(1, CARD, "25", label=INCOME)])
    assert (flow.income.amount, flow.spending.amount) == (Decimal(25), Decimal(0))


def test_a_label_never_answers_for_a_possible_transfer() -> None:
    rows = [
        row(1, CHECKING, "-40", label=Category.SENT_TO_PEOPLE),
        row(2, SAVINGS, "40", label=Category.RECEIVED_FROM_PEOPLE),
        row(3, CHECKING, "-25", label=Category.SENT_TO_PEOPLE),
        row(4, SAVINGS, "25", label=INCOME),
    ]
    flow = cash_flow(OWNER, ACCOUNTS, rows)
    assert flow.transfers.review == (pair(1, 2), pair(3, 4))
    # Both could be moves of one's own, so nothing counts before the answer.
    assert flow.unclassified == ids(1, 2, 3, 4)
    assert flow.income == flow.spending == Money(Decimal(0), "USD")
    no = [TransferDecision(pair(1, 2), False), TransferDecision(pair(3, 4), False)]
    flow = cash_flow(OWNER, ACCOUNTS, rows, no)
    assert (flow.income.amount, flow.spending.amount) == (Decimal(25), Decimal(65))
    assert flow.not_counted == ids(2)


def test_labels_never_change_a_match_or_what_is_spent() -> None:
    """Through every mix of labels and categories in a small ledger."""
    known = (None, TRANSFER, SHOPPING, INCOME)
    for categories in product(known, repeat=3):
        plain = [
            row(1, CHECKING, "-40", categories[0]),
            row(2, SAVINGS, "40", categories[1]),
            row(3, CARD, "40", categories[2], day=2),
        ]
        before = cash_flow(OWNER, ACCOUNTS, plain)
        for labels in product(LABELS[1:], repeat=3):
            # Only what has no category gets a label, and only money out is sent.
            labelled = [
                replace(
                    each,
                    automatic_category=None
                    if each.provider_category
                    else Category.SENT_TO_PEOPLE
                    if each.amount.amount < 0
                    else INCOME
                    if label == INCOME
                    else Category.RECEIVED_FROM_PEOPLE,
                )
                for each, label in zip(plain, labels, strict=True)
            ]
            after = cash_flow(OWNER, ACCOUNTS, labelled)
            assert after.transfers == before.transfers
            assert after.spending == before.spending
            assert after.one_sided == before.one_sided
            assert {*after.unclassified, *after.not_counted} <= {*before.unclassified}
