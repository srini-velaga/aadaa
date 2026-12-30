"""Check who can reach the bank services, and that the demo has none of them.

Run in Cloud Shell, which can read both Google projects. It changes nothing and reads no
secret. It uses only the standard library, because Cloud Shell has its own Python.
"""

import json
import os
import re
import subprocess
import sys
from typing import Any

TASKS_REGION = "us-east4"
WORKER, RECEIVER, API = "aadaa-worker", "aadaa-webhooks", "aadaa-api"
INVOKER = "aadaa-invoker"
PLAID = {"plaid-client-id", "plaid-secret"}
# The accounts that may read each secret.
READERS = {
    "plaid-client-id": {API, WORKER, RECEIVER},
    "plaid-secret": {API, WORKER, RECEIVER},
    "worker-db-password": {WORKER},
    "webhook-db-password": {RECEIVER},
    "private-db-password": {API},
}
# The secrets that each service may receive. The API has the bank's while links are on.
RECEIVES = {
    WORKER: PLAID | {"worker-db-password", "supabase-ca"},
    RECEIVER: PLAID | {"webhook-db-password", "supabase-ca"},
    API: PLAID | {"private-db-password", "supabase-ca"},
}
# The key that seals bank tokens, and the one that it replaced.
RING, KEY, OLD_KEY = "aadaa", "bank-tokens", "bank-token-keys"
DEMO_SECRETS = {"demo-db-password", "supabase-ca"}
# Only GitHub needs this one, to publish the demo (ADR 0054). No service may receive it.
DEMO_ADMIN = "demo-admin-password"
BANK_APIS = {"cloudtasks.googleapis.com", "cloudscheduler.googleapis.com"}
INGRESS = "run.googleapis.com/ingress"
UNCHECKED = "run.googleapis.com/invoker-iam-disabled"

Bindings = set[tuple[str, str]]


def gcloud(*args: str) -> Any:
    command = ["gcloud", *args, "--format", "json"]
    done = subprocess.run(command, check=True, stdout=subprocess.PIPE, text=True)
    return json.loads(done.stdout)


def bindings(policy: Any) -> Bindings:
    """Each role with each member that has it."""
    return {
        (binding["role"], member)
        for binding in policy.get("bindings", [])
        for member in binding["members"]
    }


class Project:
    def __init__(self, name: str, region: str) -> None:
        self.name, self.where = name, ("--project", name)
        listed = gcloud("run", "services", "list", *self.where)
        self.services = {s["metadata"]["name"]: s for s in listed}
        secrets = gcloud("secrets", "list", *self.where)
        self.secrets = {s["name"].rsplit("/", 1)[-1] for s in secrets}
        self.region = region
        self.number = gcloud("projects", "describe", name)["projectNumber"]

    def account(self, name: str) -> str:
        return f"serviceAccount:{name}@{self.name}.iam.gserviceaccount.com"

    def expects(self, role: str, member: str) -> bool:
        """Whether a role on the whole project is the owner's or of Google's agents.

        Google acts through agents with the project's number. Nobody can sign in as one.
        """
        if role == "roles/owner":
            return member.startswith("user:")
        if role == "roles/editor":
            agent = f"{self.number}@cloudservices.gserviceaccount.com"
            return member == f"serviceAccount:{agent}"
        agent = rf"service-{self.number}@[a-z0-9-]+\.iam\.gserviceaccount\.com"
        named = re.fullmatch(f"serviceAccount:{agent}", member)
        return named is not None and role.lower().endswith("serviceagent")

    def policy(self, *args: str) -> Bindings:
        return bindings(gcloud(*args, *self.where))


def received(service: Any) -> set[str]:
    """Name every secret that a service gets, as a setting or as a file."""
    spec = service["spec"]["template"]["spec"]
    settings = [e for c in spec["containers"] for e in c.get("env", [])]
    found = {
        e["valueFrom"]["secretKeyRef"]["name"] for e in settings if "valueFrom" in e
    }
    volumes = spec.get("volumes", [])
    return found | {v["secret"]["secretName"] for v in volumes if "secret" in v}


def check_private(project: Project) -> list[str]:
    problems = [
        f"{name} is not deployed" for name in RECEIVES if name not in project.services
    ]
    if problems:
        return problems

    worker = project.services[WORKER]["metadata"].get("annotations", {})
    if worker.get(INGRESS) != "internal":
        problems.append("The worker takes calls from the internet")
    if worker.get(UNCHECKED, "false") != "false":
        problems.append("Google does not check who calls the worker")
    region = ("--region", project.region)
    callers = project.policy("run", "services", "get-iam-policy", WORKER, *region)
    if callers != {("roles/run.invoker", project.account(INVOKER))}:
        problems.append(
            "Someone else than the invoker account has a role on the worker"
        )

    for name, service in project.services.items():
        runs_as = service["spec"]["template"]["spec"].get("serviceAccountName", "")
        if runs_as != project.account(name).partition(":")[2]:
            problems.append(f"{name} does not run as its own account")
        if name not in RECEIVES:
            problems.append(f"{name} is a service that this check does not know")
        elif extra := received(service) - RECEIVES[name]:
            problems.append(f"{name} receives {', '.join(sorted(extra))}")

    for secret, readers in READERS.items():
        if secret not in project.secrets:
            problems.append(f"{secret} is missing")
            continue
        found = project.policy("secrets", "get-iam-policy", secret)
        role = "roles/secretmanager.secretAccessor"
        if found != {(role, project.account(reader)) for reader in readers}:
            problems.append(f"{secret} can be read by others than {sorted(readers)}")

    if OLD_KEY in project.secrets:
        problems.append(f"{OLD_KEY} is still there, though nothing needs it")
    place = ("--location", project.region)
    role = "roles/cloudkms.cryptoKeyEncrypterDecrypter"
    users = {(role, project.account(name)) for name in (API, WORKER)}
    ring = ("kms", "keyrings", "get-iam-policy", RING, *place)
    key = ("kms", "keys", "get-iam-policy", KEY, "--keyring", RING, *place)
    if project.policy(*ring) or project.policy(*key) != users:
        problems.append("Others than the API and the worker can use the bank token key")

    queue = ("tasks", "queues", "get-iam-policy", "bank-refresh")
    if project.policy(*queue, "--location", TASKS_REGION) != {
        ("roles/cloudtasks.enqueuer", project.account(WORKER))
    }:
        problems.append("Others than the worker have a role on the queue")
    email = project.account(INVOKER).partition(":")[2]
    if project.policy("iam", "service-accounts", "get-iam-policy", email) != {
        ("roles/iam.serviceAccountUser", project.account(WORKER))
    }:
        problems.append("Others than the worker can use the invoker account")

    # A role on the whole project goes around everything above.
    granted = project.policy("projects", "get-iam-policy", project.name)
    for role, member in sorted(granted):
        if not project.expects(role, member):
            problems.append(f"{member} has {role} on the whole project")
    if len([role for role, _ in granted if role == "roles/owner"]) != 1:
        problems.append("The project does not have exactly one owner")
    for name in (*RECEIVES, INVOKER):
        email = project.account(name).partition(":")[2]
        keys = ("iam", "service-accounts", "keys", "list", "--iam-account", email)
        if gcloud(*keys, "--managed-by", "user", *project.where):
            problems.append(f"{name} has a key that can be copied")
    return problems


def check_demo(project: Project) -> list[str]:
    services = set(project.services) - {API}
    secrets = project.secrets - DEMO_SECRETS - {DEMO_ADMIN}
    # Without these APIs there can be no queue and no schedule.
    enabled = gcloud("services", "list", "--enabled", *project.where)
    apis = {api["config"]["name"] for api in enabled} & BANK_APIS
    listed = gcloud("iam", "service-accounts", "list", *project.where)
    accounts = {a["email"].partition("@")[0] for a in listed}
    accounts &= {WORKER, RECEIVER, INVOKER}
    extra = services | secrets | apis | accounts
    problems = [f"The demo has {name}" for name in sorted(extra)]
    for service in project.services.values():
        if DEMO_ADMIN in received(service):
            problems.append(f"A service of the demo receives {DEMO_ADMIN}")
        settings = service["spec"]["template"]["spec"]["containers"][0].get("env", [])
        for name in sorted(e["name"] for e in settings):
            if name.startswith(("PLAID_", "BANK_", "TASKS_", "WORKER_", "WEBHOOK_")):
                problems.append(f"The demo has {name}")
    return problems


def main(args: list[str]) -> None:
    if len(args) != 2:
        sys.exit("usage: check_worker_access.py DEMO_PROJECT PRIVATE_PROJECT")
    region = os.getenv("REGION", "us-east5")
    demo, private = (Project(name, region) for name in args)
    if problems := check_private(private) + check_demo(demo):
        sys.exit("\n".join(problems))
    print(
        "Only the expected accounts can reach the bank services, and the demo has none."
    )


if __name__ == "__main__":
    main(sys.argv[1:])
