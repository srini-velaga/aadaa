import os
from collections.abc import Iterator
from contextlib import contextmanager
from functools import cache
from uuid import UUID

from financial_core.activity import Activity
from sqlalchemy import Connection, Engine, select, text

from database.activity import is_recorded, record_activity
from database.connection import service_engine
from database.models import Identity
from database.passkeys import is_open
from database.privacy import is_closing
from database.provision_private import LOGIN


@cache
def private_engine() -> Engine:
    return service_engine(LOGIN, os.environ["PRIVATE_DB_PASSWORD"])


class InactiveSession(Exception):
    pass


class NoAccess(InactiveSession):
    """The sign-in is complete, but nobody has given this person their accounts yet."""


@contextmanager
def verified_transaction(
    engine: Engine, issuer: str, subject: UUID, session: UUID, *, by_passkey: bool
) -> Iterator[tuple[Connection, UUID]]:
    """A session that says it began with a passkey must have proven it, ADR 0036."""
    with _verified(engine, issuer, subject, session, by_passkey) as (
        conn,
        owner,
        known,
    ):
        if known:
            yield conn, owner
            return
        # Stored by itself. It is a sign-in even if this request is refused later, and
        # the session's other requests wait only this long for it.
        record_activity(conn, owner, Activity.SIGNED_IN, once_for=session)
    with _verified(engine, issuer, subject, session, by_passkey) as (conn, owner, _):
        yield conn, owner


@contextmanager
def unproven_transaction(
    engine: Engine, issuer: str, subject: UUID, session: UUID
) -> Iterator[tuple[Connection, UUID]]:
    """Only for proving that a passkey opened this session. It may read nothing yet."""
    with _verified(engine, issuer, subject, session, False) as (conn, owner, _):
        yield conn, owner


@contextmanager
def _verified(
    engine: Engine, issuer: str, subject: UUID, session: UUID, by_passkey: bool
) -> Iterator[tuple[Connection, UUID, bool]]:
    """The last value says whether this session's sign-in is already in the log."""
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
                AND row_security_active('public.owners')
                AND row_security_active('public.transfer_links')
                AND row_security_active('public.left_out_transactions')
                AND row_security_active('public.not_recurring')
                AND row_security_active('public.bill_schedules')
                AND row_security_active('public.bill_payments')
                AND row_security_active('public.paydays')
                AND row_security_active('public.payday_deposits')
                AND row_security_active('public.not_paydays')
                AND row_security_active('public.planned_payments')
                AND row_security_active('public.savings_goals')
                AND row_security_active('public.goal_progress')
                AND row_security_active('public.monthly_plans')
                AND row_security_active('public.category_rules')
                AND row_security_active('public.own_categories')
                AND row_security_active('public.watches')
                AND row_security_active('public.watch_members')
                AND row_security_active('public.securities')
                AND row_security_active('public.holding_snapshots')
                AND row_security_active('public.holdings')
                AND row_security_active('public.import_previews')
                AND row_security_active('public.imports')
                AND row_security_active('public.provider_connections')
                AND row_security_active('public.provider_accounts')
                AND row_security_active('public.balance_snapshots')
                AND row_security_active('public.unreadable_transactions')
                AND row_security_active('public.confirmations')
                AND row_security_active('public.erasures')
                AND row_security_active('public.activity_events')
                AND row_security_active('public.page_openings')
                AND row_security_active('public.alert_reads')
                AND row_security_active('public.picked_cards')
                AND row_security_active('public.added_card_rates')
                AND row_security_active('public.passkeys')
                AND row_security_active('public.passkey_sessions')
                AND row_security_active('public.possible_copies')
                AND row_security_active('public.connection_credentials')
                AND row_security_active('public.bank_consents')
                AND row_security_active('public.sync_jobs')
                AND row_security_active('public.job_outbox')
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
            # Without an owner no passkey can have been proven.
            raise InactiveSession if by_passkey else NoAccess
        conn.execute(
            text("SELECT set_config('finance.owner_id', :owner, true)"),
            {"owner": str(owner)},
        )
        signed_in = is_recorded(owner, Activity.SIGNED_IN, session)
        closing, known = conn.execute(select(is_closing(owner), signed_in)).one()
        # Nobody can use an account that is being deleted, or change it any more.
        if closing:
            raise InactiveSession
        if by_passkey and not conn.scalar(select(is_open(owner, session))):
            raise InactiveSession
        yield conn, owner, bool(known)
