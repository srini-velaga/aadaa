"""Read the single checking fixture with an isolated database login."""

import os
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from functools import lru_cache
from threading import Lock
from uuid import UUID

from sqlalchemy import URL, Engine, and_, create_engine, select

from database.connection import owner_transaction, runtime_url
from database.models import AccountRow, Observation

DEMO = UUID(int=1)
READER = "finance_demo_reader"
_LOCK = Lock()


@dataclass(frozen=True)
class Checking:
    name: str
    currency: str
    amount: Decimal | None
    as_of: datetime | None


def reader_url() -> URL:
    return runtime_url(READER, os.environ["DEMO_DB_PASSWORD"])


def reader_engine() -> Engine:
    # Without the lock, the first requests after a start could each open a pool.
    with _LOCK:
        return _reader_pool(reader_url())


@lru_cache(maxsize=1)
def _reader_pool(url: URL) -> Engine:
    """Opening a hosted connection takes about half a second, so keep a few.

    Two revisions can run at once, and Supabase Free allows 15 connections. The owner
    is set for one transaction only, so a returned connection has none.
    """
    return create_engine(
        url,
        pool_size=5,
        max_overflow=0,
        pool_timeout=3,
        # An idle connection may have been closed, or dropped without a word. Test it
        # first, replace old ones and give up on a silent one after three seconds.
        pool_pre_ping=True,
        pool_recycle=300,
        hide_parameters=True,
        connect_args={"connect_timeout": 2, "tcp_user_timeout": 3000},
    )


def checking(engine: Engine) -> Checking | None:
    query = (
        select(
            AccountRow.name,
            AccountRow.currency,
            Observation.amount,
            Observation.observed_at,
        )
        .outerjoin(
            Observation,
            and_(
                Observation.owner_id == AccountRow.owner_id,
                Observation.account_id == AccountRow.id,
                Observation.currency == AccountRow.currency,
            ),
        )
        .where(
            AccountRow.owner_id == DEMO,
            AccountRow.source == "synthetic",
            AccountRow.kind == "checking",
            AccountRow.id == UUID(int=101),
        )
        .order_by(Observation.as_of.desc(), Observation.observed_at.desc())
        .limit(1)
    )
    with owner_transaction(engine, DEMO) as connection:
        row = connection.execute(query).first()
        return Checking(*row) if row else None
