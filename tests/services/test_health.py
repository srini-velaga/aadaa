import asyncio
from importlib import import_module
from unittest.mock import AsyncMock, patch

import httpx
import psycopg
import pytest
from service_runtime import create_app


@pytest.mark.parametrize("service", ["api", "worker"])
@pytest.mark.parametrize("error", [TimeoutError(), psycopg.Error("private details")])
def test_health(
    service: str, error: Exception, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("POSTGRES_PASSWORD", "synthetic")
    monkeypatch.setattr("service_runtime.KEEP_PROBE", 0)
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
                probe.side_effect = None
                for path in ("/ready", "/readyz"):
                    assert (await c.get(path)).status_code == 200

    asyncio.run(exercise())


@pytest.mark.parametrize("working", [True, False])
def test_asking_often_logs_in_once(
    working: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("POSTGRES_PASSWORD", "synthetic")
    probe = AsyncMock(side_effect=None if working else psycopg.OperationalError)
    monkeypatch.setattr("service_runtime.probe_database", probe)
    now = 100.0
    monkeypatch.setattr("service_runtime.time.monotonic", lambda: now)

    async def exercise() -> None:
        nonlocal now
        transport = httpx.ASGITransport(app=create_app("Synthetic"))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            expected = 200 if working else 503
            answers = await asyncio.gather(*(c.get("/ready") for _ in range(20)))
            assert {answer.status_code for answer in answers} == {expected}
            assert probe.await_count == 1
            now += 5
            assert (await c.get("/ready")).status_code == expected
            assert probe.await_count == 2

    asyncio.run(exercise())


def test_a_service_without_the_login_does_not_try(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)
    probe = AsyncMock()
    monkeypatch.setattr("service_runtime.probe_database", probe)

    async def exercise() -> None:
        transport = httpx.ASGITransport(app=create_app("Synthetic"))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            assert (await c.get("/ready")).status_code == 503

    asyncio.run(exercise())
    probe.assert_not_called()
