"""Create HTTP tasks with the Cloud Tasks REST API.

https://docs.cloud.google.com/tasks/docs/reference/rest/v2/projects.locations.queues.tasks
"""

from base64 import b64encode
from dataclasses import dataclass, field

import httpx
from financial_core.jobs import RUN_LIMIT

from .jobs import QueueUnavailable

API = "https://cloudtasks.googleapis.com/v2"
# Google gives a service's own access token to code that runs inside it.
TOKEN = (
    "http://metadata.google.internal/computeMetadata/v1/"
    "instance/service-accounts/default/token"
)


@dataclass(frozen=True)
class CloudTasks:
    # projects/PROJECT/locations/REGION/queues/QUEUE
    queue: str
    # The private worker's own address. Cloud Run accepts only this as the audience.
    worker_url: str
    # The account that Cloud Tasks signs in to the worker as.
    invoker: str
    client: httpx.Client = field(
        default_factory=lambda: httpx.Client(timeout=10, trust_env=False)
    )

    def enqueue(self, name: str, body: bytes) -> None:
        task = {
            # A repeated name is refused, which makes a repeated call harmless.
            "name": f"{self.queue}/tasks/{name}",
            "dispatchDeadline": f"{RUN_LIMIT.total_seconds():.0f}s",
            "httpRequest": {
                "url": f"{self.worker_url}/tasks/refresh",
                "httpMethod": "POST",
                "headers": {"Content-Type": "application/json"},
                "body": b64encode(body).decode(),
                "oidcToken": {
                    "serviceAccountEmail": self.invoker,
                    "audience": self.worker_url,
                },
            },
        }
        try:
            token = self.client.get(TOKEN, headers={"Metadata-Flavor": "Google"})
            token.raise_for_status()
            response = self.client.post(
                f"{API}/{self.queue}/tasks",
                json={"task": task},
                headers={"Authorization": f"Bearer {token.json()['access_token']}"},
            )
            if response.status_code != httpx.codes.CONFLICT:
                response.raise_for_status()
        except httpx.HTTPError, ValueError, KeyError:
            raise QueueUnavailable from None
