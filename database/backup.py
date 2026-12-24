"""Store an encrypted copy of the private database. Runs every night.

The job holds only the public half of the key, so it cannot open what it stored. See
ADR 0024, and docs/backups.md for the setup and for a restore.
"""

import base64
import hashlib
import io
import os
import tarfile
from datetime import UTC, datetime

import httpx
import psycopg
import pyrage
from psycopg import sql

from database.connection import runtime_url

LOGIN = "finance_backup"
# Raw uploads that wait for a decision. They must be gone after 24 hours, see ADR 0014.
LEFT_OUT = frozenset({"import_previews"})
SIGN_INS = "sign-ins.csv"
TAKEN_AT = "taken-at.txt"

BUCKETS = "https://storage.googleapis.com/upload/storage/v1/b"
TOKEN = (
    "http://metadata.google.internal/computeMetadata/v1/"
    "instance/service-accounts/default/token"
)
Copy = dict[str, bytes]


def file_name(table: str) -> str:
    return f"public/{table}.csv"


def fix_formats(conn: psycopg.Connection) -> None:
    """Write values the same way on every server, so that two copies can be compared."""
    for setting, value in (
        ("timezone", "UTC"),
        ("datestyle", "ISO, YMD"),
        ("intervalstyle", "postgres"),
        ("bytea_output", "hex"),
        ("extra_float_digits", "1"),
        ("client_encoding", "UTF8"),
    ):
        conn.execute("SELECT set_config(%s, %s, true)", (setting, value))


def tables(conn: psycopg.Connection) -> list[str]:
    """Every table there is, so that a new one cannot be forgotten."""
    rows = conn.execute("""
        SELECT relname FROM pg_class
        WHERE relnamespace = 'public'::regnamespace AND relkind = 'r'
        ORDER BY relname COLLATE "C"
    """)
    return [name for (name,) in rows]


def _csv(conn: psycopg.Connection, query: sql.Composable) -> bytes:
    command = sql.SQL("COPY ({}) TO STDOUT (FORMAT csv, HEADER)").format(query)
    with conn.cursor() as cursor, cursor.copy(command) as rows:
        return b"".join(rows)


def read_table(conn: psycopg.Connection, table: str) -> bytes:
    """All rows in a fixed order, so equal tables give equal bytes."""
    names = conn.execute(
        """
        SELECT attname FROM pg_attribute
        WHERE attrelid = format('public.%%I', %s::text)::regclass
            AND attnum > 0 AND NOT attisdropped AND attgenerated = ''
        ORDER BY attname COLLATE "C"
        """,
        (table,),
    )
    columns = sql.SQL(", ").join(sql.Identifier(name) for (name,) in names)
    return _csv(
        conn,
        sql.SQL('SELECT {} FROM public.{} ORDER BY ROW({})::text COLLATE "C"').format(
            columns, sql.Identifier(table), columns
        ),
    )


def read_database(conn: psycopg.Connection) -> Copy:
    """Read everything as of one moment. The connection must not be in use yet."""
    conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
    conn.read_only = True
    with conn.transaction():
        fix_formats(conn)
        now = conn.execute("SELECT now()").fetchone()
        assert now is not None
        # New nightly copies replace the old ones within days, so an emptied database
        # has to raise the alarm instead of pushing the last good copy out.
        if not conn.execute("SELECT FROM public.owners LIMIT 1").fetchall():
            raise RuntimeError("The database has no owners, so nothing was stored")
        copy = {
            file_name(table): read_table(conn, table)
            for table in tables(conn)
            if table not in LEFT_OUT
        }
        copy[SIGN_INS] = _csv(
            conn,
            sql.SQL(
                "SELECT issuer, subject, email FROM finance_backup.sign_ins "
                "ORDER BY issuer, subject"
            ),
        )
        copy[TAKEN_AT] = now[0].isoformat(timespec="seconds").encode()
    return copy


def seal(copy: Copy, public_key: str) -> bytes:
    """Pack and encrypt. The result opens with the standard age and tar tools too."""
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w:gz") as archive:
        for name, content in copy.items():
            entry = tarfile.TarInfo(name)
            entry.size = len(content)
            archive.addfile(entry, io.BytesIO(content))
    recipient = pyrage.x25519.Recipient.from_str(public_key)
    sealed: bytes = pyrage.encrypt(packed.getvalue(), [recipient])
    return sealed


def store(client: httpx.Client, bucket: str, name: str, content: bytes) -> None:
    """Add one object. It can never replace another."""
    token = client.get(TOKEN, headers={"Metadata-Flavor": "Google"})
    token.raise_for_status()
    response = client.post(
        f"{BUCKETS}/{bucket}/o",
        params={"uploadType": "media", "name": name, "ifGenerationMatch": "0"},
        content=content,
        headers={
            "Authorization": f"Bearer {token.json()['access_token']}",
            "Content-Type": "application/octet-stream",
        },
    )
    response.raise_for_status()
    sent = base64.b64encode(hashlib.md5(content, usedforsecurity=False).digest())
    if response.json()["md5Hash"] != sent.decode():
        raise RuntimeError("The stored copy differs from the one that was sent")


def main() -> None:
    url = runtime_url(LOGIN, os.environ["BACKUP_DB_PASSWORD"])
    address = url.set(drivername="postgresql").render_as_string(hide_password=False)
    with psycopg.connect(address, connect_timeout=30) as conn:
        copy = read_database(conn)
    sealed = seal(copy, os.environ["BACKUP_PUBLIC_KEY"])
    name = f"aadaa-{datetime.now(UTC):%Y-%m-%dT%H-%M-%SZ}.tar.gz.age"
    with httpx.Client(timeout=120, trust_env=False) as client:
        store(client, os.environ["BACKUP_BUCKET"], name, sealed)
    print(f"Stored {name}, {len(sealed)} bytes")


if __name__ == "__main__":
    main()
