"""What made a finished month different from the one before. See ADR 0053."""

from collections.abc import Iterable
from dataclasses import replace
from datetime import date
from decimal import Decimal
from uuid import UUID

import pytest
from financial_core.breakdown import Interval, breakdown, vendors
from financial_core.ledger import Category, Transaction
from financial_core.recap import month_recaps
from financial_core.what_changed import Headline, WhatChanged
from test_breakdown import ACCOUNTS, CARD, CHECKING, OWNER, SAVINGS, row, usd

NOW = date(2027, 1, 9)
PAY, RENT, DINING = Category.INCOME, Category.HOUSING, Category.DINING
CAFE = "Corner Cafe"


def month(name: str, *rows: tuple[str, str, Category | None]) -> list[Transaction]:
    """Paid and the rent on the first. The rest is on the card, each from a name."""
    found = [
        row(f"{name}-01", "7700", PAY, "Employer", CHECKING),
        row(f"{name}-02", "-1500", RENT, "Landlord", CHECKING),
    ]
    for merchant, amount, category in rows:
        found.append(row(f"{name}-10", amount, category, merchant))
    return found


NOVEMBER = [
    # The card is older than the months that are compared.
    row("2026-09-01", "-1"),
    *month("2026-11", (CAFE, "-100", DINING), ("Noodles", "-60", DINING)),
]


def changed(rows: Iterable[Transaction]) -> WhatChanged | None:
    heard = {CHECKING: NOW, CARD: NOW}
    newest = month_recaps(OWNER, ACCOUNTS, rows, (), (), NOW, heard=heard)[0]
    assert newest.month == date(2026, 12, 1)
    return newest.change.parts if newest.change else None


def said(*rows: Transaction) -> list[tuple[str, str]]:
    found = changed(rows)
    assert found is not None
    return [_words(headline) for headline in found.headlines]


def _words(headline: Headline) -> tuple[str, str]:
    name = headline.category if headline.part == "spending" else headline.part
    return str(name), str(headline.change.amount)


def test_more_income_and_less_spending_explain_what_was_kept() -> None:
    found = changed(
        [
            *NOVEMBER,
            row("2026-11-20", "-265", Category.TRAVEL, "Airline"),
            *month("2026-12", (CAFE, "-212", DINING), ("Noodles", "-93", DINING)),
            row("2026-12-03", "300", PAY, "Employer", CHECKING),
        ]
    )
    assert found is not None
    kept, income, travel = found.headlines
    # $300 more income and $120 less spending.
    assert (kept.part, kept.change, kept.party) == ("kept", usd("420"), None)
    assert (income.part, income.change) == ("income", usd("300"))
    assert (travel.category, travel.change) == (Category.TRAVEL, usd("-265"))
    # Dining rose too, but only three are said. The details have it.
    dining = next(c for c in found.categories if c.category == DINING)
    assert dining.share.change == usd("145") and dining.party is not None
    assert (dining.party.name, dining.party.change) == (CAFE, usd("112"))
    assert dining.party.rest == usd("33")
    rows = [c.share.change for c in found.categories]
    assert sum((r for r in rows if r), usd("0")) == usd("-120")
    assert [(name, s.change) for name, s in found.sources] == [("Employer", usd("300"))]


def test_one_change_is_not_told_twice() -> None:
    december = month("2026-12", (CAFE, "-212", DINING), ("Noodles", "-93", DINING))
    # What was kept fell by the same $145.
    assert said(*NOVEMBER, *december) == [("dining", "145")]
    # A few dollars elsewhere don't make it another story.
    other = row("2026-12-11", "-49.99", Category.HEALTH, "Pharmacy")
    assert said(*NOVEMBER, *december, other) == [("dining", "145")]
    other = row("2026-12-11", "-50", Category.HEALTH, "Pharmacy")
    assert said(*NOVEMBER, *december, other) == [
        ("kept", "-195"),
        ("dining", "145"),
        ("health", "50"),
    ]


def test_many_small_changes_are_still_told_as_one() -> None:
    small = [
        row("2026-12-11", "-30", category, "Someone")
        for category in (Category.HEALTH, Category.TRAVEL, Category.SHOPPING)
    ]
    december = month("2026-12", (CAFE, "-100", DINING), ("Noodles", "-60", DINING))
    assert said(*NOVEMBER, *december, *small) == [("kept", "-90")]
    assert said(*NOVEMBER, *december) == []
    # Gone from one place and back in another, with nothing kept.
    raised = [
        row("2026-12-11", "-80", Category.HEALTH, "Pharmacy"),
        row("2026-12-11", "80", PAY, "Employer", CHECKING),
    ]
    assert said(*NOVEMBER, *december, *raised) == [("income", "80"), ("health", "80")]


def test_two_small_changes_do_not_hide_what_was_kept() -> None:
    small = [
        row("2026-12-11", "-40", category, "Someone")
        for category in (Category.HEALTH, Category.TRAVEL)
    ]
    december = month("2026-12", (CAFE, "-100", DINING), ("Noodles", "-60", DINING))
    assert said(*NOVEMBER, *december, *small) == [("kept", "-80")]


def test_checks_name_nobody() -> None:
    checks = Category.CASH_AND_CHECKS
    found = changed(
        [
            *NOVEMBER,
            row("2026-11-12", "-100", checks, "CHECK 1020"),
            *month("2026-12", (CAFE, "-100", DINING), ("Noodles", "-60", DINING)),
            row("2026-12-12", "-300", checks, "CHECK 1021"),
            row("2026-12-13", "-300", checks, "CHECK 1022"),
        ]
    )
    assert found is not None
    (headline,) = found.headlines
    assert (headline.change, headline.party) == (usd("500"), None)


@pytest.mark.parametrize(
    ("text", "named"),
    [
        *(
            (text, False)
            for text in (
                "CHECK 1021",
                "CHECK#1021",
                "Check Paid No. 1022",
                "CHECK PAID DEC 05",
                "CHECK/CASH",
                "CHK 1021",
                "1021",
                "ATM Withdrawal",
                "CASH-WITHDRAWAL",
                "Counter Credit",
                "DIRECT DEP",
                "REMOTE ONLINE DEPOSIT #1",
                "eDeposit in Branch",
                "DEPOSIT MADE IN A BRANCH/STORE",
                "ONLINE DEPOSIT REF #IB0K2XY7",
                "ACH DEBIT WEB ID: 9B12345678",
                "DEBIT CARD PURCHASE XXXXX1234",
                "ONLINE BILL PAY",
                "E-CHECK 1022",
                "ELECTRONIC PAYMENT",
                "EFT DEBIT",
                "WIRE TRANSFER 48213377",
                "PAYPAL INST XFER",
                "MONEY ORDER",
            )
        ),
        *(
            (text, True)
            for text in (
                "BILL.COM",
                "The Check Shop",
                "The Company Store",
                "MOBIL #1234",
                "7-11",
                "Bill's",
                "May\u2019s",
                "CHECKCARD 1205 Corner Books",
            )
        ),
    ],
)
def test_a_text_that_only_says_how_it_was_paid_names_nobody(
    text: str, named: bool
) -> None:
    found = changed(
        [
            *NOVEMBER,
            *month("2026-12", (CAFE, "-100", DINING), ("Noodles", "-60", DINING)),
            row("2026-12-12", "-300", Category.SHOPPING, text),
            row("2026-12-13", "-300", Category.SHOPPING, text),
        ]
    )
    assert found is not None
    (headline,) = found.headlines
    assert headline.change == usd("600")
    assert (headline.party.name if headline.party else None) == (
        text if named else None
    )


@pytest.mark.parametrize(
    ("texts", "name"),
    [
        (("PAYPAL *STEAM4029", "PAYPAL *EBAY9912"), None),
        (("ZELLE FROM ANNA22", "ZELLE FROM BEN77"), None),
        (("AMAZON MKTPL*2K4RT81", "AMAZON MKTPL*9B1ZZ77"), "AMAZON MKTPL"),
        (("AMAZON.COM*2K4 SEATTLE WA", "AMAZON.COM*2B9 SEATTLE WA"), "AMAZON.COM"),
        (("PAYPAL *STEAM4029 CA", "PAYPAL *EBAY9912 CA"), None),
        (("SQ *CAFE12 SEATTLE WA", "SQ *CAB345 SEATTLE WA"), None),
        (("ANNA22 SEATTLE", "BEN77 SEATTLE"), None),
        (("MOBIL #1234", "Mobil #5678"), "Mobil"),
        (("NOODLE BAR", "NOODLE BAR 12"), "NOODLE BAR"),
        (("TRADER JOES #55", "TRADER JOE'S #123"), "TRADER JOE'S"),
        (("AT&T", "ATT"), "ATT"),
        (("1234 SHELL OIL", "5678 SHELL OIL"), "SHELL OIL"),
        (("CASH APP*ANNA22", "CASH APP*BEN77"), None),
    ],
)
def test_only_what_the_texts_have_in_common_is_named(
    texts: tuple[str, str], name: str | None
) -> None:
    found = changed(
        [
            *NOVEMBER,
            *month("2026-12", (CAFE, "-100", DINING), ("Noodles", "-60", DINING)),
            row("2026-12-12", "-200", Category.SHOPPING, texts[0]),
            row("2026-12-13", "-300", Category.SHOPPING, texts[1]),
        ]
    )
    assert found is not None
    (headline,) = found.headlines
    assert (headline.party.name if headline.party else None) == name


@pytest.mark.parametrize(
    ("texts", "name"),
    [
        (("ZELLE FROM ANNA22", "ZELLE FROM BEN77"), "ZELLE"),
        (("ZELLE FROM 5551234", "ZELLE FROM 5559876"), "ZELLE"),
        (("ANNA22 ZELLE", "BEN77 ZELLE"), "zelle"),
        (("CHECK 1020", "CHECK 1020"), "CHECK 1020"),
    ],
)
def test_several_payers_are_not_listed_as_one_of_them(
    texts: tuple[str, str], name: str
) -> None:
    december = month("2026-12", (CAFE, "-100", DINING), ("Noodles", "-60", DINING))
    found = changed(
        [
            *NOVEMBER,
            *december,
            row("2026-12-12", "200", PAY, texts[0], CHECKING),
            row("2026-12-13", "300", PAY, texts[1], CHECKING),
        ]
    )
    assert found is not None
    assert [(name, share.amount) for name, share in found.sources] == [
        ("Employer", usd("7700")),
        (name, usd("500")),
    ]


def test_a_change_that_is_not_said_does_not_hide_what_was_kept() -> None:
    changes = {
        Category.DINING: ("-160", "-360"),
        Category.TRAVEL: ("-105", "0"),
        Category.GROCERIES: ("-100", "0"),
        Category.SHOPPING: ("0", "-90"),
        Category.HEALTH: ("0", "-44"),
    }
    rows = [NOVEMBER[0], *month("2026-11"), *month("2026-12")]
    for category, amounts in changes.items():
        for name, amount in zip(("2026-11", "2026-12"), amounts, strict=True):
            if amount != "0":
                rows.append(row(f"{name}-10", amount, category, "Someone"))
    assert said(*rows) == [("dining", "200"), ("kept", "-129"), ("travel", "-105")]


def test_ties_keep_their_order() -> None:
    names = (Category.TRAVEL, Category.HEALTH, Category.SHOPPING, Category.GROCERIES)
    more = [row("2026-12-11", "-70", category, "Someone") for category in names]
    december = month("2026-12", (CAFE, "-100", DINING), ("Noodles", "-60", DINING))
    expected = [("kept", "-280"), ("groceries", "70"), ("health", "70")]
    assert said(*NOVEMBER, *december, *more) == expected
    assert said(*more[::-1], *december, *NOVEMBER) == expected


def test_others_that_cancel_out_are_not_nobody() -> None:
    before = month("2026-11", ("Bakery", "-100", DINING), (CAFE, "-10", DINING))
    after = month("2026-12", (CAFE, "-110", DINING), ("Noodles", "-100", DINING))
    found = changed([NOVEMBER[0], *before, *after])
    assert found is not None
    (dining,) = found.headlines
    assert dining.party is not None
    assert (dining.party.rest, dining.party.alone) == (usd("0"), False)


def test_a_refund_lowers_its_category_and_the_merchant() -> None:
    december = month("2026-12", (CAFE, "-100", DINING), ("Noodles", "-60", DINING))
    found = changed([*NOVEMBER, *december, row("2026-12-20", "75", DINING, CAFE)])
    assert found is not None
    (dining,) = found.headlines
    assert (dining.change, dining.party and dining.party.change) == (
        usd("-75"),
        usd("-75"),
    )


@pytest.mark.parametrize(
    ("cafe", "noodles", "name", "own", "rest"),
    [
        # More than all of it, because the other one fell.
        ("-200", "-20", CAFE, "100", "-40"),
        # Half is enough, less is not.
        ("-150", "-110", CAFE, "50", "50"),
        ("-149", "-60", None, None, None),
    ],
)
def test_only_someone_who_made_up_half_of_it_is_named(
    cafe: str, noodles: str, name: str | None, own: str | None, rest: str | None
) -> None:
    others = [
        row("2026-12-12", "-26", DINING, "Bakery"),
        row("2026-12-13", "-26", DINING, "Diner"),
    ]
    december = month("2026-12", (CAFE, cafe, DINING), ("Noodles", noodles, DINING))
    found = changed([*NOVEMBER, *december, *([] if name else others)])
    assert found is not None
    party = found.headlines[0].party
    if name is None:
        assert party is None
        return
    assert party is not None and own and rest
    assert (party.name, party.change, party.rest) == (name, usd(own), usd(rest))


def test_nobody_is_named_when_some_have_no_name() -> None:
    december = month("2026-12", (CAFE, "-212", DINING), ("Noodles", "-60", DINING))
    unnamed = replace(row("2026-12-20", "-1", DINING), merchant=None)
    found = changed([*NOVEMBER, *december, unnamed])
    assert found is not None
    assert (found.headlines[0].change, found.headlines[0].party) == (usd("113"), None)


def test_a_merchant_with_another_store_number_is_the_same_one() -> None:
    december = month(
        "2026-12", ("CORNER CAFE #2210", "-212", DINING), ("Noodles", "-60", DINING)
    )
    found = changed([*NOVEMBER, *december])
    assert found is not None and found.headlines[0].party is not None
    assert found.headlines[0].party.change == usd("112")


def test_another_category_moves_the_change() -> None:
    december = month("2026-12", (CAFE, "-212", DINING), ("Noodles", "-60", DINING))
    moved = [
        replace(r, user_category=Category.GROCERIES) if r.merchant == CAFE else r
        for r in december
    ]
    assert said(*NOVEMBER, *moved) == [
        ("groceries", "212"),
        ("kept", "-112"),
        ("dining", "-100"),
    ]


def test_it_agrees_with_the_breakdown() -> None:
    rows = [*NOVEMBER, *month("2026-12", (CAFE, "-212.35", DINING))]
    found = changed(rows)
    assert found is not None
    december = breakdown(OWNER, ACCOUNTS, rows, (), Interval.MONTH, NOW)[-1]
    assert [(c.category, c.share) for c in found.categories] == [*december.categories]
    shares = {v.name: v.share.change for v in vendors(december, DINING)}
    assert shares == {CAFE: usd("112.35"), "Noodles": usd("-60")}


def test_nothing_is_compared_with_a_month_that_is_not_known() -> None:
    december = month("2026-12", (CAFE, "-212", DINING))
    assert changed(december) is None
    october = month("2026-10")
    assert changed([*october, *december]) is None
    # A card that is new in December may have had a November.
    new = row("2026-12-20", "-400", DINING, "Bistro", SAVINGS)
    assert changed([*NOVEMBER, *december, new]) is None


def test_huge_amounts_keep_their_cents() -> None:
    huge = Decimal("10000000000000000000000000000.10")
    december = month("2026-12", (CAFE, f"-{huge}", DINING), ("Noodles", "-60", DINING))
    found = changed([*NOVEMBER, *december])
    assert found is not None
    assert str(found.headlines[0].change.amount) == "9999999999999999999999999900.10"


def test_another_owner_is_refused() -> None:
    theirs = replace(row("2026-12-02", "-5"), owner_id=UUID(int=2))
    with pytest.raises(ValueError, match="owner's accounts"):
        changed([*NOVEMBER, theirs])
