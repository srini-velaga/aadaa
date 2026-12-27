"""Which category rule decides, and what a keyword is taken from. See ADR 0037."""

from datetime import UTC, datetime, timedelta
from itertools import permutations
from uuid import UUID

import pytest
from financial_core.category_rules import (
    CategoryRule,
    RuleBook,
    party,
    suggested_keyword,
)
from financial_core.ledger import LABELS, Category

NOW = datetime(2026, 3, 1, tzinfo=UTC)
LATER = NOW + timedelta(seconds=1)


def rule(
    i: int,
    text: str,
    category: Category = Category.OTHER,
    *,
    whole: bool = False,
    only_after: datetime | None = None,
) -> CategoryRule:
    return CategoryRule(UUID(int=i), text.upper(), text, whole, category, only_after)


def test_the_exact_name_comes_first_then_the_longest_keyword() -> None:
    rules = [
        rule(1, "zelle"),
        rule(2, "zelle payment to maple"),
        rule(3, "zelle to j", whole=True),
        rule(4, "to j"),
        rule(5, "ment"),
        rule(6, "alph"),
        rule(7, "beta"),
    ]
    for ordering in permutations(rules[:4]):
        book = RuleBook([*ordering, *rules[4:]])
        for text, expected in (
            ("zelle payment to maple street", 2),
            ("zelle payment to j", 1),
            ("zelle to j", 3),
            ("old zelle to j", 1),
            ("zell", None),
            ("payment", 5),
            # As long as each other, so the alphabet decides.
            ("beta alph", 6),
            ("alph beta", 6),
        ):
            found = book.rule_for(text, NOW, None)
            assert (found and found.id.int) == expected


def test_a_keyword_is_plain_text() -> None:
    book = RuleBook([rule(1, "50% off_"), rule(2, "a.c")])
    assert book.rule_for("shop 50% off_ sale", NOW, None)
    assert not book.rule_for("shop 500 offs", NOW, None)
    assert not book.rule_for("abc", NOW, None)


def test_no_rule_changes_what_the_bank_calls_income_or_a_transfer() -> None:
    book = RuleBook([rule(1, "shop"), rule(2, "shop", whole=True)])
    assert book.rule_for(None, NOW, None) is None
    for category in set(Category) - LABELS:
        assert (book.rule_for("shop", NOW, category) is None) == (
            category in {"income", "transfer", "card_payment"}
        )


def test_an_answer_about_a_card_is_no_keyword_for_anything_else() -> None:
    card = rule(1, "synth card", Category.UNLINKED_CARDS)
    book = RuleBook([card, rule(2, "synth")])
    assert book.counted_cards == {"synth card"}
    for category in (None, Category.OTHER):
        found = book.rule_for("synth card autopay", NOW, category)
        assert found and found.id.int == 2
    assert book.rule_for("synth card", NOW, Category.CARD_PAYMENT) is None


def test_a_rule_for_new_ones_leaves_the_others_to_the_next_rule() -> None:
    book = RuleBook([rule(1, "zelle"), rule(2, "zelle to maple", only_after=NOW)])
    old, new = (book.rule_for("zelle to maple", t, None) for t in (NOW, LATER))
    assert old and new and (old.id.int, new.id.int) == (1, 2)


@pytest.mark.parametrize(
    ("description", "expected"),
    [
        (
            "Zelle payment to Maple Street Rentals",
            "Zelle payment to Maple Street Rentals",
        ),
        ("  Zelle \t payment to J. Rivera 99812345", "Zelle payment to J. Rivera"),
        ("SQ *SYNTH CAFE 0123 SPRINGFIELD", "SQ *SYNTH CAFE"),
        ("7-ELEVEN 33421", "7-ELEVEN"),
        ("CASH REDEMPTION REF#A81", "CASH REDEMPTION"),
        ("12/24 4471 SYNTH MARKET 77", "SYNTH MARKET"),
        # Nothing but numbers.
        ("4471 0099", "4471 0099"),
        # One letter is too short for a keyword.
        ("A  123", "A 123"),
        ("a" * 300, "a" * 100),
    ],
)
def test_suggesting_a_keyword(description: str, expected: str) -> None:
    found = suggested_keyword(description)
    assert found == expected
    assert found.lower() in " ".join(description.lower().split())


def test_telling_people_and_places_apart() -> None:
    same = (
        ("zelle payment to j. rivera", "zelle payment from j rivera"),
        ("sq *synth cafe 0123", "sq *synth cafe 99"),
        ("cash redemption", "cash redemption ref#a81"),
    )
    for one, other in same:
        assert party(one) == party(other)
    assert party("zelle payment to j. rivera") != party("zelle payment to maple")
    assert party("4471") != party("4472")
