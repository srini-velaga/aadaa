"""What the demo's sample no longer has: rows that wait and figures that are missing.

The sample knows everything since RKI-259. Tests of partial figures take it apart here.
"""

from datetime import UTC, date, datetime, time
from decimal import Decimal
from uuid import UUID

import sqlalchemy as sa
from financial_core.accounts import Money
from financial_core.ledger import Category, Transaction
from sqlalchemy import Engine

from database.demo import DEMO
from database.history import BROKERAGE, CARD, CHECKING
from database.models import HoldingRow, Observation, SecurityRow, TransactionRow

NOTE = UUID(int=990)
# The three newest rows, none of which has posted.
PENDING = [
    Transaction(
        owner_id=DEMO,
        id=UUID(int=991 + i),
        account_id=account_id,
        amount=Money(Decimal(amount), "USD"),
        posted_on=date(2025, 12, 31),
        pending=True,
        merchant=merchant,
        provider_category=category,
    )
    for i, (account_id, merchant, amount, category) in enumerate(
        (
            (CARD, "Grocer", "-52.36", Category.GROCERIES),
            (CARD, "Cafe", "-18.75", Category.DINING),
            (CHECKING, "Pharmacy", "-12.40", Category.HEALTH),
        )
    )
]


def add_pending(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.execute(
            sa.insert(TransactionRow),
            [
                {
                    "owner_id": row.owner_id,
                    "id": row.id,
                    "account_id": row.account_id,
                    "source_id": f"incomplete/{row.id}",
                    "currency": "USD",
                    "amount": row.amount.amount,
                    "posted_on": row.posted_on,
                    "pending": True,
                    "merchant": row.merchant,
                    "provider_category": row.provider_category,
                }
                for row in PENDING
            ],
        )


def lose_balance(engine: Engine, account_id: UUID, day: date) -> None:
    """The account reported on this day, but not its balance."""
    with engine.begin() as conn:
        lost = conn.execute(
            sa.update(Observation)
            .where(
                Observation.owner_id == DEMO,
                Observation.account_id == account_id,
                Observation.as_of == day,
            )
            .values(amount=None)
        )
        assert lost.rowcount == 1


def add_unpriced_note(engine: Engine) -> None:
    """Something in the latest holdings that has no price."""
    held = {"owner_id": DEMO, "account_id": BROKERAGE}
    with engine.begin() as conn:
        conn.execute(
            sa.insert(SecurityRow).values(owner_id=DEMO, id=NOTE, name="Private note")
        )
        conn.execute(
            sa.insert(HoldingRow).values(
                **held,
                as_of=datetime.combine(date(2025, 12, 31), time(21), UTC),
                security_id=NOTE,
                quantity=1,
            )
        )
        # The brokerage counts the note with an estimate of its own.
        conn.execute(
            sa.update(Observation)
            .where(
                *(getattr(Observation, name) == value for name, value in held.items()),
                Observation.as_of == date(2026, 1, 1),
            )
            .values(amount=Observation.amount + 1500)
        )
