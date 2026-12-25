"""The services as they start when hosted. Nothing here reaches a network."""

import subprocess
import sys
from base64 import b64encode

import pytest

SETTINGS = {
    "POSTGRES_PORT": "5432",
    "POSTGRES_DB": "synthetic",
    "PLAID_ENV": "sandbox",
    "PLAID_CLIENT_ID": "synthetic",
    "PLAID_SECRET": "synthetic-plaid",
}
KEYS = {"BANK_TOKEN_KEYS": "one:" + b64encode(b"k" * 32).decode()}
WORKER = {
    "WORKER_DB_PASSWORD": "synthetic-worker",
    "TASKS_QUEUE": "projects/synthetic/locations/us-east5/queues/refresh",
    "TASKS_WORKER_URL": "https://worker.example",
    "TASKS_INVOKER": "invoker@example",
}
PRINT = "from {} import app; print(sorted(app.openapi()['paths']))"


def paths(module: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", PRINT.format(module)],
        env=env,
        capture_output=True,
        text=True,
    )


def test_the_worker_starts_with_its_settings_and_refuses_partial_ones() -> None:
    assert "/tasks/sweep" in paths("finance_worker", SETTINGS | KEYS | WORKER).stdout
    assert "/tasks" not in paths("finance_worker", {}).stdout
    for missing in (*SETTINGS, *KEYS, *WORKER):
        if missing == "TASKS_QUEUE":
            continue
        env = {k: v for k, v in (SETTINGS | KEYS | WORKER).items() if k != missing}
        assert paths("finance_worker", env).returncode != 0, missing


def test_the_worker_starts_with_a_key_at_google() -> None:
    name = "projects/p/locations/us-east5/keyRings/aadaa/cryptoKeys/bank-tokens"
    settings = SETTINGS | WORKER
    assert (
        "/tasks"
        in paths("finance_worker", settings | {"BANK_TOKEN_KMS_KEY": name}).stdout
    )
    wrong = settings | {"BANK_TOKEN_KMS_KEY": "bank-tokens"}
    assert paths("finance_worker", wrong).returncode != 0


@pytest.mark.parametrize("module", ["finance_api", "finance_worker"])
def test_only_the_receiver_takes_webhooks(module: str) -> None:
    assert "/webhooks" not in paths(module, SETTINGS | KEYS | WORKER).stdout
    receiver = SETTINGS | {"WEBHOOK_DB_PASSWORD": "synthetic-receiver"}
    found = paths("finance_api.receiver", receiver).stdout
    assert "/webhooks/plaid" in found and "/v1" not in found
