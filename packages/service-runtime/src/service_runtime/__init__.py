"""HTTP infrastructure shared by the API and worker."""

import asyncio
import os
import time

import psycopg
from fastapi import FastAPI, Response

from .logs import write_for_google

# Anyone can ask whether a service is ready, and each probe is a new login.
KEEP_PROBE = 5


async def probe_database() -> None:
    async with asyncio.timeout(2):
        async with await psycopg.AsyncConnection.connect(
            host=os.getenv("POSTGRES_HOST", "127.0.0.1"),
            port=os.getenv("POSTGRES_PORT", "5432"),
            user=os.getenv("POSTGRES_USER", "demo"),
            password=os.getenv("POSTGRES_PASSWORD"),
            dbname=os.getenv("POSTGRES_DB", "finance"),
            connect_timeout=2,
            autocommit=True,
        ) as connection:
            await connection.execute("SELECT 1")


async def _available() -> bool:
    # A service without this login must not try, because failed logins can get its
    # address blocked.
    if not os.getenv("POSTGRES_PASSWORD"):
        return False
    try:
        await probe_database()
    except psycopg.Error, OSError:
        return False
    return True


def create_app(title: str) -> FastAPI:
    # Cloud Run sets this name.
    if os.getenv("K_SERVICE"):
        write_for_google()
    app = FastAPI(title=title)
    probing = asyncio.Lock()
    probed_at: float | None = None
    available = False

    # Cloud Run keeps some paths ending in z for itself, so offer both.
    @app.get("/health")
    @app.get("/healthz")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready", include_in_schema=False)
    @app.get("/readyz", responses={503: {"description": "Database unavailable"}})
    async def ready(response: Response) -> dict[str, str]:
        nonlocal probed_at, available
        # Requests that arrive together share one probe.
        async with probing:
            if probed_at is None or time.monotonic() - probed_at >= KEEP_PROBE:
                available = await _available()
                probed_at = time.monotonic()
        if not available:
            response.status_code = 503
            return {"status": "unavailable"}
        return {"status": "ready"}

    return app
