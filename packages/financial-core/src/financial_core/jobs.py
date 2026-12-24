"""One background job is one attempt to refresh a connection.

The numbers are defaults that the owner can change here. See
docs/adr/0018-bank-events-and-jobs.md for the reasons.
"""

from datetime import timedelta
from enum import StrEnum


class JobCause(StrEnum):
    # The provider reported a change.
    EVENT = "event"
    # The provider reported that the owner repaired the sign-in elsewhere.
    REPAIRED = "repaired"
    # The connection's next planned attempt was due.
    SCHEDULED = "scheduled"
    # The owner linked, repaired or retried the connection in this app.
    OWNER = "owner"


class JobState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    # This attempt failed and the connection has another one planned.
    FAILED = "failed"
    # A retry budget is used up. The reason says which one.
    EXHAUSTED = "exhausted"
    # The connection waits for its owner, so the provider was not asked again.
    BLOCKED = "blocked"


OPEN = (JobState.QUEUED, JobState.RUNNING)


class JobReason(StrEnum):
    PROVIDER = "provider"
    # Our own code failed. The worker's log names the type of error.
    ERROR = "error"
    # No task for the job ever reported back.
    NO_RESULT = "no_result"
    # The connection's state when a job is blocked.
    PAUSED = "paused"
    REAUTH_REQUIRED = "reauth_required"
    DISCONNECTED = "disconnected"


# Tasks for one job whose runs are killed or that never arrive. Failures of the
# provider have their own budget, financial_core.connections.RETRY_DELAYS.
TASK_LIMIT = 3
# How long to wait for a task to start and for a run to finish before sending another
# task. The second must be longer than the worker may run (RUN_LIMIT).
START_WITHIN = timedelta(hours=1)
FINISH_WITHIN = timedelta(minutes=15)
RUN_LIMIT = timedelta(minutes=10)
