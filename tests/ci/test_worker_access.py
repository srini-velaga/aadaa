"""Check made-up projects, first set up as intended and then with one thing wrong."""

from collections.abc import Callable
from typing import Any

import pytest

from scripts import check_worker_access as access

DOMAIN = "iam.gserviceaccount.com"
ACCESSOR = "roles/secretmanager.secretAccessor"
USES_KEY = "roles/cloudkms.cryptoKeyEncrypterDecrypter"
type Cloud = dict[str, dict[str, Any]]


def member(name: str, project: str = "mine") -> str:
    return f"serviceAccount:{name}@{project}.{DOMAIN}"


def service(name: str, project: str, secrets: set[str], *settings: str) -> Any:
    env: list[dict[str, Any]] = [{"name": s, "value": "x"} for s in settings]
    env += [
        {"name": s.upper(), "valueFrom": {"secretKeyRef": {"name": s, "key": "latest"}}}
        for s in sorted(secrets - {"supabase-ca"})
    ]
    spec = {
        "serviceAccountName": f"{name}@{project}.{DOMAIN}",
        "containers": [{"env": env}],
        "volumes": [{"name": "certs", "secret": {"secretName": "supabase-ca"}}],
    }
    return {"metadata": {"name": name}, "spec": {"template": {"spec": spec}}}


@pytest.fixture
def cloud(monkeypatch: pytest.MonkeyPatch) -> Cloud:
    services = [service(n, "mine", s) for n, s in access.RECEIVES.items()]
    services[0]["metadata"]["annotations"] = {access.INGRESS: "internal"}
    projects: Cloud = {
        "mine": {
            "services": services,
            "secrets": {"supabase-ca", "backup-db-password", *access.READERS},
            "policies": {
                access.RING: set(),
                access.KEY: {
                    (USES_KEY, member(access.API)),
                    (USES_KEY, member(access.WORKER)),
                },
                access.WORKER: {("roles/run.invoker", member(access.INVOKER))},
                "bank-refresh": {("roles/cloudtasks.enqueuer", member(access.WORKER))},
                f"{access.INVOKER}@mine.{DOMAIN}": {
                    ("roles/iam.serviceAccountUser", member(access.WORKER))
                },
                "mine": {
                    ("roles/owner", "user:owner@example.test"),
                    (
                        "roles/editor",
                        "serviceAccount:1@cloudservices.gserviceaccount.com",
                    ),
                    (
                        "roles/run.serviceAgent",
                        f"serviceAccount:service-1@serverless-robot-prod.{DOMAIN}",
                    ),
                },
            }
            | {
                secret: {(ACCESSOR, member(reader)) for reader in readers}
                for secret, readers in access.READERS.items()
            },
            "keys": [],
        },
        "demo": {
            "services": [
                service(access.API, "demo", access.DEMO_SECRETS, "POSTGRES_HOST")
            ],
            # GitHub publishes the demo with this one. See setup-github-deploy.sh.
            "secrets": {*access.DEMO_SECRETS, "demo-admin-password"},
            "apis": {"run.googleapis.com"},
            "accounts": {access.API},
        },
    }

    def gcloud(*args: str) -> Any:
        if args[:2] == ("projects", "describe"):
            return {"projectNumber": "1"}
        found = projects[args[args.index("--project") + 1]]
        if args[:3] == ("run", "services", "list"):
            return found["services"]
        if args[:2] == ("secrets", "list"):
            return [{"name": f"projects/1/secrets/{s}"} for s in found["secrets"]]
        if args[:2] == ("services", "list"):
            return [{"config": {"name": api}} for api in found["apis"]]
        if args[:3] == ("iam", "service-accounts", "list"):
            return [{"email": f"{a}@demo.{DOMAIN}"} for a in found["accounts"]]
        if args[:3] == ("iam", "service-accounts", "keys"):
            account = args[args.index("--iam-account") + 1]
            return [k for k in found["keys"] if k == account]
        target = args[args.index("get-iam-policy") + 1]
        return {
            "bindings": [
                {"role": role, "members": [who]}
                for role, who in found["policies"][target]
            ]
        }

    monkeypatch.setattr(access, "gcloud", gcloud)
    return projects


def check() -> None:
    access.main(["demo", "mine"])


def test_the_intended_setup_passes(cloud: Cloud) -> None:
    check()


def grant(target: str, role: str, who: str) -> Callable[[Cloud], object]:
    return lambda cloud: cloud["mine"]["policies"][target].add((role, who))


def on_worker(**annotations: str) -> Callable[[Cloud], object]:
    return lambda cloud: cloud["mine"]["services"][0]["metadata"].update(
        annotations=annotations
    )


COMPUTE = "serviceAccount:1-compute@developer.gserviceaccount.com"
WRONG: dict[str, Callable[[Cloud], object]] = {
    "from the internet": on_worker(**{access.INGRESS: "all"}),
    "does not check who": on_worker(
        **{access.INGRESS: "internal", access.UNCHECKED: "true"}
    ),
    "role on the worker": grant(access.WORKER, "roles/run.invoker", "allUsers"),
    "plaid-secret can be read": grant("plaid-secret", ACCESSOR, member("backup")),
    "can use the bank token key": grant(access.KEY, USES_KEY, member(access.RECEIVER)),
    "the API and the worker can use": grant(
        access.RING, "roles/cloudkms.admin", "user:friend@example.test"
    ),
    "bank-token-keys is still there": lambda cloud: cloud["mine"]["secrets"].add(
        "bank-token-keys"
    ),
    "role on the queue": grant(
        "bank-refresh", "roles/cloudtasks.enqueuer", member(access.API)
    ),
    "use the invoker": grant(
        f"{access.INVOKER}@mine.{DOMAIN}",
        "roles/iam.serviceAccountUser",
        member(access.RECEIVER),
    ),
    "aadaa-api@mine": grant("mine", "roles/viewer", member(access.API)),
    "compute@developer.gserviceaccount.com has roles/editor": grant(
        "mine", "roles/editor", COMPUTE
    ),
    "has roles/run.invoker": grant("mine", "roles/run.invoker", COMPUTE),
    "has roles/secretmanager": grant("mine", ACCESSOR, "group:friends@example.test"),
    "friend@example.test has roles/editor": grant(
        "mine", "roles/editor", "user:friend@example.test"
    ),
    "ci@elsewhere": grant("mine", "roles/editor", member("ci", "elsewhere")),
    "has roles/run.admin": grant("mine", "roles/run.admin", member("leftover")),
    "allUsers has": grant("mine", "roles/viewer", "allUsers"),
    "service-2@": grant(
        "mine",
        "roles/run.serviceAgent",
        f"serviceAccount:service-2@serverless-robot-prod.{DOMAIN}",
    ),
    "exactly one owner": grant("mine", "roles/owner", "user:friend@example.test"),
    "receives bank-token-keys": lambda cloud: cloud["mine"]["services"].__setitem__(
        1, service(access.RECEIVER, "mine", {"bank-token-keys"})
    ),
    "worker is not deployed": lambda cloud: cloud["mine"]["services"].pop(0),
    "own account": lambda cloud: cloud["mine"]["services"][1]["spec"]["template"][
        "spec"
    ].update(serviceAccountName=COMPUTE),
    "does not know": lambda cloud: cloud["mine"]["services"].append(
        service("other", "mine", set())
    ),
    "plaid-secret is missing": lambda cloud: cloud["mine"]["secrets"].remove(
        "plaid-secret"
    ),
    "key that can be copied": lambda cloud: cloud["mine"]["keys"].append(
        f"{access.INVOKER}@mine.{DOMAIN}"
    ),
    "demo has bank-token-keys": lambda cloud: cloud["demo"]["secrets"].add(
        "bank-token-keys"
    ),
    "demo has aadaa-worker": lambda cloud: cloud["demo"]["services"].append(
        service(access.WORKER, "demo", set())
    ),
    "demo has cloudtasks": lambda cloud: cloud["demo"]["apis"].add(
        "cloudtasks.googleapis.com"
    ),
    "demo has aadaa-invoker": lambda cloud: cloud["demo"]["accounts"].add(
        access.INVOKER
    ),
    "demo receives demo-admin-password": lambda cloud: cloud["demo"].update(
        services=[service(access.API, "demo", {"demo-admin-password"})]
    ),
    "demo has PLAID_ENV": lambda cloud: cloud["demo"].update(
        services=[service(access.API, "demo", set(), "PLAID_ENV")]
    ),
}


@pytest.mark.parametrize("problem", WRONG)
def test_each_opening_is_found(cloud: Cloud, problem: str) -> None:
    WRONG[problem](cloud)
    with pytest.raises(SystemExit) as failed:
        check()
    found = str(failed.value).splitlines()
    assert len(found) == 1 and problem in found[0]
