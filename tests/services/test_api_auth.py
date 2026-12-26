from collections.abc import Callable
from datetime import UTC, datetime
from importlib import import_module
from unittest.mock import Mock, patch

import httpx
import pytest
from fastapi.testclient import TestClient
from providers.csv_import import MAX_BYTES
from pydantic import ValidationError
from sqlalchemy.exc import OperationalError

app = import_module("finance_api").app
limits = import_module("finance_api.limits")


def test_private_accounts_require_authentication() -> None:
    response = TestClient(app).get("/v1/accounts")
    assert response.status_code == 401
    assert "no-store" in response.headers["cache-control"]


@pytest.mark.parametrize(
    "override",
    [
        {"exp": 1},
        {"aud": "other"},
        {"iss": "https://other.supabase.co/auth/v1"},
        {"role": "service_role"},
        {"sub": "invalid"},
        {"session_id": None},
        {"is_anonymous": True},
        {"aal": "invalid"},
    ],
)
def test_api_rejects_invalid_claims(
    token: Callable[..., str], override: dict[str, object]
) -> None:
    with TestClient(app) as client:
        result = client.get(
            "/v1/accounts", headers={"Authorization": "Bearer " + token(**override)}
        )
        assert result.status_code == 401


@pytest.mark.parametrize(
    "began",
    [
        # A stolen session can set a password, and that opens others without the email.
        [{"method": "password", "timestamp": 1}, {"method": "totp", "timestamp": 1}],
        [{"method": "password", "timestamp": 1}, {"method": "otp", "timestamp": 1}],
        [{"method": "totp", "timestamp": 1}],
        [],
        None,
        "otp",
    ],
)
def test_only_sessions_that_began_with_an_email_code_are_accepted(
    token: Callable[..., str], began: object
) -> None:
    headers = {"Authorization": "Bearer " + token(amr=began)}
    with TestClient(app) as client:
        assert client.get("/v1/accounts", headers=headers).status_code == 401
        # Everybody may still leave.
        with patch("httpx.post", side_effect=httpx.TimeoutException("private")):
            left = client.post("/v1/auth/sign-out", headers=headers)
        assert left.status_code == 503


@pytest.mark.parametrize("declared", [True, False])
def test_a_large_body_needs_a_sign_in(
    token: Callable[..., str], declared: bool
) -> None:
    """Reading it takes many times its size, and it is read before the sign-in."""

    def send(size: int, access: str | None) -> httpx.Response:
        data = b"[" + b" " * (size - 2) + b"]"
        headers = {"Content-Type": "application/json"}
        if access:
            headers["Authorization"] = "Bearer " + access
        parts = (data[i : i + 9999] for i in range(0, size, 9999))
        answer: httpx.Response = TestClient(app).post(
            "/v1/imports/preview", headers=headers, content=data if declared else parts
        )
        return answer

    assert send(limits.ANYONE, None).status_code == 401
    for access, status in (
        (None, 413),
        ("invalid", 401),
        (token(exp=1), 401),
        (token(amr=[]), 401),
        (token(aal="aal1"), 403),
    ):
        refused = send(limits.ANYONE + 1, access)
        assert refused.status_code == status
        assert "no-store" in refused.headers["cache-control"]
    # Large enough for the largest file, in Base64.
    assert limits.SIGNED_IN > MAX_BYTES * 4 / 3 + 10_000
    # It gets as far as the database, which is not there.
    assert send(limits.SIGNED_IN, token()).status_code == 503
    assert send(limits.SIGNED_IN + 1, token()).status_code == 413


def test_api_signature_and_mfa(token: Callable[..., str]) -> None:
    with TestClient(app) as client:
        bad = token().rsplit(".", 1)[0] + ".AAAA"
        assert (
            client.get(
                "/v1/accounts", headers={"Authorization": "Bearer " + bad}
            ).status_code
            == 401
        )
        headers = {"Authorization": "Bearer " + token(aal="aal1")}
        assert client.get("/v1/accounts", headers=headers).status_code == 403
        path = "/v1/accounts/00000000-0000-0000-0000-000000000001"
        assert client.get(path, headers=headers).status_code == 403
        assert (
            client.patch(path, headers=headers, json={"name": "New"}).status_code == 403
        )
        with patch("httpx.post", side_effect=httpx.TimeoutException("private")):
            result = client.post("/v1/auth/sign-out", headers=headers)
            assert result.status_code == 503
            assert "private" not in result.text


@pytest.mark.parametrize("error", [KeyError("coffee"), OperationalError])
def test_our_own_failure_says_where_but_not_what(
    token: Callable[..., str],
    error: Exception | type[OperationalError],
    caplog: pytest.LogCaptureFixture,
) -> None:
    if not isinstance(error, Exception):
        error = error("SELECT coffee", {}, Exception("coffee"))
    headers = {"Authorization": "Bearer " + token()}
    with (
        TestClient(app) as client,
        patch("finance_api.auth.private_engine", side_effect=error),
    ):
        assert client.get("/v1/accounts", headers=headers).status_code == 503
    (line,) = [r.getMessage() for r in caplog.records if r.levelname == "ERROR"]
    assert type(error).__name__ in line and "auth.py:" in line
    assert "coffee" not in line


@pytest.mark.parametrize(
    ("method", "action"),
    [
        ("POST", ""),
        ("POST", "/00000000-0000-0000-0000-000000000001/archive"),
        ("POST", "/00000000-0000-0000-0000-000000000001/balances"),
        ("GET", "/00000000-0000-0000-0000-000000000001/balances"),
    ],
)
def test_manual_accounts_require_mfa(
    token: Callable[..., str], method: str, action: str
) -> None:
    path = "/v1/accounts" + action
    with TestClient(app) as client:
        assert client.request(method, path).status_code == 401
        headers = {"Authorization": "Bearer " + token(aal="aal1")}
        assert client.request(method, path, headers=headers).status_code == 403


def test_api_balance_date_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    accounts = import_module("finance_api.accounts")
    clock = Mock()
    monkeypatch.setattr(accounts, "datetime", clock)

    def accepts(hour: int, minute: int) -> bool:
        clock.now.return_value = datetime(2026, 3, 1, hour, minute, tzinfo=UTC)
        try:
            accounts.OpeningBalance(amount="1", as_of="2026-03-02")
        except ValidationError:
            return False
        return True

    # March 2 starts in UTC+14 at 10:00 UTC on March 1.
    assert not accepts(9, 59)
    assert accepts(10, 0)


def test_a_passkey_proof_stays_short(token: Callable[..., str]) -> None:
    # Its session has proven nothing yet.
    headers = {
        "Content-Type": "application/json",
        "Authorization": "Bearer " + token(aal="aal1", amr=[{"method": "passkey"}]),
    }
    for size, status in ((limits.ANYONE, 422), (limits.ANYONE + 1, 413)):
        body = b" " * (size - 2) + b"{}"
        answer = TestClient(app).post("/v1/auth/passkey", headers=headers, content=body)
        assert answer.status_code == status
