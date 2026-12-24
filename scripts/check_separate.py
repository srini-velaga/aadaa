"""Check that the demo and the private environment share nothing.

Run in Cloud Shell, which can read both Google projects. It changes nothing and shows
no password. It uses only the standard library, because Cloud Shell has its own Python.
"""

import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from typing import Any

SERVICE = "aadaa-api"
# The same for every Supabase project in a region, so equal values share nothing.
COMMON = {
    "POSTGRES_HOST",
    "POSTGRES_PORT",
    "POSTGRES_DB",
    "PGSSLMODE",
    "PGSSLROOTCERT",
}
COMMON_SECRET = "supabase-ca"


def gcloud(*args: str) -> str:
    return subprocess.run(
        ["gcloud", *args], check=True, stdout=subprocess.PIPE, text=True
    ).stdout


def described(*args: str) -> Any:
    return json.loads(gcloud(*args, "--format", "json"))


def status(url: str) -> int:
    """Ask with a made-up session, which no environment may accept."""
    headers = {"Authorization": "Bearer invalid"}
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return int(response.status)
    except urllib.error.HTTPError as error:
        return error.code


class Environment:
    def __init__(self, project: str, region: str, site: str) -> None:
        self.project, self.site = project, site.rstrip("/")
        where = ("--project", project, "--region", region)
        service = described("run", "services", "describe", SERVICE, *where)
        spec = service["spec"]["template"]["spec"]
        self.url = service["status"]["url"]
        self.runs_as = spec["serviceAccountName"]
        env = spec["containers"][0]["env"]
        self.settings = {e["name"]: e["value"] for e in env if "value" in e}
        self.names = {e["name"] for e in env}
        # The login is ROLE.PROJECT_REF, as Supabase's pooler expects.
        self.supabase = self.settings["POSTGRES_USER"].partition(".")[2]
        listed = described("secrets", "list", "--project", project)
        secrets = [item["name"].rsplit("/", 1)[-1] for item in listed]
        self.passwords = {
            gcloud(
                "secrets", "versions", "access", "latest",
                "--secret", name, "--project", project,
            )
            for name in secrets
            if name != COMMON_SECRET
        }  # fmt: skip
        policies = [described("projects", "get-iam-policy", project)]
        policies += [
            described("secrets", "get-iam-policy", name, "--project", project)
            for name in secrets
        ]
        self.members = {
            member
            for policy in policies
            for binding in policy.get("bindings", [])
            for member in binding["members"]
        }
        self.number = str(described("projects", "describe", project)["projectNumber"])

    def admits(self, other: "Environment") -> bool:
        """Whether an account that belongs to the other project has a role here."""
        project = rf"(?<![\w-]){re.escape(other.project)}(?![\w-])"
        # Google writes the number as 123-compute@ and service-123@ too.
        name = rf"{project}|(?<!\d){other.number}(?!\d)"
        accounts = [m for m in self.members if not m.startswith("user:")]
        return any(re.search(name, member) for member in accounts)


def shared(demo: Environment, private: Environment) -> list[str]:
    """Name what the two have in common, without any value."""
    problems = []
    if demo.project == private.project or demo.runs_as == private.runs_as:
        problems.append("They use one Google project or service account")
    if demo.supabase == private.supabase:
        problems.append("They use one Supabase project")
    issuer = f"https://{private.supabase}.supabase.co/auth/v1"
    if private.settings.get("SUPABASE_ISSUER") != issuer:
        problems.append("The private sign-in server is not its own Supabase project")
    values = {v for name, v in demo.settings.items() if name not in COMMON}
    for name, value in private.settings.items():
        if name not in COMMON and value in values:
            problems.append(f"Both have the same {name}")
    if demo.passwords & private.passwords:
        problems.append("A password or key is in both projects")
    if demo.admits(private) or private.admits(demo):
        problems.append("An account of one project has a role in the other")
    for name in sorted(demo.names):
        if name.startswith(("PRIVATE_DB_", "SUPABASE_")):
            problems.append(f"The demo has {name}")
    if "DEMO_DB_PASSWORD" in private.names:
        problems.append("The private environment has DEMO_DB_PASSWORD")
    expected = {
        f"{demo.site}/sign-in": 404,
        f"{demo.site}/api/private/v1/accounts": 404,
        f"{demo.url}/v1/accounts": 503,
        f"{demo.url}/v1/demo/checking": 200,
        f"{private.site}/sign-in": 200,
        f"{private.site}/api/private/v1/accounts": 401,
        f"{private.url}/v1/accounts": 401,
        f"{private.url}/v1/demo/checking": 503,
    }
    for url, wanted in expected.items():
        if (found := status(url)) != wanted:
            problems.append(f"{url} answered {found} instead of {wanted}")
    return problems


def main(args: list[str]) -> None:
    if len(args) != 4:
        sys.exit("usage: check_separate.py DEMO_PROJECT DEMO_SITE PRIVATE_PROJECT SITE")
    region = os.getenv("REGION", "us-east5")
    demo = Environment(args[0], region, args[1])
    private = Environment(args[2], region, args[3])
    if problems := shared(demo, private):
        sys.exit("\n".join(problems))
    print("The demo and the private environment share nothing that this can see.")


if __name__ == "__main__":
    main(sys.argv[1:])
