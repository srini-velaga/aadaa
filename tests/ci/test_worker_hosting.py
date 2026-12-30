"""Run the scripts that host the bank worker with stand-ins for Google's tools."""

import json
from pathlib import Path

import jwt
import pytest
from finance_worker.service import STOP_AFTER
from financial_core.jobs import FINISH_WITHIN, RUN_LIMIT, START_WITHIN
from test_deploy import HOST, INFRASTRUCTURE, run

NUMBER = "123456789"
VALUES = ["worker-pass", "webhook-pass", "plaid-id", "plaid-key"]
KEY = "projects/aadaa-private/locations/us-east5/keyRings/aadaa/cryptoKeys/bank-tokens"
DEPLOY = ("deploy-worker.sh", "aadaa-private", HOST, "syntheticref")
API = {
    "status": {
        "latestReadyRevisionName": "new",
        "traffic": [{"revisionName": "new", "percent": 100}, {"revisionName": "old"}],
    }
}
GCLOUD = f"""case "$*" in
    *aadaa-api*json) printf %s '{json.dumps(API)}' ;;
    *describe*aadaa-worker*json | *describe*aadaa-webhooks*json)
        echo https://aadaa-worker-{NUMBER}.us-east5.run.app
        echo https://aadaa-webhooks-{NUMBER}.us-east5.run.app ;;
    *projectNumber*) echo {NUMBER} ;;
    *print-identity-token*) echo synthetic-identity ;;
    *"scheduler jobs describe"*state*) echo PAUSED ;;
    *"logging read"*) echo 204 ;;
    esac"""
CURL = """case "$*" in
    */ready) printf 200 ;;
    */tasks/sweep) printf 404 ;;
    */webhooks/plaid) printf 401 ;;
    esac"""


def missing(*names: str, otherwise: str = GCLOUD) -> str:
    """Answer that these do not exist yet."""
    patterns = " | ".join(f'*"{name}"*' for name in names)
    return f'case "$*" in {patterns}) exit 1 ;; esac\n{otherwise}'


def lines(log: str, *words: str) -> list[str]:
    return [x for x in log.splitlines() if all(word in x for word in words)]


def flag(line: str, name: str) -> str:
    return line.split(f"{name} ")[1].split(" --")[0]


def pairs(line: str, name: str) -> dict[str, str]:
    return dict(pair.split("=", 1) for pair in flag(line, name).split(","))


def setup(tmp_path: Path, values: list[str], gcloud: str) -> tuple[int, str, str]:
    """Return the exit code, the commands, and what each new secret received."""
    stored = tmp_path / "stored"
    stored.write_text("")
    keep = f'case "$*" in *"--data-file -") cat >> {stored}; echo >> {stored} ;; esac'
    code, log = run(
        tmp_path,
        "setup-worker.sh",
        "aadaa-private",
        gcloud=f"{keep}\n{gcloud}",
        stdin="".join(f"{value}\n" for value in values),
    )
    return code, log, stored.read_text()


def test_setup_stores_each_secret_without_showing_it(tmp_path: Path) -> None:
    nothing = missing(
        "versions describe", "queues describe", "service-accounts describe"
    )
    code, log, stored = setup(tmp_path, VALUES, nothing)
    assert code == 0
    assert stored.split() == VALUES
    for value in VALUES:
        assert value not in log
    assert len(lines(log, "iam service-accounts create")) == 3
    assert lines(log, "tasks queues create")


def test_each_service_reads_only_its_own_secrets(tmp_path: Path) -> None:
    code, log, stored = setup(tmp_path, [], GCLOUD)
    assert code == 0 and not stored
    assert lines(log, "tasks queues update")
    readers: dict[str, set[str]] = {}
    for line in lines(log, "secrets add-iam-policy-binding"):
        account = line.split("serviceAccount:")[1].split("@")[0]
        readers.setdefault(account, set()).add(line.split()[3])
        assert "roles/secretmanager.secretAccessor" in line
    plaid = {"plaid-client-id", "plaid-secret"}
    assert readers == {
        "aadaa-api": plaid,
        "aadaa-worker": plaid | {"worker-db-password", "supabase-ca"},
        "aadaa-webhooks": plaid | {"webhook-db-password", "supabase-ca"},
    }
    # No role covers the whole project.
    assert not lines(log, "projects add-iam-policy-binding")
    [enqueue] = lines(log, "roles/cloudtasks.enqueuer")
    assert "tasks queues add-iam-policy-binding bank-refresh" in enqueue
    assert "serviceAccount:aadaa-worker@" in enqueue
    [name] = lines(log, "roles/iam.serviceAccountUser")
    assert "add-iam-policy-binding aadaa-invoker@" in name
    assert "serviceAccount:aadaa-worker@" in name


def test_only_the_api_and_the_worker_use_the_key(tmp_path: Path) -> None:
    code, log, _ = setup(tmp_path, [], missing("keyrings describe", "keys describe"))
    assert code == 0
    [ring] = lines(log, "kms keyrings create aadaa --location us-east5")
    [key] = lines(log, "kms keys create bank-tokens --keyring aadaa")
    assert "--purpose encryption" in key and log.index(ring) < log.index(key)
    roles = lines(log, "kms keys add-iam-policy-binding bank-tokens")
    assert {line.split("serviceAccount:")[1].split("@")[0] for line in roles} == {
        "aadaa-api",
        "aadaa-worker",
    }
    assert all("roles/cloudkms.cryptoKeyEncrypterDecrypter" in line for line in roles)


def test_repeating_the_setup_keeps_the_key(tmp_path: Path) -> None:
    code, log, _ = setup(tmp_path, [], GCLOUD)
    assert code == 0
    assert not lines(log, "kms", " create ")


def test_the_demo_gets_no_bank_services(tmp_path: Path) -> None:
    demo = missing("describe private-db-password", "describe bank-tokens")
    for script, *args in (("setup-worker.sh", "aadaa-demo"), DEPLOY):
        code, log = run(tmp_path, script, *args, gcloud=demo)
        assert code == 1
        assert "docker" not in log
        assert len(lines(log, "gcloud")) == 1


def deploy(tmp_path: Path, **replies: str) -> tuple[int, str]:
    return run(tmp_path, *DEPLOY, **{"gcloud": GCLOUD, "curl": CURL} | replies)


def test_the_worker_is_private(tmp_path: Path) -> None:
    code, log = deploy(tmp_path)
    assert code == 0
    [line] = lines(log, "run deploy aadaa-worker")
    for option in (
        "--no-allow-unauthenticated",
        "--invoker-iam-check",
        "--ingress internal",
        "--service-account aadaa-worker@aadaa-private.iam.gserviceaccount.com",
        "--max-instances 1 ",
    ):
        assert option in line
    # The numbers that ADR 0018 depends on.
    timeout = int(flag(line, "--timeout"))
    assert timeout == RUN_LIMIT.total_seconds() < FINISH_WITHIN.total_seconds()
    assert STOP_AFTER < RUN_LIMIT
    [invoker] = lines(log, "roles/run.invoker")
    assert "services add-iam-policy-binding aadaa-worker" in invoker
    assert "serviceAccount:aadaa-invoker@" in invoker

    settings = pairs(line, "--set-env-vars")
    assert settings["POSTGRES_USER"] == "finance_worker.syntheticref"
    assert settings["PLAID_ENV"] == "production"
    assert settings["PGSSLMODE"] == "verify-full"
    assert settings["TASKS_WORKER_URL"] == (
        f"https://aadaa-worker-{NUMBER}.us-east5.run.app"
    )
    secrets = pairs(line, "--set-secrets")
    assert settings["BANK_TOKEN_KMS_KEY"] == KEY and "BANK_TOKEN_KEYS" not in secrets
    assert "WEBHOOK_DB_PASSWORD" not in secrets and "POSTGRES_PASSWORD" not in secrets


def test_retries_of_a_task_end_before_the_next_task(tmp_path: Path) -> None:
    _, log, _ = setup(tmp_path, [], GCLOUD)
    [line] = lines(log, "tasks queues update")
    attempts = int(flag(line, "--max-attempts"))
    wait = int(flag(line, "--max-backoff").removesuffix("s"))
    longest = attempts * RUN_LIMIT.total_seconds() + (attempts - 1) * wait
    assert longest < START_WITHIN.total_seconds()


def test_the_receiver_cannot_open_bank_tokens(tmp_path: Path) -> None:
    code, log = deploy(tmp_path)
    assert code == 0
    [line] = lines(log, "run deploy aadaa-webhooks")
    assert "finance_api.receiver:app" in line
    assert "--allow-unauthenticated" in line
    settings = pairs(line, "--set-env-vars")
    assert settings["POSTGRES_USER"] == "finance_webhooks.syntheticref"
    assert "BANK_TOKEN_KMS_KEY" not in settings
    assert pairs(line, "--set-secrets") == {
        "/certs/supabase.crt": "supabase-ca:latest",
        "PLAID_CLIENT_ID": "plaid-client-id:latest",
        "PLAID_SECRET": "plaid-secret:latest",
        "WEBHOOK_DB_PASSWORD": "webhook-db-password:latest",
        "POSTGRES_PASSWORD": "webhook-db-password:latest",
    }


def test_the_first_deployment_starts_turned_off(tmp_path: Path) -> None:
    code, log = deploy(tmp_path, gcloud=missing("scheduler jobs describe bank-sweep"))
    assert code == 0
    [create] = lines(log, "scheduler jobs create http bank-sweep")
    address = f"https://aadaa-worker-{NUMBER}.us-east5.run.app"
    assert flag(create, "--uri") == f"{address}/tasks/sweep"
    assert flag(create, "--schedule") == "*/5 * * * *"
    assert create.endswith(f"--oidc-token-audience {address}")
    assert "--oidc-service-account-email aadaa-invoker@" in create
    [pause] = lines(log, "scheduler jobs pause bank-sweep")
    assert log.index(create) < log.index(pause)


def test_a_schedule_that_stays_on_fails_the_deployment(tmp_path: Path) -> None:
    broken = missing("scheduler jobs describe bank-sweep", "jobs pause")
    code, log = deploy(tmp_path, gcloud=broken)
    assert code == 1
    assert lines(log, "scheduler jobs create http bank-sweep")


def test_a_later_deployment_turns_nothing_on_or_off(tmp_path: Path) -> None:
    code, log = deploy(tmp_path)
    assert code == 0
    for service in ("aadaa-worker", "aadaa-webhooks"):
        assert lines(log, f"update-traffic {service}", "--to-latest")
    for change in ("create http", "pause", "resume", "jobs run", "aadaa-api --region"):
        assert not lines(log, change)


def test_a_forged_update_names_a_key_that_plaid_must_look_up(tmp_path: Path) -> None:
    _, log = deploy(tmp_path)
    [line] = lines(log, "curl", "Plaid-Verification")
    token = line.split("Plaid-Verification: ")[1].split()[0]
    header = jwt.get_unverified_header(token)
    assert header["alg"] == "ES256" and len(header["kid"]) == 36


@pytest.mark.parametrize(
    "path, answer",
    [
        ("/ready", 503),
        ("/webhooks/plaid", 204),
        ("/webhooks/plaid", 503),
        # Reached, so Google let the call through.
        ("/tasks/sweep", 204),
        ("/tasks/sweep", 503),
        ("/tasks/sweep", 000),
    ],
)
def test_a_wrong_answer_fails_the_deployment(
    tmp_path: Path, path: str, answer: int
) -> None:
    wrong = f'case "$*" in *{path}) printf {answer:03}; exit ;; esac\n{CURL}'
    code, _ = deploy(tmp_path, curl=wrong)
    assert code == 1


def test_the_worker_refuses_the_owner_from_outside_too(tmp_path: Path) -> None:
    open_to_owner = (
        f'case "$*" in *synthetic-identity*) printf 204; exit ;; esac\n{CURL}'
    )
    code, log = deploy(tmp_path, curl=open_to_owner)
    assert code == 1
    assert len(lines(log, "curl", "/tasks/sweep")) == 2


ON = GCLOUD.replace("echo PAUSED", "echo ENABLED")


def switch(
    tmp_path: Path,
    to: str,
    gcloud: str | None = None,
    sleep: str = "true",
    shell: str = "sh",
) -> tuple[int, str]:
    """Without another answer from Google, start from the opposite state."""
    gcloud = gcloud or (GCLOUD if to == "on" else ON)
    replies = {"gcloud": gcloud, "sleep": sleep}
    args = ("bank-updates.sh", to, "aadaa-private")
    return run(tmp_path, *args, shell=shell, **replies)


def remembering(tmp_path: Path) -> str:
    """Google as it is: the schedule's state follows the last command."""
    state = tmp_path / "state"
    state.write_text("PAUSED")
    return f"""case "$*" in
        *"jobs resume"*) echo ENABLED > {state} ;;
        *"jobs pause"*) echo PAUSED > {state} ;;
        *"scheduler jobs describe"*) cat {state}; exit ;;
        esac\n{GCLOUD}"""


def assert_off(log: str) -> None:
    assert lines(log, "scheduler jobs pause bank-sweep")
    assert lines(log, "tasks queues pause bank-refresh")
    [api] = lines(log, "run services update aadaa-api")
    assert "PLAID_ENV" in flag(api, "--remove-env-vars")
    assert "BANK_TOKEN_KMS_KEY" in flag(api, "--remove-env-vars")
    assert "BANK_TOKEN_KEYS" in flag(api, "--remove-secrets")


def test_off_stops_updates_and_new_links(tmp_path: Path) -> None:
    code, log = switch(tmp_path, "off")
    assert code == 0
    assert_off(log)
    assert not lines(log, "delete")


@pytest.mark.parametrize("part", ["scheduler", "tasks", "run services update"])
def test_off_does_the_rest_when_one_part_fails(tmp_path: Path, part: str) -> None:
    broken = f'case "$*" in *"{part}"*) exit 1 ;; esac\n{ON}'
    code, log = switch(tmp_path, "off", broken)
    assert code == 1
    assert_off(log)


@pytest.mark.parametrize("to", ["on", "off"])
def test_an_api_that_was_rolled_back_is_noticed(tmp_path: Path, to: str) -> None:
    held = GCLOUD.replace('"old"}', '"old", "percent": 100}').replace(
        '"new", "percent": 100', '"new", "percent": 0'
    )
    assert held != GCLOUD
    code, _ = switch(tmp_path, to, held)
    assert code == 1


def test_on_starts_the_worker_before_it_offers_links(tmp_path: Path) -> None:
    code, log = switch(tmp_path, "on")
    assert code == 0
    [ran] = lines(log, "scheduler jobs run bank-sweep")
    [api] = lines(log, "run services update aadaa-api")
    assert lines(log, "scheduler jobs resume") and lines(log, "tasks queues resume")
    assert log.index(ran) < log.index(api)
    assert pairs(api, "--update-env-vars") == {
        "PLAID_ENV": "production",
        "PLAID_WEBHOOK_URL": (
            f"https://aadaa-webhooks-{NUMBER}.us-east5.run.app/webhooks/plaid"
        ),
        "BANK_TOKEN_KMS_KEY": KEY,
    }
    assert set(pairs(api, "--update-secrets")) == {
        "PLAID_CLIENT_ID",
        "PLAID_SECRET",
    }


# Cloud Shell's sh is bash, which returns from a trap in its own way.
@pytest.mark.parametrize("shell", ["sh", "bash"])
@pytest.mark.parametrize("answer", ["403", "503", ""])
def test_a_worker_that_does_not_answer_is_turned_off_again(
    tmp_path: Path, answer: str, shell: str
) -> None:
    broken = remembering(tmp_path).replace("echo 204", f"echo {answer}")
    code, log = switch(tmp_path, "on", broken, shell=shell)
    assert code == 1
    assert_off(log)
    errors = (tmp_path / "errors").read_text()
    assert "Turning everything off again" in errors
    assert "NOT everything is off" not in errors


def test_an_answer_that_reaches_the_log_late_counts(tmp_path: Path) -> None:
    # Four minutes, in steps of five seconds.
    late = f'[ "$(grep -c ^sleep {tmp_path / "log"})" -lt 48 ] || echo 204'
    google = GCLOUD.replace("echo 204", late)
    assert google != GCLOUD
    code, log = switch(tmp_path, "on", google)
    assert code == 0
    assert set(lines(log, "sleep")) == {"sleep 5"}
    assert not lines(log, "pause")


@pytest.mark.parametrize(
    "part", ["queues resume", "jobs resume", "jobs run", "--update-env-vars"]
)
def test_on_that_fails_halfway_leaves_everything_off(tmp_path: Path, part: str) -> None:
    # As if it was on before, so that every part has something to turn off.
    broken = f'case "$*" in *"{part}"*) exit 1 ;; esac\n{remembering(tmp_path)}'
    (tmp_path / "state").write_text("PAUSED" if part == "jobs resume" else "ENABLED")
    code, log = switch(tmp_path, "on", broken)
    assert code == 1
    after = log[log.index(part) :].partition("\n")[2]
    if part == "jobs resume":
        assert lines(after, "tasks queues pause")
    else:
        assert_off(after)


@pytest.mark.parametrize("signal", ["HUP", "INT", "TERM"])
def test_interrupting_on_leaves_everything_off(tmp_path: Path, signal: str) -> None:
    # The second signal arrives while it turns everything off again.
    again = f'case "$*" in *"jobs pause"*) kill -{signal} $PPID ;; esac'
    google = f"{again}\n{remembering(tmp_path)}"
    code, log = switch(tmp_path, "on", google, sleep=f"kill -{signal} $PPID")
    assert code == 1
    assert_off(log)


@pytest.mark.parametrize("to, google", [("on", ON), ("off", GCLOUD)])
def test_repeating_the_switch_works(tmp_path: Path, to: str, google: str) -> None:
    refuses = 'case "$*" in *"jobs pause"* | *"jobs resume"*) exit 1 ;; esac'
    code, log = switch(tmp_path, to, f"{refuses}\n{google}")
    assert code == 0
    assert lines(log, "run services update aadaa-api")


def test_one_failed_look_at_the_log_is_repeated(tmp_path: Path) -> None:
    seen = tmp_path / "seen"
    fail = f"[ -e {seen} ] || {{ touch {seen}; exit 1; }}"
    once = f'case "$*" in *"logging read"*) {fail} ;; esac\n{GCLOUD}'
    code, log = switch(tmp_path, "on", once)
    assert code == 0
    assert len(lines(log, "logging read")) == 2
    assert not lines(log, "pause")


@pytest.mark.parametrize("args", [(), ("on",), ("stop", "aadaa-private")])
def test_a_wrong_command_does_nothing(tmp_path: Path, args: tuple[str, ...]) -> None:
    code, log = run(tmp_path, "bank-updates.sh", *args)
    assert code == 2 and not log


def test_hosting_scripts_agree_on_the_names() -> None:
    """One region and one name for the queue and for the schedule."""
    for name in ("bank-refresh", "bank-sweep"):
        found = [
            path.name
            for path in INFRASTRUCTURE.glob("*.sh")
            if name in path.read_text() and "us-east4" in path.read_text()
        ]
        assert len(found) >= 2, name
