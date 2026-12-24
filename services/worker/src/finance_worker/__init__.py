import os

from fastapi import FastAPI
from providers.plaid_http import plaid_from_env
from service_runtime import create_app

from database.connection import service_engine
from database.credentials import KeyRing
from database.provision_worker import WORKER

from .bank import stored_access
from .cloud_tasks import CloudTasks
from .service import create_worker


def _app() -> FastAPI:
    """Without a queue, as in local development, only the health checks run."""
    if not os.getenv("TASKS_QUEUE"):
        return create_app("Finance worker")
    engine = service_engine(WORKER, os.environ["WORKER_DB_PASSWORD"])
    queue = CloudTasks(
        os.environ["TASKS_QUEUE"],
        os.environ["TASKS_WORKER_URL"],
        os.environ["TASKS_INVOKER"],
    )
    access = stored_access(engine, plaid_from_env(), KeyRing.from_env())
    return create_worker(engine, queue, access)


app = _app()
