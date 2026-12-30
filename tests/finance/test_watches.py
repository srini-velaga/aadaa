"""What an owner watches. See ADR 0059."""

from dataclasses import replace
from datetime import date
from decimal import Decimal
from uuid import UUID

from financial_core.ledger import Category
from financial_core.watches import Watch, watched
from test_breakdown import CHECKING, report, row, usd

DINING, GROCERIES = Category.DINING, Category.GROCERIES


def watch(*merchants: str, categories: tuple[Category, ...] = ()) -> Watch:
    return Watch(UUID(int=1), "Food", Decimal(400), merchants, categories)


def test_a_transaction_counts_once_and_a_refund_lowers_it() -> None:
    month = report(
        [
            row("2026-01-02", "-30", DINING, "Corner Cafe #12"),
            row("2026-02-02", "-40", DINING, "CORNER CAFE #99"),
            row("2026-02-03", "-8", GROCERIES, "Corner Cafe"),
            row("2026-02-04", "10", DINING, "Corner Cafe"),
            row("2026-02-05", "-5", DINING, "Night Noodles"),
            row("2026-02-06", "-100", GROCERIES, "Green Grocer"),
            row("2026-02-07", "-9", DINING, "Corner Cafe", pending=True),
            row("2026-02-08", "-9", DINING, "Corner Cafe", left_out=True),
        ]
    )["2026-02"]
    # Every store of one merchant, whatever the category.
    share = watched(month, watch("corner cafe #7"))
    assert share and (share.amount, share.before) == (usd("38"), usd("30"))
    both = watched(month, watch("Corner Cafe", categories=(DINING,)))
    assert both and both.amount == usd("43")
    everything = watched(month, watch(categories=(DINING, GROCERIES)))
    assert everything and everything.amount == month.spending == usd("143")


def test_a_merchant_is_not_the_card_of_the_same_name() -> None:
    paid = row(
        "2026-02-03", "-900", Category.CARD_PAYMENT, "Synth Card payment", CHECKING
    )
    month = report(
        [
            row("2026-02-02", "-20", Category.FEES, "Synth Card"),
            replace(paid, card="synth card", card_counts=True),
        ]
    )["2026-02"]
    assert month.spending == usd("920")
    fees = watched(month, watch("Synth Card"))
    assert fees and fees.amount == usd("20")
    cards = watched(month, watch(categories=(Category.UNLINKED_CARDS,)))
    assert cards and cards.amount == usd("900")


def test_unknown_is_not_zero() -> None:
    months = report(
        [row("2026-01-20", "-30", DINING), row("2026-03-02", "-40", DINING)]
    )
    cafe = watch("Nothing like it")
    # Nothing was posted in February, so nothing is known.
    assert watched(months["2026-02"], cafe) is None
    march = watched(months["2026-03"], cafe)
    assert march and march.amount == usd("0")
    assert march.before is None and march.change is None
    # After its last category was removed.
    assert watched(months["2026-03"], watch()) is None


def test_a_month_that_has_not_ended_is_compared_with_the_same_days() -> None:
    rows = [
        row("2026-01-02", "-30", DINING),
        row("2026-01-25", "-70", DINING),
        row("2026-02-02", "-40", DINING),
    ]
    month = report(rows, today=date(2026, 2, 10))["2026-02"]
    share = watched(month, watch(categories=(DINING,)))
    assert share and share.change == usd("10")
    assert month.compared_until == date(2026, 1, 11)
