"""A body that never ends must not hold one of the few requests a service answers."""

import asyncio
from importlib import import_module
from typing import Any
from unittest.mock import MagicMock

import pytest
from starlette.types import ASGIApp, Message

limits = import_module("finance_api.limits")
webhooks = import_module("finance_api.webhooks")


@pytest.mark.parametrize(
    ("app", "path"),
    [
        (import_module("finance_api").app, "/v1/imports/preview"),
        (import_module("finance_api").app, "/health"),
        (webhooks.create_receiver(MagicMock(), MagicMock()), "/webhooks/plaid"),
    ],
    ids=["api", "api without a sign-in", "webhooks"],
)
@pytest.mark.parametrize("trickle", [True, False])
def test_a_slow_body_is_refused(
    app: ASGIApp, path: str, trickle: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(limits, "BODY_SECONDS", 0.3)
    monkeypatch.setattr(webhooks, "BODY_SECONDS", 0.3)
    sent: list[Message] = []

    async def receive() -> Message:
        # A byte now and then must not start the time again.
        await asyncio.sleep(0.05 if trickle else 60)
        return {"type": "http.request", "body": b" ", "more_body": True}

    async def send(message: Message) -> None:
        sent.append(message)

    scope: dict[str, Any] = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": [(b"content-type", b"application/json")],
        "client": ("127.0.0.1", 1),
        "server": ("test", 80),
    }

    async def exercise() -> None:
        async with asyncio.timeout(10):
            await app(scope, receive, send)

    asyncio.run(exercise())
    assert sent[0]["status"] == 408
