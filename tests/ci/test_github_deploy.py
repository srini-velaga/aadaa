"""Set up and run the demo's automatic deployment with stand-ins for the cloud."""

import json
import os
import re
import subprocess
from pathlib import Path

import pytest
from test_deploy import HOST, INFRASTRUCTURE, run
from test_worker_hosting import flag, lines

from scripts import deploy_demo

WORKFLOW = INFRASTRUCTURE.parent / ".github/workflows/deploy-demo.yml"

PASSWORD = "synthetic-admin-password"
SERVICE = {
    "spec": {
        "template": {
            "spec": {
                "containers": [
                    {
                        "env": [
                            {"name": "POSTGRES_HOST", "value": HOST},
                            {"name": "POSTGRES_USER", "value": "reader.syntheticref"},
                            {"name": "DEMO_DB_PASSWORD", "valueFrom": {}},
                        ]
                    }
                ]
            }
        }
    }
}


def setup(tmp_path: Path, stdin: str, *absent: str) -> tuple[int, str, str]:
    """Return the exit code, the commands, and what the new secret received."""
    stored = tmp_path / "stored"
    stored.write_text("")
    missing = " | ".join(f'*"{name}"*' for name in absent)
    gcloud = f"""case "$*" in
        *"--data-file -") cat >> {stored} ;;
        {missing}) exit 1 ;;
        *"services describe"*) printf %s '{json.dumps(SERVICE)}' ;;
        *projectNumber*) echo 123456789 ;;
        esac"""
    psql = f'[ "$PGPASSWORD $PGSSLMODE" = "{PASSWORD} verify-full" ]'
    script = "setup-github-deploy.sh"
    code, log = run(
        tmp_path, script, "aadaa-demo", stdin=stdin, gcloud=gcloud, psql=psql
    )
    return code, log, stored.read_text()


NEW = (
    "private-db-password",
    "versions describe",
    "service-accounts describe",
    "pools describe",
    "providers describe",
)


def test_setup_lets_in_one_workflow_and_makes_no_key(tmp_path: Path) -> None:
    # An empty line and a wrong password are asked for again.
    code, log, stored = setup(tmp_path, f"\nwrong\n{PASSWORD}\n", *NEW)
    assert code == 0
    assert stored == PASSWORD
    assert PASSWORD not in log and "keys create" not in log
    assert f"psql -h {HOST} -p 5432 -U postgres.syntheticref" in log

    (provider,) = lines(log, "create-oidc")
    for part in (
        "assertion.repository_id == '1509653078'",
        "assertion.repository_owner_id == '108430670'",
        "assertion.ref == 'refs/heads/main'",
        "/.github/workflows/deploy-demo.yml@refs/heads/main'",
        "assertion.event_name in ['workflow_run', 'workflow_dispatch']",
    ):
        assert part in provider

    # Every right is on one thing. None is on the whole project.
    assert not lines(log, "projects add-iam-policy-binding")
    rights = {flag(line, "--role") for line in lines(log, "add-iam-policy-binding")}
    assert rights == {
        "roles/iam.workloadIdentityUser",
        "roles/secretmanager.secretAccessor",
        "roles/artifactregistry.writer",
        "roles/run.developer",
        "roles/iam.serviceAccountUser",
    }


def test_setup_can_be_repeated(tmp_path: Path) -> None:
    code, log, stored = setup(tmp_path, "", "private-db-password")
    assert code == 0 and stored == ""
    assert lines(log, "update-oidc") and not lines(log, "create")


def test_setup_refuses_every_project_but_the_demo(tmp_path: Path) -> None:
    for absent in (("nothing",), ("demo-db-password", "private-db-password")):
        code, log, _ = setup(tmp_path, "", *absent)
        assert code != 0
        assert not lines(log, "enable") and not lines(log, "add-iam-policy-binding")


OLD, NEW_COMMIT = "a" * 12, "b" * 12
CANDIDATE = f"aadaa-api-c{NEW_COMMIT}-r7-1"
BY_HAND = "aadaa-api-00012-abc"
BY_HAND_IMAGE = f"registry/api@sha256:{'d' * 64}"


class Cloud:
    """A Cloud Run service that keeps what the commands change."""

    def __init__(self, live: str = BY_HAND, newest: str = OLD) -> None:
        self.live, self.newest, self.latest = live, newest, live
        self.ready = live
        self.tags: dict[str, str] = {}
        self.done: list[str] = []
        self.broken: set[str] = set()
        self.starts = True
        # Versions whose image was cleaned up. Google has a copy only while one is used.
        self.deleted: set[str] = set()
        self.kept: dict[str, str] = {}

    def describe(self) -> str:
        traffic: list[dict[str, object]] = [{"revisionName": self.live, "percent": 100}]
        for tag, name in self.tags.items():
            url = f"https://{tag}.example"
            traffic.append({"revisionName": name, "tag": tag, "url": url})
        env = [
            {"name": "POSTGRES_HOST", "value": HOST},
            {"name": "POSTGRES_USER", "value": "finance_demo_reader.syntheticref"},
        ]
        container = {"image": f"registry/api:{self.newest}", "env": env}
        return json.dumps(
            {
                "spec": {"template": {"spec": {"containers": [container]}}},
                "status": {
                    "url": "https://live.example",
                    "latestCreatedRevisionName": self.latest,
                    "latestReadyRevisionName": self.ready,
                    "traffic": traffic,
                },
            }
        )

    def needs(self, name: str) -> None:
        if name in self.deleted and name not in {self.live, *self.tags.values()}:
            raise subprocess.CalledProcessError(1, "Container import failed")

    def run(self, *args: str) -> str:
        line = " ".join(args)
        if "services describe" in line:
            return self.describe()
        if "revisions describe" in line:
            return BY_HAND_IMAGE if args[4] == BY_HAND else f"registry/{args[4]}"
        if "rev-parse" in line:
            return NEW_COMMIT
        if "secrets versions" in line:
            return PASSWORD if "demo-admin-password" in line else "certificate"
        self.done.append(line)
        if "run deploy" in line:
            self.latest = f"aadaa-api-{args[args.index('--revision-suffix') + 1]}"
            self.newest = NEW_COMMIT
            if self.starts:
                self.ready = self.tags["candidate"] = self.latest
            else:
                raise subprocess.CalledProcessError(1, args)
        if "imagetools create" in line:
            tag, image = args[-2:]
            if image.removeprefix("registry/") in self.deleted:
                raise subprocess.CalledProcessError(1, args)
            self.kept[tag.rpartition(":")[2]] = image
        if "--to-revisions" in line:
            name = args[args.index("--to-revisions") + 1].removesuffix("=100")
            self.needs(name)
            self.live = name
        if "--update-tags" in line:
            tag, name = args[args.index("--update-tags") + 1].split("=")
            self.needs(name)
            self.tags[tag] = name
        if "--remove-tags" in line:
            self.tags.pop(args[args.index("--remove-tags") + 1], None)
        return ""

    def check(self, url: str) -> None:
        serves = self.tags["candidate"] if "candidate" in url else self.live
        self.done.append(f"check {serves}")
        if url in self.broken:
            raise SystemExit("broken")


def connect(cloud: Cloud, monkeypatch: pytest.MonkeyPatch) -> Cloud:
    monkeypatch.setattr(deploy_demo, "run", cloud.run)
    monkeypatch.setattr(deploy_demo, "check_demo", cloud.check)
    monkeypatch.setattr(deploy_demo, "build", lambda commit: commit)
    monkeypatch.setattr(deploy_demo, "changed", lambda newest: newest != NEW_COMMIT)
    for step in ("rehearse", "migrate", "python"):

        def note(what: object, step: str = step) -> None:
            cloud.done.append(f"{step} {what}")

        monkeypatch.setattr(deploy_demo, step, note)
    monkeypatch.setattr("os.environ", {})
    return cloud


@pytest.fixture
def cloud(monkeypatch: pytest.MonkeyPatch) -> Cloud:
    return connect(Cloud(), monkeypatch)


def test_a_new_version_gets_no_visitors_before_the_approval(cloud: Cloud) -> None:
    assert deploy_demo.stage("7-1", False)
    # The live version is tried on the new tables too, then the new one is uploaded.
    assert cloud.done[0] == f"rehearse {[OLD, NEW_COMMIT]}"
    (deploy,) = [x for x in cloud.done if "run deploy" in x]
    assert "--no-traffic" in deploy
    assert cloud.live == BY_HAND and cloud.tags == {"candidate": CANDIDATE}

    # The same API again is not published again, unless the owner asks.
    cloud.done.clear()
    assert not deploy_demo.stage("8-1", False) and not cloud.done
    assert deploy_demo.stage("9-1", True)
    # The live version is still the one published by hand. Its commit is not known now.
    assert cloud.done[:2] == [
        f"docker pull {BY_HAND_IMAGE}",
        f"rehearse {[BY_HAND_IMAGE, NEW_COMMIT]}",
    ]


def test_publishing_checks_before_and_after_and_can_be_undone(cloud: Cloud) -> None:
    deploy_demo.stage("7-1", False)
    cloud.done.clear()
    deploy_demo.promote()
    assert cloud.live == CANDIDATE and cloud.tags["previous"] == BY_HAND
    steps = [x for x in cloud.done if "gcloud" not in x]
    assert steps == [
        "migrate head",
        "python database.update_samples",
        f"check {CANDIDATE}",
        f"check {CANDIDATE}",
    ]
    assert os.environ["POSTGRES_USER"] == "postgres.syntheticref"
    assert os.environ["PGSSLMODE"] == "verify-full"

    deploy_demo.go_back()
    assert cloud.live == BY_HAND
    assert cloud.done[-1] == f"check {BY_HAND}"
    with pytest.raises(SystemExit, match="no version"):
        deploy_demo.go_back()


def test_the_images_that_visitors_may_need_are_kept(cloud: Cloud) -> None:
    rules = json.loads((INFRASTRUCTURE / "image-cleanup.json").read_text())
    (keep,) = [x["condition"] for x in rules if "tagPrefixes" in x.get("condition", {})]
    assert keep == {"tagState": "tagged", "tagPrefixes": ["keep-"]}

    deploy_demo.stage("7-1", False)
    assert cloud.kept == {"keep-live": BY_HAND_IMAGE}
    marked = [i for i, x in enumerate(cloud.done) if "imagetools create" in x]
    assert marked[-1] < cloud.done.index(f"docker push {NEW_COMMIT}")
    deploy_demo.promote()
    deploy_demo.stage("8-1", True)
    assert cloud.kept == {
        "keep-live": f"registry/{CANDIDATE}",
        "keep-previous": BY_HAND_IMAGE,
    }


def test_the_way_back_survives_a_deleted_image(cloud: Cloud) -> None:
    """Many versions can wait before the owner approves one."""
    cloud.deleted = {BY_HAND}
    deploy_demo.stage("7-1", False)
    deploy_demo.promote()
    assert cloud.live == CANDIDATE and cloud.tags["previous"] == BY_HAND
    deploy_demo.go_back()
    assert cloud.live == BY_HAND


def test_a_published_version_without_a_way_back_is_no_failure(
    cloud: Cloud, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    deploy_demo.stage("7-1", False)
    cloud.tags["previous"] = "aadaa-api-00011-xyz"
    run = cloud.run

    def refuse(*args: str) -> str:
        if f"previous={BY_HAND}" in args:
            raise subprocess.CalledProcessError(1, args)
        return run(*args)

    monkeypatch.setattr(deploy_demo, "run", refuse)
    deploy_demo.promote()
    assert cloud.live == CANDIDATE
    # An older one would be a surprise, and a bad tag can stop the next change.
    assert "previous" not in cloud.tags
    printed = capsys.readouterr().out
    assert "DEMO UPDATED" in printed and "cannot be brought back" in printed


def test_going_back_to_a_deleted_version_changes_nothing(
    cloud: Cloud, monkeypatch: pytest.MonkeyPatch
) -> None:
    deploy_demo.stage("7-1", False)
    deploy_demo.promote()
    run = cloud.run

    def refuse(*args: str) -> str:
        if f"{BY_HAND}=100" in args:
            raise subprocess.CalledProcessError(1, args)
        return run(*args)

    monkeypatch.setattr(deploy_demo, "run", refuse)
    with pytest.raises(SystemExit, match=f"{BY_HAND} cannot be brought back"):
        deploy_demo.go_back()
    assert cloud.live == CANDIDATE
    # Google may still hold the order that failed, so it is told again.
    assert f"{CANDIDATE}=100" in cloud.done[-1]


def test_a_bad_version_never_keeps_the_visitors(cloud: Cloud) -> None:
    deploy_demo.stage("7-1", False)
    cloud.broken = {"https://candidate.example"}
    with pytest.raises(SystemExit, match="broken"):
        deploy_demo.promote()
    assert not [x for x in cloud.done if "update-traffic" in x]

    # The version before this one can still be reached afterwards.
    cloud.tags["previous"] = "aadaa-api-00011-xyz"
    cloud.broken = {"https://live.example"}
    with pytest.raises(SystemExit, match="broken"):
        deploy_demo.promote()
    assert cloud.live == BY_HAND
    assert cloud.tags["previous"] == "aadaa-api-00011-xyz"


def test_a_version_that_did_not_start_is_tried_again(cloud: Cloud) -> None:
    cloud.starts = False
    with pytest.raises(subprocess.CalledProcessError):
        deploy_demo.stage("7-1", False)
    cloud.starts = True
    assert deploy_demo.stage("7-2", False)
    assert cloud.tags["candidate"] == f"aadaa-api-c{NEW_COMMIT}-r7-2"


def test_an_approval_of_an_older_version_changes_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for tags in ({}, {"candidate": f"aadaa-api-c{'c' * 12}-r8-1"}):
        cloud = connect(Cloud(newest="c" * 12), monkeypatch)
        cloud.tags = tags
        with pytest.raises(SystemExit, match="newer version"):
            deploy_demo.promote()
        assert cloud.done == []


@pytest.mark.parametrize("what", ["candidate", "live"])
def test_a_change_from_elsewhere_stops_the_publishing(
    cloud: Cloud, monkeypatch: pytest.MonkeyPatch, what: str
) -> None:
    """The owner can also publish by hand, which waits for no job on GitHub."""
    deploy_demo.stage("7-1", False)

    def meanwhile(_: str) -> None:
        if what == "live":
            cloud.live = "aadaa-api-00013-xyz"
        else:
            cloud.tags["candidate"] = f"aadaa-api-c{'c' * 12}-r8-1"

    monkeypatch.setattr(deploy_demo, "migrate", meanwhile)
    cloud.done.clear()
    with pytest.raises(SystemExit, match="Something else"):
        deploy_demo.promote()
    assert not [x for x in cloud.done if "update-traffic" in x]


def test_a_version_that_visitors_left_can_be_published_again(cloud: Cloud) -> None:
    deploy_demo.stage("7-1", False)
    deploy_demo.promote()
    deploy_demo.go_back()
    # It does not come back by itself with the next merge.
    assert not deploy_demo.stage("8-1", False)
    assert deploy_demo.stage("9-1", True)
    deploy_demo.promote()
    assert cloud.live == f"aadaa-api-c{NEW_COMMIT}-r9-1"
    assert cloud.tags["previous"] == BY_HAND


def test_only_changes_of_the_api_are_published(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    def git(*args: str) -> str:
        who = ("-c", "user.name=Test", "-c", "user.email=test@example.com")
        return subprocess.check_output(["git", *who, *args], text=True).strip()

    def commit(name: str) -> str:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("changed")
        git("add", "-A")
        git("commit", "-qm", name)
        return git("rev-parse", "--short=12", "HEAD")

    git("init", "-q")
    first = commit("services/api/a.py")
    for name in ("apps/web/a.ts", "docs/a.md", "packages/api-client/a.ts"):
        commit(name)
        assert not deploy_demo.changed(first), name
    second = commit("database/versions/0031.py")
    assert deploy_demo.changed(first) and deploy_demo.changed("0" * 12)
    # CI that runs again for an older commit never brings the older API back.
    git("checkout", "-q", first)
    assert not deploy_demo.changed(second)


def test_the_workflow_is_the_one_that_google_lets_in() -> None:
    text = WORKFLOW.read_text()
    setup_script = (INFRASTRUCTURE / "setup-github-deploy.sh").read_text()
    assert f"/.github/workflows/{WORKFLOW.name}@refs/heads/main" in setup_script
    triggers = text.split("\non:\n")[1].split("\npermissions:\n")[0]
    names = re.findall(r"^  (\w+):$", triggers, re.MULTILINE)
    assert names == ["workflow_run", "workflow_dispatch"]
    for name in names:
        assert f"'{name}'" in setup_script

    # A fork's PR also completes CI, so only a push to main counts.
    assert "github.event.workflow_run.event == 'push'" in text
    assert "github.event.workflow_run.conclusion == 'success'" in text
    parts = re.split(r"^  ([\w-]+):\n", text.split("\njobs:\n")[1], flags=re.MULTILINE)
    jobs = dict(zip(parts[1::2], parts[2::2], strict=True))
    # Publishing waits for the owner's approval, which this environment asks for.
    assert "    needs: approve\n" in jobs["promote"]
    assert "    environment:\n      name: demo\n" in jobs["approve"]
    # Whatever changes the demo waits for its turn, and waiting for the owner does not.
    waiting = {name for name, body in jobs.items() if "    concurrency: " in body}
    assert waiting == jobs.keys() - {"approve"}
    assert "&one-at-a-time\n      group: demo\n      queue: max\n" in jobs["stage"]
    # Another company's action runs with these rights, so its code is fixed.
    for used in re.findall(r"uses: google-github-actions/\S+@(\S+)", text):
        assert re.fullmatch(r"[0-9a-f]{40}", used)
