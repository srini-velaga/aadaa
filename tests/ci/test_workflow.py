"""Check the job that GitHub requires, whose name branch rules refer to.

GitHub counts a skipped required job as passed, so it has to run and judge every time.
"""

import re
import subprocess
from pathlib import Path

import pytest

from scripts.affected import ALL

GITHUB = Path(__file__).resolve().parents[2] / ".github"
WORKFLOW = GITHUB / "workflows/ci.yml"
SETUP = GITHUB / "actions/setup/action.yml"
REQUIRED = "Verify affected targets"


def jobs() -> dict[str, str]:
    """Split the workflow by job, because the workspace has no YAML parser."""
    _, text = WORKFLOW.read_text().split("\njobs:\n")
    _, *parts = re.split(r"^  ([\w-]+):\n", text, flags=re.MULTILINE)
    return dict(zip(parts[::2], parts[1::2], strict=True))


def required() -> tuple[str, str]:
    (found,) = [x for x in jobs().items() if f"    name: {REQUIRED}\n" in x[1]]
    return found


def test_required_job_waits_for_every_other_job() -> None:
    name, body = required()
    (needs,) = re.findall(r"^    needs: \[(.+)\]$", body, re.MULTILINE)
    assert sorted(needs.split(", ")) == sorted(jobs().keys() - {name})
    assert len(jobs()) > 1


def test_required_job_is_never_skipped() -> None:
    _, body = required()
    # Neither the job nor its step has another condition.
    assert re.findall(r"^ +if: (.+)$", body, re.MULTILINE) == ["always()"]


@pytest.mark.parametrize("bad", ["failure", "cancelled", "skipped", ""])
def test_required_job_passes_only_if_every_part_passed(bad: str) -> None:
    _, body = required()
    assert "RESULTS: ${{ join(needs.*.result, ',') }}" in body
    (script,) = re.findall(r"^        run: (.+)$", body, re.MULTILINE)

    def judge(*results: str) -> int:
        env = {"RESULTS": ",".join(results)}
        # The way GitHub runs a step that names no shell.
        return subprocess.run(["bash", "-e", "-c", script], env=env).returncode

    assert judge("success", "success", "success") == 0
    for place in range(3):
        results = ["success"] * 3
        results[place] = bad
        assert judge(*results) != 0


def test_every_part_receives_the_selection() -> None:
    """A lost value is empty, which would skip the steps and still pass."""
    outputs, _ = SETUP.read_text().split("\nruns:\n")
    values = re.findall(r"^  (\w+):\n.+\n    value: (.+)$", outputs, re.MULTILINE)
    assert dict(values) == {x: f"${{{{ steps.targets.outputs.{x} }}}}" for x in ALL}

    name, _ = required()
    for part in jobs().keys() - {name}:
        body = jobs()[part]
        assert "      - uses: ./.github/actions/setup\n        id: targets\n" in body
        conditions = re.findall(r"^ +if: (.+)$", body, re.MULTILINE)
        assert conditions
        for condition in conditions:
            for test in condition.split(" || "):
                found = re.fullmatch(r"steps\.targets\.outputs\.(\w+) == 'true'", test)
                assert found and found[1] in ALL


def test_a_part_can_not_hide_a_failure() -> None:
    for file in (WORKFLOW, SETUP):
        assert "continue-on-error" not in file.read_text()
