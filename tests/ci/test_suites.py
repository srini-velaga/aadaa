"""Run the real Make targets against a synthetic tree to see what they collect."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

MAKEFILE = Path(__file__).resolve().parents[2] / "Makefile"
RECORD = """
def {name}():
    with open({log!r}, "a") as log:
        log.write({entry!r})
"""
SUITES = {
    "tests/finance/test_domain.py": "test_domain",
    "tests/finance/test_new.py": "test_new_browser_named",
    "tests/finance/postgres.py": "test_rows",
    "tests/finance/postgres_new.py": "test_new_rows",
    "tests/services/test_unrelated_name.py": "test_neither_service_named",
    "apps/web/app/preview/auth/test_auth_preview_browser.py": "test_sign_in",
    "apps/web/app/preview/future/test_future_browser.py": "test_future",
}
PROVIDERS = {
    "tests/providers/test_mock.py": "test_mock",
    "tests/providers/nested/postgres_mock.py": "test_stored_mock",
}
DATABASE = {path for path in SUITES if path.startswith("tests/finance/")}


def run(tree: Path, suites: dict[str, str], target: str) -> list[str]:
    log = tree / "log"
    for path, name in suites.items():
        file = tree / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(RECORD.format(name=name, log=str(log), entry=path + "\n"))
    demo = tree / "tests/finance/postgres.py"
    demo.write_text(
        demo.read_text()
        + RECORD.format(name="test_browser", log=str(log), entry="demo\n")
    )
    tools = tree / ".venv/bin"
    tools.mkdir(parents=True)
    stubs = {
        "python": f'exec "{sys.executable}" "$@"',
        "pytest": f'exec "{sys.executable}" -m pytest "$@"',
        "ruff": "exit 0",
        "mypy": "exit 0",
    }
    for name, body in stubs.items():
        (tools / name).write_text(f"#!/bin/sh\n{body}\n")
        (tools / name).chmod(0o700)
    env = {k: v for k, v in os.environ.items() if k not in {"MAKEFLAGS", "MAKELEVEL"}}
    result = subprocess.run(
        ["make", "-f", str(MAKEFILE), target],
        cwd=tree,
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return sorted(log.read_text().splitlines())


@pytest.mark.parametrize("providers", [{}, PROVIDERS])
def test_database_target_runs_every_file(
    tmp_path: Path, providers: dict[str, str]
) -> None:
    ran = run(tmp_path, SUITES | providers, "check-database")
    assert ran == sorted(DATABASE | set(providers))


def test_leftover_provider_directory_is_ignored(tmp_path: Path) -> None:
    (tmp_path / "tests/providers/__pycache__").mkdir(parents=True)
    result = subprocess.run(
        ["make", "-n", "-f", str(MAKEFILE), "check-database"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "tests/finance" in result.stdout
    assert "tests/providers" not in result.stdout


@pytest.mark.parametrize("target", ["check-api", "check-worker"])
def test_service_targets_run_every_file(tmp_path: Path, target: str) -> None:
    assert run(tmp_path, SUITES, target) == ["tests/services/test_unrelated_name.py"]


def test_browser_targets_run_every_file(tmp_path: Path) -> None:
    assert run(tmp_path / "demo", SUITES, "test-demo") == ["demo"]
    assert run(tmp_path / "web", SUITES, "test-previews") == sorted(
        path for path in SUITES if path.startswith("apps/web/")
    )
