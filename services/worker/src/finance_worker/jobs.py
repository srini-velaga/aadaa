"""Run refresh jobs, and send their tasks to the queue.

The rules are in docs/adr/0018-bank-events-and-jobs.md.
"""

import json
import logging
from collections.abc import Callable
from typing import Protocol
from uuid import UUID

from financial_core.connections import (
    SCHEDULED,
    TROUBLE_AFTER,
    ConnectionState,
)
from financial_core.jobs import TASK_LIMIT, JobCause, JobReason, JobState
from providers.contracts import Provider, Secret
from service_runtime.logs import describe
from sqlalchemy import Engine

from database.activity import expire_events
from database.connection import owner_transaction
from database.credentials import KeyUnavailable
from database.erasure import erase_requested
from database.imports import expire_files
from database.jobs import (
    StartedJob,
    Task,
    fail_connection,
    finish_job,
    mark_dispatched,
    owners_with_work,
    plan_tasks,
    start_job,
)
from database.linking import carry_out_changes
from database.refresh import ConnectionHealth, load_health, resume_connection
from database.usage import expire_pages

from .refresh import refresh_connection, revoke_connection

logger = logging.getLogger(__name__)

# Finds the provider and the credential of one owner's connection.
type Access = Callable[[UUID, UUID], tuple[Provider, Secret]]


class QueueUnavailable(Exception):
    """The queue did not accept a task. The outbox keeps it for the next sweep."""


class Queue(Protocol):
    def enqueue(self, name: str, body: bytes) -> None:
        """Send body to the worker's refresh endpoint at least once.

        Do nothing if a task with this name was already accepted.
        """


def sweep(engine: Engine, queue: Queue) -> bool:
    """Send every task that is due. Run it on a schedule. False if some could not be.

    Stopping at any point is safe. A task that was sent but not marked is sent again
    under the same name, and the worker ignores a second delivery.
    """
    owners = owners_with_work(engine)
    # Deleting needs neither the queue nor a bank, so it does not wait for them.
    complete = all(
        [
            _expire(engine, "files", expire_files),
            _expire(engine, "events", expire_events),
            _expire(engine, "page openings", expire_pages),
            *(_erase(engine, owner_id) for owner_id in owners),
        ]
    )
    for owner_id in owners:
        try:
            with owner_transaction(engine, owner_id) as conn:
                tasks = plan_tasks(conn, owner_id)
            for task in tasks:
                body = {
                    "owner_id": str(task.owner_id),
                    "job_id": str(task.job_id),
                    "number": task.number,
                }
                name = f"{task.job_id}-{task.number}"
                queue.enqueue(name, json.dumps(body).encode())
                with owner_transaction(engine, owner_id) as conn:
                    mark_dispatched(conn, task)
        except QueueUnavailable:
            logger.error("The queue is unavailable")
            return False
        except Exception as error:
            # One owner's trouble must not hold up the others.
            logger.error("Could not plan an owner's tasks: %s", describe(error))
            complete = False
    return complete


def _expire(engine: Engine, what: str, delete: Callable[[Engine], None]) -> bool:
    """Delete what is past its deadline. False if that failed."""
    try:
        delete(engine)
    except Exception as error:
        logger.error("Could not delete expired %s: %s", what, describe(error))
        return False
    return True


def _erase(engine: Engine, owner_id: UUID) -> bool:
    """Delete an owner who asked for it. False if that failed."""
    try:
        with owner_transaction(engine, owner_id) as conn:
            erased = erase_requested(conn, owner_id)
    except Exception as error:
        logger.error("Could not erase owner %s: %s", owner_id, describe(error))
        return False
    if erased:
        # The record of last resort if a backup has to be restored.
        logger.warning("Erased owner %s", owner_id)
    return True


def run_job(engine: Engine, access: Access, task: Task) -> None:
    """Refresh the job's connection, or revoke it, and record how it went.

    A second delivery of a task does nothing. An error that is raised here means that
    the result could not be recorded. The sweep then sends another task.
    """
    with owner_transaction(engine, task.owner_id) as conn:
        job = start_job(conn, task)
        if job is None:
            return
        seen = load_health(conn, task.owner_id, job.connection_id)
        if job.cause == JobCause.REPAIRED and seen.state in (
            ConnectionState.REAUTH_REQUIRED,
            # A slow run may still be about to store that a sign-in is needed. A new
            # plan makes that answer too old to count.
            ConnectionState.ACTIVE,
        ):
            resume_connection(conn, task.owner_id, job.connection_id)
            seen = load_health(conn, task.owner_id, job.connection_id)
    changed = _change_answers(engine, task, job)
    reason = _refresh(engine, access, task, job, seen)
    if not changed and task.number < TASK_LIMIT:
        # Left unfinished, so that the sweep sends another task. An update may never be
        # planned here, because the connection may not work. The last task ends the job
        # as usual, because the connection has done nothing wrong.
        return
    with owner_transaction(engine, task.owner_id) as conn:
        health = load_health(conn, task.owner_id, job.connection_id)
        state, why = _result(seen, health, reason)
        recorded = finish_job(conn, task, state, why)
    if recorded:
        _report(task, job, health, state, why)


def _report(
    task: Task,
    job: StartedJob,
    health: ConnectionHealth,
    state: JobState,
    reason: JobReason | None,
) -> None:
    """Say how a run went. An error is what sends an email, see ADR 0027."""
    trouble = state == JobState.EXHAUSTED or (
        state == JobState.FAILED and health.failures >= TROUBLE_AFTER
    )
    last = health.last_success_at
    logger.log(
        logging.ERROR if trouble else logging.INFO,
        "Job %s for connection %s %s%s after waiting %.0f s, "
        "%s failures in a row, last success %s",
        task.job_id,
        job.connection_id,
        state,
        f", {reason}," if reason else "",
        job.waited.total_seconds(),
        health.failures,
        last.isoformat(timespec="minutes") if last else "never",
    )


def _change_answers(engine: Engine, task: Task, job: StartedJob) -> bool:
    """Carry out what the owner changed about possible copies. False if that failed."""
    try:
        with owner_transaction(engine, task.owner_id) as conn:
            carry_out_changes(conn, task.owner_id, job.connection_id)
    except Exception as error:
        logger.error("Job %s changed no answer: %s", task.job_id, describe(error))
        return False
    return True


def _refresh(
    engine: Engine,
    access: Access,
    task: Task,
    job: StartedJob,
    seen: ConnectionHealth,
) -> JobReason:
    """Return the reason to record if this attempt turns out to have failed."""
    if seen.state not in SCHEDULED:
        # There may be no credential any more, and nothing to use it for.
        return JobReason.PROVIDER
    revoking = seen.state == ConnectionState.DISCONNECTING
    if revoking:
        # Also for restoring a backup, like the owners that were erased.
        logger.warning("Consent withdrawn for connection %s", job.connection_id)
    attempt = revoke_connection if revoking else refresh_connection
    give_up = True
    try:
        provider, credential = access(task.owner_id, job.connection_id)
        attempt(engine, provider, task.owner_id, job.connection_id, credential)
        return JobReason.PROVIDER
    except KeyUnavailable as error:
        # The bank was never asked. Giving up would delete the token, and nobody could
        # end the access any more once the key works again.
        give_up = False
        logger.log(
            logging.INFO if error.temporary else logging.ERROR,
            "Job %s could not use the bank token key: %s",
            task.job_id,
            error,
        )
    except Exception as error:
        logger.error("Job %s failed: %s", task.job_id, describe(error))
    with owner_transaction(engine, task.owner_id) as conn:
        # Not every error has been counted. Without this the connection could stay
        # due, and every sweep would try again without a limit.
        if load_health(conn, task.owner_id, job.connection_id) == seen:
            fail_connection(conn, task.owner_id, job.connection_id, give_up)
    return JobReason.ERROR


def _result(
    seen: ConnectionHealth, health: ConnectionHealth, reason: JobReason
) -> tuple[JobState, JobReason | None]:
    if health.state == ConnectionState.ACTIVE:
        if health.last_success_at != seen.last_success_at:
            return JobState.SUCCEEDED, None
        return JobState.FAILED, reason
    if seen.state == ConnectionState.DISCONNECTING:
        if health.state == ConnectionState.DISCONNECTING:
            return JobState.FAILED, reason
        if health.revoked_at is not None:
            return JobState.SUCCEEDED, None
        return JobState.EXHAUSTED, reason
    if health.state == ConnectionState.DISCONNECTING:
        # The owner withdrew consent during the run. The next sweep plans the rest.
        return JobState.BLOCKED, JobReason.DISCONNECTED
    if health.state == ConnectionState.PAUSED and seen.state == ConnectionState.ACTIVE:
        return JobState.EXHAUSTED, reason
    return JobState.BLOCKED, JobReason(health.state.value)
