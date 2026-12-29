"""Rejected requests explain what is wrong without repeating what was sent."""

import logging
import re
from collections.abc import Callable, Iterator
from importlib import import_module
from typing import Annotated, Any, Literal
from unittest.mock import Mock
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

app = import_module("finance_api").app
auth = import_module("finance_api.auth")
configured_bank = import_module("finance_api.linking").configured_bank
handle_errors = import_module("finance_api.errors").handle_errors

ID = str(UUID(int=1))
SECRET = "synthetic-secret"
SCHEMA = app.openapi()


def body_fields() -> Iterator[tuple[str, str, list[str]]]:
    """Every endpoint that takes a body, so new ones are covered when added."""
    for path, methods in SCHEMA["paths"].items():
        for method, operation in methods.items():
            if "requestBody" in operation:
                body = operation["requestBody"]["content"]["application/json"]
                name = body["schema"]["$ref"].rsplit("/", 1)[1]
                fields = SCHEMA["components"]["schemas"][name]["properties"]
                # Every variable in a path is an ID.
                url = re.sub(r"\{\w+\}", ID, path)
                yield method.upper(), url, list(fields)


BODIES = list(body_fields())
ENDPOINTS = [(method, path) for method, path, _ in BODIES]
RENAME = "/v1/accounts/" + ID


@pytest.fixture
def database() -> Iterator[Mock]:
    """Pass the sign-in checks, and record any use of the database or the bank."""
    conn = Mock()
    app.dependency_overrides[auth.verify] = lambda: auth.Claims(
        "synthetic", UUID(int=1), UUID(int=101), "aal2", True, True, None
    )
    app.dependency_overrides[auth.authorized] = lambda: (conn, UUID(int=11))
    # Endpoints that call the bank open their own transactions instead.
    app.dependency_overrides[auth.require_mfa] = lambda: conn.claims
    app.dependency_overrides[configured_bank] = lambda: conn.bank
    yield conn
    app.dependency_overrides.clear()


def send(method: str, path: str, body: bytes, **headers: str) -> Any:
    # The default client would raise server errors instead of returning a 500.
    client = TestClient(app, raise_server_exceptions=False)
    kind = {"Content-Type": "application/json"}
    return client.request(method, path, content=body, headers=kind | headers)


def rejected(
    caplog: pytest.LogCaptureFixture, method: str, path: str, body: bytes
) -> list[dict[str, Any]]:
    with caplog.at_level(logging.DEBUG):
        response = send(method, path, body)
    assert response.status_code == 422, response.text
    assert "no-store" in response.headers["cache-control"]
    assert SECRET not in response.text + caplog.text
    errors: list[dict[str, Any]] = response.json()["detail"]
    assert errors and all(set(error) == {"type", "loc", "msg"} for error in errors)
    return errors


def test_every_body_endpoint_is_found() -> None:
    assert ("PATCH", RENAME) in ENDPOINTS
    assert ("POST", "/v1/accounts") in ENDPOINTS
    assert ("POST", RENAME + "/balances") in ENDPOINTS
    assert ("PUT", f"/v1/transactions/{ID}/category") in ENDPOINTS
    assert ("PUT", f"/v1/transactions/{ID}/left-out") in ENDPOINTS
    assert ("PUT", "/v1/transactions/categories") in ENDPOINTS
    assert ("POST", "/v1/transactions/categories/preview") in ENDPOINTS
    assert ("POST", "/v1/transactions/download") in ENDPOINTS
    assert ("PUT", f"/v1/transfers/{ID}/{ID}") in ENDPOINTS
    assert ("PUT", f"/v1/transactions/{ID}/category-rule") in ENDPOINTS
    assert ("POST", f"/v1/transactions/{ID}/category-rule/preview") in ENDPOINTS
    assert ("PUT", f"/v1/category-rules/{ID}") in ENDPOINTS
    assert ("POST", "/v1/imports/preview") in ENDPOINTS
    assert ("POST", f"/v1/imports/{ID}/confirm") in ENDPOINTS
    assert ("POST", "/v1/me/confirmations") in ENDPOINTS
    assert ("POST", "/v1/me/export") in ENDPOINTS
    assert ("POST", "/v1/auth/passkey") in ENDPOINTS
    assert ("POST", "/v1/me/passkeys") in ENDPOINTS
    assert ("POST", "/v1/connections") in ENDPOINTS
    assert ("POST", "/v1/connections/link-token") in ENDPOINTS
    assert ("POST", f"/v1/connections/{ID}/investments") in ENDPOINTS


@pytest.mark.parametrize("number", ["NaN", "Infinity", "-Infinity"])
@pytest.mark.parametrize(("method", "path", "fields"), BODIES)
def test_numbers_that_json_does_not_allow(
    database: Mock,
    caplog: pytest.LogCaptureFixture,
    method: str,
    path: str,
    fields: list[str],
    number: str,
) -> None:
    rejected(caplog, method, path, number.encode())
    for field in [*fields, "unknown"]:
        body = f'{{"{field}": {number}, "other": "{SECRET}"}}'
        errors = rejected(caplog, method, path, body.encode())
        # A choice between types adds which of them it was.
        assert ["body", field] in [error["loc"][:2] for error in errors]
    assert not database.mock_calls


@pytest.mark.parametrize(
    "body",
    [
        f'{{"name": "{SECRET}'.encode(),
        f'{{"name": "{SECRET}"'.encode(),
        f'{{"name": "{SECRET}\xff"}}'.encode("latin-1"),
        f'{{"name": "{SECRET}"}}'.encode("utf-16")[:-1],
        f'{{"name": "{SECRET}", "size": {"9" * 5000}}}'.encode(),
        f'{{"name": "{SECRET}", "deep": {"[" * 60_000}'.encode(),
    ],
    ids=["cut text", "cut object", "latin-1", "cut utf-16", "long number", "deep"],
)
@pytest.mark.parametrize(("method", "path"), ENDPOINTS)
def test_unreadable_json(
    database: Mock,
    caplog: pytest.LogCaptureFixture,
    method: str,
    path: str,
    body: bytes,
) -> None:
    (error,) = rejected(caplog, method, path, body)
    assert error["type"] == "json_invalid" and error["loc"][0] == "body"
    assert not database.mock_calls


def test_messages_leave_out_submitted_values(
    database: Mock, caplog: pytest.LogCaptureFixture
) -> None:
    # Half of a surrogate pair is valid in JSON text but cannot be sent back.
    for body in (rb'{"name": "\ud800"}', rb'{"name": "New", "\ud800": 1}'):
        rejected(caplog, "PATCH", RENAME, body)
    # Pydantic's own message would quote the first invalid character.
    errors = rejected(
        caplog, "POST", "/v1/accounts", f'{{"request_id": "{SECRET}"}}'.encode()
    )
    (error,) = [error for error in errors if error["loc"] == ["body", "request_id"]]
    assert error["msg"] == "Input should be a valid UUID"
    response = send("GET", RENAME + "/balances?start=" + SECRET, b"")
    assert response.status_code == 422
    assert SECRET not in response.text
    assert "YYYY-MM-DD" in response.json()["detail"][0]["msg"]
    assert not database.mock_calls


class Cash(BaseModel):
    kind: Literal["cash"]


class Card(BaseModel):
    kind: Literal["card"]


def test_choice_between_shapes_leaves_out_submitted_values() -> None:
    later = FastAPI()
    handle_errors(later)

    @later.post("/later")
    def endpoint(body: Annotated[Cash | Card, Field(discriminator="kind")]) -> None:
        pytest.fail("accepted an unknown kind")

    response = TestClient(later).post("/later", json={"kind": SECRET})
    assert response.status_code == 422
    assert SECRET not in response.text


@pytest.mark.parametrize(("method", "path"), ENDPOINTS)
def test_sign_in_is_checked_first(
    token: Callable[..., str], method: str, path: str
) -> None:
    body = b'{"name": NaN}'
    assert send(method, path, body).status_code == 401
    partial = "Bearer " + token(aal="aal1")
    # This one is only for sessions that began with a passkey.
    expected = 401 if path == "/v1/auth/passkey" else 403
    assert send(method, path, body, Authorization=partial).status_code == expected


def test_other_errors_are_unchanged() -> None:
    response = send("GET", "/v1/missing", b"")
    assert (response.status_code, response.json()) == (404, {"detail": "Not Found"})


def test_published_error_format() -> None:
    error = SCHEMA["components"]["schemas"]["ValidationError"]
    assert set(error["properties"]) == {"type", "loc", "msg"}
