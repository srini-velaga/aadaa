"""Refuse large and slow requests before anything reads them."""

import asyncio

from fastapi import HTTPException
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .auth import require_mfa, verify

# FastAPI parses a body before it checks the sign-in, and parsed JSON can take 30 times
# the memory. The service has 512 MB and answers 10 requests at a time.
ANYONE = 64 * 1024
# The largest CSV file is 1 MB, which Base64 makes a third longer.
SIGNED_IN = 1_500_000
# The website and Plaid send a body in one go. A slower one would hold one of the few
# requests that the service answers at a time, and Google bills for the wait.
BODY_SECONDS = 10
# Signing in allows no more here, because these are a few short values.
SHORT = {"/v1/auth/passkey", "/v1/browser-errors", "/v1/page-openings"}


def _limit(headers: Headers) -> int:
    scheme, _, token = headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer":
        return ANYONE
    # Refuses like any endpoint, so that an expired session leads back to the sign-in.
    require_mfa(verify(token))
    return SIGNED_IN


async def _refuse(
    error: HTTPException, scope: Scope, receive: Receive, send: Send
) -> None:
    refused = JSONResponse({"detail": error.detail}, error.status_code, error.headers)
    refused.headers["Cache-Control"] = "private, no-store"
    await refused(scope, receive, send)


class BodyLimit:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        limit, body, more = ANYONE, bytearray(), True
        started = asyncio.get_running_loop().time()
        while more:
            try:
                async with asyncio.timeout_at(started + BODY_SECONDS):
                    message = await receive()
            except TimeoutError:
                refusal = HTTPException(408, "The request took too long to arrive")
                await _refuse(refusal, scope, receive, send)
                return
            if message["type"] != "http.request":
                # The caller has gone.
                return
            body += message.get("body", b"")
            more = message.get("more_body", False)
            if len(body) <= limit:
                continue
            try:
                if scope["path"] not in SHORT:
                    limit = _limit(headers)
                if len(body) > limit:
                    raise HTTPException(413, "The request is too large")
            except HTTPException as error:
                await _refuse(error, scope, receive, send)
                return
        pending: list[Message] = [{"type": "http.request", "body": bytes(body)}]

        async def replay() -> Message:
            return pending.pop() if pending else await receive()

        await self.app(scope, replay, send)
