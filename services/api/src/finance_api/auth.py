"""Verify Supabase access tokens against a pinned project public key."""

import logging
import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID

import httpx
import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from service_runtime.logs import describe
from sqlalchemy import Connection
from sqlalchemy.exc import SQLAlchemyError

from database.private import (
    InactiveSession,
    NoAccess,
    private_engine,
    verified_transaction,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Claims:
    issuer: str
    subject: UUID
    session: UUID
    aal: str
    # Whether this session began with a code by email.
    by_email: bool
    # Whether it says that it began with a passkey. Only the database knows the proof.
    by_passkey: bool
    # When this session last entered an authenticator code. None if it is not known.
    code_at: datetime | None


def unauthorized(detail: str = "Invalid session") -> HTTPException:
    return HTTPException(401, detail, headers={"WWW-Authenticate": "Bearer"})


def bearer(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
    ],
) -> str:
    if not credentials:
        raise unauthorized()
    return credentials.credentials


Token = Annotated[str, Depends(bearer)]


def _methods(data: dict[str, Any]) -> list[tuple[Any, Any]]:
    """Read Supabase's list of sign-in methods, each with the time it was last used."""
    listed = data.get("amr")
    return [
        (method.get("method"), method.get("timestamp"))
        for method in (listed if isinstance(listed, list) else ())
        if isinstance(method, dict)
    ]


def _code_at(methods: list[tuple[Any, Any]]) -> datetime | None:
    times = [time for name, time in methods if name == "totp"]
    if len(times) != 1 or type(times[0]) is not int:
        return None
    return datetime.fromtimestamp(times[0], UTC)


def verify(token: Token) -> Claims:
    try:
        issuer = os.environ["SUPABASE_ISSUER"]
        if not re.fullmatch(r"https://[a-z0-9-]+\.supabase\.co/auth/v1", issuer):
            raise ValueError
        key = jwt.PyJWK.from_json(os.environ["SUPABASE_PUBLIC_JWK"])
        if key.algorithm_name != "ES256" or not key.key_id:
            raise ValueError
    except KeyError, ValueError, jwt.PyJWTError, TypeError:
        raise HTTPException(503, "Authentication unavailable") from None
    try:
        if jwt.get_unverified_header(token).get("kid") != key.key_id:
            raise ValueError
        data = jwt.decode(
            token,
            key,
            algorithms=["ES256"],
            issuer=issuer,
            audience="authenticated",
            options={
                "strict_aud": True,
                "require": ["sub", "exp", "iat", "session_id", "aal"],
            },
        )
        if (
            data.get("role") != "authenticated"
            or data.get("is_anonymous") is not False
            or data["aal"] not in ("aal1", "aal2")
            or not isinstance(data["session_id"], str)
        ):
            raise ValueError
        methods = _methods(data)
        names = [name for name, _ in methods]
        return Claims(
            issuer,
            UUID(data["sub"]),
            UUID(data["session_id"]),
            data["aal"],
            "otp" in names and "password" not in names,
            "passkey" in names and "password" not in names,
            _code_at(methods),
        )
    except jwt.PyJWTError, ValueError, TypeError, OverflowError, OSError:
        raise unauthorized() from None


Verified = Annotated[Claims, Depends(verify)]


def require_mfa(claims: Verified) -> Claims:
    # Whoever steals a session can set a password and add an authenticator with it. They
    # must not open new sessions, or signing out everywhere would not end the theft.
    if not claims.by_email and not claims.by_passkey:
        raise unauthorized()
    # A passkey is both steps in one, ADR 0036. Whoever opens a transaction for this
    # session passes by_passkey on, so that one without a proof opens nothing.
    if claims.aal != "aal2" and not claims.by_passkey:
        raise HTTPException(403, "MFA required")
    return claims


MfaClaims = Annotated[Claims, Depends(require_mfa)]


@contextmanager
def private_transaction(claims: Claims) -> Iterator[tuple[Connection, UUID]]:
    """Check the session and act as its owner until the block ends.

    Most endpoints take accounts.Access instead, which is one of these for the whole
    request.
    """
    try:
        with verified_transaction(
            private_engine(),
            claims.issuer,
            claims.subject,
            claims.session,
            by_passkey=claims.by_passkey,
        ) as context:
            yield context
    except NoAccess:
        # The website tells this person what to do, see ADR 0015.
        raise unauthorized("No access yet") from None
    except InactiveSession:
        raise unauthorized() from None
    except (SQLAlchemyError, PermissionError, KeyError, ValueError) as error:
        logger.error("Private data unavailable: %s", describe(error))
        raise HTTPException(503, "Private data unavailable") from None


def authorized(claims: MfaClaims) -> Iterator[tuple[Connection, UUID]]:
    with private_transaction(claims) as context:
        yield context


def sign_out(token: Token, claims: Verified) -> None:
    # A user must also be able to leave an incomplete MFA flow.
    try:
        response = httpx.post(
            f"{claims.issuer}/logout",
            params={"scope": "local"},
            headers={
                "Authorization": f"Bearer {token}",
                "apikey": os.environ["SUPABASE_PUBLISHABLE_KEY"],
            },
            timeout=5,
            trust_env=False,
        )
        if response.status_code in (401, 403):
            raise unauthorized()
        response.raise_for_status()
    except httpx.HTTPError, KeyError, ValueError:
        raise HTTPException(503, "Sign-out unavailable") from None
