from collections.abc import Callable
from datetime import UTC, datetime
from importlib import import_module
from unittest.mock import Mock, patch

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.exc import OperationalError

app = import_module("finance_api").app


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
