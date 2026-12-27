"""Copy a private database, lose it, and restore it. Run by make check-database.

Two synthetic owners have a row in every table that belongs to one.
"""

import os
import re
from pathlib import Path
from secrets import token_hex
from uuid import UUID, uuid4

import httpx
import psycopg
import pyrage
import pytest
import sqlalchemy as sa
from alembic import command
from postgres import ISSUER, admin, runtime  # noqa: F401
from postgres_overview import owners  # noqa: F401
from postgres_privacy import Owners, left, owned, two  # noqa: F401
from postgres_private_environment import hosted, sign_in_server  # noqa: F401
from postgres_sync import CONFIG, worker  # noqa: F401
from sqlalchemy import Engine, text

from database import backup, erasure, invite, restore
from database.backup import LOGIN
from database.connection import maintenance_url, service_engine
from database.models import Base, Identity, Owner, ProviderConnection
from database.private import private_engine
from database.provision_backup import provision_backup
from database.provision_private import provision_private
from database.provision_usage import provision_usage
from database.provision_worker import provision_worker
from database.refresh import withdraw_consent

GUIDE = Path(__file__).resolve().parents[2] / "docs/backups.md"
EMAILS = {i: f"synthetic-{i}@example.test" for i in (1, 2)}


@pytest.fixture
def key() -> str:
    return str(pyrage.x25519.Identity.generate())


@pytest.fixture
def ready(two: Owners, monkeypatch: pytest.MonkeyPatch) -> Owners:  # noqa: F811
    with two.admin.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE auth.users ADD COLUMN email text")
        for user, email in EMAILS.items():
            conn.execute(
                text("UPDATE auth.users SET email = :email WHERE id = :id"),
                {"email": email, "id": UUID(int=user)},
            )
    monkeypatch.setenv("BACKUP_DB_PASSWORD", token_hex(16))
    provision_backup()
    monkeypatch.setenv("USAGE_DB_PASSWORD", token_hex(16))
    provision_usage()
    return two


def take(monkeypatch: pytest.MonkeyPatch, key: str) -> bytes:
    """Run the job with the settings it has when hosted. Google is a stand-in."""
    stored: list[bytes] = []

    def keep(_: httpx.Client, bucket: str, name: str, content: bytes) -> None:
        assert bucket == "synthetic-backups"
        assert re.fullmatch(r"aadaa-[\dT-]+Z\.tar\.gz\.age", name)
        stored.append(content)

    with monkeypatch.context() as hosted_job:
        hosted_job.setattr(backup, "store", keep)
        hosted_job.setenv("BACKUP_BUCKET", "synthetic-backups")
        hosted_job.setenv("BACKUP_PUBLIC_KEY", restore.public_half(key))
        for name in ("POSTGRES", "PRIVATE_DB", "WORKER_DB", "WEBHOOK_DB"):
            hosted_job.delenv(f"{name}_PASSWORD", raising=False)
        backup.main()
    return stored[0]


def load(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, key: str, copy: bytes
) -> None:
    """Run make db-restore."""
    file = tmp_path / "copy.age"
    file.write_bytes(copy)
    monkeypatch.setattr(restore, "getpass", lambda _: key)
    restore.main(["load", str(file)])


def contents(engine: Engine) -> dict[str, list[str]]:
    """Every row of every table, read without the code under test."""
    with engine.connect() as conn:
        return {
            t.name: sorted(repr(tuple(r)) for r in conn.execute(sa.select(t)))
            for t in Base.metadata.tables.values()
        }


def guide_sql(heading: str) -> str:
    """The first SQL block under a heading of the guide, so that it cannot rot."""
    section = GUIDE.read_text().split(f"\n### {heading}\n")[1]
    return section.split("```sql\n")[1].split("```")[0]


def run_guide(engine: Engine, heading: str) -> list[str]:
    url = engine.url.set(drivername="postgresql")
    with psycopg.connect(url.render_as_string(hide_password=False)) as conn:
        cursor = conn.execute(guide_sql(heading).encode())
        return [row[0] for row in cursor.fetchall()] if cursor.description else []


def provision_again() -> None:
    provision_private()
    provision_worker()
    provision_backup()
    provision_usage()
    private_engine.cache_clear()


def test_a_lost_database_comes_back_without_what_was_deleted(
    ready: Owners,
    key: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    one, other = ready.ids[1], ready.ids[2]
    with ready.admin.begin() as conn:
        conn.exec_driver_sql("""
            INSERT INTO page_totals VALUES (now(), 'overview', 3, 2);
            INSERT INTO deleted_account_costs VALUES (now(), 1, 0, 9);
            INSERT INTO cost_months VALUES
                (now(), 3, 1, 90, 0.30, 0.30, 0.42, 0, 0, 0, 0.9);
            INSERT INTO card_products VALUES
                ('us-harbor', 'Harbor', 'Harbor Bank', 95, 'points', true);
            INSERT INTO card_rates (card_id, rate) VALUES ('us-harbor', 1.5);
            INSERT INTO card_list_refresh (next_try_at) VALUES (now())
        """)
    before = contents(ready.admin)
    assert all(rows for table, rows in before.items() if table != "erasures")
    copy = take(monkeypatch, key)
    assert "synthetic-" not in capsys.readouterr().out

    # After the copy, owner 2 disconnects their bank and links another one, and owner 1
    # leaves.
    linked = ready.connection(2)["id"]
    with ready.admin.begin() as conn:
        withdraw_consent(conn, other, UUID(linked))
        conn.execute(
            sa.insert(ProviderConnection).values(
                owner_id=other,
                id=uuid4(),
                provider="plaid",
                source_id="synthetic-later",
                institution_name="Later Bank",
            )
        )
    ready.delete()
    ready.work()
    assert left(ready, one) == {"erasures"}

    # The database is damaged, set aside and restored.
    with ready.admin.begin() as conn:
        conn.exec_driver_sql("TRUNCATE public.accounts CASCADE")
    for engine in (ready.system.worker_engine, private_engine()):
        engine.dispose()
    run_guide(ready.admin, "Set the damaged tables aside")
    load(monkeypatch, tmp_path, key, copy)
    shown = capsys.readouterr().out
    assert "Every table matches the copy" in shown
    assert all(email in shown for email in EMAILS.values())
    assert contents(ready.admin) == before | {"import_previews": []}

    # Both requests are repeated before anyone can sign in.
    given = dict(line.split("=") for line in run_guide(ready.admin, "Repeat deletions"))
    assert given == {"OWNERS": f'"{one}"', "CONNECTIONS": given["CONNECTIONS"]}
    assert linked in given["CONNECTIONS"]
    ids = {name: value.strip('"').split() for name, value in given.items()}
    after = ["--owners", *ids["OWNERS"], "--connections", *ids["CONNECTIONS"]]
    monkeypatch.setattr("sys.argv", ["erasure", *after])
    erasure.main()
    assert "Asked again for 1 owners." in capsys.readouterr().out
    # Someone may have removed a passkey after the copy, so none of them counts.
    restored = contents(ready.admin)
    assert not restored["passkeys"] and not restored["passkey_sessions"]
    # Nothing here can end the access at a bank that the copy does not know.
    assert run_guide(ready.admin, "Banks that the copy does not know") == ["Later Bank"]
    provision_again()
    ready.call(1, "GET", "/v1/accounts", 401)
    ready.work()
    assert left(ready, one) == {"erasures"}
    assert ready.connection(2)["state"] == "disconnected"
    assert owned(ready.admin, other)["transactions"] == len(
        [row for row in before["transactions"] if repr(other) in row]
    )
    assert ready.call(2, "GET", "/v1/accounts", 200)
    # The next night works too, and holds nothing of the person who left.
    later = restore.open_copy(take(monkeypatch, key), key)
    assert [n for n in later if str(one).encode() in later[n]] == [
        "public/erasures.csv"
    ]

    # Another copy can follow, and the tables of the first attempt stay.
    for engine in (ready.system.worker_engine, private_engine()):
        engine.dispose()
    run_guide(ready.admin, "Try another copy")
    run_guide(ready.admin, "Set the damaged tables aside")
    load(monkeypatch, tmp_path, key, copy)
    assert contents(ready.admin) == before | {"import_previews": []}
    assert run_guide(ready.admin, "Repeat deletions")[0] == f'OWNERS="{one}"'
    assert sa.inspect(ready.admin).get_table_names("damaged_1")


def test_the_login_reads_everything_and_changes_nothing(ready: Owners) -> None:
    engine = service_engine(LOGIN, os.environ["BACKUP_DB_PASSWORD"])

    def refused(statement: str) -> None:
        with (
            pytest.raises(sa.exc.ProgrammingError, match="permission denied|must be"),
            engine.begin() as conn,
        ):
            # Whoever has the login can turn this setting off, so it proves nothing.
            conn.exec_driver_sql("SET TRANSACTION READ WRITE")
            conn.exec_driver_sql(statement)

    # A restore would start a sequence at 1 again, so whoever adds one has to handle it.
    assert not sa.inspect(ready.admin).get_sequence_names()
    names = sa.inspect(ready.admin).get_table_names()
    assert set(names) == set(Base.metadata.tables) | {"alembic_version"}
    for table in names:
        refused(f"DELETE FROM public.{table}")
        refused(f"INSERT INTO public.{table} DEFAULT VALUES")
        column = sa.inspect(ready.admin).get_columns(table)[0]["name"]
        refused(f"UPDATE public.{table} SET {column} = {column}")
        refused(f"TRUNCATE public.{table}")
    for statement in (
        "SELECT * FROM public.import_previews",
        "SELECT * FROM auth.users",
        "SELECT * FROM auth.sessions",
        "SELECT * FROM auth.mfa_factors",
        "SELECT finance_sync.owners_with_work()",
        "CREATE TABLE public.extra (id int)",
        "CREATE TABLE finance_backup.extra (id int)",
        "CREATE ROLE extra",
        "ALTER TABLE public.accounts DISABLE ROW LEVEL SECURITY",
        "SET ROLE finance_worker",
    ):
        refused(statement)
    with pytest.raises(sa.exc.InternalError, match="read-only"), engine.begin() as conn:
        conn.exec_driver_sql("CREATE TEMP TABLE extra (id int)")
    # A table of a later migration is in the next copy without another grant.
    with ready.admin.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE public.later (id int)")
    with engine.begin() as conn:
        assert not conn.exec_driver_sql("SELECT * FROM public.later").all()
    engine.dispose()


@pytest.mark.parametrize("password", ["", "POSTGRES_PASSWORD", "WORKER_DB_PASSWORD"])
def test_the_login_has_its_own_password(
    two: Owners,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    password: str,
) -> None:
    monkeypatch.setenv("BACKUP_DB_PASSWORD", os.environ.get(password, ""))
    with pytest.raises(ValueError, match="own password"):
        provision_backup()


def test_a_copy_is_of_one_moment(
    ready: Owners, key: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = contents(ready.admin)
    read = backup.read_table

    def slowly(conn: psycopg.Connection, table: str) -> bytes:
        with ready.admin.begin() as other:
            other.execute(sa.insert(Owner).values(id=uuid4()))
        return read(conn, table)

    monkeypatch.setattr(backup, "read_table", slowly)
    copy = restore.open_copy(take(monkeypatch, key), key)
    assert len(restore.rows(copy["public/owners.csv"])) == len(before["owners"])
    assert set(copy) == {
        *(f"public/{t}.csv" for t in Base.metadata.tables if t != "import_previews"),
        "public/alembic_version.csv",
        "sign-ins.csv",
        "taken-at.txt",
    }


def test_an_empty_database_raises_the_alarm(
    ready: Owners, key: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with ready.admin.begin() as conn:
        conn.exec_driver_sql("TRUNCATE public.owners CASCADE")
    with pytest.raises(RuntimeError, match="no owners"):
        take(monkeypatch, key)


def test_a_restore_is_complete_or_changes_nothing(
    ready: Owners, key: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    sealed = take(monkeypatch, key)
    before = contents(ready.admin)
    with pytest.raises(ValueError, match="holds data"):
        load(monkeypatch, tmp_path, key, sealed)
    assert contents(ready.admin) == before

    with ready.admin.execution_options(isolation_level="AUTOCOMMIT").connect() as conn:
        conn.exec_driver_sql("CREATE DATABASE fresh")
    monkeypatch.setenv("POSTGRES_DB", "fresh")
    fresh = sa.create_engine(maintenance_url(), poolclass=sa.NullPool)
    copy = restore.open_copy(sealed, key)
    accounts = copy["public/accounts.csv"]
    lost_row = b"\n".join(accounts.splitlines()[:-1]) + b"\n"
    lines = accounts.splitlines(keepends=True)
    unsorted = b"".join([lines[0], *reversed(lines[1:])])
    for broken, reason in (
        ({"public/accounts.csv": lost_row}, psycopg.IntegrityError),
        ({"public/accounts.csv": unsorted}, RuntimeError),
        ({"public/extra.csv": b"id\n"}, ValueError),
    ):
        with pytest.raises(reason):
            restore.restore(copy | broken)
        assert not any(contents(fresh).values())
    restore.restore(copy)
    assert contents(fresh) == before | {"import_previews": []}


NEW = "https://replacement.supabase.co/auth/v1"


def test_people_return_in_a_new_project(
    hosted: Engine,  # noqa: F811
    key: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """With the administrator that Supabase gives, and its real sign-in tables."""

    def add_user(number: int, email: str) -> UUID:
        user = UUID(int=number)
        with hosted.begin() as conn:
            conn.execute(
                text("""
                    INSERT INTO auth.users (id, email, email_confirmed_at)
                    VALUES (:id, :email, now())
                """),
                {"id": user, "email": email},
            )
        return user

    def add_authenticator(user: UUID) -> None:
        with hosted.begin() as conn:
            conn.execute(
                text("""
                    INSERT INTO auth.mfa_factors (id, user_id, friendly_name,
                        factor_type, status, created_at, updated_at)
                    VALUES (:id, :user, 'Phone', 'totp', 'verified', now(), now())
                """),
                {"id": uuid4(), "user": user},
            )

    with sign_in_server(monkeypatch, sign_ups=False):
        command.upgrade(CONFIG, "head")
    for login in ("WORKER", "WEBHOOK", "BACKUP", "USAGE"):
        monkeypatch.setenv(f"{login}_DB_PASSWORD", token_hex(16))
    with hosted.begin() as conn:
        people = {
            i: invite.give_access(conn, ISSUER, add_user(i, email))
            for i, email in EMAILS.items()
        }
    provision_again()
    sealed = take(monkeypatch, key)
    copy = restore.open_copy(sealed, key)
    run_guide(hosted, "Set the damaged tables aside")
    load(monkeypatch, tmp_path, key, sealed)

    # The new project has its own users and address.
    with hosted.begin() as conn:
        conn.exec_driver_sql("DELETE FROM auth.users")
    monkeypatch.setattr(restore, "hosted_issuer", lambda: NEW)
    monkeypatch.setattr("builtins.input", lambda _: "yes")
    stranger, back = add_user(20, "stranger@example.test"), add_user(21, EMAILS[1])
    add_authenticator(stranger)
    with pytest.raises(ValueError, match="email"):
        restore.reconnect(hosted, copy, stranger)
    with pytest.raises(ValueError, match="email"):
        restore.reconnect(hosted, copy, uuid4())
    # Without this, whoever reads their email could take over the restored data.
    with pytest.raises(ValueError, match="authenticator"):
        restore.reconnect(hosted, copy, back)
    add_authenticator(back)
    restore.reconnect(hosted, copy, back)
    with hosted.connect() as conn:
        found = set(conn.execute(sa.select(Identity.__table__)).all())
    assert found == {(NEW, back, people[1]), (ISSUER, UUID(int=2), people[2])}
    with pytest.raises(ValueError, match="already has accounts"):
        restore.reconnect(hosted, copy, back)
    with hosted.begin() as conn:
        conn.execute(sa.delete(Identity).where(Identity.subject == back))
    with pytest.raises(ValueError, match="old sign-in"):
        restore.reconnect(hosted, copy, back)
