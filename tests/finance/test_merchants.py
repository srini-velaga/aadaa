"""Who most of the spending in a period went to. See ADR 0041."""

from dataclasses import replace
from decimal import Decimal
from uuid import UUID

import pytest
from financial_core.breakdown import MAX_LISTED
from financial_core.breakdown import Interval as By
from financial_core.ledger import Category
from financial_core.merchants import MOST, top_merchants
from test_breakdown import CARD, CHECKING, report, row


def test_merchants_are_ranked_across_categories() -> None:
    rows = [
        row("2026-12-02", "-68.50", merchant="Maple Market #12"),
        row("2026-12-08", "-54.30", merchant="MAPLE MARKET #7"),
        row("2026-12-09", "-80", Category.DINING, "Maple Market #9"),
        row("2026-12-16", "-700", Category.TRANSPORT, "Park Auto", CHECKING),
        row("2026-11-16", "-9000", merchant="Last Month Shop"),
    ]
    auto, maple = top_merchants(report(rows)["2026-12"])
    assert (auto.name, str(auto.amount.amount), auto.count) == ("Park Auto", "700", 1)
    # One merchant, whatever the store, with the category of most of it first.
    assert str(maple.amount.amount) == "202.80"
    assert maple.categories == (Category.GROCERIES, Category.DINING)
    assert [t.posted_on.day for t in maple.transactions] == [9, 8, 2]
    # What is listed adds up to the amount.
    assert -sum(t.amount.amount for t in maple.transactions) == maple.amount.amount


def test_refunds_count_and_never_rank_alone() -> None:
    rows = [
        row("2026-12-02", "-60", merchant="Oak Fuel"),
        row("2026-12-03", "25", merchant="Oak Fuel"),
        row("2026-12-04", "40", merchant="Pine Shoes"),
        row("2026-12-05", "-15", merchant="Even Shop"),
        row("2026-12-06", "15", merchant="Even Shop"),
    ]
    [oak] = top_merchants(report(rows)["2026-12"])
    assert (oak.name, oak.amount.amount, oak.count) == ("Oak Fuel", Decimal(35), 2)


def test_what_names_nobody_is_not_a_merchant() -> None:
    rows = [
        row("2026-12-01", "-900", Category.CASH_AND_CHECKS, "Check 1204"),
        row("2026-12-01", "-800", Category.HOUSING, "CHECK 1205"),
        row("2026-12-01", "-700", merchant=None),
        row("2026-12-01", "-600", Category.CARD_PAYMENT, "Synth card", CHECKING),
        row("2026-12-01", "-500", Category.TRANSFER, "To savings", CHECKING),
        row("2026-12-01", "-4", merchant="Birch Café", pending=False),
        row("2026-12-01", "-400", merchant="Pending Shop", pending=True),
        row("2026-12-01", "-300", merchant="Left Out Shop", left_out=True),
    ]
    found = top_merchants(report(rows)["2026-12"])
    assert [merchant.name for merchant in found] == ["Birch Café"]


def test_there_are_at_most_five_and_ties_go_by_name() -> None:
    names = ["Fig", "Elm", "Date", "Cherry", "Beech", "Apple"]
    rows = [row("2026-12-01", "-10", merchant=name) for name in names]
    found = top_merchants(report(rows)["2026-12"])
    assert [m.name for m in found] == sorted(names)[:MOST]


def test_every_payment_counts_beyond_those_listed() -> None:
    rows = [row("2026-12-01", "-1") for _ in range(MAX_LISTED + 3)]
    rows.append(row("2026-10-01", "-1", account=CARD))
    [whole] = top_merchants(report(rows, By.QUARTER)["2026-Q4"])
    assert whole.count == MAX_LISTED + 4
    assert len(whole.transactions) == MAX_LISTED
    assert whole.amount.amount == MAX_LISTED + 4


def test_a_name_with_a_number_is_kept_beyond_those_listed() -> None:
    rows = [
        row("2026-12-01", "-1", merchant="TST* 85C Birch Bakery")
        for _ in range(MAX_LISTED + 1)
    ]
    [bakery] = top_merchants(report(rows)["2026-12"])
    assert bakery.name == "TST* 85C Birch Bakery"


@pytest.mark.parametrize(
    ("texts", "name"),
    [
        (
            ("POS PURCHASE 1204 MAPLE MARKET", "POS PURCHASE 1211 MAPLE MARKET"),
            "POS PURCHASE MAPLE MARKET",
        ),
        (
            (
                "PURCHASE AUTHORIZED ON 12/04 MAPLE",
                "PURCHASE AUTHORIZED ON 12/11 MAPLE",
            ),
            "PURCHASE AUTHORIZED ON MAPLE",
        ),
        (("POS XX1204 MAPLE MARKET", "POS XX9917 MAPLE MARKET"), "POS MAPLE MARKET"),
        (("7-11 #12 SEATTLE", "7-11 #14 SEATTLE"), "7-11 SEATTLE"),
        (("1234 SHELL OIL", "5678 SHELL OIL"), "SHELL OIL"),
        (("MOBIL #1234", "Mobil #5678"), "Mobil"),
        (("AMAZON MKTPL*2K4RT81", "AMAZON MKTPL*9B1ZZ77"), "AMAZON MKTPL"),
        (("ZELLE FROM ANNA22", "ZELLE FROM BEN77"), None),
        (("SQ *CAFE12 SEATTLE WA", "SQ *CAB345 SEATTLE WA"), None),
        (("CHECK 1204", "CHECK 1205"), None),
        (("POS 1204 85C BAKERY", "POS 1211 85C BAKERY"), "POS 85C BAKERY"),
        (("1234 MOTEL 6", "5678 MOTEL 6"), "MOTEL 6"),
        (
            ("Payment to Cedar Apartments", "Payment Cedar Apartments"),
            "Payment Cedar Apartments",
        ),
        (("Payment to 1204", "Payment 1205"), None),
        # "ABC1234" can be the name of a shop as well.
        (("ABC1234 SHELL", "XYZ5678 SHELL"), None),
    ],
)
def test_a_reference_before_the_name_hides_nobody(
    texts: tuple[str, ...], name: str | None
) -> None:
    rows = [row("2026-12-01", "-5", merchant=text) for text in texts]
    found = top_merchants(report(rows)["2026-12"])
    assert [merchant.name for merchant in found] == ([name] if name else [])


def test_an_own_category_is_kept() -> None:
    own = UUID(int=900)
    rows = [row("2026-12-01", "-5")]
    [found] = top_merchants(
        report(
            [replace(rows[0], user_category=Category.DINING, user_own_category=own)]
        )["2026-12"]
    )
    assert found.categories == (own,)
