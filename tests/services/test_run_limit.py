import subprocess
import sys
from pathlib import Path

import pytest

RUN = """
import sys, time
from datetime import timedelta
from pathlib import Path
from unittest.mock import MagicMock

from fastapi.testclient import TestClient
from finance_worker import service

def slow(*_):
    time.sleep(3)
    Path(sys.argv[2]).write_text("too late")
    return True

service.STOP_AFTER = timedelta(seconds=float(sys.argv[3]))
service.run_job = service.sweep = slow
client = TestClient(service.create_worker(MagicMock(), MagicMock(), MagicMock()))
ids = "00000000-0000-0000-0000-000000000001"
body = {"owner_id": ids, "job_id": ids, "number": 1}
assert client.post(sys.argv[1], json=body).status_code == 204
"""


@pytest.mark.parametrize("path", ["/tasks/refresh", "/tasks/sweep"])
def test_a_run_that_takes_too_long_never_writes_again(
    path: str, tmp_path: Path
) -> None:
    """Cloud Run closes the connection after the limit, but lets the code go on."""
    written = tmp_path / "written"

    def run(limit: str) -> subprocess.CompletedProcess[str]:
        command = [sys.executable, "-c", RUN, path, str(written), limit]
        return subprocess.run(command, capture_output=True, text=True, timeout=60)

    stopped = run("0.5")
    assert stopped.returncode == 1 and "took too long" in stopped.stderr
    assert not written.exists()
    assert run("30").returncode == 0 and written.exists()
