from unittest.mock import patch

import pytest

from scripts import dev


@pytest.mark.parametrize("name", ["api", "web", "worker"])
def test_dev_credentials(name: str) -> None:
    worker = {"WORKER_DB_PASSWORD": "synthetic-worker"}
    receiver = {"WEBHOOK_DB_PASSWORD": "synthetic-receiver"}
    bank = {"PLAID_SECRET": "synthetic-plaid", "BANK_TOKEN_KEYS": "synthetic-key"}
    credentials = {
        "DEMO_DB_PASSWORD": "synthetic-demo",
        "PRIVATE_DB_PASSWORD": "synthetic-private",
        "PRIVATE_DB_OTHER": "synthetic-other",
    }
    env = {"POSTGRES_PASSWORD": "synthetic-postgres", "PATH": "/synthetic"}
    with (
        patch("os.environ", env | credentials | worker | receiver | bank),
        patch("subprocess.Popen") as launch,
    ):
        dev.launch(name)
    child = launch.call_args.kwargs["env"]
    assert child["PATH"] == env["PATH"]
    if name == "api":
        assert credentials.items() <= child.items()
    else:
        assert credentials.keys().isdisjoint(child)
    assert (worker.items() <= child.items()) == (name == "worker")
    assert "WEBHOOK_DB_PASSWORD" not in child
    if name == "web":
        assert bank.keys().isdisjoint(child)
    else:
        assert bank.items() <= child.items()
    if name == "web":
        assert "POSTGRES_PASSWORD" not in child
        assert child["API_BASE_URL"] == f"http://{dev.HOST}:{dev.PORTS['api']}"
    else:
        assert child["POSTGRES_PASSWORD"] == env["POSTGRES_PASSWORD"]
