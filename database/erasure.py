"""Delete everything about the owners who asked for it. See ADR 0022."""

import sys
from collections.abc import Iterable
from uuid import UUID

import sqlalchemy as sa
from financial_core.connections import ConnectionState
from financial_core.jobs import JobState
from sqlalchemy import Connection, Engine, create_engine, func, select, text

from database.connection import maintenance_url
from database.ledger import lock_ledger
from database.models import Base, Erasure, Owner, ProviderConnection, SyncJob
from database.refresh import withdraw_consent

# What the worker still needs to end access at the bank.
UNTIL_REVOKED = {"provider_connections", "sync_jobs", "job_outbox"}
# The record itself, and the sign-in, which finance_sync.erase_login deletes.
NOT_HERE = {"erasures", "identities"}


def erase_requested(conn: Connection, owner_id: UUID) -> bool:
    """Delete what can go now, if the owner asked for it. True once nothing is left.

    Data and the sign-in go first. A bank connection stays until the bank has confirmed
    the end of access or the retries are used up. Repeat it until it returns True.
    """
    lock_ledger(conn, owner_id)
    asked = conn.execute(
        select(Erasure.owner_id)
        .where(Erasure.owner_id == owner_id, Erasure.completed_at.is_(None))
        .with_for_update()
    ).one_or_none()
    if asked is None:
        return False
    # Repeated, because a sign-in at a bank can end just after the owner asked.
    withdraw_consent(conn, owner_id)
    _delete(conn, owner_id, _owned() - UNTIL_REVOKED)
    conn.execute(text("SELECT finance_sync.erase_login(:owner)"), {"owner": owner_id})
    conn.execute(
        sa.update(Erasure)
        .where(Erasure.owner_id == owner_id)
        .values(erased_at=func.coalesce(Erasure.erased_at, func.clock_timestamp()))
    )
    if conn.scalar(select(_revoking(owner_id) | _running(owner_id))):
        return False
    _delete(conn, owner_id, UNTIL_REVOKED)
    conn.execute(sa.delete(Owner).where(Owner.id == owner_id))
    conn.execute(
        sa.update(Erasure)
        .where(Erasure.owner_id == owner_id)
        .values(completed_at=func.clock_timestamp())
    )
    return True


def _owned() -> set[str]:
    """Every table with rows of an owner, so that a new one cannot be forgotten."""
    tables = Base.metadata.tables.values()
    return {t.name for t in tables if "owner_id" in t.columns} - NOT_HERE


def _delete(conn: Connection, owner_id: UUID, names: set[str]) -> None:
    for table in reversed(Base.metadata.sorted_tables):
        if table.name in names:
            conn.execute(sa.delete(table).where(table.c.owner_id == owner_id))


def _revoking(owner_id: UUID) -> sa.ColumnElement[bool]:
    return sa.exists().where(
        ProviderConnection.owner_id == owner_id,
        ProviderConnection.state == ConnectionState.DISCONNECTING.value,
    )


def _running(owner_id: UUID) -> sa.ColumnElement[bool]:
    return sa.exists().where(
        SyncJob.owner_id == owner_id, SyncJob.state == JobState.RUNNING.value
    )


def erase_again(engine: Engine, owner_ids: Iterable[UUID]) -> int:
    """Ask again for owners that a restored backup brought back.

    The worker does the rest. Returns how many of them exist.
    """
    with engine.begin() as conn:
        if not conn.scalar(
            text(
                "SELECT rolsuper OR rolbypassrls "
                "FROM pg_roles WHERE rolname = current_user"
            )
        ):
            raise PermissionError("Use an administrator that can see every owner")
        # The backup can also hold a record that says the deletion was finished.
        found = conn.scalars(
            select(Owner.id).where(
                sa.or_(
                    Owner.id.in_(list(owner_ids)),
                    sa.exists().where(Erasure.owner_id == Owner.id),
                )
            )
        ).all()
        for owner_id in found:
            conn.execute(sa.delete(Erasure).where(Erasure.owner_id == owner_id))
            conn.execute(sa.insert(Erasure).values(owner_id=owner_id))
            withdraw_consent(conn, owner_id)
        return len(found)


if __name__ == "__main__":
    count = erase_again(
        create_engine(maintenance_url()), [UUID(value) for value in sys.argv[1:]]
    )
    print(f"Asked again for {count} owners.")
