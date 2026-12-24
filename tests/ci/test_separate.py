"""Compare two made-up environments, first separate and then with one thing shared."""

import json
from collections.abc import Callable
from copy import deepcopy
from typing import Any

import pytest

from scripts import check_separate

Cloud = dict[str, dict[str, Any]]
SITES = ["https://demo.example", "https://private.example"]


def project(name: str, number: str, login: str, **settings: str) -> dict[str, Any]:
    account = f"{name}-api@{name}.iam.gserviceaccount.com"
    settings |= {"POSTGRES_HOST": "pooler.example", "POSTGRES_USER": f"{login}.{name}"}
    password = f"{login.split('_')[1].upper()}_DB_PASSWORD"
    return {
        "number": number,
        "account": account,
        "settings": settings,
        "refs": [password],
        "secrets": {"supabase-ca": "public", "login": f"synthetic-{name}"},
        "members": ["user:owner@example.test", f"serviceAccount:{account}"],
    }


@pytest.fixture
def cloud(monkeypatch: pytest.MonkeyPatch) -> Cloud:
    projects = {
        "demo": project("demo", "111", "finance_demo_reader"),
        "mine": project(
            "mine",
            "222",
            "finance_private",
            SUPABASE_ISSUER="https://mine.supabase.co/auth/v1",
        ),
    }

    def gcloud(*args: str) -> str:
        name = args[args.index("--project") + 1] if "--project" in args else args[2]
        found = projects[name]
        if args[:2] == ("secrets", "versions"):
            return str(found["secrets"][args[args.index("--secret") + 1]])
        env = [{"name": k, "value": v} for k, v in found["settings"].items()]
        env += [{"name": ref, "valueFrom": {}} for ref in found["refs"]]
        spec = {"serviceAccountName": found["account"], "containers": [{"env": env}]}
        return json.dumps(
            {
                ("run", "services"): {
                    "spec": {"template": {"spec": spec}},
                    "status": {"url": f"https://api.{name}"},
                },
                ("secrets", "list"): [
                    {"name": f"projects/{found['number']}/secrets/{secret}"}
                    for secret in found["secrets"]
                ],
                ("secrets", "get-iam-policy"): {"etag": "x"},
                ("projects", "get-iam-policy"): {
                    "bindings": [{"role": "roles/x", "members": found["members"]}]
                },
                ("projects", "describe"): {"projectNumber": found["number"]},
            }[args[0], "services" if args[0] == "run" else args[1]]
        )

    answers = {
        "https://demo.example": (404, 404),
        "https://private.example": (200, 401),
        "https://api.demo": (503, 200),
        "https://api.mine": (401, 503),
    }

    def status(url: str) -> int:
        host = "/".join(url.split("/")[:3])
        return answers[host][
            url.endswith(("/demo/checking", "/api/private/v1/accounts"))
        ]

    monkeypatch.setattr(check_separate, "gcloud", gcloud)
    monkeypatch.setattr(check_separate, "status", status)
    return projects


def compare() -> None:
    check_separate.main(["demo", SITES[0], "mine", SITES[1]])


def test_separate_environments_pass(
    cloud: Cloud, capsys: pytest.CaptureFixture[str]
) -> None:
    compare()
    assert "synthetic-" not in capsys.readouterr().out


SHARED: dict[str, Callable[[dict[str, Any], dict[str, Any]], object]] = {
    "one Supabase project": lambda demo, mine: mine["settings"].update(
        POSTGRES_USER="finance_private.demo",
        SUPABASE_ISSUER="https://demo.supabase.co/auth/v1",
    ),
    "sign-in server is not": lambda demo, mine: mine["settings"].update(
        SUPABASE_ISSUER="https://demo.supabase.co/auth/v1"
    ),
    "same EXTRA": lambda demo, mine: [
        side["settings"].update(EXTRA="value") for side in (demo, mine)
    ],
    "password or key": lambda demo, mine: mine["secrets"].update(
        copied=demo["secrets"]["login"]
    ),
    "one Google project": lambda demo, mine: mine.update(account=demo["account"]),
    "role in the other": lambda demo, mine: demo["members"].append(
        f"serviceAccount:{mine['account']}"
    ),
    "demo has SUPABASE_ISSUER": lambda demo, mine: demo["settings"].update(
        SUPABASE_ISSUER="https://other.example"
    ),
    "has DEMO_DB_PASSWORD": lambda demo, mine: mine["refs"].append("DEMO_DB_PASSWORD"),
}


@pytest.mark.parametrize("problem", SHARED)
def test_anything_shared_fails(cloud: Cloud, problem: str) -> None:
    SHARED[problem](cloud["demo"], cloud["mine"])
    before = deepcopy(cloud)
    with pytest.raises(SystemExit) as failed:
        compare()
    assert problem in str(failed.value)
    assert "synthetic-" not in str(failed.value)
    assert cloud == before


def test_a_demo_with_sign_in_fails(
    cloud: Cloud, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(check_separate, "status", lambda url: 200)
    with pytest.raises(SystemExit, match="demo.example/sign-in answered 200"):
        compare()


@pytest.mark.parametrize(
    "member",
    [
        "serviceAccount:222-compute@developer.gserviceaccount.com",
        "serviceAccount:service-222@serverless-robot-prod.iam.gserviceaccount.com",
        "serviceAccount:222@cloudservices.gserviceaccount.com",
        "serviceAccount:mine@appspot.gserviceaccount.com",
        "projectOwner:mine",
    ],
)
def test_every_kind_of_project_account_is_noticed(cloud: Cloud, member: str) -> None:
    cloud["demo"]["members"].append(member)
    with pytest.raises(SystemExit, match="role in the other"):
        compare()


def test_a_similar_name_is_not_the_other_project(cloud: Cloud) -> None:
    cloud["demo"]["members"].append("serviceAccount:x@mine-too.iam.gserviceaccount.com")
    cloud["demo"]["members"].append("serviceAccount:12223-compute@developer.example")
    compare()
