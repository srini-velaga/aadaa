"""HTTP infrastructure shared by the API and worker."""

import asyncio
import os

import psycopg
from fastapi import FastAPI, Response

from .logs import write_for_google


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


def create_app(title: str) -> FastAPI:
    # Cloud Run sets this name.
    if os.getenv("K_SERVICE"):
        write_for_google()
    app = FastAPI(title=title)

    # Cloud Run keeps some paths ending in z for itself, so offer both.
    @app.get("/health")
    @app.get("/healthz")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready", include_in_schema=False)
    @app.get("/readyz", responses={503: {"description": "Database unavailable"}})
    async def ready(response: Response) -> dict[str, str]:
        try:
            await probe_database()
        except psycopg.Error, OSError:
            response.status_code = 503
            return {"status": "unavailable"}
        return {"status": "ready"}

    return app
