import os
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

from sqlalchemy import URL, Connection, Engine, text

LOCAL_HOSTS = ("127.0.0.1", "localhost")


def _url(username: str, password: str) -> URL:
    """Point at the configured server. PGSSLMODE and PGSSLROOTCERT reach libpq."""
    host = os.getenv("POSTGRES_HOST", "127.0.0.1")
    if host not in LOCAL_HOSTS and os.getenv("PGSSLMODE") != "verify-full":
        raise ValueError("Set PGSSLMODE=verify-full to use a remote database")
    return URL.create(
        "postgresql+psycopg",
        host=host,
        port=int(os.environ["POSTGRES_PORT"]),
        username=username,
        password=password,
        database=os.environ["POSTGRES_DB"],
    )


def maintenance_url() -> URL:
    """The administrator, for migrations and provisioning. Never for serving data."""
    return _url(os.environ["POSTGRES_USER"], os.environ["POSTGRES_PASSWORD"])


def runtime_url(role: str, password: str) -> URL:
    """Supabase's pooler expects role.project, so follow POSTGRES_USER's suffix."""
    _, dot, project = os.getenv("POSTGRES_USER", "").partition(".")
    return _url(f"{role}{dot}{project}", password)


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
