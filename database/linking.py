"""Store consents, and the connection that each one leads to. See ADR 0021."""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import sqlalchemy as sa
from financial_core.account_matching import (
    UNNAMED,
    Description,
    match_accounts,
    may_be_typed_in,
)
from financial_core.accounts import AccountType
from financial_core.activity import Activity
from financial_core.connections import (
    FREE_BANK_LINKS,
    UNUSED_SIGN_INS,
    ConnectionState,
)
from financial_core.jobs import JobCause
from sqlalchemy import Connection, Row, select
from sqlalchemy.dialects.postgresql import insert

from database.activity import record_activity
from database.balances import continued_accounts
from database.holdings import move_holdings
from database.jobs import add_job
from database.ledger import lock_ledger, split_transactions
from database.models import (
    AccountRow,
    BankConsent,
    HoldingSnapshotRow,
    Owner,
    PossibleCopy,
    ProviderAccountRow,
    ProviderConnection,
)
from database.planned_payments import move_planned
from database.refresh import REOPENS, linked_balances, move_balances
from database.sync import (
    combine_accounts,
    continue_account,
    link_account,
    start_over,
)

# The source of an account that its owner typed in.
TYPED_IN = "manual"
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


@dataclass(frozen=True)
class Copy:
    """An account that the provider lists as new and that the owner may have already.

    It may be one of the provider's under an old ID, or one that the owner typed in.
    """

    id: UUID
    connection_id: UUID
    source_id: str
    name: str | None
    mask: str | None
    kind: str
    currency: str
    may_be: Sequence[UUID]
    answered_at: datetime | None
    same_as: UUID | None
    holdings_until: datetime | None
    change_asked_at: datetime | None
    change_to: UUID | None
    # Those of an answered one: its link, and the ID that its account had before.
    link_number: int = 0
    old_source_id: str | None = None


def count_bank_links(conn: Connection, owner_id: UUID) -> tuple[int, int]:
    """How many banks the owner has linked, ever, and how many they can link.

    A disconnected bank keeps its row, so it keeps counting. Lock the ledger before
    adding a connection, so that two of them cannot both take the last place.
    """
    used = select(sa.func.count()).where(ProviderConnection.owner_id == owner_id)
    row = conn.execute(
        select(used.scalar_subquery().label("used"), Owner.extra_bank_links).where(
            Owner.id == owner_id
        )
    ).one()
    return row.used, FREE_BANK_LINKS + row.extra_bank_links


def sign_ins_left(conn: Connection, owner_id: UUID) -> bool:
    """Whether another sign-in may be handed to the provider, which can charge for it.

    One that led to no connection counts, and so does one that is still at work or was
    cut off. Lock the ledger before claiming one.
    """
    unused = sa.select(sa.func.count()).where(
        BankConsent.owner_id == owner_id,
        BankConsent.connection_id.is_(None),
        sa.or_(
            BankConsent.claimed_at.is_not(None), BankConsent.withdrawn_at.is_not(None)
        ),
    )
    extra = select(Owner.extra_bank_links).where(Owner.id == owner_id)
    return conn.scalars(unused).one() < UNUSED_SIGN_INS + conn.scalars(extra).one()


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
        select(
            BankConsent.connection_id,
            BankConsent.version,
            BankConsent.claimed_at,
            # Nobody can say whether the provider finished one that was cut off.
            sa.or_(
                BankConsent.withdrawn_at.is_not(None),
                BankConsent.claimed_at < sa.func.clock_timestamp() - CLAIM_ENDS,
            ).label("used_up"),
        ).where(BankConsent.owner_id == owner_id, BankConsent.id == consent_id)
    ).one_or_none()


def claim_consent(conn: Connection, owner_id: UUID, consent_id: UUID) -> datetime:
    """Let one request at a time finish a sign-in, without a lock while it waits.

    Lock the ledger first, and look whether another request made a claim.
    """
    claimed_at = BankConsent.claimed_at
    return conn.scalars(
        _update_unused(owner_id, consent_id)
        .where(claimed_at.is_(None))
        .values(claimed_at=sa.func.clock_timestamp())
        .returning(sa.type_coerce(claimed_at, sa.DateTime(timezone=True)))
    ).one()


def release_consent(
    conn: Connection, owner_id: UUID, consent_id: UUID, claim: datetime
) -> None:
    """Let the sign-in be finished again, because the provider did not say it did."""
    conn.execute(
        _update_unused(owner_id, consent_id)
        .where(BankConsent.claimed_at == claim)
        .values(claimed_at=None)
    )


def end_consent(
    conn: Connection, owner_id: UUID, consent_id: UUID, claim: datetime
) -> None:
    """End a consent whose sign-in the provider finished and that has no connection."""
    now = sa.func.clock_timestamp()
    conn.execute(
        _update_unused(owner_id, consent_id)
        .where(BankConsent.claimed_at == claim, BankConsent.withdrawn_at.is_(None))
        .values(claimed_at=None, withdrawn_at=now)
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
) -> bool:
    """Give each account that the provider reports a place, if it has none yet.

    It is a new account, one that the owner has under an old ID, or, if that is not
    certain or the owner may have typed it in, a question for the owner. Pass every
    account that the provider reports, because the ones that are missing may have a new
    ID. True if one is a new account.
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
    moved_on = {i for ids in matches.unclear.values() for i in ids}
    moved_on |= set(matches.same.values())
    closing = (
        PossibleCopy.owner_id == owner_id,
        PossibleCopy.connection_id == connection_id,
        PossibleCopy.source_id.in_(moved_on),
        PossibleCopy.answered_at.is_not(None),
    )
    waiting = select(PossibleCopy.id).where(
        *closing, PossibleCopy.change_asked_at.is_not(None)
    )
    for copy_id in conn.scalars(waiting).all():
        record_activity(conn, owner_id, Activity.COPY_CHANGE_DROPPED, copy_id)
    conn.execute(
        sa.update(PossibleCopy)
        .where(*closing)
        .values(closed=True, change_asked_at=None, change_to=None)
    )
    _drop_candidates(
        conn,
        owner_id,
        connection_id,
        {linked[old_id].account_id for old_id in matches.same.values()},
    )

    questions = {
        row.source_id: row
        for row in conn.execute(
            select(PossibleCopy.source_id, PossibleCopy.id, PossibleCopy.may_be).where(
                *_asked(owner_id, connection_id)
            )
        )
    }
    asked = {source_id: row.id for source_id, row in questions.items()}
    typed_in = _typed_in_accounts(conn, owner_id)
    unclear: dict[str, list[UUID]] = {}
    for source_id in new:
        if source_id in matches.same:
            continue
        may_be = [linked[i].account_id for i in matches.unclear.get(source_id, ())]
        known = questions[source_id].may_be if source_id in questions else ()
        may_be += [
            row.id
            for row in typed_in
            # One that was archived or renamed after we asked can still be the answer,
            # and only the question keeps its money from counting twice.
            if (row.archived_at is None or row.id in known)
            and may_be_typed_in(
                _description(row.name, None, AccountType(row.kind), row.currency),
                reported[source_id],
                asked=row.id in known,
            )
        ]
        if may_be:
            unclear[source_id] = may_be
    for source_id in asked.keys() - unclear.keys():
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
        waits = source_id in matches.same or source_id in unclear
        if source_id not in stored and waits:
            link_account(conn, owner_id, connection_id, source_id, None, *described)
        if source_id in matches.same:
            old_id = matches.same[source_id]
            continue_account(conn, owner_id, connection_id, old_id, source_id)
        elif source_id in unclear:
            facts = {
                "kind": this.kind.value,
                "currency": this.currency,
                "may_be": unclear[source_id],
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
    return bool(set(new) - matches.same.keys() - unclear.keys())


def _typed_in_accounts(conn: Connection, owner_id: UUID) -> Sequence[Row[Any]]:
    """Those that no bank's account continues yet."""
    continued = continued_accounts(owner_id).subquery()
    return conn.execute(
        select(
            AccountRow.id,
            AccountRow.name,
            AccountRow.kind,
            AccountRow.currency,
            AccountRow.archived_at,
        )
        .where(
            AccountRow.owner_id == owner_id,
            AccountRow.source == TYPED_IN,
            AccountRow.id.not_in(select(continued.c.old_id)),
        )
        .order_by(AccountRow.id)
    ).all()


def _drop_candidates(
    conn: Connection, owner_id: UUID, connection_id: UUID, account_ids: set[UUID]
) -> None:
    """No answer can name an account that has just gone on under a new ID by itself."""
    copies = conn.execute(
        select(
            PossibleCopy.id,
            PossibleCopy.may_be,
            PossibleCopy.change_to,
            PossibleCopy.change_asked_at,
        ).where(
            PossibleCopy.owner_id == owner_id,
            PossibleCopy.connection_id == connection_id,
            PossibleCopy.answered_at.is_not(None),
            ~PossibleCopy.closed,
        )
    ).all()
    for copy in copies:
        left = [i for i in copy.may_be if i not in account_ids]
        if len(left) == len(copy.may_be):
            continue
        values: dict[str, Any] = {"may_be": left} if left else {"closed": True}
        if not left or copy.change_to in account_ids:
            values |= {"change_asked_at": None, "change_to": None}
            if copy.change_asked_at is not None:
                record_activity(conn, owner_id, Activity.COPY_CHANGE_DROPPED, copy.id)
        conn.execute(
            sa.update(PossibleCopy)
            .where(PossibleCopy.owner_id == owner_id, PossibleCopy.id == copy.id)
            .values(**values)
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
    described: tuple[str | None, str | None],
    kind: str,
    currency: str,
) -> None:
    name, _ = described
    _insert_account(conn, owner_id, connection_id, account_id, name, kind, currency)
    link_account(conn, owner_id, connection_id, source_id, account_id, *described)


def _insert_account(
    conn: Connection,
    owner_id: UUID,
    connection_id: UUID,
    account_id: UUID,
    name: str | None,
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
            name=name or UNNAMED,
            kind=kind,
            currency=currency,
            source=bank.provider,
            institution_name=(bank.institution_name or "")[:LONGEST_INSTITUTION]
            or None,
        )
    )


def _asked(owner_id: UUID, connection_id: UUID) -> tuple[sa.ColumnElement[bool], ...]:
    return (
        PossibleCopy.owner_id == owner_id,
        PossibleCopy.connection_id == connection_id,
        PossibleCopy.answered_at.is_(None),
    )


def possible_copies(conn: Connection, owner_id: UUID) -> list[Copy]:
    """The accounts that count nowhere until the owner says what they are.

    Nothing is asked about a connection that has ended.
    """
    copies = _copies(conn, owner_id)
    continued = _continued(conn, owner_id)
    return [
        replace(copy, may_be=_free(copy, copies, continued))
        for copy in copies
        if copy.answered_at is None
    ]


def answered_copies(
    conn: Connection, owner_id: UUID, *, ended: bool = False
) -> list[Copy]:
    """The answers that can still change, with the accounts that each could name.

    An answer is history once the provider has given that account yet another ID, or
    once the connection has ended. Ask for those too to finish what is still open.

    An account that goes on from a typed-in one is still an account of its own, so its
    answer can name those of the provider as well. The other way takes two changes.
    """
    copies = _copies(conn, owner_id, ended)
    continued = _continued(conn, owner_id)
    typed_in = set(
        conn.scalars(
            select(AccountRow.id).where(
                AccountRow.owner_id == owner_id, AccountRow.source == TYPED_IN
            )
        )
    )
    links = conn.execute(
        select(
            ProviderAccountRow.connection_id,
            ProviderAccountRow.source_id,
            ProviderAccountRow.account_id,
            ProviderAccountRow.retired,
            ProviderAccountRow.link_number,
        ).where(
            ProviderAccountRow.owner_id == owner_id,
            ProviderAccountRow.account_id.is_not(None),
        )
    ).all()
    current = {link.account_id: link for link in links if not link.retired}
    replaced = {
        (link.account_id, link.link_number + 1): link.source_id
        for link in links
        if link.retired
    }
    last_readings = {
        row.account_id: row.observed_at
        for row in conn.execute(linked_balances(owner_id))
    }
    found = []
    for copy in copies:
        # The provider's old account that this one goes on as.
        merged = None if copy.same_as in typed_in else copy.same_as
        link = current.get(merged or copy.id)
        if copy.answered_at is None or link is None or link.source_id != copy.source_id:
            continue
        old = replaced.get((merged, link.link_number)) if merged else None
        if merged and old is None:
            continue

        def is_listed(account_id: UUID, since: datetime = copy.answered_at) -> bool:
            """Whether the bank still reports it, so that it is not under a new ID."""
            last = last_readings.get(account_id)
            return last is not None and last > since

        may_be = [
            account_id
            for account_id in _free(copy, copies, continued)
            if account_id == copy.same_as
            or (account_id in typed_in and merged is None)
            or (account_id in current and not is_listed(account_id))
        ]
        if may_be:
            found.append(
                replace(
                    copy,
                    may_be=may_be,
                    link_number=link.link_number,
                    old_source_id=old,
                )
            )
    return found


def _copies(conn: Connection, owner_id: UUID, ended: bool = False) -> list[Copy]:
    rows = conn.execute(
        select(
            PossibleCopy.id,
            PossibleCopy.connection_id,
            PossibleCopy.source_id,
            PossibleCopy.kind,
            PossibleCopy.currency,
            PossibleCopy.may_be,
            PossibleCopy.answered_at,
            PossibleCopy.same_as,
            PossibleCopy.holdings_until,
            PossibleCopy.change_asked_at,
            PossibleCopy.change_to,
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
        .where(
            PossibleCopy.owner_id == owner_id,
            ~PossibleCopy.closed,
            *(() if ended else (ProviderConnection.state.in_(REOPENS),)),
        )
        .order_by(PossibleCopy.id)
    )
    return [Copy(**row._mapping) for row in rows]


def _continued(conn: Connection, owner_id: UUID) -> dict[UUID, UUID]:
    """The typed-in accounts, with the one that each goes on as at a provider."""
    rows = conn.execute(continued_accounts(owner_id))
    return {row.old_id: row.new_id for row in rows}


def _free(
    copy: Copy, copies: Collection[Copy], continued: Mapping[UUID, UUID]
) -> list[UUID]:
    """The accounts that no other copy goes on as, because only one can.

    A typed-in one stays taken after the connection that took it has ended.
    """
    taken: set[UUID | None] = {
        old_id for old_id, new_id in continued.items() if new_id != copy.id
    }
    taken |= {
        account_id
        for other in copies
        if other.id != copy.id
        for account_id in (other.same_as, other.change_to)
    }
    return [account_id for account_id in copy.may_be if account_id not in taken]


def settle_possible_copy(
    conn: Connection, owner_id: UUID, copy: Copy, same_as: UUID | None
) -> None:
    """Store the owner's answer: one of the accounts it may be, or None for another.

    The next sync fetches what was left out. Lock the ledger before loading the copy.
    """
    # An update that was saving something is done now, so that came before the answer.
    _lock_connection(conn, owner_id, copy.connection_id)
    answered_at = conn.execute(select(sa.func.clock_timestamp())).scalar_one()
    typed_in = _is_typed_in(conn, owner_id, same_as)
    if same_as is None or typed_in:
        described = (copy.name, copy.mask)
        source = (copy.connection_id, copy.source_id)
        _add_account(
            conn, owner_id, *source, copy.id, described, copy.kind, copy.currency
        )
    else:
        old_source_id = _source_of(conn, owner_id, copy.connection_id, same_as)
        continue_account(
            conn, owner_id, copy.connection_id, old_source_id, copy.source_id
        )
    holdings_until = _newest_holdings(conn, owner_id, same_as)
    _record_answer(conn, owner_id, copy.id, same_as, answered_at, holdings_until)
    if same_as is not None and typed_in:
        _archive(conn, owner_id, same_as, answered_at)
    if same_as is not None:
        # Any connection can ask about a typed-in account.
        _settle_others(conn, owner_id, None if typed_in else copy.connection_id)


def _is_typed_in(conn: Connection, owner_id: UUID, account_id: UUID | None) -> bool:
    source = select(AccountRow.source).where(
        AccountRow.owner_id == owner_id, AccountRow.id == account_id
    )
    return account_id is not None and conn.scalar(source) == TYPED_IN


def _archive(
    conn: Connection, owner_id: UUID, account_id: UUID, answered_at: datetime
) -> None:
    """Close a typed-in account that goes on at a provider.

    The time is that of the answer, so that a change can tell this from archiving by
    hand, which stays.
    """
    conn.execute(
        sa.update(AccountRow)
        .where(
            AccountRow.owner_id == owner_id,
            AccountRow.id == account_id,
            AccountRow.archived_at.is_(None),
        )
        .values(archived_at=answered_at)
    )


def _lock_connection(conn: Connection, owner_id: UUID, connection_id: UUID) -> None:
    conn.execute(
        select(ProviderConnection.id)
        .where(
            ProviderConnection.owner_id == owner_id,
            ProviderConnection.id == connection_id,
        )
        .with_for_update(key_share=True)
    )


def _settle_others(
    conn: Connection, owner_id: UUID, connection_id: UUID | None
) -> None:
    """An account that can be no other one any more is a new one.

    Without a connection, look at all of them, and let each that gets one be updated.
    """
    for copy in possible_copies(conn, owner_id):
        if connection_id in (None, copy.connection_id) and not copy.may_be:
            if connection_id is None:
                add_job(conn, owner_id, copy.connection_id, JobCause.OWNER)
            settle_possible_copy(conn, owner_id, copy, None)
            record_activity(conn, owner_id, Activity.COPY_SETTLED, copy.id)


def _source_of(
    conn: Connection, owner_id: UUID, connection_id: UUID, account_id: UUID
) -> str:
    return conn.execute(
        select(ProviderAccountRow.source_id).where(
            ProviderAccountRow.owner_id == owner_id,
            ProviderAccountRow.connection_id == connection_id,
            ProviderAccountRow.account_id == account_id,
            ~ProviderAccountRow.retired,
        )
    ).scalar_one()


def _newest_holdings(
    conn: Connection, owner_id: UUID, account_id: UUID | None
) -> datetime | None:
    return conn.scalar(
        select(sa.func.max(HoldingSnapshotRow.as_of)).where(
            HoldingSnapshotRow.owner_id == owner_id,
            HoldingSnapshotRow.account_id == account_id,
        )
    )


def _record_answer(
    conn: Connection,
    owner_id: UUID,
    copy_id: UUID,
    same_as: UUID | None,
    answered_at: datetime | sa.Function[datetime],
    holdings_until: datetime | None,
) -> None:
    """Store an answer that has just been carried out.

    Whatever the account it names got from then on may have to move again.
    """
    conn.execute(
        sa.update(PossibleCopy)
        .where(PossibleCopy.owner_id == owner_id, PossibleCopy.id == copy_id)
        .values(
            answered_at=answered_at,
            same_as=same_as,
            holdings_until=holdings_until,
            change_asked_at=None,
            change_to=None,
        )
    )


def ask_for_change(
    conn: Connection, owner_id: UUID, copy: Copy, same_as: UUID | None
) -> None:
    """Store another answer for the worker to carry out, or go back to the one it has.

    A typed-in account needs no worker, because nothing moves: the totals only stop or
    start to count it. Lock the ledger before loading the copy.
    """
    answer = copy.same_as if copy.change_asked_at is None else copy.change_to
    if same_as != answer:
        record_activity(conn, owner_id, Activity.COPY_ANSWER_CHANGED, copy.id)
    stands = copy.same_as
    if _is_typed_in(conn, owner_id, stands) and same_as != stands:
        conn.execute(
            sa.update(AccountRow)
            .where(
                AccountRow.owner_id == owner_id,
                AccountRow.id == stands,
                # Unless the owner had archived it by hand.
                AccountRow.archived_at == copy.answered_at,
            )
            .values(archived_at=None)
        )
        stands = None
    if _is_typed_in(conn, owner_id, same_as):
        assert same_as is not None and copy.answered_at is not None
        stands = same_as
        _archive(conn, owner_id, same_as, copy.answered_at)
    changes = same_as != stands
    conn.execute(
        sa.update(PossibleCopy)
        .where(PossibleCopy.owner_id == owner_id, PossibleCopy.id == copy.id)
        .values(
            same_as=stands,
            change_asked_at=sa.func.clock_timestamp() if changes else None,
            change_to=same_as if changes else None,
        )
    )
    if stands is not None and stands != copy.same_as:
        _settle_others(conn, owner_id, None)


def carry_out_changes(conn: Connection, owner_id: UUID, connection_id: UUID) -> None:
    """Move what the bank reported to the accounts that the owner's new answers name.

    All of it happens in the caller's transaction, so no total sees a part of it. It
    needs nothing from the bank, and works after a disconnect too. A change that is no
    longer possible is dropped.
    """
    # Before looking, because a job may start while the request that needs it commits.
    # A sync takes its locks in this order too, and saving balances takes the second.
    lock_ledger(conn, owner_id)
    asked = (
        PossibleCopy.owner_id == owner_id,
        PossibleCopy.connection_id == connection_id,
        PossibleCopy.change_asked_at.is_not(None),
    )
    if conn.scalar(select(PossibleCopy.id).where(*asked).limit(1)) is None:
        return
    _lock_connection(conn, owner_id, connection_id)
    for copy_id in conn.scalars(select(PossibleCopy.id).where(*asked)).all():
        for copy in answered_copies(conn, owner_id, ended=True):
            if copy.id == copy_id and copy.change_to in (None, *copy.may_be):
                _change(conn, owner_id, copy)
                record_activity(conn, owner_id, Activity.COPY_CHANGE_DONE, copy_id)
                break
        else:
            conn.execute(
                sa.update(PossibleCopy)
                .where(PossibleCopy.owner_id == owner_id, PossibleCopy.id == copy_id)
                .values(change_asked_at=None, change_to=None)
            )
            record_activity(conn, owner_id, Activity.COPY_CHANGE_DROPPED, copy_id)
    _settle_others(conn, owner_id, connection_id)


def _change(conn: Connection, owner_id: UUID, copy: Copy) -> None:
    """Carry out one change. The copy has its own account in between."""
    source = (conn, owner_id, copy.connection_id)
    if copy.same_as is not None:
        assert copy.old_source_id is not None and copy.answered_at is not None
        _insert_account(*source, copy.id, copy.name, copy.kind, copy.currency)
        _update_link(*source, copy.source_id, account_id=copy.id, link_number=0)
        _update_link(*source, copy.old_source_id, retired=False)
        both = (conn, owner_id, copy.same_as, copy.id)
        split_transactions(*both, copy.link_number, copy.answered_at)
        move_balances(*both, since=copy.answered_at)
        move_holdings(*both, after=copy.holdings_until)
    same_as = copy.change_to
    holdings_until = _newest_holdings(conn, owner_id, same_as)
    if same_as is not None:
        old_source_id = _source_of(*source, same_as)
        link_number = (
            1
            + conn.execute(
                select(ProviderAccountRow.link_number).where(
                    ProviderAccountRow.owner_id == owner_id,
                    ProviderAccountRow.connection_id == copy.connection_id,
                    ProviderAccountRow.source_id == old_source_id,
                )
            ).scalar_one()
        )
        _update_link(*source, old_source_id, retired=True)
        _update_link(
            *source, copy.source_id, account_id=same_as, link_number=link_number
        )
        combine_accounts(*source, copy.id, same_as, link_number)
        move_balances(conn, owner_id, copy.id, same_as)
        move_holdings(conn, owner_id, copy.id, same_as)
        move_planned(conn, owner_id, copy.id, same_as)
        conn.execute(
            sa.delete(AccountRow).where(
                AccountRow.owner_id == owner_id, AccountRow.id == copy.id
            )
        )
    # Last, because the worker may delete only while the change is open. The rows that
    # this transaction hid have the same time. The bank had nothing for that account
    # meanwhile, or it could not have been named.
    _record_answer(conn, owner_id, copy.id, same_as, sa.func.now(), holdings_until)
