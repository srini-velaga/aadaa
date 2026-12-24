"""Read the single local checking fixture with an isolated database login."""

import os
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import URL, Engine, and_, create_engine, select
from sqlalchemy.pool import NullPool

from database.connection import owner_transaction
from database.models import AccountRow, Observation

DEMO = UUID(int=1)
READER = "finance_demo_reader"


@dataclass(frozen=True)
class Checking:
    name: str
    currency: str
    amount: Decimal | None
    as_of: datetime | None


def reader_engine() -> Engine:
    url = URL.create(
        "postgresql+psycopg",
        host="127.0.0.1",
        port=int(os.environ["POSTGRES_PORT"]),
        database=os.environ["POSTGRES_DB"],
        username=READER,
        password=os.environ["DEMO_DB_PASSWORD"],
    )
    return create_engine(url, poolclass=NullPool, connect_args={"connect_timeout": 2})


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
