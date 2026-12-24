"""Read-only access to the one synthetic owner. Nothing in a request can change it."""

from collections.abc import Iterator
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException
from sqlalchemy import Connection
from sqlalchemy.exc import SQLAlchemyError

from database.connection import owner_transaction
from database.demo import DEMO, reader_engine


def demo_owner() -> Iterator[tuple[Connection, UUID]]:
    try:
        with owner_transaction(reader_engine(), DEMO) as conn:
            yield conn, DEMO
    except SQLAlchemyError, PermissionError, KeyError, ValueError:
        raise HTTPException(503, "Demo unavailable") from None


DemoAccess = Annotated[tuple[Connection, UUID], Depends(demo_owner, scope="function")]
