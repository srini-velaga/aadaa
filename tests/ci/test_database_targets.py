"""Run the real database targets with a harmless command in place of Alembic."""

import subprocess
from pathlib import Path

import pytest

MAKEFILE = Path(__file__).resolve().parents[2] / "Makefile"


@pytest.mark.parametrize(
    "target, host", [("db-rollback", "127.0.0.1"), ("db-migrate", "db.example")]
)
def test_rollback_never_leaves_this_computer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, target: str, host: str
) -> None:
    monkeypatch.delenv("POSTGRES_HOST", raising=False)
    (tmp_path / ".env").write_text("POSTGRES_HOST=db.example\n")
    show = "ALEMBIC=sh -c 'echo host=$$POSTGRES_HOST'"
    output = subprocess.check_output(
        ["make", "-s", "-f", str(MAKEFILE), target, show], cwd=tmp_path, text=True
    )
    assert output.split()[-1] == f"host={host}"
