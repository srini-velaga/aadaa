import os
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

from sqlalchemy import URL, Connection, Engine, text


def local_url() -> URL:
    return URL.create(
        "postgresql+psycopg",
        host="127.0.0.1",
        port=int(os.environ["POSTGRES_PORT"]),
        username=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        database=os.environ["POSTGRES_DB"],
    )


@contextmanager
def owner_transaction(engine: Engine, owner_id: UUID) -> Iterator[Connection]:
    """Use a trusted owner resolved by the backend and a dedicated runtime login."""
    with engine.begin() as conn:
        if (
            conn.scalar(
                text(
                    "SELECT rolsuper OR rolbypassrls "
                    "FROM pg_roles WHERE rolname = current_user"
                )
            )
            is not False
        ):
            raise PermissionError("Runtime role must enforce row security")
        conn.execute(
            text("SELECT set_config('finance.owner_id', :owner, true)"),
            {"owner": str(owner_id)},
        )
        yield conn
