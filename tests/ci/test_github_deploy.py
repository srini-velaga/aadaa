"""Run the setup of the demo's automatic deployment with stand-ins for the tools."""

import json
from pathlib import Path

from test_deploy import HOST, run
from test_worker_hosting import flag, lines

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
