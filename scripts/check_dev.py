"""Integration checks using a disposable Compose project and synthetic data."""

import os
import signal
import socket
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import urlopen
from uuid import uuid4

os.environ.update(
    COMPOSE_PROJECT_NAME=f"finance-test-{uuid4().hex}",
    POSTGRES_USER="demo",
    POSTGRES_DB="finance",
    POSTGRES_PASSWORD="temporary",
    POSTGRES_PORT="5432",
    WEB_PORT="3000",
    API_PORT="8000",
    WORKER_PORT="8001",
)


def compose(*args: str) -> str:
    return subprocess.check_output(
        [
            "docker",
            "compose",
            "--env-file",
            ".env",
            "-f",
            "infrastructure/compose.yaml",
            *args,
        ],
        text=True,
    ).strip()


def sql(query: str) -> str:
    return compose(
        "exec",
        "-T",
        "db",
        "psql",
        "-U",
        "demo",
        "-d",
        "finance",
        "-At",
        "-v",
        "ON_ERROR_STOP=1",
        "-c",
        query,
    )


def make(target: str) -> None:
    subprocess.run(["make", target], check=True, timeout=60)


def wait_for(path: str) -> None:
    deadline = time.monotonic() + 45
    while True:
        try:
            with urlopen(f"http://127.0.0.1:{path}", timeout=5) as response:
                if path.endswith("/overview"):
                    # React can separate the report name and message with a comment.
                    assert b"Net worth could not be loaded." in response.read().replace(
                        b"<!-- -->", b""
                    )
                return
        except URLError, TimeoutError, ConnectionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.5)


def wait_until_not_ready(port: int) -> None:
    # A service keeps its last answer for a few seconds.
    deadline = time.monotonic() + 20
    while True:
        try:
            urlopen(f"http://127.0.0.1:{port}/readyz", timeout=5).close()
        except HTTPError as error:
            assert error.code == 503
            return
        if time.monotonic() >= deadline:
            raise AssertionError(f"{port} unexpectedly ready without PostgreSQL")
        time.sleep(0.5)


def assert_stopped() -> None:
    for port in [8000, 8001, 3000]:
        with socket.socket() as sock:
            assert sock.connect_ex(("127.0.0.1", port)) != 0, port


def test_stack() -> None:
    # An unrelated listener must survive a failed launch with a port override.
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        conflict = subprocess.run(
            ["make", "dev"],
            env=dict(os.environ, WEB_PORT=str(port)),
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert conflict.returncode and f"Cannot use 127.0.0.1:{port}" in conflict.stderr
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            pass
    assert not compose("ps", "-q", "db")
    make("db-up")
    sql("CREATE TABLE probe AS SELECT 42 AS n")
    make("db-down")
    make("db-up")
    assert sql("SELECT n FROM probe") == "42"
    print("Database persistence passed", flush=True)
    make("db-down")

    stack = subprocess.Popen(["make", "dev"], start_new_session=True)
    for path in ["8000/readyz", "8001/readyz", "3000/overview"]:
        wait_for(path)
    make("smoke")
    compose("stop", "db")
    for port in (8000, 8001):
        wait_for(f"{port}/healthz")
        wait_until_not_ready(port)
    make("db-up")
    for port in (8000, 8001):
        wait_for(f"{port}/readyz")
    make("smoke")
    print("Database outage and recovery passed", flush=True)
    assert subprocess.run(["make", "dev-api"], timeout=10).returncode != 0
    wait_for("8000/healthz")
    os.killpg(stack.pid, signal.SIGINT)
    stack.wait(timeout=30)
    assert_stopped()
    assert not compose("ps", "-q", "db")
    print("Port conflict and Ctrl-C passed", flush=True)

    # An early web exit must stop both siblings but keep a pre-started DB.
    make("db-up")
    with tempfile.TemporaryDirectory() as directory:
        stub = Path(directory) / "pnpm"
        stub.write_text("#!/bin/sh\nexit 17\n")
        stub.chmod(0o700)
        env = dict(os.environ, PATH=directory + os.pathsep + os.environ["PATH"])
        result = subprocess.run(
            ["make", "dev"], env=env, stderr=subprocess.PIPE, text=True, timeout=30
        )
        assert result.returncode and "web exited with status 17" in result.stderr, (
            result.stderr
        )
    assert_stopped()
    assert sql("SELECT n FROM probe") == "42"
    print("Child failure cleanup passed", flush=True)

    children = [
        subprocess.Popen(["make", f"dev-{name}"]) for name in ("api", "worker", "web")
    ]
    for path in ["8000/readyz", "8001/readyz", "3000/overview"]:
        wait_for(path)
    make("down")
    for child in children:
        assert child.wait(timeout=10) == 0
    assert_stopped()
    assert not compose("ps", "-q", "db")
    make("db-up")
    assert sql("SELECT n FROM probe") == "42"
    print("Independent targets and make down passed", flush=True)


if __name__ == "__main__":
    try:
        test_stack()
    finally:
        make("down")
        compose("down", "-v")
