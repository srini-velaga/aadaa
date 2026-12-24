import os
from collections.abc import Iterator
from contextlib import contextmanager
from functools import cache
from uuid import UUID

from sqlalchemy import URL, Connection, Engine, create_engine, select, text

from database.models import Identity
from database.provision_private import LOGIN


@cache
def private_engine() -> Engine:
    url = URL.create(
        "postgresql+psycopg",
        host="127.0.0.1",
        port=int(os.environ["POSTGRES_PORT"]),
        database=os.environ["POSTGRES_DB"],
        username=LOGIN,
        password=os.environ["PRIVATE_DB_PASSWORD"],
    )
    return create_engine(
        url,
        pool_size=5,
        max_overflow=0,
        pool_timeout=3,
        hide_parameters=True,
        connect_args={"connect_timeout": 3},
    )


class InactiveSession(Exception):
    pass


@contextmanager
def verified_transaction(
    engine: Engine, issuer: str, subject: UUID, session: UUID
) -> Iterator[tuple[Connection, UUID]]:
    with engine.begin() as conn:
        if (
            conn.scalar(
                text("""
            SELECT rolname = :login AND current_user = session_user
                AND NOT (rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb)
                AND NOT EXISTS (SELECT FROM pg_auth_members WHERE member = r.oid)
                AND row_security_active('public.accounts')
                AND row_security_active('public.identities')
                AND row_security_active('public.balance_observations')
                AND row_security_active('public.transactions')
                AND row_security_active('public.category_overrides')
                AND row_security_active('public.transfer_links')
                AND row_security_active('public.securities')
                AND row_security_active('public.holding_snapshots')
                AND row_security_active('public.holdings')
            FROM pg_roles r WHERE rolname = current_user
        """),
                {"login": LOGIN},
            )
            is not True
        ):
            raise PermissionError("Unsafe runtime login")
        conn.execute(
            text("""
            SELECT set_config('finance.issuer', :issuer, true),
                   set_config('finance.subject', :subject, true),
                   set_config('finance.session', :session, true)
        """),
            {"issuer": issuer, "subject": str(subject), "session": str(session)},
        )
        if not conn.scalar(
            text("""
            SELECT EXISTS (SELECT FROM finance_auth.active_session
                WHERE id = :session AND user_id = :subject)
        """),
            {"session": session, "subject": subject},
        ):
            raise InactiveSession
        owner = conn.scalar(
            select(Identity.owner_id).where(
                Identity.issuer == issuer, Identity.subject == subject
            )
        )
        if owner is None:
            raise InactiveSession
        conn.execute(
            text("SELECT set_config('finance.owner_id', :owner, true)"),
            {"owner": str(owner)},
        )
        yield conn, owner
