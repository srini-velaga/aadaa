"""Store provider connections, and each sync together with its cursor. See ADR 0016."""

from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from itertools import accumulate, batched
from typing import Any
from uuid import UUID, uuid4

import sqlalchemy as sa
from financial_core.accounts import Money
from financial_core.cash_flow import TransferDecision
from financial_core.ledger import Category, Transaction, Unsaved
from sqlalchemy import Connection, Row, select
from sqlalchemy.dialects.postgresql import insert

from database.ledger import (
    BATCH,
    Change,
    Move,
    Record,
    Remove,
    answered_transactions,
    apply_changes,
    combine_transactions,
    load_ledger,
    lock_ledger,
    renumber_transaction,
    set_known_since,
)
from database.models import (
    AccountRow,
    PossibleCopy,
    ProviderAccountRow,
    ProviderConnection,
    TransactionRow,
    UnreadableRow,
)

# Few accounts go longer without a transaction. See ADR 0021.
COVERS = timedelta(days=31)


@dataclass(frozen=True)
class SourceTransaction:
    source_id: str
    source_account_id: str
    amount: Money
    posted_on: date  # The provider's provisional date while pending.
    pending: bool
    merchant: str | None
    category: Category | None
    predecessor_source_id: str | None
    authorized_on: date | None
    merchant_source_id: str | None
    category_detail: str | None
    category_confidence: str | None


@dataclass(frozen=True)
class Gap:
    """A transaction that exists at the provider and cannot be stored."""

    source_id: str
    source_account_id: str
    # None when it is pending or its date is unknown.
    posted_on: date | None


@dataclass(frozen=True)
class SourcePage:
    """Each ID is in rows or gaps at most once, in its newest version."""

    rows: Collection[SourceTransaction]
    gaps: Collection[Gap]
    # Applied last.
    removed: Collection[str]


@dataclass(frozen=True)
class SyncChanges:
    """Every page of one sync, in order."""

    # None if the provider has no transactions yet.
    cursor: str | None
    # True when the sync started from no cursor, so it holds everything there is.
    full: bool
    pages: Sequence[SourcePage]


class UnknownAccount(Exception):
    """The provider reports an account that link_account has not been called for."""

    def __str__(self) -> str:
        return "A provider account is not linked yet."


class ConsentWithdrawn(Exception):
    """The owner disconnected the bank while its data was being fetched."""

    def __str__(self) -> str:
        return "The owner has withdrawn consent."


def require_consent(conn: Connection, owner_id: UUID, connection_id: UUID) -> None:
    """Hold the connection as it is until the caller's transaction ends.

    Fails if the owner has no such connection.
    """
    withdrawn_at = conn.execute(
        select(ProviderConnection.withdrawn_at)
        .where(
            ProviderConnection.owner_id == owner_id,
            ProviderConnection.id == connection_id,
        )
        .with_for_update(key_share=True)
    ).scalar_one()
    if withdrawn_at is not None:
        raise ConsentWithdrawn


def find_connection(
    conn: Connection, owner_id: UUID, provider: str, source_id: str
) -> UUID | None:
    return conn.scalar(
        select(ProviderConnection.id).where(
            ProviderConnection.owner_id == owner_id,
            ProviderConnection.provider == provider,
            ProviderConnection.source_id == source_id,
        )
    )


def add_connection(
    conn: Connection,
    owner_id: UUID,
    provider: str,
    source_id: str,
    institution_id: str | None = None,
    institution_name: str | None = None,
) -> UUID:
    """Return our ID for the provider's connection, which stays the same on repeats."""
    lock_ledger(conn, owner_id)
    found = find_connection(conn, owner_id, provider, source_id)
    if found is not None:
        return found
    connection_id = uuid4()
    conn.execute(
        sa.insert(ProviderConnection).values(
            owner_id=owner_id,
            id=connection_id,
            provider=provider,
            source_id=source_id,
            institution_id=institution_id,
            institution_name=institution_name,
        )
    )
    return connection_id


def link_account(
    conn: Connection,
    owner_id: UUID,
    connection_id: UUID,
    source_id: str,
    account_id: UUID | None,
    name: str | None = None,
    mask: str | None = None,
) -> None:
    """Say which account holds a provider account's rows.

    None means that the ledger cannot hold it or that the owner has to decide, so its
    rows are kept as gaps. Giving it an account later clears the cursor, and the next
    sync fetches them again. A retired ID starts anew.
    """
    lock_ledger(conn, owner_id)
    this_link = (
        ProviderAccountRow.owner_id == owner_id,
        ProviderAccountRow.connection_id == connection_id,
        ProviderAccountRow.source_id == source_id,
    )
    known = conn.execute(
        select(ProviderAccountRow.account_id, ProviderAccountRow.retired).where(
            *this_link
        )
    ).one_or_none()
    if known is None:
        conn.execute(
            sa.insert(ProviderAccountRow).values(
                owner_id=owner_id,
                connection_id=connection_id,
                source_id=source_id,
                account_id=account_id,
                name=name,
                mask=mask,
            )
        )
    elif not known.retired and known.account_id == account_id:
        return
    elif not known.retired and known.account_id is not None:
        raise ValueError("The provider account is already linked")
    else:
        conn.execute(
            sa.update(ProviderAccountRow)
            .where(*this_link)
            .values(account_id=account_id, retired=False)
        )
        start_over(conn, owner_id, connection_id)


def start_over(conn: Connection, owner_id: UUID, connection_id: UUID) -> None:
    """Let the next sync fetch the whole history."""
    conn.execute(
        sa.update(ProviderConnection)
        .where(
            ProviderConnection.owner_id == owner_id,
            ProviderConnection.id == connection_id,
        )
        .values(cursor=None)
    )


def continue_account(
    conn: Connection,
    owner_id: UUID,
    connection_id: UUID,
    old_source_id: str,
    new_source_id: str,
) -> None:
    """Keep an account whose provider now reports it under another ID.

    Both IDs must be known, and no account may be linked to the new one. The next sync
    fetches the whole history, which replaces what came under the old ID. That one stays
    with the account, because its rows and gaps still name it.
    """
    lock_ledger(conn, owner_id)
    old_link = (
        ProviderAccountRow.owner_id == owner_id,
        ProviderAccountRow.connection_id == connection_id,
        ProviderAccountRow.source_id == old_source_id,
    )
    old = conn.execute(
        select(ProviderAccountRow.account_id, ProviderAccountRow.link_number).where(
            *old_link
        )
    ).one()
    conn.execute(sa.update(ProviderAccountRow).where(*old_link).values(retired=True))
    link_account(conn, owner_id, connection_id, new_source_id, old.account_id)
    conn.execute(
        sa.update(ProviderAccountRow)
        .where(
            ProviderAccountRow.owner_id == owner_id,
            ProviderAccountRow.connection_id == connection_id,
            ProviderAccountRow.source_id == new_source_id,
        )
        .values(link_number=old.link_number + 1)
    )


def load_cursor(conn: Connection, owner_id: UUID, connection_id: UUID) -> str | None:
    """Return where the next sync starts. Fails if the owner has no such connection."""
    return conn.execute(
        select(ProviderConnection.cursor).where(
            ProviderConnection.owner_id == owner_id,
            ProviderConnection.id == connection_id,
        )
    ).scalar_one()


def save_sync(
    conn: Connection,
    owner_id: UUID,
    connection_id: UUID,
    start: str | None,
    changes: SyncChanges,
) -> bool:
    """Apply one sync and move the cursor in the caller's transaction.

    False, with nothing written, if the cursor is no longer the one that this sync
    started from. Its changes may be older than what is stored, so drop them. The same
    goes for an answer about a possible copy that came after this transaction began,
    because what it hides would look as if it was hidden before the answer.
    """
    lock_ledger(conn, owner_id)
    require_consent(conn, owner_id, connection_id)
    answered = sa.exists(PossibleCopy.id).where(
        PossibleCopy.owner_id == owner_id,
        PossibleCopy.connection_id == connection_id,
        PossibleCopy.answered_at > sa.func.now(),
    )
    if conn.scalar(select(answered)):
        return False
    accounts = linked_accounts(conn, owner_id, connection_id, retired=True)
    for page in changes.pages:
        reported = {row.source_account_id for row in page.rows}
        if not reported | {g.source_account_id for g in page.gaps} <= accounts.keys():
            raise UnknownAccount
    moved = conn.execute(
        sa.update(ProviderConnection)
        .where(
            ProviderConnection.owner_id == owner_id,
            ProviderConnection.id == connection_id,
            ProviderConnection.cursor.is_not_distinct_from(start),
        )
        .values(cursor=changes.cursor)
    )
    if moved.rowcount == 0:
        return False

    stored = _stored_rows(conn, owner_id, connection_id)
    saved_gaps = _saved_gaps(conn, owner_id, connection_id)
    live = {(r.account_id, r.source_id): r for r in stored if r.removed_at is None}
    # A row that moved leaves a hidden copy in each account it was in.
    copies: dict[str, set[UUID]] = {}
    for stored_row in stored:
        copies.setdefault(stored_row.source_id, set()).add(stored_row.account_id)
    # What exists once every page is applied. An unreadable change to a stored row
    # adds a gap and leaves the row as it was.
    rows: dict[str, SourceTransaction] = {}
    gaps: dict[str, Gap] = {}
    closed: set[str] = set()
    ledger: list[Change] = []
    for page in changes.pages:
        gaps |= {gap.source_id: gap for gap in page.gaps}
        for row in page.rows:
            account = accounts[row.source_account_id]
            if account.currency != row.amount.currency:
                posted_on = None if row.pending else row.posted_on
                gaps[row.source_id] = Gap(
                    row.source_id, row.source_account_id, posted_on
                )
                continue
            ledger.append(_record(account, row))
            known = copies.setdefault(row.source_id, set())
            ledger += [
                Move(row.source_id, other, account.id) for other in known - {account.id}
            ]
            known.add(account.id)
            rows[row.source_id] = row
            gaps.pop(row.source_id, None)
            closed.add(row.source_id)
        for source_id in page.removed:
            ledger += [Remove(held, source_id) for held in copies.get(source_id, ())]
            rows.pop(source_id, None)
            gaps.pop(source_id, None)
            closed.add(source_id)

    if changes.full:
        missing_rows, missing_gaps = _missing(
            list(live.values()), saved_gaps, rows, gaps, accounts
        )
        ledger += _hide(r for r in live.values() if r.source_id in missing_rows)
        closed |= missing_gaps
    apply_changes(conn, owner_id, ledger)
    _save_gaps(
        conn,
        owner_id,
        connection_id,
        closed=[g.source_id for g in saved_gaps if g.source_id in closed],
        gaps=gaps.values(),
    )
    _replace_history(conn, owner_id, connection_id, stored)
    return True


def combine_accounts(
    conn: Connection,
    owner_id: UUID,
    connection_id: UUID,
    old_account_id: UUID,
    new_account_id: UUID,
    link_number: int,
) -> None:
    """Move an account's rows into the one that it turned out to be.

    Link its provider account there first. The rows replace what that account has from
    an older link, as if a sync had just fetched them.
    """
    earlier = _stored_rows(conn, owner_id, connection_id)
    combine_transactions(conn, owner_id, old_account_id, new_account_id, link_number)
    _replace_history(conn, owner_id, connection_id, earlier)


def _replace_history(
    conn: Connection, owner_id: UUID, connection_id: UUID, earlier: Sequence[Row[Any]]
) -> None:
    """Hide what the new history of an account covers, and pass the answers on."""
    accounts = linked_accounts(conn, owner_id, connection_id, retired=True)
    stored = _stored_rows(conn, owner_id, connection_id)
    gaps = {g.source_id: g for g in _saved_gaps(conn, owner_id, connection_id)}
    old_rows, old_gaps = _outdated(stored, gaps, accounts)
    apply_changes(conn, owner_id, _hide(old_rows))
    counted = {r.id for r in stored if r.removed_at is None} - {r.id for r in old_rows}
    set_known_since(conn, owner_id, _known_before(earlier, stored, accounts))
    _keep_answers(conn, owner_id, earlier, stored, counted, accounts)
    _save_gaps(conn, owner_id, connection_id, closed=old_gaps, gaps=())


def _hide(rows: Iterable[Row[Any]]) -> list[Change]:
    # A pending row whose posted one goes first would count for a moment, and keep the
    # owner's answers.
    pending_first = sorted(rows, key=lambda row: not row.pending)
    return [Remove(row.account_id, row.source_id) for row in pending_first]


def _record(account: Row[Any], row: SourceTransaction) -> Record:
    return Record(
        account_id=account.id,
        source_id=row.source_id,
        currency=row.amount.currency,
        amount=row.amount.amount,
        posted_on=row.posted_on,
        pending=row.pending,
        merchant=row.merchant,
        provider_category=row.category,
        predecessor_source_id=row.predecessor_source_id,
        link_number=account.link_number,
        authorized_on=row.authorized_on,
        merchant_source_id=row.merchant_source_id,
        category_detail=row.category_detail,
        category_confidence=row.category_confidence,
    )


def _missing(
    stored: Sequence[Row[Any]],
    saved_gaps: Sequence[Row[Any]],
    rows: Mapping[str, SourceTransaction],
    gaps: Mapping[str, Gap],
    accounts: Mapping[str, Row[Any]],
) -> tuple[set[str], set[str]]:
    """Find the stored IDs that a full history no longer has. See ADR 0006.

    What an account has from an earlier ID is left to _outdated, because this history
    can be the first part of a new one.
    """
    current = _link_numbers(accounts)

    def place(source_account_id: str) -> UUID | str:
        # An account can have had several IDs. One that we do not hold has only its own.
        return accounts[source_account_id].id or source_account_id

    returned = rows.keys() | gaps.keys()
    posted: list[tuple[str, date]] = [
        (gap.source_account_id, gap.posted_on)
        for gap in gaps.values()
        if gap.posted_on is not None
    ]
    posted += [
        (row.source_account_id, row.posted_on)
        for row in rows.values()
        # An unreadable change is newer than the row, and may have another date.
        if not row.pending and row.source_id not in gaps
    ]
    oldest: dict[UUID | str, date] = {}
    for account, day in posted:
        oldest[place(account)] = min(day, oldest.get(place(account), day))

    def is_missing(source_id: str, held_by: UUID | str, posted_on: date | None) -> bool:
        # The provider may offer less history than is stored.
        predates = posted_on is not None and posted_on < oldest.get(held_by, date.max)
        return source_id not in returned and not predates

    lost = {
        r.source_id
        for r in stored
        if r.link_number == current[r.account_id]
        and is_missing(r.source_id, r.account_id, _posted_on(r))
    }
    kept = {r.source_id for r in stored} - lost

    def is_closed(gap: Row[Any]) -> bool:
        account = accounts[gap.source_account_id]
        if account.retired:
            # Without a place, no later history can cover it.
            return account.id is None and gap.source_id not in returned
        return gap.source_id not in kept and is_missing(
            gap.source_id, place(gap.source_account_id), gap.posted_on
        )

    return lost, {gap.source_id for gap in saved_gaps if is_closed(gap)}


def _outdated(
    stored: Sequence[Row[Any]],
    open_gaps: Mapping[str, Row[Any]],
    accounts: Mapping[str, Row[Any]],
) -> tuple[list[Row[Any]], set[str]]:
    """Find what an account still has from an old ID and its new history covers.

    That history can arrive in parts. A day is covered if the new ID listed a posted
    row on it or shortly before, so one late row does not hide months that the
    provider no longer offers. One that it has withdrawn since covers its days too.
    """
    current = _link_numbers(accounts)
    listed = [row for row in stored if row.removed_at is None]
    days: dict[UUID, list[date]] = {}
    for row in stored:
        if row.link_number == current[row.account_id] and not row.pending:
            days.setdefault(row.account_id, []).append(row.posted_on)
    for found in days.values():
        found.sort()

    def covered(account_id: UUID | None, posted_on: date | None) -> bool:
        if account_id is None or account_id not in days:
            return False
        if posted_on is None:
            return True
        earlier = bisect_right(days[account_id], posted_on)
        last = days[account_id][earlier - 1] if earlier else None
        return last is not None and posted_on - last <= COVERS

    # The provider still lists these, in a version that cannot be read.
    unreadable = {
        source_id
        for source_id, gap in open_gaps.items()
        if not accounts[gap.source_account_id].retired
    }
    rows = [
        row
        for row in listed
        if row.link_number < current[row.account_id]
        and row.source_id not in unreadable
        and covered(row.account_id, _posted_on(row))
    ]
    return rows, {
        source_id
        for source_id, gap in open_gaps.items()
        if source_id not in unreadable
        and covered(accounts[gap.source_account_id].id, gap.posted_on)
    }


def _link_numbers(accounts: Mapping[str, Row[Any]]) -> dict[UUID, int]:
    return {a.id: a.link_number for a in accounts.values() if a.id and not a.retired}


def _known_before(
    earlier: Sequence[Row[Any]],
    stored: Sequence[Row[Any]],
    accounts: Mapping[str, Row[Any]],
) -> list[tuple[UUID, datetime]]:
    """Find the new rows of an account with another ID that are old, and since when.

    Each takes the time of an equal row that it can stand for. The provider may also
    list a charge differently, so one without an equal takes the first time at which we
    had such a row of its day or a later one. See ADR 0030.
    """
    moved = {account_id: n for account_id, n in _link_numbers(accounts).items() if n}
    before = {(row.account_id, row.id): row for row in earlier}
    rows = {(r.account_id, r.source_id): r for r in stored if r.account_id in moved}
    added = {key for key, row in rows.items() if (row.account_id, row.id) not in before}
    if not added:
        return []
    replaced = {(r.account_id, r.predecessor_source_id) for r in rows.values()}

    equal: dict[tuple[Any, ...], datetime] = {}
    days: dict[UUID, list[tuple[date, datetime]]] = {}
    for key, row in rows.items():
        if key in added:
            continue
        was = before[row.account_id, row.id]
        older = was.link_number < moved[row.account_id]
        # Transactions can also get other IDs later than their account. One with a
        # newer version has not gone.
        gone = row.removed_at is not None and key not in replaced
        if older or gone:
            known = equal.get(_facts(row), row.known_since)
            equal[_facts(row)] = min(known, row.known_since)
        if older or (gone and was.removed_at is None):
            days.setdefault(row.account_id, []).append((row.posted_on, row.known_since))
    # For each day, the first time at which we had it or a later one.
    for found in days.values():
        found.sort(reverse=True)
        times = accumulate((time for _, time in found), min)
        found[:] = [(day, time) for (day, _), time in zip(found, times, strict=True)]
        found.reverse()

    def since(row: Row[Any]) -> datetime:
        # A newer version is as old as the first.
        key = (row.account_id, row.source_id)
        versions = {key: row}
        while (older := (row.account_id, row.predecessor_source_id)) in rows:
            if older in versions:
                break
            key, row = older, rows[older]
            versions[key] = row
        times = [version.known_since for version in versions.values()]
        if key in added:
            covered = days.get(row.account_id, [])
            place = bisect_left(covered, row.posted_on, key=lambda day: day[0])
            if _facts(row) in equal:
                times.append(equal[_facts(row)])
            elif place < len(covered):
                times.append(covered[place][1])
        first: datetime = min(times)
        return first

    return [
        (rows[key].id, time)
        for key in added
        if (time := since(rows[key])) < rows[key].known_since
    ]


def _keep_answers(
    conn: Connection,
    owner_id: UUID,
    earlier: Sequence[Row[Any]],
    stored: Sequence[Row[Any]],
    counted: Collection[UUID],
    accounts: Mapping[str, Row[Any]],
) -> None:
    """Pass the owner's answers on when an account's history comes under another ID.

    Its transactions can get new IDs as well. Each new row is paired with a hidden one
    of the same facts, the last that counted first. Without an answer, that one still
    takes the pair, so an answer about a duplicate does not reach the real charge. For
    the same reason, a row that comes back under its own ID can pair with itself.
    """
    removed_at = {row.id: row.removed_at for row in earlier}
    before = {row.id for row in earlier if row.removed_at is None}
    moved = {account_id: n for account_id, n in _link_numbers(accounts).items() if n}
    new = [
        row
        for row in stored
        if row.account_id in moved and row.id in counted and row.id not in before
    ]
    if not new:
        return
    answered = answered_transactions(conn, owner_id)
    added: dict[tuple[Any, ...], list[str]] = {}
    for row in new:
        if row.id not in answered:
            added.setdefault(_facts(row), []).append(row.source_id)

    def last_counted(row: Row[Any]) -> tuple[bool, float, bool]:
        if row.id in before:
            return True, 0, row.id not in answered
        return False, removed_at[row.id].timestamp(), row.id not in answered

    # Rows of the new history that an earlier sync has paired already.
    paired = Counter(
        _facts(row)
        for row in stored
        if row.link_number == moved.get(row.account_id)
        and row.id in counted
        and row.id in before
    )
    # One that this sync added and hid at once never counted, and has no answer. One
    # that it listed again and hid keeps its earlier time.
    hidden = [
        row
        for row in stored
        if row.account_id in moved and row.id in removed_at and row.id not in counted
    ]
    back = {row.id for row in new}
    hidden += [row for row in earlier if row.id in back]
    for old in sorted(hidden, key=last_counted, reverse=True):
        if old.id in back:
            if old.source_id in added.get(_facts(old), ()):
                added[_facts(old)].remove(old.source_id)
        elif old.link_number < moved[old.account_id] and paired[_facts(old)]:
            paired[_facts(old)] -= 1
        elif new_ids := added.get(_facts(old)):
            new_id = new_ids.pop(0)
            if old.id in answered:
                renumber_transaction(
                    conn, owner_id, old.account_id, old.source_id, new_id
                )


def _facts(row: Row[Any]) -> tuple[Any, ...]:
    return (row.account_id, row.posted_on, row.pending, row.amount, row.merchant)


def _posted_on(row: Row[Any]) -> date | None:
    return None if row.pending else row.posted_on


def linked_accounts(
    conn: Connection, owner_id: UUID, connection_id: UUID, *, retired: bool = False
) -> dict[str, Row[Any]]:
    """Load each provider account with our ID, currency and type, or None for all.

    Without the retired ones, because a provider that lists one of those again needs
    the owner to resume the connection.
    """
    found = conn.execute(
        select(
            ProviderAccountRow.source_id,
            ProviderAccountRow.retired,
            ProviderAccountRow.link_number,
            AccountRow.id,
            AccountRow.currency,
            AccountRow.kind,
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
            *(() if retired else (~ProviderAccountRow.retired,)),
        )
    )
    return {row.source_id: row for row in found}


def _stored_rows(
    conn: Connection, owner_id: UUID, connection_id: UUID
) -> Sequence[Row[Any]]:
    """Load the connection's rows, also the withdrawn ones."""
    return conn.execute(
        select(
            TransactionRow.id,
            TransactionRow.source_id,
            TransactionRow.account_id,
            TransactionRow.posted_on,
            TransactionRow.pending,
            TransactionRow.amount,
            TransactionRow.merchant,
            TransactionRow.removed_at,
            TransactionRow.link_number,
            TransactionRow.predecessor_source_id,
            TransactionRow.known_since,
        )
        .join(
            ProviderAccountRow,
            sa.and_(
                ProviderAccountRow.owner_id == TransactionRow.owner_id,
                ProviderAccountRow.account_id == TransactionRow.account_id,
            ),
        )
        .where(
            TransactionRow.owner_id == owner_id,
            ProviderAccountRow.connection_id == connection_id,
            ~ProviderAccountRow.retired,
            # A file that was imported into the account is not the provider's.
            TransactionRow.import_id.is_(None),
        )
        .order_by(TransactionRow.id)
    ).all()


def unsaved_transactions(
    conn: Connection, owner_id: UUID
) -> dict[tuple[UUID, str], Unsaved]:
    """Load the gaps of every connection, archived accounts included.

    The keys are only for comparing two reads. They hold the provider's own IDs, so
    never return or log them.
    """
    gaps = conn.execute(
        select(
            UnreadableRow.connection_id,
            UnreadableRow.source_id,
            UnreadableRow.source_account_id,
            UnreadableRow.posted_on,
        ).where(UnreadableRow.owner_id == owner_id)
    ).all()
    if not gaps:
        return {}
    links = conn.execute(
        select(
            ProviderAccountRow.connection_id,
            ProviderAccountRow.source_id,
            ProviderAccountRow.account_id,
        ).where(ProviderAccountRow.owner_id == owner_id)
    ).all()
    accounts = {(row.connection_id, row.source_id): row.account_id for row in links}
    # A bank can send a placeholder, such as year 1 or 9999. Tomorrow has begun in
    # some time zones.
    earliest = date(1900, 1, 1)
    latest = datetime.now(UTC).date() + timedelta(days=1)
    found = {}
    for row in gaps:
        known = row.posted_on is not None and earliest <= row.posted_on <= latest
        account_id = accounts[row.connection_id, row.source_account_id]
        found[row.connection_id, row.source_id] = Unsaved(
            frozenset({(account_id, row.posted_on if known else None)})
        )
    # Match the older versions here. Right after a first sync, the database has no
    # statistics for this owner and would compare every gap with every row.
    connections = {row.account_id: row.connection_id for row in links}
    stored = conn.execute(
        select(
            TransactionRow.id,
            TransactionRow.source_id,
            TransactionRow.account_id,
            TransactionRow.posted_on,
        ).where(
            TransactionRow.owner_id == owner_id,
            TransactionRow.current,
            TransactionRow.import_id.is_(None),
        )
    )
    for older in stored:
        key = (connections.get(older.account_id), older.source_id)
        if key in found:
            place = (older.account_id, older.posted_on)
            version = Unsaved(frozenset({place}), frozenset({older.id}))
            found[key] = _merged(found[key], version)
    return found


def _merged(one: Unsaved, other: Unsaved) -> Unsaved:
    return Unsaved(one.places | other.places, one.stored | other.stored)


def gaps_around[Read](
    conn: Connection, owner_id: UUID, read: Callable[[], Read]
) -> tuple[Read, list[Unsaved]]:
    """Read something of the ledger, with everything that may be missing from it.

    A sync can commit at any time. One that ends before the ledger is read can add a
    gap, and one that ends after it can close a gap whose row was not read. So look
    for gaps on both sides. For a moment this can list a gap that was just closed.
    """
    gaps = unsaved_transactions(conn, owner_id)
    found = read()
    for key, gap in unsaved_transactions(conn, owner_id).items():
        gaps[key] = _merged(gaps.get(key, gap), gap)
    return found, list(gaps.values())


def load_ledger_and_gaps(
    conn: Connection, owner_id: UUID
) -> tuple[list[Transaction], list[TransferDecision], list[Unsaved]]:
    (rows, decisions), gaps = gaps_around(
        conn, owner_id, lambda: load_ledger(conn, owner_id)
    )
    return rows, decisions, gaps


def _saved_gaps(
    conn: Connection, owner_id: UUID, connection_id: UUID
) -> Sequence[Row[Any]]:
    return conn.execute(
        select(
            UnreadableRow.source_id,
            UnreadableRow.source_account_id,
            UnreadableRow.posted_on,
        ).where(
            UnreadableRow.owner_id == owner_id,
            UnreadableRow.connection_id == connection_id,
        )
    ).all()


def _save_gaps(
    conn: Connection,
    owner_id: UUID,
    connection_id: UUID,
    *,
    closed: Collection[str],
    gaps: Iterable[Gap],
) -> None:
    for source_ids in batched(closed, BATCH, strict=False):
        conn.execute(
            sa.delete(UnreadableRow).where(
                UnreadableRow.owner_id == owner_id,
                UnreadableRow.connection_id == connection_id,
                UnreadableRow.source_id.in_(source_ids),
            )
        )
    for batch in batched(gaps, BATCH, strict=False):
        new = insert(UnreadableRow).values(
            [
                {"owner_id": owner_id, "connection_id": connection_id, **vars(gap)}
                for gap in batch
            ]
        )
        conn.execute(
            new.on_conflict_do_update(
                index_elements=["owner_id", "connection_id", "source_id"],
                set_={
                    "source_account_id": new.excluded.source_account_id,
                    "posted_on": new.excluded.posted_on,
                },
            )
        )
