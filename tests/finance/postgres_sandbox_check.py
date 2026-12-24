"""Run the Plaid Sandbox check against a stand-in. Run by make check-database.

The real one needs keys, so CI cannot run it. This one finds steps that trip over what
earlier steps left behind. How Plaid itself answers stays for the real one.
"""

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
from finance_api import app
from finance_api.linking import Bank, configured_bank
from postgres import admin  # noqa: F401
from postgres_linking import (  # noqa: F401
    CARD,
    CHECKING,
    HOLDINGS,
    SECRET,
    WEBHOOK,
    FakePlaid,
    Item,
    deliver,
    keys,
    send,
)
from postgres_overview import owners  # noqa: F401
from providers.plaid import PlaidProvider
from providers.plaid_http import SANDBOX, HttpTransport
from sandbox_plaid import Recorder, Report, test_plaid_sandbox

from database.credentials import KeyRing

__all__ = ["test_plaid_sandbox"]


@dataclass
class FakeSandbox(FakePlaid):
    """FakePlaid with the endpoints that only the Sandbox has."""

    securities: list[dict[str, Any]] = field(default_factory=list)
    takes_custom_users: bool = True

    def answer(self, request: httpx.Request) -> httpx.Response:
        path, body = request.url.path, json.loads(request.content)
        if path == "/sandbox/public_token/create":
            return self.create(body)
        if path == "/sandbox/item/reset_login":
            self.items[body["access_token"]].error = "ITEM_LOGIN_REQUIRED"
            return self.reply(reset_login=True)
        if path == "/transactions/sync" and body.get("cursor") == "not-a-cursor":
            return self.refuse("INVALID_FIELD")
        reply = super().answer(request)
        if reply.status_code != 200:
            return reply
        found = reply.json()
        if path == HOLDINGS:
            found["securities"] = self.securities
        elif path == "/transactions/sync":
            for purchase in found["added"]:
                [first, *_] = self.items[body["access_token"]].accounts
                purchase["account_id"] = first["account_id"]
        return self.reply(**found)

    def create(self, body: dict[str, Any]) -> httpx.Response:
        options = body.get("options", {})
        shapes = [CHECKING, CARD]
        if options and not self.takes_custom_users:
            return self.refuse("INVALID_CREDENTIALS")
        if options:
            assert options["override_username"] == "user_custom"
            custom = json.loads(options["override_password"])["override_accounts"]
            shapes = [shape(number, made) for number, made in enumerate(custom)]
        signed_in = self.sign_in(*shapes, institution=body["institution_id"])
        item = self.waiting[signed_in["public_token"]]
        item.consented = item.products = set(body["initial_products"])
        if options:
            for number, made in enumerate(custom):
                for held in made.get("holdings", []):
                    self.hold(item, f"custom-{number}", held)
        return self.reply(public_token=signed_in["public_token"])

    def hold(self, item: Item, account_id: str, held: dict[str, Any]) -> None:
        security = held["security"]
        ticker = security["ticker_symbol"]
        price, quantity = held["institution_price"], held["quantity"]
        self.securities.append(
            {
                "security_id": ticker,
                "name": security["name"],
                "ticker_symbol": ticker,
                "type": "cash" if ticker.startswith("CUR:") else "equity",
                "iso_currency_code": security["currency"],
            }
        )
        item.holdings.append(
            {
                "account_id": account_id,
                "security_id": ticker,
                "quantity": quantity,
                "institution_price": price,
                "institution_price_as_of": held["institution_price_as_of"],
                "institution_value": quantity * price,
                "iso_currency_code": held["currency"],
            }
        )


def shape(number: int, made: dict[str, Any]) -> dict[str, Any]:
    """Turn a custom user's account into one that Plaid's API would return."""
    return {
        "account_id": f"custom-{number}",
        "name": made["meta"]["name"],
        "mask": f"000{number}",
        "type": made["type"],
        "subtype": made["subtype"],
        "balances": {
            "current": made["starting_balance"],
            "available": None,
            "iso_currency_code": "USD",
        },
    }


@pytest.fixture
def sandbox() -> FakeSandbox:
    return FakeSandbox()


@pytest.fixture
def plaid(sandbox: FakeSandbox) -> Recorder:
    client = httpx.Client(transport=httpx.MockTransport(sandbox.answer))
    return Recorder(
        HttpTransport(SANDBOX, "synthetic-client", SECRET, client, pauses=(0,))
    )


@pytest.fixture
def bank(plaid: Recorder, keys: KeyRing) -> Iterator[Bank]:  # noqa: F811
    bank = Bank(PlaidProvider(plaid, WEBHOOK), keys)
    app.dependency_overrides[configured_bank] = lambda: bank
    yield bank
    del app.dependency_overrides[configured_bank]


@pytest.mark.parametrize(
    ("trouble", "reported"),
    [
        ({"takes_custom_users": False}, "It stopped at line"),
        ({"down": {HOLDINGS}}, "Holdings are saved (failed)"),
    ],
)
def test_one_run_shows_everything(
    trouble: dict[str, Any],
    reported: str,
    sandbox: FakeSandbox,
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A step that fails or stops early does not keep the later ones from running."""
    for name, value in trouble.items():
        setattr(sandbox, name, value)
    names = ("admin", "owners", "plaid", "bank", "send", "deliver")
    fixtures = {name: request.getfixturevalue(name) for name in names}
    # Only now, because starting the database waits as well.
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    with pytest.raises(pytest.fail.Exception, match=re.escape(reported)):
        test_plaid_sandbox(**fixtures)
    shown = capsys.readouterr().out
    assert "A link token opens to add investments at Robinhood" in shown
    assert not re.search("(access|public|link)-sandbox|" + SECRET, shown)


def test_only_our_own_words_are_repeated(capsys: pytest.CaptureFixture[str]) -> None:
    def stop(error: BaseException) -> None:
        raise error

    report = Report()
    report.attempt(lambda: stop(ValueError("a whole row")))
    report.attempt(lambda: stop(AssertionError("Our own words")))
    report.attempt(lambda: stop(AssertionError()))
    first, second, third = report.failed
    assert first.endswith("ValueError") and third.endswith("AssertionError")
    assert second.endswith("Our own words")
    assert "a whole row" not in capsys.readouterr().out
