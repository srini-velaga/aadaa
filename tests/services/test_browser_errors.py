"""Reports of errors in people's browsers, which hold nothing from the page."""

import logging
from collections.abc import Callable, Iterator
from importlib import import_module
from typing import Any
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

app = import_module("finance_api").app
browser_errors = import_module("finance_api.browser_errors")
limits = import_module("finance_api.limits")

PATH = "/v1/browser-errors"
PLACE = "0hc5zsreujg2c.js:1:23456"
REPORT = {"page": "transactions", "type": "TypeError", "places": [PLACE]}


@pytest.fixture(autouse=True)
def nothing_sent_yet() -> Iterator[None]:
    browser_errors.reports.clear()
    yield
    browser_errors.reports.clear()


@pytest.fixture
def send(token: Callable[..., str]) -> Callable[..., httpx.Response]:
    def post(report: object = REPORT, **claims: object) -> httpx.Response:
        headers = {"Authorization": "Bearer " + token(**claims)}
        # No database runs here, so this also proves that a report needs none.
        answer: httpx.Response = TestClient(app).post(
            PATH, json=report, headers=headers
        )
        return answer

    return post


def test_a_report_is_one_line_without_the_person(
    send: Callable[..., httpx.Response],
    caplog: pytest.LogCaptureFixture,
) -> None:
    person = str(uuid4())
    assert send(sub=person).status_code == 204
    (record,) = [x for x in caplog.records if x.name.startswith("finance_api")]
    # An error line would hide behind the alert about failed requests, or hide those.
    assert record.levelno == logging.WARNING
    assert record.getMessage() == (
        f"Browser error on transactions: TypeError\n  {PLACE}"
    )
    assert person not in caplog.text


def test_the_loader_of_our_code_is_a_place_too(
    send: Callable[..., httpx.Response],
) -> None:
    report = {"type": "ChunkLoadError", "places": ["turbopack-" + PLACE]}
    assert send(REPORT | report).status_code == 204


def test_it_needs_a_full_sign_in(send: Callable[..., httpx.Response]) -> None:
    assert TestClient(app).post(PATH, json=REPORT).status_code == 401
    assert send(exp=1).status_code == 401
    assert send(aal="aal1").status_code == 403


@pytest.mark.parametrize(
    "change",
    [
        {"page": "/transactions?search=coffee"},
        {"page": "https://aadaa.example/accounts"},
        {"type": "Error: coffee costs 4.50"},
        {"type": "Coffee"},
        {"places": ["coffee"]},
        {"places": ["4.50"]},
        {"places": [f"{PLACE} coffee"]},
        {"places": [f"{PLACE}\ncoffee"]},
        {"places": [f"{PLACE}\n"]},
        {"places": ["https://aadaa.example/_next/static/chunks/" + PLACE]},
        {"places": ["0hc5zsreujg2c.js:1:٤٥"]},
        {"places": [PLACE] * 11},
        {"message": "coffee costs 4.50"},
        {"email": "alex.mercer@example.test"},
    ],
)
def test_text_from_the_page_is_refused_and_not_logged(
    send: Callable[..., httpx.Response],
    caplog: pytest.LogCaptureFixture,
    change: dict[str, Any],
) -> None:
    assert send(REPORT | change).status_code == 422
    assert not [x for x in caplog.records if x.name.startswith("finance_api")]


def test_nobody_can_send_thousands(
    send: Callable[..., httpx.Response],
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = 1000.0
    monkeypatch.setattr(browser_errors, "monotonic", lambda: now)
    first, second = str(uuid4()), str(uuid4())
    answers = [send(sub=first).status_code for _ in range(50)]
    allowed = browser_errors.PER_HOUR
    assert answers == [204] * allowed + [429] * (50 - allowed)
    assert caplog.text.count("Browser error") == allowed
    # A new session does not help, and nobody else is held up.
    assert send(sub=first, session_id=str(uuid4())).status_code == 429
    assert send(sub=second).status_code == 204
    now += 3600
    assert send(sub=first).status_code == 204
    # Those who sent none since are forgotten.
    assert len(browser_errors.reports) == 1


@pytest.mark.parametrize("path", [PATH, "/v1/page-openings"])
def test_signing_in_allows_no_large_report(
    token: Callable[..., str], path: str
) -> None:
    def post(size: int) -> int:
        answer = TestClient(app).post(
            path,
            content=b" " * size,
            headers={"Authorization": "Bearer " + token()},
        )
        return int(answer.status_code)

    assert post(limits.ANYONE) == 422
    assert post(limits.ANYONE + 1) == 413
