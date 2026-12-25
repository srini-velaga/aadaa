"""Probe the running local stack without creating or modifying data."""

import os
import sys
from urllib.error import URLError
from urllib.request import urlopen

import psycopg


def check_web() -> None:
    port = os.getenv("WEB_PORT", "3000")
    with urlopen(f"http://127.0.0.1:{port}/overview", timeout=20) as response:
        if b"Overview" not in response.read():
            raise RuntimeError("Missing overview")
    print("Web overview OK")


def check_stack() -> None:
    for service, default in [("API", "8000"), ("WORKER", "8001")]:
        port = os.getenv(f"{service}_PORT", default)
        for endpoint in ("healthz", "readyz"):
            url = f"http://127.0.0.1:{port}/{endpoint}"
            print(f"Checking {service} /{endpoint}", flush=True)
            with urlopen(url, timeout=5) as response:
                if response.status != 200:
                    raise RuntimeError(f"Unexpected status {response.status}")
    with psycopg.connect(
        host="127.0.0.1",
        port=os.getenv("POSTGRES_PORT", "5432"),
        user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        dbname=os.environ["POSTGRES_DB"],
        connect_timeout=3,
        options="-c statement_timeout=3000",
    ) as db:
        if db.execute("SELECT 1").fetchone() != (1,):
            raise RuntimeError("Unexpected database result")
    print("PostgreSQL SELECT 1 OK")


if __name__ == "__main__":
    try:
        check_web()
        if "--web-only" not in sys.argv:
            check_stack()
    except (URLError, OSError, RuntimeError, psycopg.Error) as error:
        sys.exit(str(error))
