"""The HTTP client for Plaid, without a network."""

import json
import logging
from collections.abc import Callable
from contextlib import nullcontext

import httpx
import pytest
from providers.contracts import ConnectionClosed, KeysRejected, Secret
from providers.plaid import PlaidProvider, Reply
from providers.plaid_http import PRODUCTION, SANDBOX, HttpTransport, plaid_from_env

SECRET, TOKEN = "synthetic-secret", "access-sandbox-synthetic"
SETTINGS = {
    "PLAID_ENV": "sandbox",
    "PLAID_CLIENT_ID": "synthetic-client",
    "PLAID_SECRET": SECRET,
}


def transport(answer: Callable[[httpx.Request], httpx.Response]) -> HttpTransport:
    client = httpx.Client(transport=httpx.MockTransport(answer))
    return HttpTransport(SANDBOX, "synthetic-client", SECRET, client, pauses=(0, 0))


def test_a_request_carries_the_keys_and_returns_the_raw_body() -> None:
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(400, content=b'{"amount": 1.10}')

    reply = transport(answer).post("/item/get", {"access_token": TOKEN})
    assert (reply.status, reply.body) == (400, b'{"amount": 1.10}')
    [request] = seen
    assert str(request.url) == "https://sandbox.plaid.com/item/get"
    assert request.headers["PLAID-CLIENT-ID"] == "synthetic-client"
    assert request.headers["PLAID-SECRET"] == SECRET
    assert json.loads(request.content) == {"access_token": TOKEN}


@pytest.mark.parametrize("status", [500, 503, None])
def test_a_brief_outage_is_retried(status: int | None) -> None:
    calls = 0

    def answer(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 3:
            return httpx.Response(200, content=b"{}")
        if status is None:
            raise httpx.ReadTimeout("slow")
        return httpx.Response(status)

    assert transport(answer).post("/item/get", {}).status == 200


def test_a_long_outage_ends_without_details(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    calls = 0

    def answer(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ConnectError(f"{SECRET} {TOKEN}")

    with pytest.raises(OSError) as error:
        transport(answer).post("/item/get", {"access_token": TOKEN})
    assert calls == 3
    assert error.value.__cause__ is None and error.value.__suppress_context__
    assert SECRET not in str(error.value) + caplog.text
    assert TOKEN not in str(error.value) + caplog.text


def test_a_rate_limit_is_not_retried() -> None:
    calls = 0

    def answer(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(429)

    assert transport(answer).post("/item/get", {}).status == 429
    assert calls == 1


def test_keys_stay_out_of_reprs() -> None:
    assert SECRET not in repr(transport(lambda request: httpx.Response(200)))


@pytest.mark.parametrize(
    "change",
    [
        {"PLAID_ENV": "Production"},
        {"PLAID_ENV": ""},
        {"PLAID_ENV": "production"},  # Nothing outside Cloud Run ends a real bank.
        {"PLAID_CLIENT_ID": ""},
        {"PLAID_SECRET": ""},
    ],
)
def test_only_complete_settings_are_accepted(
    monkeypatch: pytest.MonkeyPatch, change: dict[str, str]
) -> None:
    for name, value in SETTINGS.items():
        monkeypatch.setenv(name, value)
    plaid_from_env()
    for name, value in change.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(ValueError) as error:
        plaid_from_env()
    assert SECRET not in str(error.value)


def test_production_asks_its_own_host(monkeypatch: pytest.MonkeyPatch) -> None:
    hosts: list[str] = []

    def send(self: HttpTransport, path: str, body: object) -> Reply:
        hosts.append(self.host)
        return Reply(200, b"{}")

    monkeypatch.setattr(HttpTransport, "_send", send)
    for name, value in SETTINGS.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("K_SERVICE", "aadaa-api")
    for environment in ("sandbox", "production"):
        monkeypatch.setenv("PLAID_ENV", environment)
        plaid_from_env().disconnect(Secret("access-production-synthetic"))
    assert hosts == ["https://sandbox.plaid.com", "https://production.plaid.com"]


def test_production_treats_a_pretend_bank_as_closed() -> None:
    asked: list[object] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(json.loads(request.content)["access_token"])
        body = b'{"error_code": "INVALID_ACCESS_TOKEN"}'
        return httpx.Response(400, content=body)

    client = httpx.Client(transport=httpx.MockTransport(answer))
    plaid = HttpTransport(PRODUCTION, "synthetic-client", SECRET, client)
    PlaidProvider(plaid).disconnect(Secret(TOKEN))
    with pytest.raises(ConnectionClosed):
        PlaidProvider(plaid).fetch_accounts(Secret(TOKEN))
    assert asked == []
    # A real bank's token stays, whatever Plaid says about it.
    with pytest.raises(KeysRejected):
        PlaidProvider(plaid).disconnect(Secret("access-production-synthetic"))
    # So does a pretend one while the Sandbox is in use.
    with pytest.raises(KeysRejected):
        PlaidProvider(transport(answer)).disconnect(Secret(TOKEN))


def test_holdings_get_the_minute_that_plaid_can_need() -> None:
    waits: dict[str, float] = {}

    def answer(request: httpx.Request) -> httpx.Response:
        waits[request.url.path] = request.extensions["timeout"]["read"]
        return httpx.Response(200, content=b"{}")

    client = httpx.Client(transport=httpx.MockTransport(answer), timeout=10)
    plaid = HttpTransport(SANDBOX, "synthetic-client", SECRET, client)
    for path in ("/item/get", "/investments/holdings/get"):
        plaid.post(path, {})
    assert waits == {"/item/get": 10, "/investments/holdings/get": 90}


@pytest.mark.parametrize("status", [503, None])
def test_a_slow_request_is_not_repeated_at_once(status: int | None) -> None:
    """Three long waits in each round could outlast the worker's time."""
    calls = 0

    def answer(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if status is None:
            raise httpx.ReadTimeout("slow")
        return httpx.Response(status)

    with nullcontext() if status else pytest.raises(OSError):
        transport(answer).post("/investments/holdings/get", {})
    assert calls == 1
