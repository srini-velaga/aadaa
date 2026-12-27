"""Fetch and read OpenCard DB, a public list of credit cards. See ADR 0046.

Its data is under CC BY 4.0: https://github.com/thedavidweng/opencard-db
"""

import json
import time
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import httpx
from financial_core.card_rewards import CardRate, ListedCard, RewardUnit

# The CDN that the list's own guide names. "latest" is the newest release of the data.
URL = (
    "https://cdn.jsdelivr.net/gh/thedavidweng/opencard-db@latest/exports/cards-all.json"
)
# It had 2.4 MB in December 2026.
MAX_BYTES = 20_000_000
MAX_SECONDS = 60
UNITS = {
    "cashback_percent": RewardUnit.PERCENT,
    "points_multiplier": RewardUnit.POINTS,
    "miles_multiplier": RewardUnit.MILES,
}


class CardListUnavailable(Exception):
    """The list could not be fetched. Trying again later can help."""


class CardListUnreadable(Exception):
    """The file is not the list that we know. Its text is never quoted."""


def download_card_list(client: httpx.Client | None = None) -> bytes:
    """Ask for the public file. The request says nothing about us or anyone."""
    client = client or httpx.Client(timeout=10, trust_env=False)
    started = time.monotonic()
    content = bytearray()
    try:
        with client, client.stream("GET", URL) as response:
            response.raise_for_status()
            for chunk in response.iter_bytes():
                content += chunk
                if len(content) > MAX_BYTES:
                    raise CardListUnreadable
                if time.monotonic() - started > MAX_SECONDS:
                    raise CardListUnavailable
    except httpx.HTTPError:
        raise CardListUnavailable from None
    return bytes(content)


def read_cards(content: bytes) -> list[ListedCard]:
    """Return the US cards, or raise CardListUnreadable if anything looks wrong.

    One card in a new format means that the whole file may be, so none is skipped.
    """
    try:
        listed = json.loads(content, parse_float=Decimal, parse_constant=_refuse)
        cards = [_card(card) for card in listed if card["country"] == "us"]
    except ArithmeticError, LookupError, RecursionError, TypeError, ValueError:
        raise CardListUnreadable from None
    if not cards or len({card.id for card in cards}) < len(cards):
        raise CardListUnreadable
    return cards


def _refuse(constant: str) -> None:
    raise ValueError("Expected no NaN or infinity")


def _card(card: dict[str, Any]) -> ListedCard:
    fee, rewards = card["annual_fee"], card["rewards"]
    if fee["currency"] != "USD":
        raise ValueError("Expected a fee in USD")
    base = rewards["base_rate"]["points_per_dollar"]
    rates = [CardRate(label=None, rate=_rate(base))] if base is not None else []
    for category in rewards.get("categories", []):
        # The list's own rules allow no category without a rate.
        limit = category.get("cap") or {}
        rates.append(
            CardRate(
                label=_text(category["label"]),
                rate=_rate(category["points_per_dollar"]),
                limit_amount=_optional(limit.get("amount"), _number),
                limit_currency=_optional(limit.get("currency"), _text),
                limit_period=_optional(limit.get("period"), _text),
            )
        )
    # Older cards without a unit count in points, like the name of the list's own field.
    unit = rewards.get("rate_type", "points_multiplier")
    return ListedCard(
        id=_text(card["id"]),
        name=_text(card["name"]),
        issuer=_text(card["issuer"]),
        annual_fee=_optional(fee["amount"], _number),
        unit=UNITS[unit],
        rates=frozenset(rates),
    )


def _optional[T](value: object, read: Callable[[object], T]) -> T | None:
    return None if value is None else read(value)


def _text(value: object) -> str:
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise ValueError("Expected text")
    return value.strip()


def _number(value: object) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, int | Decimal) or value < 0:
        raise ValueError("Expected a number that is not negative")
    return Decimal(value)


def _rate(value: object) -> Decimal:
    """The list writes 1.5 for 1.5%, never 0.015, and no card earns more than 100%."""
    rate = _number(value)
    if rate > 100:
        raise ValueError("Expected a usual rate")
    return rate
