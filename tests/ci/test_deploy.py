"""Run the deployment scripts with stand-ins for the tools that reach the cloud."""

import json
import os
import shutil
import subprocess
import tarfile
from collections.abc import Callable
from pathlib import Path
from uuid import UUID

import pytest
from finance_api.auth import verify

INFRASTRUCTURE = Path(__file__).resolve().parents[2] / "infrastructure"
HOST = "aws-0-us-east-1.pooler.supabase.com"
KEY = "sb_publishable_synthetic"

# What each tool answers when a deployment goes well. A test can replace one.
REPLIES = {
    "git": """case "$1" in
        status) ;;
        archive) tar -c -T /dev/null ;;
        *) echo abc123 ;;
        esac""",
    "gcloud": """case "$1 $2" in
        "run services") echo https://api.example ;;
        "secrets describe") exit 1 ;;
        esac""",
    "curl": """case "$*" in
        *jwks.json) printf %s "$JWKS" ;;
        */demo/*http_code* | *http_code*/demo/*) printf 503 ;;
        *http_code*/sign-in) printf 200 ;;
        *http_code*) printf 401 ;;
        esac""",
    "vercel.sh": 'case "$*" in "env ls "*) echo SUPABASE_ISSUER ;; esac',
    "docker": "true",
}


def run(
    tmp_path: Path,
    script: str,
    *args: str,
    jwks: str = "",
    stdin: str = "",
    shell: str = "sh",
    **replies: str,
) -> tuple[int, str]:
    """Return the exit code and the commands. Error messages go to the file errors."""
    log = tmp_path / "log"
    log.write_text("")
    scripts = tmp_path / "infrastructure"
    skip = shutil.ignore_patterns("node_modules")
    shutil.copytree(INFRASTRUCTURE, scripts, ignore=skip, dirs_exist_ok=True)
    for tool, reply in (REPLIES | replies).items():
        # Our own scripts are called by their path.
        stub = (scripts if tool.endswith(".sh") else tmp_path) / tool
        stub.write_text(f'#!/bin/sh\necho "{tool} $*" >> "{log}"\n{reply}\n')
        stub.chmod(0o700)
    env = {
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "PRIVATE_DB_PASSWORD": "synthetic-private",
        "POSTGRES_PASSWORD": "synthetic-admin",
        "JWKS": jwks,
    }
    command = [shell, str(scripts / script), *args]
    result = subprocess.run(
        command, env=env, input=stdin.encode(), capture_output=True, check=False
    )
    (tmp_path / "errors").write_bytes(result.stderr)
    return result.returncode, log.read_text()


def deployed(log: str) -> str:
    (line,) = [x for x in log.splitlines() if x.startswith("gcloud run deploy")]
    return line


def jwks(*names: str) -> str:
    """The project's own key under each name, the way Supabase publishes them."""
    public = json.loads(os.environ["SUPABASE_PUBLIC_JWK"])
    extra = {"ext": True, "key_ops": ["verify"], "use": "sig"}
    return json.dumps({"keys": [public | extra | {"kid": name} for name in names]})


def test_demo_receives_only_the_read_only_login(tmp_path: Path) -> None:
    code, log = run(tmp_path, "deploy-api.sh", "aadaa-demo", HOST, "syntheticref")
    assert code == 0
    line = deployed(log)
    assert "POSTGRES_USER=finance_demo_reader.syntheticref" in line
    assert "PGSSLMODE=verify-full" in line
    assert "DEMO_DB_PASSWORD=demo-db-password:latest" in line
    assert "--max-instances 1 " in line
    # Whatever the demo was given by hand does not survive a deployment.
    assert "--set-env-vars" in line and "--update-env-vars" not in line
    for private in ("PRIVATE_DB", "POSTGRES_PASSWORD", "SUPABASE_", "synthetic-"):
        assert private not in line


def test_private_receives_the_private_login_and_sign_in(
    tmp_path: Path, token: Callable[..., str], monkeypatch: pytest.MonkeyPatch
) -> None:
    args = ("deploy-api.sh", "aadaa-private", HOST, "syntheticref", KEY)
    code, log = run(tmp_path, *args, jwks=jwks("test"))
    assert code == 0
    line = deployed(log)
    assert "PRIVATE_DB_PASSWORD=private-db-password:latest" in line
    assert "PGSSLMODE=verify-full" in line
    assert "--max-instances 1 " in line
    for other in ("DEMO_DB", "demo_reader", "POSTGRES_PASSWORD", "synthetic-"):
        assert other not in line

    # gcloud splits the settings at the character between the carets.
    packed = line.split("--update-env-vars ^|^")[1].split(" --")[0]
    settings = dict(pair.split("=", 1) for pair in packed.split("|"))
    assert settings["POSTGRES_USER"] == "finance_private.syntheticref"
    signed = token(7, iss="https://syntheticref.supabase.co/auth/v1")
    for name in ("SUPABASE_ISSUER", "SUPABASE_PUBLIC_JWK", "SUPABASE_PUBLISHABLE_KEY"):
        monkeypatch.setenv(name, settings[name])
    assert verify(signed).subject == UUID(int=7)
    assert settings["SUPABASE_PUBLISHABLE_KEY"] == KEY


def test_private_pins_one_signing_key(
    tmp_path: Path, token: Callable[..., str]
) -> None:
    args = ("deploy-api.sh", "aadaa-private", HOST, "ref", KEY)
    for published in (jwks(), jwks("current", "standby"), "", '{"keys": [{}]}'):
        code, log = run(tmp_path, *args, jwks=published)
        assert code != 0
        assert "docker" not in log and "run deploy" not in log


@pytest.mark.parametrize("key", [(), (KEY,)])
def test_an_environment_never_replaces_the_other(
    tmp_path: Path, token: Callable[..., str], key: tuple[str, ...]
) -> None:
    """Each project holds one login's password, which shows what it is for."""
    other = "demo-db-password" if key else "private-db-password"
    found = f'case "$*" in "secrets describe {other} "*) ;; *) exit 1 ;; esac'
    args = ("deploy-api.sh", "a-project", HOST, "ref", *key)
    code, log = run(tmp_path, *args, jwks=jwks("test"), gcloud=found)
    assert code == 1
    assert "docker" not in log and "run deploy" not in log


def refused_uploads(tmp_path: Path, tries: int = 1) -> dict[str, str]:
    """Docker cannot upload, and crane can from this try on."""
    log = tmp_path / "log"
    crane = tmp_path / "crane"
    crane.write_text(
        '#!/bin/sh\n[ "$(cat "$2")" = "$3" ] || exit 1\n'
        f'echo "crane $1 $3" >> "{log}"\n'
        f'[ "$(grep -c ^crane "{log}")" -ge {tries} ]\n'
    )
    crane.chmod(0o700)
    archive = tmp_path / "crane.tgz"
    with tarfile.open(archive, "w:gz") as packed:
        packed.add(crane, "crane")
    return {
        "docker": 'case "$1" in push) exit 1 ;; save) echo "$4" > "$3" ;; esac',
        "curl": f"""case "$*" in
            *go-containerregistry*)
                while [ "$1" != -o ]; do shift; done
                cp "{archive}" "$2"
                exit ;;
            esac
            {REPLIES["curl"]}""",
        "uname": "echo Linux x86_64",
        "sleep": "true",
        # The stand-in is not the archive that the script expects.
        "sha256sum": "true",
    }


@pytest.mark.parametrize("tries", [1, 3, 4])
@pytest.mark.parametrize(
    "script, deploy",
    [
        ("deploy-api.sh", "run deploy"),
        ("deploy-worker.sh", "run deploy"),
        ("deploy-backup.sh", "run jobs deploy"),
    ],
)
def test_a_refused_upload_goes_through_crane(
    tmp_path: Path, script: str, deploy: str, tries: int
) -> None:
    """Cloud Shell can refuse Docker's upload and let every other program through."""
    args = BACKUP[1:] if script == "deploy-backup.sh" else ("aadaa", HOST, "ref")
    gcloud = NEW_PROJECT if script == "deploy-backup.sh" else REPLIES["gcloud"]
    if script == "deploy-worker.sh":
        gcloud = "true"
    replies = refused_uploads(tmp_path, tries)
    _, log = run(tmp_path, script, *args, gcloud=gcloud, **replies)
    pushed = [x for x in log.splitlines() if x.startswith("crane ")]
    assert len(pushed) >= min(tries, 3)
    assert all("docker.pkg.dev/aadaa" in x and "abc123" in x for x in pushed)
    assert (deploy in log) == (tries <= 3)


def test_a_changed_crane_is_not_run(tmp_path: Path) -> None:
    replies = refused_uploads(tmp_path) | {"sha256sum": "cat >/dev/null; exit 1"}
    code, log = run(tmp_path, "push-image.sh", "registry.example/api:1", **replies)
    assert code == 1 and "sha256sum -c -" in log and "\ncrane " not in log


def test_a_secret_key_is_refused(tmp_path: Path) -> None:
    args = ("deploy-api.sh", "aadaa-private", HOST, "ref", "sb_secret_synthetic")
    code, log = run(tmp_path, *args)
    assert code == 1 and not log


@pytest.mark.parametrize(
    "script, args",
    [
        ("deploy-api.sh", ("aadaa-demo", HOST, "ref")),
        ("deploy-web.sh", ("aadaa-private", "https://web.example")),
    ],
)
def test_uncommitted_changes_are_not_deployed(
    tmp_path: Path, script: str, args: tuple[str, ...]
) -> None:
    code, log = run(tmp_path, script, *args, git="echo ' M file'")
    assert code == 1
    assert {line.split()[0] for line in log.splitlines()} == {"git"}


def test_private_website_is_published_from_one_commit(tmp_path: Path) -> None:
    args = ("deploy-web.sh", "aadaa-private", "https://web.example")
    code, log = run(tmp_path, *args)
    assert code == 0
    (line,) = [x for x in log.splitlines() if " deploy " in x]
    assert "--prod" in line and "--project aadaa-private" in line
    assert "commit=abc123" in line


@pytest.mark.parametrize("lost, status", [(2, 0), (3, 1)])
def test_a_lost_connection_to_vercel_is_tried_again(
    tmp_path: Path, lost: int, status: int
) -> None:
    vercel = f"""case "$*" in
        "env ls "*) echo SUPABASE_ISSUER ;;
        *) [ "$(grep -c " deploy " "{tmp_path}/log")" -gt {lost} ] ;;
        esac"""
    args = ("deploy-web.sh", "aadaa-private", "https://web.example")
    replies = {"vercel.sh": vercel, "sleep": "true"}
    code, log = run(tmp_path, *args, **replies)
    assert code == status
    assert len([x for x in log.splitlines() if " deploy " in x]) == 3


def test_website_without_sign_in_is_not_published(tmp_path: Path) -> None:
    args = ("deploy-web.sh", "aadaa", "https://web.example")
    code, log = run(tmp_path, *args, **{"vercel.sh": "echo API_BASE_URL"})
    assert code == 1 and " deploy " not in log


def test_the_vercel_tool_comes_from_its_lock_file(tmp_path: Path) -> None:
    scripts = tmp_path / "infrastructure"
    shutil.copytree(INFRASTRUCTURE, scripts, ignore=shutil.ignore_patterns("node_*"))
    lock = scripts / "vercel/package-lock.json"
    packages = json.loads(lock.read_text())["packages"]
    del packages[""]
    assert packages and all(p["integrity"] and p["resolved"] for p in packages.values())

    log = tmp_path / "log"
    log.write_text("")
    npm = tmp_path / "npm"
    npm.write_text(f"""#!/bin/sh
        echo "$*" >> "{log}"
        cd "{scripts}/vercel" && mkdir -p node_modules
        touch node_modules/.package-lock.json
        # Like npm, which succeeds without a package that it could not download.
        [ ! -e "{tmp_path}/offline" ] || exit 0
        mkdir -p node_modules/@vercel/vc-native-test/bin
        printf '#!/bin/sh\\necho "$2"' > node_modules/@vercel/vc-native-test/bin/vercel
        chmod +x node_modules/@vercel/vc-native-test/bin/vercel
        """)
    npm.chmod(0o700)
    os.utime(lock, (0, 0))

    def vercel() -> tuple[int, bytes, bytes]:
        command = ["sh", str(scripts / "vercel.sh"), "env", "two words"]
        env = {"PATH": f"{tmp_path}:{os.environ['PATH']}"}
        done = subprocess.run(command, env=env, capture_output=True, check=False)
        return done.returncode, done.stdout, done.stderr

    (tmp_path / "offline").touch()
    code, _, error = vercel()
    assert code == 1 and b"Try again" in error
    (tmp_path / "offline").unlink()
    for _ in range(2):
        assert vercel() == (0, b"two words\n", b"")
    # Installed once after the failure, and again only when the lock file changes.
    installs = log.read_text().splitlines()
    assert len(installs) == 2
    assert all(i.startswith("ci ") and "--ignore-scripts" in i for i in installs)
    os.utime(lock)
    assert vercel()[0] == 0
    assert len(log.read_text().splitlines()) == 3


def test_a_missing_vercel_tool_is_named(tmp_path: Path) -> None:
    args = ("deploy-web.sh", "aadaa-private", "https://web.example")
    code, log = run(tmp_path, *args, **{"vercel.sh": "exit 7"})
    assert code == 7 and " deploy " not in log


def test_website_that_cannot_reach_the_api_fails_the_check(tmp_path: Path) -> None:
    args = ("deploy-web.sh", "aadaa-private", "https://web.example")
    code, _ = run(tmp_path, *args, curl="printf 503")
    assert code == 1


PUBLIC_KEY = "age1synthetic"
BACKUP = ("deploy-backup.sh", "aadaa-private", HOST, "ref", PUBLIC_KEY, "me@x.test")
NEW_PROJECT = """case "$*" in
    "secrets describe demo-db-password "* | "iam service-accounts describe "* | \
    "storage buckets describe "* | "scheduler jobs describe "*) exit 1 ;;
    *"channels create "*) echo channel-1 ;;
    esac"""


def lines(log: str, command: str) -> list[str]:
    return [x for x in log.splitlines() if x.startswith(f"gcloud {command} ")]


def test_backup_job_cannot_open_or_remove_a_copy(tmp_path: Path) -> None:
    code, log = run(tmp_path, *BACKUP, gcloud=NEW_PROJECT)
    assert code == 0
    (job,) = lines(log, "run jobs deploy")
    assert "POSTGRES_USER=finance_backup.ref" in job
    assert "PGSSLMODE=verify-full" in job
    assert f"BACKUP_PUBLIC_KEY={PUBLIC_KEY}" in job
    for other in ("PRIVATE_DB", "DEMO_DB", "POSTGRES_PASSWORD", "synthetic-"):
        assert other not in job
    # Each account gets one right, on one thing. None is for the whole project.
    assert "projects add-iam-policy-binding" not in log
    granted = [x for x in log.splitlines() if "add-iam-policy-binding" in x]
    assert sorted(x.split("--role ")[1].split()[0] for x in granted) == [
        "roles/run.invoker",
        "roles/secretmanager.secretAccessor",
        "roles/secretmanager.secretAccessor",
        "roles/storage.objectCreator",
    ]
    (invoker,) = [x for x in granted if "run.invoker" in x]
    assert "aadaa-backup-timer@" in invoker
    (timer,) = lines(log, "scheduler jobs create")
    assert "/jobs/aadaa-backup:run" in timer and "aadaa-backup-timer@" in timer
    assert lines(log, "monitoring policies create")
    assert "email_address=me@x.test" in log
    assert '"notificationChannels": ["channel-1"]' in log and "CHANNEL" not in log
    # The alert has to come first, so that it is seen to work before it is needed.
    assert "jobs execute" not in log


def test_backup_setup_can_be_repeated(tmp_path: Path) -> None:
    everything = """case "$*" in
        "secrets describe demo-db-password "*) exit 1 ;;
        *" list "*) echo found ;;
        esac"""
    code, log = run(tmp_path, *BACKUP, gcloud=everything)
    assert code == 0
    assert " create " not in log
    assert lines(log, "run jobs deploy")
    # A corrected address and a changed alert arrive too.
    (channel,) = lines(log, "beta monitoring channels update")
    assert "found" in channel and "email_address=me@x.test" in channel
    assert lines(log, "monitoring policies update")
    # A bucket that was made by hand gets the same rules.
    (bucket,) = lines(log, "storage buckets update")
    assert "--clear-soft-delete --no-versioning" in bucket


def test_backup_refuses_the_demo_a_private_key_and_a_missing_login(
    tmp_path: Path,
) -> None:
    code, log = run(tmp_path, *BACKUP, gcloud="true")
    assert code == 1 and "docker" not in log
    code, log = run(tmp_path, *BACKUP)
    assert code == 1 and "docker" not in log and "create" not in log
    private = [*BACKUP[:4], "AGE-SECRET-KEY-1SYNTHETIC", BACKUP[5]]
    code, log = run(tmp_path, *private, gcloud=NEW_PROJECT)
    assert code == 1 and not log


def test_a_missing_backup_is_noticed_within_hours() -> None:
    policy = json.loads((INFRASTRUCTURE / "backup-alert.json").read_text())
    (condition,) = policy["conditions"]
    query = condition["conditionPrometheusQueryLanguage"]["query"]
    # One night and an hour. Google evaluates longer windows only as a preview.
    assert "[25h]" in query and 'result="succeeded"' in query
    assert 'job_name="aadaa-backup"' in query
    # Without this, a job that never ran would raise nothing.
    assert "or vector(0)" in query
    strategy = policy["alertStrategy"]
    assert strategy["notificationPrompts"] == ["OPENED", "CLOSED"]
    (repeat,) = strategy["notificationChannelStrategy"]
    assert repeat["renotifyInterval"] == "86400s"


def test_no_copy_outlives_the_promise_of_seven_days(tmp_path: Path) -> None:
    (rule,) = json.loads((INFRASTRUCTURE / "backup-expiry.json").read_text())["rule"]
    # Google deletes some time after this age, so two days are left for that.
    assert rule == {"action": {"type": "Delete"}, "condition": {"age": 5}}
    _, log = run(tmp_path, *BACKUP, gcloud=NEW_PROJECT)
    (bucket,) = lines(log, "storage buckets create")
    assert "--soft-delete-duration 0" in bucket
    assert "--public-access-prevention" in bucket


ALERTS = ("worker-silent", "worker-errors", "api-errors", "browser-errors")


def test_failures_send_an_email(tmp_path: Path) -> None:
    code, log = run(
        tmp_path, "deploy-alerts.sh", "aadaa-private", "me@x.test", gcloud=NEW_PROJECT
    )
    assert code == 0
    assert len(lines(log, "beta monitoring channels create")) == 1
    created = lines(log, "monitoring policies create")
    assert len(created) == len(ALERTS)
    assert log.count('"notificationChannels": ["channel-1"]') == len(ALERTS)
    assert "CHANNEL" not in log and "email_address=me@x.test" in log
    everything = NEW_PROJECT.replace(
        '*"channels create "*) echo channel-1', '*" list "*) echo found'
    )
    code, log = run(
        tmp_path, "deploy-alerts.sh", "aadaa-private", "me@x.test", gcloud=everything
    )
    assert code == 0 and " create " not in log
    assert len(lines(log, "monitoring policies update")) == len(ALERTS)
    # The backup may have made the channel under its own name.
    (found,) = lines(log, "beta monitoring channels list")
    assert '"aadaa alerts" OR displayName="aadaa backup"' in found
    (kept,) = lines(log, "beta monitoring channels update")
    assert "--display-name aadaa alerts" in kept
    code, log = run(
        tmp_path, "deploy-alerts.sh", "aadaa-demo", "me@x.test", gcloud="true"
    )
    assert code == 1 and "monitoring" not in log


@pytest.mark.parametrize("script", [BACKUP, ("deploy-alerts.sh", "p", "me@x.test")])
def test_no_alert_is_set_without_its_email(
    tmp_path: Path, script: tuple[str, ...]
) -> None:
    refused = NEW_PROJECT.replace(
        '*"channels create "*) echo channel-1', "*channels*) exit 1"
    )
    code, log = run(tmp_path, *script, gcloud=refused)
    assert code != 0 and lines(log, "beta monitoring channels list")
    assert "monitoring policies" not in log


def test_an_alert_carries_no_data_and_does_not_flood() -> None:
    policies = [
        json.loads((INFRASTRUCTURE / f"{name}-alert.json").read_text())
        for name in ALERTS
    ]
    silent, *errors, browser = policies
    query = silent["conditions"][0]["conditionPrometheusQueryLanguage"]["query"]
    # A worker that was never called or never answered well raises it too.
    assert "or vector(0)" in query and 'response_code_class="2xx"' in query
    services = set()
    for policy in errors:
        (condition,) = policy["conditions"]
        # Labels taken from a log line would be copied into the email.
        assert set(condition["conditionMatchedLog"]) == {"filter"}
        found = condition["conditionMatchedLog"]["filter"]
        assert "severity>=ERROR OR httpRequest.status>=500" in found
        services.add(found.split("service_name")[1].split(" ")[0])
        assert policy["alertStrategy"]["notificationRateLimit"] == {"period": "43200s"}
        # Anyone can ask for /ready, and the private API has no password for it.
        assert ('"/ready"' in found) == ("!=" in found.split("service_name")[1])
    # Together they cover every service, also a new one.
    assert services == {'="aadaa-worker"', '!="aadaa-worker"'}
    # Errors in a browser have their own email, so that they can't use up another one.
    (condition,) = browser["conditions"]
    assert set(condition["conditionMatchedLog"]) == {"filter"}
    found = condition["conditionMatchedLog"]["filter"]
    # Google may keep a line that holds only a message as plain text.
    for field in ("jsonPayload.message", "textPayload"):
        assert f'{field}:"Browser error on "' in found
    assert "severity" not in found and "httpRequest" not in found
    assert browser["alertStrategy"]["notificationRateLimit"] == {"period": "43200s"}
    guide = (INFRASTRUCTURE.parent / "docs/alerts.md").read_text()
    for policy in policies:
        heading = policy["documentation"]["content"].split('under "')[1].split('"')[0]
        assert f"\n## {heading}\n" in guide
