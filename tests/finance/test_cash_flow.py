from collections.abc import Sequence
from datetime import date, timedelta
from decimal import Decimal
from itertools import permutations
from uuid import UUID

import pytest
from financial_core.accounts import Account, AccountType, Money
from financial_core.cash_flow import (
    MATCH_WINDOW,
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
