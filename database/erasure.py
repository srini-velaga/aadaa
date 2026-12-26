"""Delete everything about the owners who asked for it. See ADR 0022."""

import logging
from argparse import ArgumentParser
from collections.abc import Iterable
from uuid import UUID

import sqlalchemy as sa
from financial_core.connections import ConnectionState
from financial_core.jobs import JobState
from sqlalchemy import Connection, Engine, create_engine, func, select, text
from sqlalchemy.dialects.postgresql import insert

from database.connection import maintenance_url
from database.models import Base, Erasure, Owner, Passkey, ProviderConnection, SyncJob
from database.refresh import withdraw_consent

logger = logging.getLogger(__name__)

# What the worker still needs to end access at the bank.
UNTIL_REVOKED = {
    "provider_connections",
    "connection_credentials",
    "sync_jobs",
    "job_outbox",
}
# The record itself, and the sign-in, which finance_sync.erase_login deletes.
NOT_HERE = {"erasures", "identities"}


def erase_requested(conn: Connection, owner_id: UUID) -> bool:
    """Delete what can go now, if the owner asked for it. True the first time.

    Data and the sign-in go first. A bank connection stays until the bank has confirmed
    the end of access or the retries are used up. Repeat it until the owner is gone.
    """
    asked = conn.execute(
        select(Erasure.erased_at)
        .where(Erasure.owner_id == owner_id, Erasure.completed_at.is_(None))
        .with_for_update()
    ).one_or_none()
    if asked is None:
        return False
    # The request did this already. Nothing may be deleted while a bank is still open.
    withdraw_consent(conn, owner_id)
    if asked.erased_at is None:
        conn.execute(
            text("SELECT finance_sync.keep_costs(:owner)"), {"owner": owner_id}
        )
    _delete(conn, owner_id, _owned() - UNTIL_REVOKED)
    conn.execute(text("SELECT finance_sync.erase_login(:owner)"), {"owner": owner_id})
    conn.execute(
        sa.update(Erasure)
        .where(Erasure.owner_id == owner_id)
        .values(erased_at=func.coalesce(Erasure.erased_at, func.clock_timestamp()))
    )
    first = asked.erased_at is None
    if conn.scalar(select(_revoking(owner_id) | _running(owner_id))):
        return first
    for source_id in conn.scalars(
        select(ProviderConnection.source_id).where(
            ProviderConnection.owner_id == owner_id,
            ProviderConnection.revoked_at.is_(None),
        )
    ):
        # Nothing else leads back to it. An administrator can end the access.
        logger.error("Plaid Item %s may still be open after a deletion", source_id)
    _delete(conn, owner_id, UNTIL_REVOKED)
    conn.execute(sa.delete(Owner).where(Owner.id == owner_id))
    conn.execute(
        sa.update(Erasure)
        .where(Erasure.owner_id == owner_id)
        .values(completed_at=func.clock_timestamp())
    )
    return first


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
        _require_administrator(conn)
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
            # If the backup says that the data went already, its costs are kept too.
            asked = insert(Erasure).values(owner_id=owner_id)
            conn.execute(
                asked.on_conflict_do_update(
                    index_elements=[Erasure.owner_id], set_={"completed_at": None}
                )
            )
            withdraw_consent(conn, owner_id)
        return len(found)


def withdraw_again(engine: Engine, connection_ids: Iterable[UUID]) -> int:
    """Withdraw consent again for connections that a restored backup reopened.

    The worker ends the access. Returns how many of them exist.
    """
    with engine.begin() as conn:
        _require_administrator(conn)
        found = conn.execute(
            select(ProviderConnection.owner_id, ProviderConnection.id).where(
                ProviderConnection.id.in_(list(connection_ids))
            )
        ).all()
        for row in found:
            withdraw_consent(conn, row.owner_id, row.id)
        return len(found)


def forget_passkeys(engine: Engine) -> int:
    """Allow no passkey after a restore, and end the sessions that they opened.

    The backup can hold one that its owner removed since. Everyone can sign in with
    codes and set up a new one. Returns how many there were.
    """
    with engine.begin() as conn:
        _require_administrator(conn)
        return conn.execute(sa.delete(Passkey)).rowcount


def _require_administrator(conn: Connection) -> None:
    able = "SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user"
    if not conn.scalar(text(able)):
        raise PermissionError("Use an administrator that can see every owner")


def main() -> None:
    parser = ArgumentParser(description="Repeat requests after restoring a backup.")
    parser.add_argument("--owners", nargs="*", type=UUID, default=[])
    parser.add_argument("--connections", nargs="*", type=UUID, default=[])
    given = parser.parse_args()
    engine = create_engine(maintenance_url())
    print(f"Asked again for {erase_again(engine, given.owners)} owners.")
    count = withdraw_again(engine, given.connections)
    print(f"Withdrew consent again for {count} connections.")
    print(f"Removed {forget_passkeys(engine)} passkeys. Their owners can add new ones.")


if __name__ == "__main__":
    main()
