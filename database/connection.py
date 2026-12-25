import os
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

from sqlalchemy import URL, Connection, Engine, create_engine, text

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


def service_engine(role: str, password: str) -> Engine:
    """Connect with a limited login. Its errors never quote stored values."""
    return create_engine(
        runtime_url(role, password),
        pool_size=5,
        max_overflow=0,
        pool_timeout=3,
        # An idle connection may have been closed, or dropped without a word. Test it
        # first, so that this fails no request and sends no email.
        pool_pre_ping=True,
        pool_recycle=300,
        hide_parameters=True,
        connect_args={"connect_timeout": 3, "tcp_user_timeout": 3000},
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
