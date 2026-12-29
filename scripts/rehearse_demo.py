"""Try the next version on a temporary copy of the demo's database.

The copy starts where the hosted one did, at revision 0005 with sample data and the
read-only login, and receives every later migration. The version that is live now must
still work on it, because the demo goes back to that one without changing the database.
"""

import os
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from secrets import token_hex

import psycopg

from database.connection import maintenance_url
from scripts.check_demo import check_demo

STARTED_AT = "0005"


def docker(*args: str) -> str:
    return subprocess.check_output(["docker", *args], text=True).strip()


@contextmanager
def container(*args: str) -> Iterator[str]:
    name = docker("run", "--rm", "-d", *args)
    try:
        yield name
    except BaseException:
        subprocess.run(["docker", "logs", "--tail", "50", name], check=False)
        raise
    finally:
        docker("rm", "-f", name)


def python(*args: str) -> None:
    subprocess.run([sys.executable, "-m", *args], check=True)


def migrate(revision: str) -> None:
    python("alembic", "-c", "database/alembic.ini", "upgrade", revision)


def wait_for_database() -> None:
    url = maintenance_url().set(drivername="postgresql")
    for _ in range(60):
        try:
            psycopg.connect(url.render_as_string(hide_password=False)).close()
            return
        except psycopg.OperationalError:
            time.sleep(1)
    raise SystemExit("The temporary database did not start.")


def rehearse(images: list[str]) -> None:
    """Migrate the copy, then check each image on it."""
    os.environ |= {
        "POSTGRES_HOST": "127.0.0.1",
        "POSTGRES_DB": "postgres",
        "POSTGRES_USER": "postgres",
        "POSTGRES_PASSWORD": token_hex(16),
        "DEMO_DB_PASSWORD": token_hex(16),
    }
    local = ("-p", "127.0.0.1::5432", "-e", "POSTGRES_PASSWORD")
    with container(*local, "postgres:17-alpine") as database:
        port = docker("port", database, "5432/tcp").split(":")[-1]
        os.environ["POSTGRES_PORT"] = port
        wait_for_database()
        migrate(STARTED_AT)
        python("database.seed")
        python("database.provision_demo")
        migrate("head")
        python("database.update_samples")
        for image in images:
            print(f"Checking {image}", flush=True)
            # The same settings as on Cloud Run: never the administrator's password.
            names = ("HOST", "PORT", "DB", "USER")
            settings = [x for n in names for x in ("-e", f"POSTGRES_{n}")]
            settings += ["-e", "DEMO_DB_PASSWORD", "-e", "PORT=18080"]
            with container("--network", "host", *settings, image):
                check_demo("http://127.0.0.1:18080")


if __name__ == "__main__":
    rehearse(sys.argv[1:])
