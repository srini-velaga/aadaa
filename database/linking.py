"""Store consents, and the connection that each one leads to. See ADR 0021."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import sqlalchemy as sa
from financial_core.account_matching import UNNAMED, Description, match_accounts
from financial_core.accounts import AccountType
from financial_core.connections import ConnectionState
from sqlalchemy import Connection, Row, select
from sqlalchemy.dialects.postgresql import insert

from database.ledger import lock_ledger
from database.models import (
    AccountRow,
    BankConsent,
    PossibleCopy,
    ProviderAccountRow,
    ProviderConnection,
)
from database.refresh import REOPENS
from database.sync import continue_account, link_account, start_over

# accounts.institution_name holds no more.
LONGEST_INSTITUTION = 80
# Longer than a request takes, even when the provider answers slowly. If one is slower
# still, another may finish the same sign-in, and use_consent lets only one of them win.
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


def claim_consent(
    conn: Connection, owner_id: UUID, consent_id: UUID
) -> datetime | None:
    """Let one request at a time finish a sign-in, without a lock while it waits.

    Return the claim, or None while another request holds one.
    """
    now = sa.func.clock_timestamp()
    claimed_at = BankConsent.claimed_at
    return conn.scalar(
        _update_unused(owner_id, consent_id)
        .where(sa.or_(claimed_at.is_(None), claimed_at < now - CLAIM_ENDS))
        .values(claimed_at=now)
        .returning(claimed_at)
    )


def release_consent(
    conn: Connection, owner_id: UUID, consent_id: UUID, claim: datetime
) -> None:
    conn.execute(
        _update_unused(owner_id, consent_id)
        .where(BankConsent.claimed_at == claim)
        .values(claimed_at=None)
    )


def use_consent(
    conn: Connection, owner_id: UUID, consent_id: UUID, connection_id: UUID
) -> bool:
    """Return False if the consent already led to another connection."""
    conn.execute(
        _update_unused(owner_id, consent_id).values(
            connection_id=connection_id, claimed_at=None
        )
    )
    consent = load_consent(conn, owner_id, consent_id)
    return consent is not None and consent.connection_id == connection_id


def _update_unused(owner_id: UUID, consent_id: UUID) -> sa.Update:
    return sa.update(BankConsent).where(
        BankConsent.owner_id == owner_id,
        BankConsent.id == consent_id,
        BankConsent.connection_id.is_(None),
    )


def find_duplicate(
    conn: Connection,
    owner_id: UUID,
    institution_id: str,
    accounts: Collection[tuple[str | None, str | None]],
) -> Row[Any] | None:
    """Find a connection that seems to hold one of these accounts, by name and mask.

    A name or mask that is not known could be any, so it counts as equal. After a bank
    is disconnected, only accounts that still count in the owner's totals matter.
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
        .outerjoin(
            AccountRow,
            sa.and_(
                AccountRow.owner_id == ProviderAccountRow.owner_id,
                AccountRow.id == ProviderAccountRow.account_id,
            ),
        )
        .where(
            ProviderConnection.owner_id == owner_id,
            ProviderConnection.institution_id == institution_id,
            AccountRow.archived_at.is_(None),
            sa.or_(
                AccountRow.id.is_not(None),
                ProviderConnection.state.not_in(
                    (ConnectionState.DISCONNECTING, ConnectionState.DISCONNECTED)
                ),
            ),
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
    found: Collection[SourceAccount],
) -> None:
    """Give each account that the provider reports a place, if it has none yet.

    It is a new account, one that the owner has under an old ID, or, if that is not
    certain, a question for the owner. Pass every account that the provider reports,
    because the ones that are missing may have a new ID.
    """
    lock_ledger(conn, owner_id)
    stored = {
        row.source_id: row
        for row in conn.execute(
            select(
                ProviderAccountRow.source_id,
                ProviderAccountRow.account_id,
                ProviderAccountRow.retired,
                ProviderAccountRow.name,
                ProviderAccountRow.mask,
                AccountRow.kind,
                AccountRow.currency,
            )
            .outerjoin(
                AccountRow,
                sa.and_(
                    AccountRow.owner_id == ProviderAccountRow.owner_id,
                    AccountRow.id == ProviderAccountRow.account_id,
                ),
            )
            .where(
                ProviderAccountRow.owner_id == owner_id,
                ProviderAccountRow.connection_id == connection_id,
            )
            .order_by(ProviderAccountRow.source_id)
        )
    }
    reported: dict[str, Description] = {}
    everything = set()
    for account in found:
        everything.add(account.source_id)
        row = stored.get(account.source_id)
        name, mask = account.name, account.mask
        supported = account.kind is not None and account.currency is not None
        if row.retired if row else not supported:
            # One that was retired is compared like a new one.
            link_account(
                conn, owner_id, connection_id, account.source_id, None, name, mask
            )
        if row is not None and (row.name, row.mask) != (name, mask):
            _update_link(
                conn, owner_id, connection_id, account.source_id, name=name, mask=mask
            )
        if account.kind is not None and account.currency is not None:
            reported[account.source_id] = _description(
                name, mask, account.kind, account.currency
            )
    linked = {
        source_id: row
        for source_id, row in stored.items()
        if row.account_id is not None and not row.retired
    }
    gone = {
        source_id: _description(row.name, row.mask, AccountType(row.kind), row.currency)
        for source_id, row in linked.items()
        if source_id not in everything
    }
    names = {account.source_id: account.name for account in found}
    new = [source_id for source_id in reported if source_id not in linked]
    matches = match_accounts(gone, reported, new)

    asked = {
        row.source_id: row.id
        for row in conn.execute(
            select(PossibleCopy.source_id, PossibleCopy.id).where(
                *_asked(owner_id, connection_id)
            )
        )
    }
    for source_id in asked.keys() - matches.unclear.keys():
        conn.execute(
            sa.delete(PossibleCopy).where(
                PossibleCopy.owner_id == owner_id, PossibleCopy.id == asked[source_id]
            )
        )
    ended = [
        source_id
        for source_id, row in stored.items()
        if row.account_id is None and not row.retired and source_id not in everything
    ]
    for source_id in ended:
        # If it comes back, it must not be left out without a question.
        _update_link(conn, owner_id, connection_id, source_id, retired=True)
    if ended:
        # A whole history closes the gaps that they left.
        start_over(conn, owner_id, connection_id)
    for source_id in new:
        this = reported[source_id]
        # A question keeps its ID, because the owner may be answering it right now.
        question = asked.get(source_id) or uuid4()
        described = (names[source_id], this.mask)
        if source_id not in stored and source_id in matches.same | matches.unclear:
            link_account(conn, owner_id, connection_id, source_id, None, *described)
        if source_id in matches.same:
            old_id = matches.same[source_id]
            continue_account(conn, owner_id, connection_id, old_id, source_id)
        elif source_id in matches.unclear:
            facts = {
                "kind": this.kind.value,
                "currency": this.currency,
                "may_be": [linked[i].account_id for i in matches.unclear[source_id]],
            }
            conn.execute(
                insert(PossibleCopy)
                .values(
                    owner_id=owner_id,
                    id=question,
                    connection_id=connection_id,
                    source_id=source_id,
                    **facts,
                )
                .on_conflict_do_update(index_elements=["owner_id", "id"], set_=facts)
            )
        else:
            _add_account(
                conn,
                owner_id,
                connection_id,
                source_id,
                question,
                described,
                this.kind.value,
                this.currency,
            )


def _description(
    name: str | None, mask: str | None, kind: AccountType, currency: str
) -> Description:
    return Description(None if name == UNNAMED else name, mask, kind, currency)


def _update_link(
    conn: Connection, owner_id: UUID, connection_id: UUID, source_id: str, **values: Any
) -> None:
    conn.execute(
        sa.update(ProviderAccountRow)
        .where(
            ProviderAccountRow.owner_id == owner_id,
            ProviderAccountRow.connection_id == connection_id,
            ProviderAccountRow.source_id == source_id,
        )
        .values(**values)
    )


def _add_account(
    conn: Connection,
    owner_id: UUID,
    connection_id: UUID,
    source_id: str,
    account_id: UUID,
    described: tuple[str, str | None],
    kind: str,
    currency: str,
) -> None:
    bank = conn.execute(
        select(ProviderConnection.provider, ProviderConnection.institution_name).where(
            ProviderConnection.owner_id == owner_id,
            ProviderConnection.id == connection_id,
        )
    ).one()
    conn.execute(
        sa.insert(AccountRow).values(
            owner_id=owner_id,
            id=account_id,
            name=described[0],
            kind=kind,
            currency=currency,
            source=bank.provider,
            institution_name=(bank.institution_name or "")[:LONGEST_INSTITUTION]
            or None,
        )
    )
    link_account(conn, owner_id, connection_id, source_id, account_id, *described)


def _asked(owner_id: UUID, connection_id: UUID) -> tuple[sa.ColumnElement[bool], ...]:
    return (
        PossibleCopy.owner_id == owner_id,
        PossibleCopy.connection_id == connection_id,
    )


def possible_copies(conn: Connection, owner_id: UUID) -> Sequence[Row[Any]]:
    """The accounts that count nowhere until the owner says what they are.

    Nothing is asked about a connection that has ended.
    """
    return conn.execute(
        select(
            PossibleCopy.id,
            PossibleCopy.connection_id,
            PossibleCopy.source_id,
            PossibleCopy.kind,
            PossibleCopy.currency,
            PossibleCopy.may_be,
            ProviderAccountRow.name,
            ProviderAccountRow.mask,
        )
        .join(
            ProviderAccountRow,
            sa.and_(
                ProviderAccountRow.owner_id == PossibleCopy.owner_id,
                ProviderAccountRow.connection_id == PossibleCopy.connection_id,
                ProviderAccountRow.source_id == PossibleCopy.source_id,
            ),
        )
        .join(
            ProviderConnection,
            sa.and_(
                ProviderConnection.owner_id == PossibleCopy.owner_id,
                ProviderConnection.id == PossibleCopy.connection_id,
            ),
        )
        .where(PossibleCopy.owner_id == owner_id, ProviderConnection.state.in_(REOPENS))
        .order_by(PossibleCopy.id)
    ).all()


def settle_possible_copy(
    conn: Connection, owner_id: UUID, copy: Row[Any], same_as: UUID | None
) -> None:
    """Store the owner's answer: one of the accounts it may be, or None for another.

    The next sync fetches what was left out. Lock the ledger before loading the copy.
    """
    _close(conn, owner_id, copy, same_as)
    if same_as is None:
        return
    for other in possible_copies(conn, owner_id):
        if other.connection_id == copy.connection_id and same_as in other.may_be:
            left = [account_id for account_id in other.may_be if account_id != same_as]
            if left:
                conn.execute(
                    sa.update(PossibleCopy)
                    .where(
                        PossibleCopy.owner_id == owner_id, PossibleCopy.id == other.id
                    )
                    .values(may_be=left)
                )
            else:
                _close(conn, owner_id, other, None)


def _close(
    conn: Connection, owner_id: UUID, copy: Row[Any], same_as: UUID | None
) -> None:
    conn.execute(
        sa.delete(PossibleCopy).where(
            PossibleCopy.owner_id == owner_id, PossibleCopy.id == copy.id
        )
    )
    source = (copy.connection_id, copy.source_id)
    if same_as is None:
        described = (copy.name, copy.mask)
        _add_account(
            conn, owner_id, *source, copy.id, described, copy.kind, copy.currency
        )
        return
    old_source_id = conn.execute(
        select(ProviderAccountRow.source_id).where(
            ProviderAccountRow.owner_id == owner_id,
            ProviderAccountRow.connection_id == copy.connection_id,
            ProviderAccountRow.account_id == same_as,
            ~ProviderAccountRow.retired,
        )
    ).scalar_one()
    continue_account(conn, owner_id, copy.connection_id, old_source_id, copy.source_id)
