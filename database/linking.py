"""Store consents, and the connection that each one leads to. See ADR 0021."""

from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import sqlalchemy as sa
from financial_core.accounts import AccountType
from sqlalchemy import Connection, Row, select

from database.ledger import lock_ledger
from database.models import (
    AccountRow,
    BankConsent,
    ProviderAccountRow,
    ProviderConnection,
)
from database.sync import link_account

# accounts.institution_name holds no more.
LONGEST_INSTITUTION = 80
# Longer than a request can take when every call to the provider times out.
CLAIM_ENDS = timedelta(minutes=5)


@dataclass(frozen=True)
class SourceAccount:
    source_id: str
    name: str
    mask: str | None
    kind: AccountType | None  # None when it could be an asset or a debt.
    currency: str | None  # None when the ledger cannot hold it.


def record_consent(
    conn: Connection, owner_id: UUID, provider: str, version: str, scopes: Sequence[str]
) -> UUID:
    consent_id = uuid4()
    conn.execute(
        sa.insert(BankConsent).values(
            owner_id=owner_id,
            id=consent_id,
            provider=provider,
            version=version,
            scopes=list(scopes),
        )
    )
    return consent_id


def load_consent(conn: Connection, owner_id: UUID, consent_id: UUID) -> Row[Any] | None:
    return conn.execute(
        select(BankConsent.connection_id, BankConsent.version).where(
            BankConsent.owner_id == owner_id, BankConsent.id == consent_id
        )
    ).one_or_none()


def claim_consent(conn: Connection, owner_id: UUID, consent_id: UUID) -> bool:
    """Let one request at a time finish a sign-in, without a lock while it waits."""
    now = sa.func.clock_timestamp()
    return _update_unused(
        conn,
        owner_id,
        consent_id,
        sa.or_(
            BankConsent.claimed_at.is_(None), BankConsent.claimed_at < now - CLAIM_ENDS
        ),
        claimed_at=now,
    )


def release_consent(conn: Connection, owner_id: UUID, consent_id: UUID) -> None:
    _update_unused(conn, owner_id, consent_id, claimed_at=None)


def use_consent(
    conn: Connection, owner_id: UUID, consent_id: UUID, connection_id: UUID
) -> bool:
    """Return False if another connection has used it already."""
    return _update_unused(
        conn, owner_id, consent_id, connection_id=connection_id, claimed_at=None
    )


def _update_unused(
    conn: Connection,
    owner_id: UUID,
    consent_id: UUID,
    *conditions: sa.ColumnElement[bool],
    **values: object,
) -> bool:
    updated = conn.execute(
        sa.update(BankConsent)
        .where(
            BankConsent.owner_id == owner_id,
            BankConsent.id == consent_id,
            BankConsent.connection_id.is_(None),
            *conditions,
        )
        .values(**values)
    )
    return updated.rowcount == 1


def find_duplicate(
    conn: Connection,
    owner_id: UUID,
    institution_id: str,
    accounts: Collection[tuple[str | None, str | None]],
) -> Row[Any] | None:
    """Find a connection that seems to hold one of these accounts, by name and mask.

    A name or mask that is not known could be any, so it counts as equal.
    """
    stored = conn.execute(
        select(
            ProviderConnection.id,
            ProviderConnection.institution_name,
            ProviderAccountRow.name,
            ProviderAccountRow.mask,
        )
        .join(
            ProviderAccountRow,
            sa.and_(
                ProviderAccountRow.owner_id == ProviderConnection.owner_id,
                ProviderAccountRow.connection_id == ProviderConnection.id,
            ),
        )
        .where(
            ProviderConnection.owner_id == owner_id,
            ProviderConnection.institution_id == institution_id,
        )
        .order_by(ProviderConnection.id)
    )
    for row in stored:
        for name, mask in accounts:
            if _same(name, row.name) and _same(mask, row.mask):
                return row
    return None


def _same(one: str | None, other: str | None) -> bool:
    return one is None or other is None or one == other


def link_new_accounts(
    conn: Connection,
    owner_id: UUID,
    connection_id: UUID,
    found: Iterable[SourceAccount],
) -> None:
    """Create an account for each provider account that is not linked yet."""
    lock_ledger(conn, owner_id)
    bank = conn.execute(
        select(ProviderConnection.provider, ProviderConnection.institution_name).where(
            ProviderConnection.owner_id == owner_id,
            ProviderConnection.id == connection_id,
        )
    ).one()
    known = set(
        conn.scalars(
            select(ProviderAccountRow.source_id).where(
                ProviderAccountRow.owner_id == owner_id,
                ProviderAccountRow.connection_id == connection_id,
            )
        )
    )
    for account in found:
        if account.source_id in known:
            continue
        account_id = None
        if account.kind is not None and account.currency is not None:
            account_id = uuid4()
            conn.execute(
                sa.insert(AccountRow).values(
                    owner_id=owner_id,
                    id=account_id,
                    name=account.name,
                    kind=account.kind.value,
                    currency=account.currency,
                    source=bank.provider,
                    institution_name=(bank.institution_name or "")[:LONGEST_INSTITUTION]
                    or None,
                )
            )
        link_account(
            conn,
            owner_id,
            connection_id,
            account.source_id,
            account_id,
            account.name,
            account.mask,
        )
