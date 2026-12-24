"""Supervise local development processes on POSIX hosts."""

import contextlib
import fcntl
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import psycopg

HOST = "127.0.0.1"
PORTS = {
    "web": int(os.getenv("WEB_PORT", "3000")),
    "api": int(os.getenv("API_PORT", "8000")),
    "worker": int(os.getenv("WORKER_PORT", "8001")),
}
# The apps that receive each secret. The webhook receiver does not run here.
SECRETS = {
    "DEMO_DB_": ("api",),
    "PRIVATE_DB_": ("api",),
    "WORKER_DB_": ("worker",),
    "WEBHOOK_DB_": ("receiver",),
    "PLAID_": ("api", "worker"),
    "BANK_TOKEN_": ("api", "worker"),
}
DB_PORT = int(os.getenv("POSTGRES_PORT", "5432"))
COMPOSE = [
    "docker",
    "compose",
    "--env-file",
    ".env",
    "-f",
    "infrastructure/compose.yaml",
]
STATE = Path(".cache/dev") / (
    "project-" + os.getenv("COMPOSE_PROJECT_NAME", "personal-finance-dev")
)


def compose(*args: str) -> str:
    return subprocess.check_output([*COMPOSE, *args], text=True).strip()


def available(port: int) -> None:
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((HOST, port))
            sock.listen()
        except OSError as exc:
            raise RuntimeError(f"Cannot use {HOST}:{port}. Check .env ports.") from exc


def start_database() -> None:
    if not compose("ps", "-q", "db"):
        available(DB_PORT)
    compose("up", "-d", "--wait", "--wait-timeout", "30", "db")
    with psycopg.connect(
        host=HOST,
        port=DB_PORT,
        user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        dbname=os.environ["POSTGRES_DB"],
        connect_timeout=3,
    ) as db:
        db.execute("SELECT 1")
    print(f"PostgreSQL ready on {HOST}:{DB_PORT}", flush=True)


def launch(name: str) -> subprocess.Popen[bytes]:
    port = str(PORTS[name])
    others = tuple(prefix for prefix, apps in SECRETS.items() if name not in apps)
    env = {k: v for k, v in os.environ.items() if not k.startswith(others)}
    if name == "web":
        env = {k: v for k, v in env.items() if not k.startswith("POSTGRES_")}
        env.setdefault("API_BASE_URL", f"http://{HOST}:{PORTS['api']}")
        cmd = [
            "pnpm",
            "--filter",
            "@finance/web",
            "dev",
            "--hostname",
            HOST,
            "--port",
            port,
        ]
    else:
        env["POSTGRES_HOST"] = HOST
        cmd = [
            sys.executable,
            "-m",
            "uvicorn",
            f"finance_{name}:app",
            "--host",
            HOST,
            "--port",
            port,
        ]
    return subprocess.Popen(cmd, env=env, start_new_session=True)


def stop(children: list[subprocess.Popen[bytes]]) -> None:
    for child in children:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(child.pid, signal.SIGTERM)
    for child in children:
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(child.pid, signal.SIGKILL)
            child.wait()


def down() -> None:
    # Signal supervisors through files, never by trusting a saved PID.
    deadline = time.monotonic() + 50
    for path in STATE.glob("*.lock"):
        with path.open("a") as lock:
            while True:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    path.with_suffix(".stop").touch()
                    if time.monotonic() > deadline:
                        raise RuntimeError(f"Timed out stopping {path.stem}") from None
                    time.sleep(0.2)
    compose("down")


def run(target: str) -> None:
    if target == "down":
        down()
        return
    if target == "db-down":
        compose("down")
        return
    if target == "db-up":
        start_database()
        return

    names = list(PORTS) if target == "dev" else [target.removeprefix("dev-")]
    STATE.mkdir(parents=True, exist_ok=True)
    request = STATE / f"{target}.stop"
    with (STATE / f"{target}.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError(f"{target} is already running") from exc
        request.unlink(missing_ok=True)
        children: list[subprocess.Popen[bytes]] = []
        owned_db = False
        try:
            for name in names:
                available(PORTS[name])
            if target == "dev":
                if len({DB_PORT, *PORTS.values()}) != 4:
                    raise RuntimeError("Use four distinct ports in .env")
                owned_db = not compose("ps", "-q", "db")
                start_database()
            for name in names:
                children.append(launch(name))
            while not request.exists():
                for name, child in zip(names, children, strict=True):
                    if child.poll() is not None:
                        raise RuntimeError(
                            f"{name} exited with status {child.returncode}"
                        )
                time.sleep(0.2)
        finally:
            # A terminal interrupt may also be forwarded by make or uv.
            signal.signal(signal.SIGINT, signal.SIG_IGN)
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
            stop(children)
            if owned_db:
                compose("down")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        run(sys.argv[1])
    except KeyboardInterrupt:
        pass
    except (
        RuntimeError,
        OSError,
        subprocess.CalledProcessError,
        psycopg.Error,
    ) as error:
        sys.exit(str(error))
