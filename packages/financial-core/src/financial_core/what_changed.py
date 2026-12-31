"""What made a month different from the one before. See ADR 0053."""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from itertools import dropwhile, takewhile
from uuid import UUID

from financial_core.accounts import Money
from financial_core.breakdown import (
    ZERO,
    PeriodFlow,
    Share,
    Vendor,
    income_sources,
    vendor_key,
    vendors,
)
from financial_core.category_rules import is_number
from financial_core.ledger import Category, Transaction
from financial_core.recurring import NO_PAYEE
from financial_core.schedules import HOW_PAID, MONTHS

# The owner of aadaa chose both. Anything smaller is only in the details.
WORTH_SAYING = Decimal(50)
MOST = 3
# These can be part of the name of a shop, such as Bill.com or The Company Store.
_FILLER = frozenset(
    "a an app at bank bill branch by card co com company corp customer for "
    "from id image in inc llc made memo mobile money no of on person store "
    "the to web www".split()
)
# With one of these and nothing else than both, a text names nobody, in every category.
# A check, cash or a deposit can be from or to anyone.
_HOW = (HOW_PAID - _FILLER) | frozenset(
    "atm cardless cash cashapp inst sq tst transfer transfers xfer e eft "
    "electronic paypal venmo wire zelle cashed cashier check checks cheque "
    "cheques chk chks chq ck cks counter credit dda ddep dep deposit "
    "deposited deposits draft drafts ecash echeck edeposit nbr negotiated "
    "num number paid pd presented ref reference remote returned s serial "
    "substitute teller transaction order wd wdl withdraw withdrawal "
    "withdrawals withdrawl written wthdrl".split()
)


class ChangePart(StrEnum):
    KEPT = "kept"
    INCOME = "income"
    SPENDING = "spending"


@dataclass(frozen=True)
class Party:
    """The one that made up at least half of a change."""

    name: str
    change: Money
    # What everyone else changed by, so that the two add up.
    rest: Money
    # Whether nobody else changed. The rest can be zero because others cancel out.
    alone: bool


@dataclass(frozen=True)
class CategoryChange:
    # None is uncategorized, and an ID is one of the owner's own.
    category: Category | UUID | None
    share: Share
    party: Party | None


@dataclass(frozen=True)
class Headline:
    part: ChangePart
    # Only for spending, where None is uncategorized.
    category: Category | UUID | None
    change: Money
    party: Party | None


@dataclass(frozen=True)
class WhatChanged:
    # The largest first.
    headlines: tuple[Headline, ...]
    # These add up to the change of the income, and of the spending.
    sources: tuple[tuple[str | None, Share], ...]
    categories: tuple[CategoryChange, ...]


def what_changed(month: PeriodFlow, before: PeriodFlow) -> WhatChanged | None:
    """Compare two whole months that follow each other, as the breakdown has them."""
    if month.spending_before is None or month.compared_until != month.start:
        return None
    payers = income_sources(month, before)
    income = _total(payer.share for payer in payers)
    categories = tuple(
        CategoryChange(
            category,
            share,
            None
            if category in NO_PAYEE
            else _most(_total([share]), vendors(month, category)),
        )
        for category, share in month.categories
    )
    spending = [
        Headline(ChangePart.SPENDING, c.category, _total([c.share]), c.party)
        for c in categories
    ]
    found = [
        Headline(ChangePart.INCOME, None, income, _most(income, payers)),
        *spending,
    ]
    kept = income - _total(c.share for c in categories)
    said = _largest(found)
    # When one of those that are said is about all of it, both would say the same.
    rests = [
        kept - h.change if h.part == ChangePart.INCOME else kept + h.change
        for h in said
    ]
    if not any(_small(rest) for rest in rests):
        said = _largest([*said, Headline(ChangePart.KEPT, None, kept, None)])
    return WhatChanged(
        headlines=tuple(said),
        sources=tuple(
            (_shared(payer) or vendor_key(payer.name), payer.share) for payer in payers
        ),
        categories=categories,
    )


def _largest(headlines: Iterable[Headline]) -> list[Headline]:
    order = list(ChangePart)
    return sorted(
        (headline for headline in headlines if not _small(headline.change)),
        key=lambda h: (_size(h.change), order.index(h.part), str(h.category or "")),
    )[:MOST]


def _total(shares: Iterable[Share]) -> Money:
    return sum((share.change or ZERO for share in shares), ZERO)


def _size(change: Money) -> Decimal:
    """Sorts the largest change first, in either direction."""
    return change.amount.copy_abs().copy_negate()


def _small(change: Money) -> bool:
    return change.amount.copy_abs() < WORTH_SAYING


def _shared(party: Vendor) -> str | None:
    """The words that all its texts begin with, or None without any.

    "PAYPAL *STEAM4029 CA" and "PAYPAL *EBAY9912 CA" only share "PAYPAL".
    """
    texts = [_words(row.merchant) for row in party.transactions]
    complete = party.count == len(texts)
    if complete and all(text == texts[0] for text in texts):
        return party.name
    if not complete:
        # The others are not listed. They can have other numbers.
        known = dropwhile(lambda word: not _letters(word), texts[0])
        texts.append(list(takewhile(lambda word: not is_number(word), known)))
    found = _start(texts) or _start(
        # Some begin with the number of the store.
        [list(dropwhile(lambda word: not _letters(word), text)) for text in texts]
    )
    return " ".join(_without_to(found)) or None


def _without_to(words: list[str]) -> list[str]:
    while words and words[-1].casefold() in ("to", "from"):
        words = words[:-1]
    return words


def _start(texts: list[list[str]]) -> list[str]:
    """What they all begin with, whatever the punctuation, as the first one has it."""

    def same(words: tuple[str, ...]) -> bool:
        return len({re.sub(r"\W", "", word).casefold() for word in words}) == 1

    return [words[0] for words in takewhile(same, zip(*texts, strict=False))]


def _words(text: str | None) -> list[str]:
    """A reference often follows a sign and no space, as in "AMAZON.COM*2K4RT81"."""
    apart = re.sub(r"(?=[*#])", " ", text or "")
    return [word for word in apart.split() if re.search(r"\w", word)]


def name_of(party: Vendor) -> str | None:
    """Who it is, or None where its text only says how it was paid."""
    return _named(_shared(party) or "")


def name_from_all(rows: Sequence[Transaction]) -> str | None:
    """As above, from every row of one party with the newest first.

    A bank can write a reference before the name, as in "POS 1204 MAPLE MARKET",
    so what follows one counts too. "CAFE12" can be the name itself and is no reference.
    """
    texts = [_words(row.merchant) for row in rows]
    if all(text == texts[0] for text in texts):
        return _named(rows[0].merchant or "")
    # Only some of them can say "to", which is no reason to tell them apart.
    plain = [[w for w in text if w.casefold() not in ("to", "from")] for text in texts]
    return _common(texts) or _common(plain)


def _common(texts: list[list[str]]) -> str | None:
    start = _start(texts)
    # A number that is in all of them is part of the name, as in "MOTEL 6".
    shared = set.intersection(*(set(text[len(start) :]) for text in texts))
    rest = [
        [
            word
            for word in text[len(start) :]
            if word in shared or not _is_reference(word)
        ]
        for text in texts
    ]
    return _named(" ".join(_without_to([*start, *_start(rest)])))


def _is_reference(word: str) -> bool:
    letters = sum(map(str.isalpha, word))
    return not letters or (letters < 3 and is_number(word))


def _named(text: str) -> str | None:
    words = _letters(" ".join(_without_numbers(text)) or text)
    if not words:
        # A longer number is that of a check. "7-11" is a shop.
        return None if re.search(r"\d{3}", text) else text or None
    if not _HOW.isdisjoint(words) and all(
        word in _HOW or word in _FILLER or MONTHS.fullmatch(word) for word in words
    ):
        return None
    return text


def _without_numbers(text: str) -> list[str]:
    """Its words without references, which can have letters too."""
    return [word for word in text.split() if not is_number(word)]


def _letters(text: str | None) -> tuple[str, ...]:
    """Its words without punctuation and digits. "Bill's" is one."""
    plain = re.sub("['\u2019]", "", (text or "").casefold())
    return tuple(re.findall(r"[^\W\d_]+", plain))


def _most(change: Money, parties: list[Vendor]) -> Party | None:
    names = [name_of(party) for party in parties]
    # What has no name could belong to any of the others.
    if not change.amount or None in names:
        return None
    largest = min(
        (
            (name or "", _total([party.share]))
            for name, party in zip(names, parties, strict=True)
            if (_total([party.share]).amount > 0) == (change.amount > 0)
        ),
        key=lambda party: (_size(party[1]), party[0]),
    )
    name, own = largest
    if _size(own + own) > _size(change):
        return None
    changed = sum(1 for party in parties if _total([party.share]).amount)
    return Party(name, own, change - own, changed == 1)
