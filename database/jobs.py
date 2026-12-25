"""Store refresh jobs and the tasks that start them. See ADR 0018."""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import sqlalchemy as sa
from financial_core.connections import SCHEDULED
from financial_core.jobs import (
    FINISH_WITHIN,
    START_WITHIN,
    TASK_LIMIT,
    JobCause,
    JobReason,
    JobState,
)
from sqlalchemy import Connection, Engine, func, select, text
from sqlalchemy.dialects.postgresql import insert

from database.connection import owner_transaction
from database.models import OutboxTask, SyncJob
from database.refresh import due_connections, load_health, record_failure

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Task:
    owner_id: UUID
    job_id: UUID
    # Counts the tasks of a job from 1.
    number: int


@dataclass(frozen=True)
class StartedJob:
    connection_id: UUID
    cause: JobCause
    # How long the job waited to start.
    waited: timedelta


def receive_event(
    engine: Engine, provider: str, source_id: str, cause: JobCause
) -> None:
    """Store a job for the connection that an event names, if we have it.

    Call it only for an event whose sender was verified.
    """
    with engine.connect() as conn:
        found = conn.execute(
            text("SELECT * FROM finance_sync.route(:provider, :source_id)"),
            {"provider": provider, "source_id": source_id},
        ).all()
    # Providers may only promise IDs that are unique for one owner.
    for owner_id, connection_id in found:
        with owner_transaction(engine, owner_id) as conn:
            add_job(conn, owner_id, connection_id, cause)


def add_job(
    conn: Connection, owner_id: UUID, connection_id: UUID, cause: JobCause
) -> None:
    """Store a job with its first task, unless one like it still waits to start."""
    job_id = uuid4()
    added = conn.execute(
        insert(SyncJob)
        .values(
            owner_id=owner_id, id=job_id, connection_id=connection_id, cause=cause.value
        )
        .on_conflict_do_nothing()
        # An insert does not report its row count otherwise. The receiver's login
        # cannot use RETURNING, because it may not read jobs.
        .execution_options(preserve_rowcount=True)
    )
    if added.rowcount:
        _add_task(conn, Task(owner_id, job_id, 1))


def owners_with_work(engine: Engine) -> Sequence[UUID]:
    with engine.connect() as conn:
        return conn.scalars(text("SELECT * FROM finance_sync.owners_with_work()")).all()


def plan_tasks(conn: Connection, owner_id: UUID) -> Sequence[Task]:
    """Add the owner's missing jobs and tasks, and return every task still to send."""
    for connection_id in due_connections(conn, owner_id):
        if not conn.scalar(select(_open_job(owner_id, connection_id))):
            add_job(conn, owner_id, connection_id, JobCause.SCHEDULED)
    _recover(conn, owner_id)
    waiting = conn.execute(
        select(OutboxTask.job_id, OutboxTask.number)
        .where(OutboxTask.owner_id == owner_id, OutboxTask.dispatched_at.is_(None))
        .order_by(OutboxTask.created_at)
    )
    return [Task(owner_id, row.job_id, row.number) for row in waiting]


def _open_job(owner_id: UUID, connection_id: UUID) -> sa.Exists:
    return sa.exists().where(
        SyncJob.owner_id == owner_id,
        SyncJob.connection_id == connection_id,
        SyncJob.expected_by.is_not(None),
    )


def _recover(conn: Connection, owner_id: UUID) -> None:
    """Send another task for each job that did not start or finish in time."""
    late = conn.execute(
        select(SyncJob.id, SyncJob.connection_id)
        .where(
            SyncJob.owner_id == owner_id,
            SyncJob.expected_by <= func.clock_timestamp(),
        )
        .with_for_update(skip_locked=True)
    ).all()
    for job in late:
        # Read this under the lock, because another sweep may just have added a task.
        sent, all_sent = conn.execute(
            select(
                func.coalesce(func.max(OutboxTask.number), 0),
                func.bool_and(OutboxTask.dispatched_at.is_not(None)),
            ).where(OutboxTask.owner_id == owner_id, OutboxTask.job_id == job.id)
        ).one()
        if all_sent is False:
            # An outage of the queue must not use up the job's tasks.
            continue
        if sent < TASK_LIMIT:
            _add_task(conn, Task(owner_id, job.id, sent + 1))
        else:
            _end(conn, owner_id, job.id, JobState.EXHAUSTED, JobReason.NO_RESULT)
            # Its killed runs recorded nothing. Without this the connection stays
            # due, and a new job would start the same failure again at once.
            fail_connection(conn, owner_id, job.connection_id)
            health = load_health(conn, owner_id, job.connection_id)
            logger.error(
                "No run of job %s for connection %s ever reported back, "
                "%s failures in a row, now %s",
                job.id,
                job.connection_id,
                health.failures,
                health.state,
            )


def mark_dispatched(conn: Connection, task: Task) -> None:
    """Record that the queue has the task, and give it time to start."""
    conn.execute(
        sa.update(OutboxTask)
        .where(
            OutboxTask.owner_id == task.owner_id,
            OutboxTask.job_id == task.job_id,
            OutboxTask.number == task.number,
        )
        .values(dispatched_at=func.clock_timestamp())
    )
    _update(
        conn,
        task.owner_id,
        task.job_id,
        SyncJob.expected_by.is_not(None),
        # The task may have started already.
        SyncJob.attempt < task.number,
        expected_by=func.clock_timestamp() + START_WITHIN,
    )


def start_job(conn: Connection, task: Task) -> StartedJob | None:
    """Claim the job for this task. None if the task is a duplicate or too late."""
    started = _update(
        conn,
        task.owner_id,
        task.job_id,
        SyncJob.expected_by.is_not(None),
        SyncJob.attempt < task.number,
        state=JobState.RUNNING.value,
        attempt=task.number,
        started_at=func.clock_timestamp(),
        expected_by=func.clock_timestamp() + FINISH_WITHIN,
    ).one_or_none()
    if started is None:
        return None
    waited = started.started_at - started.created_at
    return StartedJob(started.connection_id, JobCause(started.cause), waited)


def finish_job(
    conn: Connection, task: Task, state: JobState, reason: JobReason | None
) -> bool:
    """Record the result. False if another task has taken over the job."""
    return _end(
        conn, task.owner_id, task.job_id, state, reason, SyncJob.attempt == task.number
    )


def fail_connection(
    conn: Connection, owner_id: UUID, connection_id: UUID, give_up: bool = True
) -> None:
    """Count a failed attempt that the worker could not record itself."""
    seen = load_health(conn, owner_id, connection_id)
    if seen.state in SCHEDULED:
        record_failure(conn, owner_id, connection_id, seen, give_up=give_up)


def _add_task(conn: Connection, task: Task) -> None:
    conn.execute(
        sa.insert(OutboxTask).values(
            owner_id=task.owner_id, job_id=task.job_id, number=task.number
        )
    )


def _end(
    conn: Connection,
    owner_id: UUID,
    job_id: UUID,
    state: JobState,
    reason: JobReason | None,
    *only_if: sa.ColumnElement[bool],
) -> bool:
    ended = _update(
        conn,
        owner_id,
        job_id,
        SyncJob.expected_by.is_not(None),
        *only_if,
        state=state.value,
        reason=None if reason is None else reason.value,
        finished_at=func.clock_timestamp(),
        expected_by=None,
    )
    return ended.one_or_none() is not None


def _update(
    conn: Connection,
    owner_id: UUID,
    job_id: UUID,
    *only_if: sa.ColumnElement[bool],
    **values: Any,
) -> sa.CursorResult[Any]:
    return conn.execute(
        sa.update(SyncJob)
        .where(SyncJob.owner_id == owner_id, SyncJob.id == job_id, *only_if)
        .values(**values)
        .returning(
            SyncJob.connection_id,
            SyncJob.cause,
            SyncJob.created_at,
            SyncJob.started_at,
        )
    )
