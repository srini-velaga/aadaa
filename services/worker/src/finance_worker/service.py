"""The worker's endpoints. Cloud Run must refuse every caller but our own accounts."""

import logging
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import timedelta
from threading import Timer
from uuid import UUID

from fastapi import FastAPI, HTTPException
from financial_core.jobs import RUN_LIMIT
from pydantic import BaseModel, PositiveInt
from service_runtime import create_app
from sqlalchemy import Engine

from database.jobs import Task

from .cards import refresh_cards
from .jobs import Access, Queue, run_job, sweep

logger = logging.getLogger(__name__)
# Before Cloud Run gives up, because it only closes the connection. The run would go on.
STOP_AFTER = RUN_LIMIT - timedelta(seconds=30)


class RefreshTask(BaseModel):
    owner_id: UUID
    job_id: UUID
    number: PositiveInt


@contextmanager
def limited() -> Iterator[None]:
    """Stop the whole process if this takes too long. A thread cannot be stopped.

    Open transactions are rolled back. The queue and the sweep try again what else ran.
    """
    timer = Timer(STOP_AFTER.total_seconds(), _stop)
    timer.daemon = True
    timer.start()
    try:
        yield
    finally:
        timer.cancel()


def _stop() -> None:
    logger.critical("A run took too long, so the worker stops")
    os._exit(1)


def create_worker(
    engine: Engine,
    queue: Queue,
    access: Access,
    card_list: Callable[[], bytes] | None = None,
) -> FastAPI:
    """Build the app. The engine logs in as database.provision_worker.WORKER.

    Without a way to fetch the list of credit cards, that one is never refreshed.

    The endpoints check no credentials themselves. See ADR 0018 for the settings that
    keep the service private.
    """
    app = create_app("Finance worker")

    @app.post("/tasks/refresh", status_code=204)
    def refresh(task: RefreshTask) -> None:
        """Cloud Tasks calls this. Any answer but 2xx makes it try again."""
        with limited():
            run_job(engine, access, Task(task.owner_id, task.job_id, task.number))

    @app.post("/tasks/sweep", status_code=204)
    def scheduled_sweep() -> None:
        """Cloud Scheduler calls this."""
        with limited():
            complete = sweep(engine, queue)
            # Last, so that no bank waits for it. It reports its own failures.
            if card_list:
                refresh_cards(engine, card_list)
        if not complete:
            raise HTTPException(503, "Some tasks were not sent")

    return app
