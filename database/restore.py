"""Restore an encrypted copy into an empty database. See docs/backups.md."""

import csv
import io
import sys
import tarfile
import time
from getpass import getpass
from graphlib import TopologicalSorter
from pathlib import Path
from uuid import UUID

import psycopg
import pyrage
import sqlalchemy as sa
from psycopg import sql
from sqlalchemy import Engine, text

from database.backup import (
    LEFT_OUT,
    SIGN_INS,
    TAKEN_AT,
    Copy,
    file_name,
    fix_formats,
    read_table,
    tables,
)
from database.connection import maintenance_url
from database.invite import authenticators, hosted_issuer
from database.models import Identity

# One field can hold a long list, and Python stops at 131,072 characters by default.
csv.field_size_limit(sys.maxsize)


def public_half(private_key: str) -> str:
    return str(pyrage.x25519.Identity.from_str(private_key).to_public())


def new_key() -> None:
    """Show a new private key once, and its public half after it was saved."""
    key = str(pyrage.x25519.Identity.generate())
    print("Save this private key in your password manager and in a second place:")
    print(f"\n  {key}\n")
    if getpass("Paste it back from where you saved it: ").strip() != key:
        sys.exit("That is not the same key. Start again.")
    print(f"Public key, which is safe to share: {public_half(key)}")


def open_copy(sealed: bytes, private_key: str) -> Copy:
    try:
        identity = pyrage.x25519.Identity.from_str(private_key.strip())
        packed = pyrage.decrypt(sealed, [identity])
    except (pyrage.IdentityError, pyrage.DecryptError) as error:
        raise ValueError("This key does not open this copy") from error
    copy = {}
    with tarfile.open(fileobj=io.BytesIO(packed), mode="r:gz") as archive:
        for entry in archive:
            content = archive.extractfile(entry)
            assert content is not None
            copy[entry.name] = content.read()
    return copy


def rows(content: bytes) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(content.decode(), newline="")))


def _connect() -> psycopg.Connection:
    url = maintenance_url().set(drivername="postgresql")
    return psycopg.connect(url.render_as_string(hide_password=False))


def _parents_first(conn: psycopg.Connection) -> list[str]:
    """Order the tables so that every row finds the rows it refers to."""
    order: TopologicalSorter[str] = TopologicalSorter({t: () for t in tables(conn)})
    for child, parent in conn.execute("""
        SELECT c.relname, p.relname FROM pg_constraint f
        JOIN pg_class c ON c.oid = f.conrelid JOIN pg_class p ON p.oid = f.confrelid
        WHERE f.contype = 'f' AND f.connamespace = 'public'::regnamespace
            AND c.oid <> p.oid
    """):
        order.add(child, parent)
    return list(order.static_order())


def _has_rows(conn: psycopg.Connection, table: str) -> bool:
    query = sql.SQL("SELECT FROM public.{} LIMIT 1").format(sql.Identifier(table))
    return bool(conn.execute(query).fetchall())


def restore(copy: Copy) -> None:
    """Load everything or nothing, and compare each table with the copy."""
    from alembic import command
    from alembic.config import Config

    version = "alembic_version"
    with _connect() as conn:
        if any(_has_rows(conn, t) for t in tables(conn) if t != version):
            raise ValueError("This database holds data. Restore into an empty one")
    config = Config("database/alembic.ini")
    command.upgrade(config, rows(copy[file_name(version)])[0]["version_num"])
    with _connect() as conn:
        fix_formats(conn)
        if read_table(conn, version) != copy[file_name(version)]:
            raise ValueError("This database is newer than the copy. Use an empty one")
        order = [t for t in _parents_first(conn) if t not in LEFT_OUT]
        if {file_name(t) for t in order} != set(copy) - {SIGN_INS, TAKEN_AT}:
            raise ValueError("The copy and this version have different tables")
        for table in order:
            content = copy[file_name(table)]
            if table != version:
                _load(conn, table, content)
            if read_table(conn, table) != content:
                raise RuntimeError(f"{table} differs from the copy. Nothing was saved")
    command.upgrade(config, "head")


def _load(conn: psycopg.Connection, table: str, content: bytes) -> None:
    columns = next(csv.reader(io.StringIO(content.decode(), newline="")))
    command = sql.SQL("COPY public.{} ({}) FROM STDIN (FORMAT csv, HEADER)").format(
        sql.Identifier(table), sql.SQL(", ").join(map(sql.Identifier, columns))
    )
    with conn.cursor() as cursor, cursor.copy(command) as target:
        target.write(content)


def reconnect(engine: Engine, copy: Copy, subject: UUID) -> None:
    """Give a person their restored data back, under their user in a new project.

    The new user must have the email address that the copy lists for the old one.
    """
    with engine.begin() as conn:
        email = conn.scalar(
            text("SELECT email FROM auth.users WHERE id = :id"), {"id": subject}
        )
        known = [r for r in rows(copy[SIGN_INS]) if email and r["email"] == email]
        if len(known) != 1:
            raise ValueError("The copy has no sign-in with this user's email address")
        print(f"Authenticators of {email}:")
        for line in authenticators(conn, subject):
            print(f"  {line}")
        if input("Did they just add all of these? Type yes: ") != "yes":
            sys.exit("Nothing changed.")
        taken = sa.select(Identity.owner_id).where(Identity.subject == subject)
        if conn.scalar(taken):
            raise ValueError("This user already has accounts, so nothing changed")
        moved = conn.execute(
            sa.update(Identity)
            .where(
                Identity.issuer == known[0]["issuer"],
                Identity.subject == UUID(known[0]["subject"]),
            )
            .values(issuer=hosted_issuer(), subject=subject)
        )
        if moved.rowcount != 1:
            raise ValueError("Their old sign-in is not in this database")
    print("They can use the app again.")


def main(args: list[str]) -> None:
    if args == ["key"]:
        return new_key()
    action, path, *user = args
    copy = open_copy(Path(path).read_bytes(), getpass("Private key of the backup: "))
    if action == "reconnect":
        engine = sa.create_engine(maintenance_url(), hide_parameters=True)
        return reconnect(engine, copy, UUID(user[0]))
    started = time.monotonic()
    restore(copy)
    count = sum(len(rows(copy[name])) for name in copy if name.startswith("public/"))
    print(f"Restored {count} rows in {time.monotonic() - started:.0f} seconds.")
    print("Every table matches the copy.")
    print(f"The copy is from {copy[TAKEN_AT].decode()}. Later changes are lost.")
    print("People in it:", ", ".join(r["email"] for r in rows(copy[SIGN_INS])))
    print("Now run make db-after-restore, before anyone can sign in.")


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except ValueError as error:
        sys.exit(str(error))
