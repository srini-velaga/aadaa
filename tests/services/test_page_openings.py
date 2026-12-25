"""Which pages people open. postgres_usage.py tests what is stored."""

from collections.abc import Callable, Iterator
from importlib import import_module
from typing import Any
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi.testclient import TestClient

app = import_module("finance_api").app
pages = import_module("finance_api.pages")

PATH = "/v1/page-openings"


@pytest.fixture(autouse=True)
def recorded(monkeypatch: pytest.MonkeyPatch) -> Iterator[MagicMock]:
    pages.openings.clear()
    transaction, record = MagicMock(), MagicMock()
    transaction.return_value.__enter__.return_value = ("conn", "owner")
    monkeypatch.setattr(pages, "private_transaction", transaction)
    monkeypatch.setattr(pages, "record_page", record)
    yield record
    pages.openings.clear()


@pytest.fixture
def send(token: Callable[..., str]) -> Callable[..., httpx.Response]:
    def post(body: object, **claims: object) -> httpx.Response:
        headers = {"Authorization": "Bearer " + token(**claims)}
        answer: httpx.Response = TestClient(app).post(PATH, json=body, headers=headers)
        return answer

    return post


def test_it_needs_a_full_sign_in(
    send: Callable[..., httpx.Response], recorded: MagicMock
) -> None:
    body = {"page": "overview"}
    assert TestClient(app).post(PATH, json=body).status_code == 401
    assert send(body, aal="aal1").status_code == 403
    recorded.assert_not_called()


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"page": "home"},
        {"page": "Overview"},
        {"page": "/transactions?search=coffee"},
        {"page": "4.50"},
        {"page": "alex.mercer@example.test"},
        {"page": "192.0.2.7"},
        {"page": "statement.csv"},
        {"page": "transactions", "search": "coffee"},
        {"page": "transactions", "opened_at": "2026-12-01T00:00:00Z"},
        {"page": ["transactions"]},
    ],
)
def test_only_a_page_from_the_list_is_taken(
    send: Callable[..., httpx.Response], recorded: MagicMock, body: dict[str, Any]
) -> None:
    assert send(body).status_code == 422
    recorded.assert_not_called()


def test_a_broken_page_cannot_fill_the_database(
    send: Callable[..., httpx.Response],
    recorded: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(pages.openings, "_per_hour", 2)
    answers = [send({"page": "overview"}).status_code for _ in range(3)]
    assert answers == [204, 204, 429]
    assert recorded.call_count == 2
