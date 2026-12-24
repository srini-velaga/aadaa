"""Run the deployment script with stand-ins for the tools that reach the cloud."""

import os
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "infrastructure/deploy-api.sh"
HOST = "aws-0-us-east-1.pooler.supabase.com"


def deploy(tmp_path: Path, *args: str, changed: str = "") -> tuple[int, str]:
    log = tmp_path / "log"
    log.touch()
    for tool in ("gcloud", "docker", "curl", "git"):
        reply = {
            "git": f'[ "$1" = status ] && printf %s "{changed}" || echo abc123',
            "gcloud": '[ "$2" = services ] && echo https://api.example || true',
        }.get(tool, "true")
        stub = tmp_path / tool
        stub.write_text(f'#!/bin/sh\necho "{tool} $*" >> "{log}"\n{reply}\n')
        stub.chmod(0o700)
    env = {
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "PRIVATE_DB_PASSWORD": "synthetic-private",
        "POSTGRES_PASSWORD": "synthetic-admin",
    }
    result = subprocess.run(["sh", str(SCRIPT), *args], env=env, capture_output=True)
    return result.returncode, log.read_text()


def test_demo_receives_only_the_read_only_login(tmp_path: Path) -> None:
    code, log = deploy(tmp_path, "aadaa-demo", HOST, "syntheticref")
    assert code == 0
    (run,) = [line for line in log.splitlines() if line.startswith("gcloud run deploy")]
    assert "POSTGRES_USER=finance_demo_reader.syntheticref" in run
    assert "PGSSLMODE=verify-full" in run
    assert "DEMO_DB_PASSWORD=demo-db-password:latest" in run
    assert "--max-instances 1 " in run
    for private in ("PRIVATE_DB", "POSTGRES_PASSWORD", "SUPABASE_", "synthetic-"):
        assert private not in run


def test_uncommitted_changes_are_not_deployed(tmp_path: Path) -> None:
    code, log = deploy(tmp_path, "aadaa-demo", HOST, "ref", changed=" M file")
    assert code == 1
    assert "docker" not in log and "gcloud" not in log
