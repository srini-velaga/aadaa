"""Run the deployment scripts with stand-ins for the tools that reach the cloud."""

import json
import os
import subprocess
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
    "npx": 'case "$*" in *" env ls "*) echo SUPABASE_ISSUER ;; esac',
    "docker": "true",
}


def run(
    tmp_path: Path, script: str, *args: str, jwks: str = "", **replies: str
) -> tuple[int, str]:
    log = tmp_path / "log"
    log.write_text("")
    for tool, reply in (REPLIES | replies).items():
        stub = tmp_path / tool
        stub.write_text(f'#!/bin/sh\necho "{tool} $*" >> "{log}"\n{reply}\n')
        stub.chmod(0o700)
    env = {
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "PRIVATE_DB_PASSWORD": "synthetic-private",
        "POSTGRES_PASSWORD": "synthetic-admin",
        "JWKS": jwks,
    }
    command = ["sh", str(INFRASTRUCTURE / script), *args]
    result = subprocess.run(command, env=env, capture_output=True, check=False)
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
    packed = line.split("--set-env-vars ^|^")[1].split(" --")[0]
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


def test_website_without_sign_in_is_not_published(tmp_path: Path) -> None:
    args = ("deploy-web.sh", "aadaa", "https://web.example")
    code, log = run(tmp_path, *args, npx="echo API_BASE_URL")
    assert code == 1 and " deploy " not in log


def test_website_that_cannot_reach_the_api_fails_the_check(tmp_path: Path) -> None:
    args = ("deploy-web.sh", "aadaa-private", "https://web.example")
    code, _ = run(tmp_path, *args, curl="printf 503")
    assert code == 1
