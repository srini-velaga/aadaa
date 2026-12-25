"""Refuse large requests before anything reads them."""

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


def _signed_in(headers: Headers) -> bool:
    scheme, _, token = headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer":
        return False
    try:
        require_mfa(verify(token))
    except HTTPException:
        return False
    return True


class BodyLimit:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        limit, body, more = ANYONE, bytearray(), True
        while more:
            message = await receive()
            if message["type"] != "http.request":
                # The caller has gone.
                return
            body += message.get("body", b"")
            more = message.get("more_body", False)
            if len(body) > limit and limit == ANYONE and _signed_in(headers):
                limit = SIGNED_IN
            if len(body) > limit:
                refused = JSONResponse({"detail": "The request is too large"}, 413)
                refused.headers["Cache-Control"] = "private, no-store"
                await refused(scope, receive, send)
                return
        pending: list[Message] = [{"type": "http.request", "body": bytes(body)}]

        async def replay() -> Message:
            return pending.pop() if pending else await receive()

        await self.app(scope, replay, send)
