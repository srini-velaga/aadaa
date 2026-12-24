import subprocess
import sys
from pathlib import Path

import pytest

from scripts import affected as selector
from scripts.affected import ALL, affected


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("apps/web/app/page.tsx", {"web"}),
        ("services/worker/main.py", {"worker"}),
        ("services/api/schema.py", {"api", "contract", "web"}),
        ("packages/api-client/index.ts", {"web", "contract"}),
        ("packages/service-runtime/src/app.py", {"web", "api", "worker", "contract"}),
        ("packages/financial-core/domain.py", {"api", "worker", "contract"}),
        ("packages/providers/mock.py", {"api", "worker", "contract"}),
        ("database/migrations/001.py", {"api", "worker", "contract"}),
        # Only make check loads all of tests/ together and sees name collisions.
        ("tests/finance/test_new.py", ALL),
        ("tests/providers/test_new.py", ALL),
        ("tests/services/test_new.py", ALL),
        ("tests/conftest.py", ALL),
        ("apps/web/app/preview/auth/test_auth_preview_browser.py", {"web"}),
        ("Makefile", ALL),
        ("uv.lock", ALL),
        (".github/workflows/ci.yml", ALL),
        ("future/unknown", ALL),
        ("docs/adr/example.md", set()),
    ],
)
def test_selection(path: str, expected: set[str]) -> None:
    assert affected([path]) == expected


def test_move_includes_old_and_new_consumers() -> None:
    assert affected(["services/worker/old.py", "apps/web/new.ts"]) == {"worker", "web"}


def git(repo: Path, *args: str) -> str:
    identity = ["-c", "user.name=Synthetic", "-c", "user.email=synthetic@example.test"]
    return subprocess.check_output(
        ["git", "-C", str(repo), *identity, *args], text=True
    ).strip()


def commit(repo: Path, path: str) -> str:
    target = repo / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(path)
    git(repo, "add", path)
    git(repo, "commit", "-q", "-m", path)
    return git(repo, "rev-parse", "HEAD")


def select(repo: Path, *args: str) -> set[str]:
    output = subprocess.check_output(
        [sys.executable, str(Path(selector.__file__).resolve()), *args],
        cwd=repo,
        text=True,
    )
    pairs = [line.split("=") for line in output.splitlines()]
    assert {name for name, _ in pairs} == ALL
    return {name for name, value in pairs if value == "true"}


@pytest.fixture
def origin(tmp_path: Path) -> Path:
    repo = tmp_path / "origin"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    commit(repo, "README.md")
    return repo


def checkout(origin: Path, ref: str) -> Path:
    """Copy one ref the way actions/checkout does with fetch-depth 2."""
    clone = origin.parent / "clone"
    git(origin, "clone", "-q", "--depth=2", "-b", ref, origin.as_uri(), str(clone))
    return clone


def test_pull_request_selection_survives_main_moving(origin: Path) -> None:
    opened_against = git(origin, "rev-parse", "HEAD")
    git(origin, "checkout", "-q", "-b", "feature")
    commit(origin, "apps/web/app/one.ts")
    commit(origin, "apps/web/app/two.ts")
    git(origin, "checkout", "-q", "main")
    commit(origin, "services/worker/one.py")
    commit(origin, "services/worker/two.py")
    git(origin, "checkout", "-q", "-b", "merge")
    git(origin, "merge", "-q", "--no-ff", "-m", "merge", "feature")

    clone = checkout(origin, "merge")
    # GitHub can still report this commit as the base, but it was never fetched.
    missing = subprocess.run(
        ["git", "-C", str(clone), "cat-file", "-e", opened_against],
        capture_output=True,
    )
    assert missing.returncode != 0
    # Changes that reached main separately do not belong to the PR.
    assert select(clone, "--pull-request") == {"web"}


def test_pull_request_without_merge_commit_runs_everything(origin: Path) -> None:
    git(origin, "checkout", "-q", "-b", "feature")
    commit(origin, "services/worker/one.py")
    commit(origin, "apps/web/app/one.ts")
    assert select(checkout(origin, "feature"), "--pull-request") == ALL


def test_push_runs_everything(origin: Path) -> None:
    assert select(origin) == ALL
