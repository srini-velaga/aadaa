"""Select checks from both sides of a PR diff, including deleted paths."""

import os
import subprocess
import sys
from collections.abc import Iterable

ALL = {"web", "api", "worker", "contract", "stack"}


def affected(paths: Iterable[str]) -> set[str]:
    checks: set[str] = set()
    for path in paths:
        if path.startswith("apps/web/"):
            checks.add("web")
        elif path.startswith("services/worker/"):
            checks.add("worker")
        elif path.startswith("services/api/"):
            checks.update(("api", "contract", "web"))
        elif path.startswith("packages/api-client/"):
            checks.update(("contract", "web"))
        elif path.startswith(
            (
                "packages/financial-core/",
                "packages/providers/",
                "database/",
            )
        ):
            # The API can expose types from these, which changes its contract.
            checks.update(("api", "worker", "contract"))
        elif path.startswith("packages/service-runtime/"):
            checks.update(("api", "worker", "contract", "web"))
        elif path in {"README.md", "AGENTS.md", "CONTRIBUTING.md"} or path.startswith(
            "docs/"
        ):
            continue
        else:
            return ALL.copy()
    return checks


def git(*args: str) -> bytes:
    return subprocess.check_output(["git", *args])


def pull_request_paths() -> list[str] | None:
    """List what the checked-out PR merge commit changes relative to main.

    The base SHA in the event payload can predate the merge commit and be absent
    from a shallow checkout. The merge commit's own first parent never is.
    """
    _, *parents = git("rev-list", "--parents", "-n1", "HEAD").split()
    if len(parents) != 2:
        print("HEAD is not a PR merge commit. Selecting all checks.", file=sys.stderr)
        return None
    diff = git("diff", "--no-renames", "--name-only", "-z", "HEAD^1", "HEAD", "--")
    return [os.fsdecode(path) for path in diff.split(b"\0") if path]


if __name__ == "__main__":
    paths = pull_request_paths() if sys.argv[1:] == ["--pull-request"] else None
    selected = ALL if paths is None else affected(paths)
    for check in sorted(ALL):
        print(f"{check}={str(check in selected).lower()}")
