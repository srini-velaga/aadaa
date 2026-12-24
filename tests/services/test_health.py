import asyncio
from importlib import import_module
from unittest.mock import AsyncMock, patch

import httpx
import psycopg
import pytest


@pytest.mark.parametrize("service", ["api", "worker"])
@pytest.mark.parametrize("error", [TimeoutError(), psycopg.Error("private details")])
def test_health(service: str, error: Exception) -> None:
    app = import_module(f"finance_{service}").app

    async def exercise() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            probe = AsyncMock(side_effect=[error, None])
            with patch("service_runtime.probe_database", probe):
                # Cloud Run keeps some paths ending in z for itself.
                for path in ("/health", "/healthz"):
                    assert (await c.get(path)).json() == {"status": "ok"}
                probe.assert_not_called()
                failed = await c.get("/readyz")
                assert failed.status_code == 503
                assert failed.json() == {"status": "unavailable"}
                assert (await c.get("/readyz")).status_code == 200

    asyncio.run(exercise())
