"""Which of an owner's category rules decides for a transaction. See ADR 0037."""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from financial_core.ledger import SPENDING, Category

MIN_KEYWORD = 2
MAX_KEYWORD = 100


@dataclass(frozen=True)
class CategoryRule:
    id: UUID
    # The merchant or the keyword as the owner saw it.
    written: str
    # The same in small letters with single spaces, as the descriptions to compare with.
    key: str
    # Whether a description has to be the key, and not only contain it.
    whole: bool
    # What it counts as, if the category is one of the owner's own.
    category: Category
    # Only for transactions that aadaa knows since a later time. None is for all.
    only_after: datetime | None
    own_category: UUID | None = None

    @property
    def keyword(self) -> str | None:
        return None if self.whole else self.written

    @property
    def for_card(self) -> bool:
        """Whether it is the answer for a card that isn't linked. See ADR 0042."""
        return self.category == Category.UNLINKED_CARDS

    @property
    def shown_category(self) -> Category | UUID:
        return self.own_category or self.category


class RuleBook:
    """An owner's rules in the order in which they are asked."""

    def __init__(self, rules: Iterable[CategoryRule]) -> None:
        rules = list(rules)
        self._ordered = sorted(
            (rule for rule in rules if not rule.for_card),
            key=lambda rule: (not rule.whole, -len(rule.key), rule.key),
        )
        # These are for one card each, so a part of its name is not enough.
        self.counted_cards = frozenset(rule.key for rule in rules if rule.for_card)

    def rule_for(
        self,
        description: str | None,
        known_since: datetime,
        provider_category: Category | None,
    ) -> CategoryRule | None:
        """The rule that sets the category, unless the owner chose one for this row."""
        if description is None or provider_category not in SPENDING | {None}:
            return None
        for rule in self._ordered:
            fits = rule.key == description if rule.whole else rule.key in description
            if fits and (rule.only_after is None or rule.only_after < known_since):
                return rule
        return None


def _is_number(word: str) -> bool:
    """Whether it looks like a reference, a date or a store number."""
    return "#" in word or sum(map(str.isdigit, word)) > 1


def suggested_keyword(description: str) -> str:
    """The first words of a description up to a number, which differs each time."""
    # Other kinds of space are part of a word here, so that this is always in it.
    words = re.split(r"[ \t\r\n\f\v]+", description.strip())
    whole = " ".join(words)
    start = next((i for i, word in enumerate(words) if not _is_number(word)), None)
    if start is not None:
        words = words[start:]
        end = next((i for i, word in enumerate(words) if _is_number(word)), None)
        words = words[:end]
    keyword = " ".join(words)
    # A single letter would match almost everything, and is refused as a keyword.
    if len(keyword) < MIN_KEYWORD:
        keyword = whole
    return keyword[:MAX_KEYWORD].strip()


# The last digits of a card, as in “ending in 1234”, “XXXX1234” or “CRD 1234”.
_CARD_NUMBER = re.compile(
    r"(\bending( in)?|\b(crd|card)|\bx+|\*+|\.{2,}|…) ?\d{4}\b", re.I
)


def card_keyword(description: str) -> str:
    """The words that name the card in a card payment, with its last digits if known.

    It leaves out only what differs each time. Where it leaves out too little, a card is
    asked about again. Too much would give one card's answer to another card.
    """
    whole = " ".join(re.split(r"[ \t\r\n\f\v]+", description.strip()))
    numbers = [found.span() for found in _CARD_NUMBER.finditer(whole)]
    kept: list[str] = []
    after_sign = False
    for word in re.finditer(r"[^ ]+", whole):
        of_card = any(
            start < word.end() and word.start() < end for start, end in numbers
        )
        # “Confirmation# abcd” is a reference too.
        if of_card or not (_is_number(word.group()) or after_sign):
            kept.append(word.group())
        after_sign = word.group().endswith("#")
    name = " ".join(kept)
    if len(name) < MIN_KEYWORD:
        name = whole
    # A name that is too long loses its beginning rather than the digits of the card.
    end = max([MAX_KEYWORD, *(found.end() for found in _CARD_NUMBER.finditer(name))])
    return name[end - MAX_KEYWORD : end].strip()


def party(description: str) -> str:
    """Whom a description names, as far as its words tell. Equal ones look the same."""
    words = [
        re.sub(r"\W", "", word)
        for word in description.split()
        if not _is_number(word) and word not in ("to", "from")
    ]
    return " ".join(filter(None, words)) or description
