"""Receive Plaid's webhooks. The rules are in docs/adr/0018-bank-events-and-jobs.md.

This is an app of its own, so that the public API never has the endpoint and this one
never has the API's access to private data.
"""

import asyncio
import hashlib
import hmac
import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated

import jwt
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from financial_core.jobs import JobCause
from providers.contracts import EventKind, ProviderError
from providers.plaid import WebhookKey, webhook_event
from service_runtime import create_app
from service_runtime.logs import describe
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError

from database.jobs import receive_event

from .limits import BODY_SECONDS

PROVIDER = "plaid"
# Plaid's documentation asks to reject a webhook that is older than this.
OLDEST = 5 * 60
CLOCK_SKEW = 60
LARGEST_BODY = 64 * 1024
# Fetch a known key again after a day, to notice when Plaid retires it.
KEEP_KEY = 24 * 60 * 60
# If that fails, keep using it for up to a week.
DROP_KEY = 7 * KEEP_KEY
# Anyone can name an unknown key. Do not let them use up our requests to Plaid.
LOOKUPS_PER_MINUTE = 10
CAUSES = {
    EventKind.CHANGED: JobCause.EVENT,
    EventKind.REPAIRED: JobCause.REPAIRED,
}

logger = logging.getLogger(__name__)
type KeyLookup = Callable[[str], WebhookKey | None]


class Rejected(Exception):
    """Not a current webhook from Plaid. The text never quotes the request."""


class KeysUnavailable(Exception):
    """The signature cannot be checked now, so Plaid should send the webhook again."""


@dataclass(frozen=True)
class _Key:
    public: jwt.PyJWK
    expired_at: int | None
    fetched_at: float


class Verifier:
    def __init__(self, lookup: KeyLookup) -> None:
        self._lookup = lookup
        self._keys: dict[str, _Key] = {}
        self._lookups: deque[float] = deque(maxlen=LOOKUPS_PER_MINUTE)
        self._lock = threading.Lock()

    def verify(self, token: str | None, body: bytes) -> None:
        """Follow https://plaid.com/docs/api/webhooks/webhook-verification/."""
        if token is None:
            raise Rejected("unsigned")
        try:
            header = jwt.get_unverified_header(token)
            key_id = header.get("kid")
            if header.get("alg") != "ES256" or not isinstance(key_id, str):
                raise Rejected("unexpected signature type")
            key = self._key(key_id)
            claims = jwt.decode(
                token,
                key.public,
                algorithms=["ES256"],
                leeway=CLOCK_SKEW,
                options={"require": ["iat", "request_body_sha256"]},
            )
        except jwt.PyJWTError:
            raise Rejected("invalid signature") from None
        issued, digest = claims["iat"], claims["request_body_sha256"]
        if type(issued) is not int or not isinstance(digest, str):
            raise Rejected("invalid claims")
        if time.time() - issued > OLDEST:
            raise Rejected("too old")
        if key.expired_at is not None and issued >= key.expired_at:
            raise Rejected("signed with a retired key")
        actual = hashlib.sha256(body).hexdigest()
        if not hmac.compare_digest(actual.encode(), digest.encode(errors="replace")):
            raise Rejected("changed body")

    def _key(self, key_id: str) -> _Key:
        known = self._keys.get(key_id)
        if known is not None and time.time() - known.fetched_at < KEEP_KEY:
            return known
        # One lookup at a time, so that webhooks that arrive together share it.
        with self._lock:
            newer = self._keys.get(key_id)
            if newer is not None and newer is not known:
                return newer
            try:
                return self._fetch(key_id)
            except KeysUnavailable:
                if known is None or time.time() - known.fetched_at >= DROP_KEY:
                    raise
                return known

    def _fetch(self, key_id: str) -> _Key:
        now = time.time()
        if len(self._lookups) == LOOKUPS_PER_MINUTE and now - self._lookups[0] < 60:
            raise KeysUnavailable
        self._lookups.append(now)
        try:
            found = self._lookup(key_id)
            if found is None:
                raise Rejected("unknown key")
            public = jwt.PyJWK.from_dict(found.jwk, algorithm="ES256")
        except ProviderError, jwt.PyJWTError:
            raise KeysUnavailable from None
        key = self._keys[key_id] = _Key(public, found.expired_at, now)
        return key


async def _body(request: Request) -> bytes:
    body = bytearray()
    try:
        async with asyncio.timeout(BODY_SECONDS):
            async for chunk in request.stream():
                body += chunk
                if len(body) > LARGEST_BODY:
                    raise HTTPException(413, "Too large")
    except TimeoutError:
        raise HTTPException(408, "Too slow") from None
    return bytes(body)


def create_receiver(engine: Engine, lookup: KeyLookup) -> FastAPI:
    """Build the app. The engine logs in as database.provision_worker.RECEIVER."""
    app = create_app("Finance webhooks")
    verifier = Verifier(lookup)

    # Plaid sends again after 408, 425, 429 and 5xx, but not after other 4xx codes.
    @app.post("/webhooks/plaid", status_code=204)
    def plaid(
        body: Annotated[bytes, Depends(_body)],
        plaid_verification: Annotated[str | None, Header()] = None,
    ) -> None:
        try:
            verifier.verify(plaid_verification, body)
        except Rejected as error:
            logger.warning("Rejected a webhook: %s", error)
            raise HTTPException(401, "Invalid webhook") from None
        except KeysUnavailable:
            logger.warning("Could not check a webhook")
            raise HTTPException(503, "Try again later") from None
        event = webhook_event(body)
        if event is None:
            return
        try:
            receive_event(engine, PROVIDER, event.connection_id, CAUSES[event.kind])
        except (SQLAlchemyError, PermissionError) as error:
            logger.error("Could not store an event: %s", describe(error))
            raise HTTPException(503, "Try again later") from None

    return app
