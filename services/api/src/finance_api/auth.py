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

from database.private import InactiveSession, private_engine, verified_transaction

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Claims:
    issuer: str
    subject: UUID
    session: UUID
    aal: str
    # When this session last entered an authenticator code. None if it is not known, or
    # if the session did not begin with a code by email.
    code_at: datetime | None


def unauthorized() -> HTTPException:
    return HTTPException(401, "Invalid session", headers={"WWW-Authenticate": "Bearer"})


def bearer(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
    ],
) -> str:
    if not credentials:
        raise unauthorized()
    return credentials.credentials


Token = Annotated[str, Depends(bearer)]


def _code_at(data: dict[str, Any]) -> datetime | None:
    """Read Supabase's list of sign-in methods, each with the time it was last used."""
    listed = data.get("amr")
    methods = [
        (method.get("method"), method.get("timestamp"))
        for method in (listed if isinstance(listed, list) else ())
        if isinstance(method, dict)
    ]
    times = [time for name, time in methods if name == "totp"]
    # A stolen session can set a password, and so begin another without the email.
    if "otp" not in [name for name, _ in methods]:
        return None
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
        return Claims(
            issuer,
            UUID(data["sub"]),
            UUID(data["session_id"]),
            data["aal"],
            _code_at(data),
        )
    except jwt.PyJWTError, ValueError, TypeError, OverflowError, OSError:
        raise unauthorized() from None


Verified = Annotated[Claims, Depends(verify)]


def require_mfa(claims: Verified) -> Claims:
    if claims.aal != "aal2":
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
            private_engine(), claims.issuer, claims.subject, claims.session
        ) as context:
            yield context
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
