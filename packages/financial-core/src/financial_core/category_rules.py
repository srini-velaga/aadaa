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


def _says_card(word: str) -> bool:
    return word.casefold().rstrip("#:") in ("card", "crd")


def _is_card_number(words: list[str], i: int) -> bool:
    """Whether a word has the last digits of a card, as banks write them."""
    word = words[i].casefold().rstrip(".,;:)")
    before = [each.casefold() for each in words[max(i - 2, 0) : i]]
    # “ending in 1234”, and American Express has five digits.
    if before[-1:] == ["ending"] or before == ["ending", "in"]:
        return re.fullmatch(r"[#*x]?(\d-)?\d{4,5}", word) is not None
    if not re.fullmatch(r"\d{4}", word[-4:]):
        return False
    rest = word[:-4]
    if before and _says_card(before[-1]) and rest in ("", "#", "x"):
        return True
    # “XXXX1234”, “4111********1234”, “...1234” or “XXXX 1234”.
    mask = (rest or "".join(before[-1:])).rstrip("-")
    if mask.endswith(("xx", "*", "•", "…", "..")):
        return True
    # “1234” alone, unless it looks like a day such as 0105, or a year.
    return not rest and not re.fullmatch(
        r"(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])|(19|20)\d\d", word
    )


def card_keyword(description: str) -> str:
    """The words that name the card in a card payment, with its last digits if known.

    It leaves out only what differs each time. Where it leaves out too little, a card is
    asked about again. Too much would give one card's answer to another card.
    """
    words = re.split(r"[ \t\r\n\f\v]+", description.strip())
    name, needed, after_sign = "", 0, False
    for i, word in enumerate(words):
        of_card = not after_sign and _is_card_number(words, i)
        if of_card or _says_card(word) or not (after_sign or _is_number(word)):
            name = f"{name} {word}".strip()
        if of_card:
            needed = len(name)
        # “Confirmation# abcd” is a reference, and “Card# 1234” is not.
        after_sign = word.rstrip(":").endswith("#") and not _says_card(word)
    if len(name) < MIN_KEYWORD:
        name = " ".join(words)
    # A name that is too long loses its beginning rather than the digits of the card.
    end = max(MAX_KEYWORD, needed)
    return name[end - MAX_KEYWORD : end].strip()


def party(description: str) -> str:
    """Whom a description names, as far as its words tell. Equal ones look the same."""
    words = [
        re.sub(r"\W", "", word)
        for word in description.split()
        if not _is_number(word) and word not in ("to", "from")
    ]
    return " ".join(filter(None, words)) or description
