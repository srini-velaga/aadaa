"""The requests that reach Google, without Google."""

import json
from base64 import b64decode
from importlib import import_module

import httpx
import pytest

cloud_tasks = import_module("finance_worker.cloud_tasks")
QueueUnavailable = import_module("finance_worker.jobs").QueueUnavailable
QUEUE = "projects/synthetic/locations/us-east5/queues/refresh"
WORKER = "https://worker.example"
INVOKER = "invoker@synthetic.iam.gserviceaccount.com"


def queue(
    status: int = 200, token: object = None, error: Exception | None = None
) -> tuple[object, list[httpx.Request]]:
    requests: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.host == "metadata.google.internal":
            return httpx.Response(200, json=token or {"access_token": "synthetic"})
        if error:
            raise error
        return httpx.Response(status, json={})

    client = httpx.Client(transport=httpx.MockTransport(answer))
    return cloud_tasks.CloudTasks(QUEUE, WORKER, INVOKER, client), requests


def test_a_task_signs_in_to_the_private_worker() -> None:
    tasks, requests = queue()
    tasks.enqueue("job-1", b'{"number": 1}')  # type: ignore[attr-defined]
    metadata, create = requests
    assert metadata.headers["Metadata-Flavor"] == "Google"
    assert str(create.url) == f"https://cloudtasks.googleapis.com/v2/{QUEUE}/tasks"
    assert create.headers["Authorization"] == "Bearer synthetic"
    task = json.loads(create.content)["task"]
    assert task["name"] == f"{QUEUE}/tasks/job-1"
    assert task["dispatchDeadline"] == "600s"
    request = task["httpRequest"]
    assert (request["httpMethod"], request["url"]) == (
        "POST",
        f"{WORKER}/tasks/refresh",
    )
    assert b64decode(request["body"]) == b'{"number": 1}'
    assert request["oidcToken"] == {
        "serviceAccountEmail": INVOKER,
        "audience": WORKER,
    }


def test_a_task_that_exists_already_counts_as_sent() -> None:
    tasks, _ = queue(status=409)
    tasks.enqueue("job-1", b"{}")  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "tasks",
    [
        queue(status=403)[0],
        queue(status=429)[0],
        queue(status=503)[0],
        queue(token={"error": "synthetic"})[0],
        queue(error=httpx.ConnectTimeout("synthetic"))[0],
    ],
)
def test_a_refused_task_stays_in_the_outbox(tasks: object) -> None:
    with pytest.raises(QueueUnavailable):
        tasks.enqueue("job-1", b"{}")  # type: ignore[attr-defined]
