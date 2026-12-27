"""Reading and fetching the card list, with made-up cards and without the network."""

import json
from decimal import Decimal
from typing import Any

import httpx
import pytest
from financial_core.card_rewards import CardRate, RewardUnit
from providers import card_list
from providers.card_list import (
    URL,
    CardListUnavailable,
    CardListUnreadable,
    download_card_list,
    read_cards,
)


def card(name: str = "everyday", **changes: Any) -> dict[str, Any]:
    return {
        "id": f"us-harbor-{name}",
        "name": f"Harbor {name.title()}",
        "country": "us",
        "issuer": "Harbor Bank",
        "annual_fee": {"amount": 95, "currency": "USD", "first_year": 0},
        "rewards": {
            "rate_type": "points_multiplier",
            "base_rate": {"points_per_dollar": 1, "description": None},
            "categories": [
                {"label": "Dining", "points_per_dollar": 3, "cap": None},
                {
                    "label": "Wholesale clubs",
                    "points_per_dollar": 1.5,
                    "cap": {"amount": 500, "currency": "USD", "period": "quarter"},
                },
            ],
        },
        "image": {"url": "https://images.example/card.png"},
    } | changes


def content(*cards: object) -> bytes:
    return json.dumps(cards).encode()


def rewards(**changes: Any) -> dict[str, Any]:
    found: dict[str, Any] = card()["rewards"] | changes
    return found


def test_a_card_is_read_with_all_its_rates() -> None:
    [found] = read_cards(content(card(), card(id="ca-harbor-everyday", country="ca")))
    assert (found.id, found.name) == ("us-harbor-everyday", "Harbor Everyday")
    assert (found.issuer, found.unit) == ("Harbor Bank", RewardUnit.POINTS)
    assert found.annual_fee == Decimal(95)
    assert found.rates == {
        CardRate(label=None, rate=Decimal(1)),
        CardRate(label="Dining", rate=Decimal(3)),
        CardRate(
            label="Wholesale clubs",
            rate=Decimal("1.5"),
            limit_amount=Decimal(500),
            limit_currency="USD",
            limit_period="quarter",
        ),
    }


@pytest.mark.parametrize(
    ("words", "unit"),
    [
        ("cashback_percent", RewardUnit.PERCENT),
        ("points_multiplier", RewardUnit.POINTS),
        ("miles_multiplier", RewardUnit.MILES),
    ],
)
def test_units(words: str, unit: RewardUnit) -> None:
    [found] = read_cards(content(card(rewards=rewards(rate_type=words))))
    assert found.unit == unit


def test_what_the_list_does_not_say_is_unknown_and_not_zero() -> None:
    unknown = card(
        annual_fee={"amount": None, "currency": "USD"},
        rewards={"base_rate": {"points_per_dollar": None}},
    )
    [found] = read_cards(content(unknown))
    assert found.annual_fee is None
    assert found.rates == frozenset()


@pytest.mark.parametrize(
    "broken",
    [
        b"",
        b"<html>Not found</html>",
        b"\xff\xfe",
        content(card())[:-40],
        b"{}",
        b'{"cards": []}',
        b"[]",
        b"[" * 100_000,
        content(card(country="ca")),
        content("card"),
        content(card(), card()),
        content(card(), card() | {"id": "us-harbor-travel", "name": ""}),
        content(card() | {"name": "Harbor\0"}),
        content(card(annual_fee={"amount": 95, "currency": "EUR"})),
        content(card(annual_fee={"amount": -95, "currency": "USD"})),
        content(card(annual_fee={"amount": "95", "currency": "USD"})),
        content(card(annual_fee=95)),
        content(card(rewards=rewards(rate_type="stamps"))),
        content(card(rewards=rewards(base_rate={"points_per_dollar": True}))),
        content(card(rewards=rewards(base_rate={"points_per_dollar": 101}))),
        content(card(rewards=rewards(base_rate={"points_per_dollar": float("nan")}))),
        content(card(rewards=rewards(categories=[{"label": "Dining"}]))),
    ],
)
def test_a_broken_file_is_refused_as_a_whole(broken: bytes) -> None:
    with pytest.raises(CardListUnreadable):
        read_cards(broken)


def client(answer: httpx.Response | Exception, asked: list[httpx.Request]) -> Any:
    def reply(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        if isinstance(answer, Exception):
            raise answer
        return answer

    return httpx.Client(transport=httpx.MockTransport(reply))


def test_the_download_sends_nothing_about_anyone() -> None:
    asked: list[httpx.Request] = []
    assert download_card_list(client(httpx.Response(200, content=b"[]"), asked)) == (
        b"[]"
    )
    [request] = asked
    assert (request.method, str(request.url)) == ("GET", URL)
    assert not request.content and not request.url.query
    assert set(request.headers) == {
        "host",
        "accept",
        "accept-encoding",
        "connection",
        "user-agent",
    }


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(302, headers={"location": "https://elsewhere.example"}),
        httpx.Response(404),
        httpx.Response(503),
        httpx.ConnectError("synthetic"),
        httpx.ReadTimeout("synthetic"),
    ],
)
def test_an_outage(answer: httpx.Response | Exception) -> None:
    asked: list[httpx.Request] = []
    with pytest.raises(CardListUnavailable):
        download_card_list(client(answer, asked))
    assert len(asked) == 1


def test_a_file_that_is_too_large_or_too_slow_is_given_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(card_list, "MAX_BYTES", 1)
    with pytest.raises(CardListUnreadable):
        download_card_list(client(httpx.Response(200, content=b"[]"), []))
    monkeypatch.undo()
    monkeypatch.setattr(card_list, "MAX_SECONDS", -1)
    with pytest.raises(CardListUnavailable):
        download_card_list(client(httpx.Response(200, content=b"[]"), []))
