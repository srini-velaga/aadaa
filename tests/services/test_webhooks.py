"""Only current, signed webhooks are accepted. Keys are generated for each test."""

import hashlib
import json
import logging
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from importlib import import_module
from typing import Any
from unittest.mock import MagicMock

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from providers.contracts import ProviderUnavailable
from providers.plaid import WebhookKey
from sqlalchemy.exc import OperationalError

webhooks = import_module("finance_api.webhooks")
BODY = b'{\n  "webhook_type": "TRANSACTIONS",\n  "item_id": "synthetic-item"\n}'


class Plaid:
    """Signs webhooks like Plaid, and answers the lookup of the public key."""

    def __init__(self) -> None:
        self.private = ec.generate_private_key(ec.SECP256R1())
        public = json.loads(
            jwt.algorithms.ECAlgorithm.to_jwk(self.private.public_key())
        )
        self.jwk = public | {"kid": "key-1", "alg": "ES256", "use": "sig"}
        self.expired_at: int | None = None
        self.asked: list[str] = []
        self.down = False

    def lookup(self, key_id: str) -> WebhookKey | None:
        self.asked.append(key_id)
        if self.down:
            raise ProviderUnavailable
        return WebhookKey(self.jwk, self.expired_at) if key_id == "key-1" else None

    def sign(
        self,
        body: bytes = BODY,
        age: float = 0,
        key_id: str = "key-1",
        key: Any = None,
        algorithm: str = "ES256",
        **changes: object,
    ) -> str:
        claims = {
            "iat": int(time.time() - age),
            "request_body_sha256": hashlib.sha256(body).hexdigest(),
        } | changes
        return jwt.encode(
            {name: value for name, value in claims.items() if value is not None},
            self.private if key is None else key,
            algorithm=algorithm,
            headers={"kid": key_id},
        )


@pytest.fixture
def plaid() -> Plaid:
    return Plaid()


@pytest.fixture
def received(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Stands in for the database."""
    store = MagicMock()
    monkeypatch.setattr(webhooks, "receive_event", store)
    return store


@pytest.fixture
def client(plaid: Plaid, received: MagicMock) -> TestClient:
    return TestClient(webhooks.create_receiver(MagicMock(), plaid.lookup))


def event(code: str = "SYNC_UPDATES_AVAILABLE", kind: str = "TRANSACTIONS") -> bytes:
    payload = {"webhook_type": kind, "webhook_code": code, "item_id": "synthetic-item"}
    return json.dumps(payload, indent=2).encode()


def send(client: TestClient, body: bytes, token: str | None) -> int:
    headers = {} if token is None else {"Plaid-Verification": token}
    response = client.post("/webhooks/plaid", content=body, headers=headers)
    status: int = response.status_code
    return status


@pytest.mark.parametrize(
    ("kind", "code", "cause"),
    [
        ("TRANSACTIONS", "SYNC_UPDATES_AVAILABLE", "event"),
        ("HOLDINGS", "DEFAULT_UPDATE", "event"),
        ("ITEM", "ERROR", "event"),
        ("ITEM", "USER_PERMISSION_REVOKED", "event"),
        ("ITEM", "LOGIN_REPAIRED", "repaired"),
    ],
)
def test_a_signed_event_is_stored(
    client: TestClient,
    plaid: Plaid,
    received: MagicMock,
    kind: str,
    code: str,
    cause: str,
) -> None:
    body = event(code, kind)
    for age in (0, 290, -30):
        assert send(client, body, plaid.sign(body, age=age)) == 204
    assert [call.args[1:] for call in received.call_args_list] == [
        ("plaid", "synthetic-item", cause)
    ] * 3
    assert plaid.asked == ["key-1"], "The key should be cached"


@pytest.mark.parametrize(
    "body",
    [
        event("DEFAULT_UPDATE"),
        event("PENDING_DISCONNECT", "ITEM"),
        event().replace(b"item_id", b"other"),
        b"[]",
        b"not json",
    ],
)
def test_other_signed_webhooks_cause_no_work(
    client: TestClient, plaid: Plaid, received: MagicMock, body: bytes
) -> None:
    assert send(client, body, plaid.sign(body)) == 204
    received.assert_not_called()


OTHER_KEY = ec.generate_private_key(ec.SECP256R1())


@pytest.mark.parametrize(
    "token",
    [
        lambda plaid: None,
        lambda plaid: "",
        lambda plaid: "not.a.token",
        lambda plaid: plaid.sign(event(), key=OTHER_KEY),
        lambda plaid: plaid.sign(event(), key_id="unknown"),
        lambda plaid: plaid.sign(event(), key="s" * 64, algorithm="HS256"),
        lambda plaid: plaid.sign(event(), key="", algorithm="none"),
        lambda plaid: plaid.sign(event() + b" "),
        lambda plaid: plaid.sign(event(), age=310),
        lambda plaid: plaid.sign(event(), age=-120),
        lambda plaid: plaid.sign(event(), iat=None),
        lambda plaid: plaid.sign(event(), iat=True),
        lambda plaid: plaid.sign(event(), request_body_sha256=None),
        lambda plaid: plaid.sign(event(), request_body_sha256=5),
        lambda plaid: plaid.sign(event(), request_body_sha256="\u00e9"),
    ],
    ids=[
        "unsigned",
        "empty",
        "not a token",
        "another key",
        "unknown key",
        "shared secret",
        "no signature",
        "changed body",
        "old",
        "from the future",
        "no time",
        "time is not a number",
        "no body hash",
        "body hash is a number",
        "body hash is not hex",
    ],
)
def test_invalid_or_stale_webhooks_cause_no_work(
    client: TestClient,
    plaid: Plaid,
    received: MagicMock,
    caplog: pytest.LogCaptureFixture,
    token: Callable[[Plaid], str | None],
) -> None:
    # Plaid does not repeat a webhook after a 401.
    assert send(client, event(), token(plaid)) == 401
    received.assert_not_called()
    assert "synthetic-item" not in caplog.text


def test_a_retired_key_signs_nothing_new(
    client: TestClient, plaid: Plaid, received: MagicMock
) -> None:
    plaid.expired_at = int(time.time()) - 60
    assert send(client, event(), plaid.sign(event())) == 401
    received.assert_not_called()
    # It was still valid when this one was sent.
    assert send(client, event(), plaid.sign(event(), age=90)) == 204


def test_a_key_is_checked_again_after_a_day(
    client: TestClient, plaid: Plaid, monkeypatch: pytest.MonkeyPatch
) -> None:
    for _ in range(2):
        assert send(client, event(), plaid.sign(event())) == 204
    assert plaid.asked == ["key-1"]
    monkeypatch.setattr(webhooks, "KEEP_KEY", 0)
    assert send(client, event(), plaid.sign(event())) == 204
    assert plaid.asked == ["key-1", "key-1"]


def test_plaid_is_asked_to_repeat_what_cannot_be_checked_or_stored(
    client: TestClient,
    plaid: Plaid,
    received: MagicMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    plaid.down = True
    assert send(client, event(), plaid.sign(event())) == 503
    received.assert_not_called()
    plaid.down = False
    received.side_effect = OperationalError("synthetic statement", {}, Exception())
    with caplog.at_level(logging.DEBUG):
        assert send(client, event(), plaid.sign(event())) == 503
    assert "synthetic statement" not in caplog.text
    received.side_effect = None
    assert send(client, event(), plaid.sign(event())) == 204


def test_unknown_keys_cannot_use_up_our_requests_to_plaid(
    client: TestClient, plaid: Plaid
) -> None:
    assert send(client, event(), plaid.sign(event())) == 204
    for number in range(30):
        send(client, event(), plaid.sign(event(), key_id=f"made-up-{number}"))
    assert len(plaid.asked) == webhooks.LOOKUPS_PER_MINUTE
    # A key that is known already keeps working.
    assert send(client, event(), plaid.sign(event())) == 204


def test_a_known_key_outlasts_a_flood_or_an_outage(
    client: TestClient, plaid: Plaid, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert send(client, event(), plaid.sign(event())) == 204
    monkeypatch.setattr(webhooks, "KEEP_KEY", 0)
    plaid.down = True
    assert send(client, event(), plaid.sign(event())) == 204
    for number in range(webhooks.LOOKUPS_PER_MINUTE):
        send(client, event(), plaid.sign(event(), key_id=f"made-up-{number}"))
    plaid.down = False
    plaid.asked.clear()
    assert send(client, event(), plaid.sign(event())) == 204
    assert not plaid.asked
    # That does not last forever, because the key may have been retired.
    monkeypatch.setattr(webhooks, "DROP_KEY", 0)
    assert send(client, event(), plaid.sign(event())) == 503


def test_webhooks_at_the_same_time_share_one_lookup(plaid: Plaid) -> None:
    def slow(key_id: str) -> WebhookKey | None:
        time.sleep(0.05)
        return plaid.lookup(key_id)

    verifier = webhooks.Verifier(slow)
    token = plaid.sign(event())
    with ThreadPoolExecutor(20) as pool:
        list(pool.map(lambda _: verifier.verify(token, event()), range(20)))
    assert plaid.asked == ["key-1"]


def test_a_large_body_is_refused(client: TestClient, plaid: Plaid) -> None:
    body = b" " * (webhooks.LARGEST_BODY + 1)
    assert send(client, body, plaid.sign(body)) == 413
    assert not plaid.asked


def test_the_public_api_has_no_webhook_endpoint() -> None:
    app = import_module("finance_api").app
    assert TestClient(app).post("/webhooks/plaid").status_code == 404
    assert not [path for path in app.openapi()["paths"] if "webhook" in path]


def test_the_receiver_has_no_other_endpoint(client: TestClient) -> None:
    paths = client.get("/openapi.json").json()["paths"]
    assert set(paths) == {"/health", "/healthz", "/readyz", "/webhooks/plaid"}
