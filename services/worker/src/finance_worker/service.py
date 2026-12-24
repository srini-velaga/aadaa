"""The worker's endpoints. Cloud Run must refuse every caller but our own accounts."""

from uuid import UUID

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, PositiveInt
from service_runtime import create_app
from sqlalchemy import Engine

from database.jobs import Task

from .jobs import Access, Queue, run_job, sweep


class RefreshTask(BaseModel):
    owner_id: UUID
    job_id: UUID
    number: PositiveInt


def create_worker(engine: Engine, queue: Queue, access: Access) -> FastAPI:
    """Build the app. The engine logs in as database.provision_worker.WORKER.

    The endpoints check no credentials themselves. See ADR 0018 for the settings that
    keep the service private.
    """
    app = create_app("Finance worker")

    @app.post("/tasks/refresh", status_code=204)
    def refresh(task: RefreshTask) -> None:
        """Cloud Tasks calls this. Any answer but 2xx makes it try again."""
        run_job(engine, access, Task(task.owner_id, task.job_id, task.number))

    @app.post("/tasks/sweep", status_code=204)
    def scheduled_sweep() -> None:
        """Cloud Scheduler calls this."""
        if not sweep(engine, queue):
            raise HTTPException(503, "Some tasks were not sent")

    return app
