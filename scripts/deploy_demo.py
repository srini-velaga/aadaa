"""Publish the API to the demo. .github/workflows/deploy-demo.yml runs each step.

stage     Try the new version on a copy of the database, then upload it to an address
          of its own. Visitors keep the version they have.
promote   Bring the demo's database up to date, check the new version on it, and send
          the visitors there.
go-back   Send the visitors to the version before. The database stays as it is.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from scripts.check_demo import check_demo
from scripts.rehearse_demo import migrate, python, rehearse

PROJECT = "aadaa-demo"
WHERE = ("--project", PROJECT, "--region", "us-east5")
IMAGE = f"us-east5-docker.pkg.dev/{PROJECT}/aadaa/api"
# What the image is made of. The API client is only for the website.
SOURCES = (
    "services/api",
    "packages",
    "database",
    "pyproject.toml",
    "uv.lock",
    "infrastructure/python.Dockerfile",
    ":!packages/api-client",
)


def run(*args: str) -> str:
    done = subprocess.run(args, check=True, stdout=subprocess.PIPE, text=True)
    return done.stdout.strip()


def head() -> str:
    return run("git", "rev-parse", "--short=12", "HEAD")


class Service:
    """What Cloud Run has now."""

    def __init__(self) -> None:
        shown = run(
            *("gcloud", "run", "services", "describe", "aadaa-api", *WHERE),
            *("--format", "json"),
        )
        self.data: dict[str, Any] = json.loads(shown)
        self.url: str = self.data["status"]["url"]
        self.traffic: list[dict[str, Any]] = self.data["status"]["traffic"]
        self.container = self.data["spec"]["template"]["spec"]["containers"][0]
        # The newest version, which is not always the one that visitors get.
        self.newest: str = self.container["image"].rpartition(":")[2]

    @property
    def live(self) -> str:
        (name,) = [x["revisionName"] for x in self.traffic if x.get("percent") == 100]
        return str(name)

    def tagged(self, tag: str) -> dict[str, Any]:
        found = [x for x in self.traffic if x.get("tag") == tag]
        return found[0] if found else {}

    def commit(self, revision: str) -> str | None:
        """Read it from the name that stage gives. One published by hand has none."""
        if found := re.search(r"-c([0-9a-f]{12})-", revision):
            return found[1]
        if revision == self.data["status"]["latestCreatedRevisionName"]:
            return self.newest
        return None

    def live_image(self) -> str:
        """Build it again, because old images are deleted, or download it."""
        if commit := self.commit(self.live):
            return build(commit)
        # Google names the image of an older version by its content, not its commit.
        image = run(
            *("gcloud", "run", "revisions", "describe", self.live, *WHERE),
            *("--format", "value(spec.containers[0].image)"),
        )
        run("docker", "pull", image)
        return image

    def setting(self, name: str) -> str:
        (value,) = [x["value"] for x in self.container["env"] if x["name"] == name]
        return str(value)


def update_traffic(*change: str) -> None:
    run("gcloud", "run", "services", "update-traffic", "aadaa-api", *WHERE, *change)


def send_visitors(revision: str) -> None:
    update_traffic("--to-revisions", f"{revision}=100")
    now = Service()
    if now.live != revision:
        raise SystemExit(f"Visitors get {now.live} instead of {revision}.")


def changed(newest: str | None) -> bool:
    """Whether this commit has another API than the newest version, and is not older."""
    if newest is None:
        return True
    older = subprocess.run(["git", "merge-base", "--is-ancestor", "HEAD", newest])
    if older.returncode == 0:
        return False
    same = subprocess.run(["git", "diff", "--quiet", newest, "HEAD", "--", *SOURCES])
    return same.returncode != 0


def build(commit: str) -> str:
    """Build from the commit alone, never from other files that lie beside it."""
    image = f"{IMAGE}:{commit}"
    with tempfile.TemporaryDirectory() as folder:
        archive = Path(folder) / "source.tar"
        run("git", "archive", "--output", str(archive), commit)
        with archive.open("rb") as source:
            subprocess.run(
                [
                    *("docker", "build", "--platform", "linux/amd64"),
                    *("-f", "infrastructure/python.Dockerfile"),
                    *("--build-arg", "SERVICE=api", "--build-arg", "PORT=8080"),
                    *("-t", image, "-"),
                ],
                stdin=source,
                check=True,
            )
    return image


def stage(attempt: str, always: bool) -> bool:
    service, commit = Service(), head()
    # One that never started does not count, so trying again publishes it.
    ready = service.data["status"]["latestReadyRevisionName"]
    if not always and not changed(service.commit(ready)):
        print("The API is the same as in the newest version. Nothing to publish.")
        return False
    # The new one comes last. It is tried once if it is live already.
    images = list(dict.fromkeys((service.live_image(), build(commit))))
    rehearse(images)
    run("docker", "push", images[-1])
    # Every setting of the service stays as it is.
    run(
        *("gcloud", "run", "deploy", "aadaa-api", *WHERE, "--image", images[-1]),
        *("--no-traffic", "--tag", "candidate"),
        *("--revision-suffix", f"c{commit}-r{attempt}"),
    )
    print(f"{commit} waits at {Service().tagged('candidate')['url']}")
    return True


def update_database(service: Service) -> None:
    def secret(name: str) -> str:
        return run(
            *("gcloud", "secrets", "versions", "access", "latest"),
            *("--secret", name, "--project", PROJECT),
        )

    password = secret("demo-admin-password")
    # GitHub then hides it, should anything ever print it.
    print(f"::add-mask::{password}", flush=True)
    with tempfile.TemporaryDirectory() as folder:
        certificate = Path(folder) / "ca.crt"
        certificate.write_text(secret("supabase-ca"))
        reader = service.setting("POSTGRES_USER")
        os.environ |= {
            "POSTGRES_HOST": service.setting("POSTGRES_HOST"),
            "POSTGRES_PORT": "5432",
            "POSTGRES_DB": "postgres",
            "POSTGRES_USER": f"postgres.{reader.partition('.')[2]}",
            "POSTGRES_PASSWORD": password,
            "PGSSLMODE": "verify-full",
            "PGSSLROOTCERT": str(certificate),
        }
        migrate("head")
        python("database.update_samples")


def promote() -> None:
    service = Service()
    candidate = service.tagged("candidate")
    revision = candidate.get("revisionName")
    if not revision or {service.commit(revision), service.newest} != {head()}:
        raise SystemExit("A newer version waits. Approve that one instead.")
    before = service.live
    update_database(service)
    check_demo(candidate["url"])
    now = Service()
    if now.live != before or now.tagged("candidate") != candidate:
        raise SystemExit("Something else changed the demo. Nothing was published.")
    try:
        send_visitors(revision)
        check_demo(service.url)
    except BaseException:
        print("The new version failed. Going back.", file=sys.stderr, flush=True)
        send_visitors(before)
        raise
    if before != revision:
        update_traffic("--update-tags", f"previous={before}")
    print(f"DEMO UPDATED to {head()}. Before: {before}")


def go_back() -> None:
    service = Service()
    before = service.tagged("previous").get("revisionName")
    if not before or before == service.live:
        raise SystemExit("There is no version to go back to.")
    send_visitors(before)
    check_demo(service.url)
    print(f"DEMO WENT BACK to {before}. Before: {service.live}")


if __name__ == "__main__":
    match sys.argv[1:]:
        case ["stage", attempt, always]:
            ready = stage(attempt, always == "true")
            with open(os.environ["GITHUB_OUTPUT"], "a") as output:
                output.write(f"ready={str(ready).lower()}\n")
        case ["promote"]:
            promote()
        case ["go-back"]:
            go_back()
        case _:
            raise SystemExit(__doc__)
