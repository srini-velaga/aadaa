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
                "tests/services/",
            )
        ):
            checks.update(("api", "worker"))
        elif path.startswith("packages/service-runtime/"):
            checks.update(("api", "worker", "contract", "web"))
        elif path in {"README.md", "AGENTS.md", "CONTRIBUTING.md"} or path.startswith(
            "docs/"
        ):
            continue
        else:
            return ALL.copy()
    return checks


if __name__ == "__main__":
    selected = ALL
    if len(sys.argv) > 1 and sys.argv[1]:
        diff = subprocess.check_output(
            [
                "git",
                "diff",
                "--no-renames",
                "--name-only",
                "-z",
                sys.argv[1],
                "HEAD",
                "--",
            ]
        )
        selected = affected(os.fsdecode(p) for p in diff.split(b"\0") if p)
    for check in sorted(ALL):
        print(f"{check}={str(check in selected).lower()}")
