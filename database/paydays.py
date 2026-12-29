"""Keep the paydays that an owner confirmed or dismissed. See ADR 0055."""

from collections import defaultdict
from collections.abc import Collection
from uuid import UUID

import sqlalchemy as sa
from financial_core.accounts import Money
from financial_core.activity import Activity
from financial_core.paydays import Calendar, Payday, PayRhythm
from sqlalchemy import Connection, select

from database.activity import record_activity
from database.models import NotPayday, PaydayDeposit, PaydayRow


def load_paydays(conn: Connection, owner_id: UUID) -> list[Payday]:
    # One statement sees one moment, so no payday is read without its deposits.
    query = (
        select(PaydayRow.__table__, PaydayDeposit.transaction_id, PaydayDeposit.belongs)
        .outerjoin(
            PaydayDeposit,
            sa.and_(
                PaydayDeposit.owner_id == PaydayRow.owner_id,
                PaydayDeposit.payday_id == PaydayRow.id,
            ),
        )
        .where(PaydayRow.owner_id == owner_id)
        .order_by(PaydayRow.id)
    )
    rows = {}
    answers: dict[tuple[UUID, bool | None], set[UUID]] = defaultdict(set)
    for row in conn.execute(query):
        rows[row.id] = row
        answers[row.id, row.belongs].add(row.transaction_id)
    return [
        Payday(
            id=row.id,
            calendar=Calendar(PayRhythm(row.rhythm), row.due_on, tuple(row.month_days)),
            varies=row.varies,
            chosen=frozenset(answers[row.id, True]),
            turn=row.turn,
            refused=frozenset(answers[row.id, False]),
            amount=None if row.amount is None else Money(row.amount, "USD"),
            paused_on=row.paused_on,
            skipped=frozenset(row.skipped),
        )
        for row in rows.values()
    ]


def save_payday(conn: Connection, owner_id: UUID, payday: Payday) -> None:
    """Add a payday, or put it in the place of the one with its ID.

    Hold the ledger lock, and check first that its deposits are the owner's and count
    for no other payday. One that has them without counting them loses them.
    """
    _delete(conn, owner_id, payday.id)
    conn.execute(
        sa.delete(PaydayDeposit).where(
            PaydayDeposit.owner_id == owner_id,
            PaydayDeposit.belongs,
            PaydayDeposit.transaction_id.in_(payday.chosen),
        )
    )
    conn.execute(
        sa.insert(PaydayRow).values(
            owner_id=owner_id,
            id=payday.id,
            rhythm=payday.calendar.rhythm,
            due_on=payday.calendar.due_on,
            month_days=list(payday.calendar.month_days),
            varies=payday.varies,
            amount=payday.amount.amount if payday.amount else None,
            turn=payday.turn,
            paused_on=payday.paused_on,
            skipped=sorted(payday.skipped),
        )
    )
    conn.execute(
        sa.insert(PaydayDeposit),
        [
            {
                "owner_id": owner_id,
                "payday_id": payday.id,
                "transaction_id": row_id,
                "belongs": belongs,
            }
            for belongs, ids in ((True, payday.chosen), (False, payday.refused))
            for row_id in ids
        ],
    )
    record_activity(conn, owner_id, Activity.PAYDAY_SAVED, payday.id)


def remove_payday(conn: Connection, owner_id: UUID, payday_id: UUID) -> None:
    """Forget a payday. One that is gone is fine. Hold the ledger lock."""
    if _delete(conn, owner_id, payday_id):
        record_activity(conn, owner_id, Activity.PAYDAY_REMOVED, payday_id)


def _delete(conn: Connection, owner_id: UUID, payday_id: UUID) -> bool:
    # The database removes the answers about deposits.
    deleted = conn.scalars(
        sa.delete(PaydayRow)
        .where(PaydayRow.owner_id == owner_id, PaydayRow.id == payday_id)
        .returning(PaydayRow.id)
    )
    return bool(deleted.all())


def forget_deposits(
    conn: Connection, owner_id: UUID, rows: sa.Select[tuple[UUID]]
) -> None:
    """Remove the answers about these transactions, whose import is undone.

    A payday without any deposit left says nothing, so it goes too.
    """
    touched: Collection[UUID] = conn.scalars(
        sa.delete(PaydayDeposit)
        .where(
            PaydayDeposit.owner_id == owner_id, PaydayDeposit.transaction_id.in_(rows)
        )
        .returning(PaydayDeposit.payday_id)
    ).all()
    held = conn.scalars(
        select(PaydayDeposit.payday_id).where(
            PaydayDeposit.owner_id == owner_id, PaydayDeposit.belongs
        )
    )
    for payday_id in set(touched) - set(held):
        remove_payday(conn, owner_id, payday_id)


def dismissed_deposits(conn: Connection, owner_id: UUID) -> set[UUID]:
    """The deposits that each stand for a suggestion that was dismissed."""
    query = select(NotPayday.transaction_id).where(NotPayday.owner_id == owner_id)
    return set(conn.scalars(query))


def dismiss_deposit(conn: Connection, owner_id: UUID, transaction_id: UUID) -> None:
    """Suggest nothing for its source. Hold the ledger lock, and check first that no
    deposit of the source is dismissed yet.
    """
    conn.execute(
        sa.insert(NotPayday).values(owner_id=owner_id, transaction_id=transaction_id)
    )
    record_activity(conn, owner_id, Activity.PAYDAY_DISMISSED, transaction_id)


def suggest_again(
    conn: Connection, owner_id: UUID, transaction_ids: Collection[UUID]
) -> None:
    """Take a dismissal back. Give every deposit of the source."""
    changed = conn.scalars(
        sa.delete(NotPayday)
        .where(
            NotPayday.owner_id == owner_id,
            NotPayday.transaction_id.in_(transaction_ids),
        )
        .returning(NotPayday.transaction_id)
    ).all()
    for transaction_id in changed:
        record_activity(
            conn, owner_id, Activity.PAYDAY_DISMISSAL_REMOVED, transaction_id
        )
