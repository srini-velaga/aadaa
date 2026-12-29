"""Set up the private environment the way a hosted one allows, then check it.

Uses Supabase's own sign-in server, so the live check of scripts/check_private.py is
tried against the real rules. Run by make check-database.
"""

import json
import os
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from secrets import token_hex
from threading import Thread
from uuid import UUID, uuid4

import httpx
import jwt
import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from cryptography.hazmat.primitives.asymmetric import ec
from postgres import ISSUER, admin, docker, server  # noqa: F401
from postgres_hosted import API_ROLES, PRIVILEGED
from postgres_sign_in_browser import API
from sqlalchemy import Engine, text

from database import invite
from database.connection import maintenance_url
from database.models import AccountRow, Base, Identity, Owner
from database.provision_private import (
    ACTIVE_SESSION,
    PASSKEY_RIGHTS,
    PASSKEYS,
    provision_private,
)
from scripts import check_private

AUTH_IMAGE = "supabase/gotrue:v2.189.0"
SECRET, PUBLISHABLE = "sb_secret_synthetic", "sb_publishable_synthetic"
REAL = UUID(int=77)


@pytest.fixture
def hosted(
    admin: Engine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Engine]:
    """An administrator with the rights that Supabase gives, and no more."""
    password = token_hex(16)
    with admin.begin() as conn:
        for statement in (
            f"CREATE ROLE hosted LOGIN CREATEROLE BYPASSRLS PASSWORD '{password}'",
            "ALTER SCHEMA public OWNER TO hosted",
            "GRANT CREATE ON DATABASE postgres TO hosted",
            f"CREATE ROLE supabase_auth_admin LOGIN PASSWORD '{password}'",
            "ALTER ROLE supabase_auth_admin SET search_path = auth",
            "CREATE SCHEMA auth AUTHORIZATION supabase_auth_admin",
            "GRANT USAGE ON SCHEMA auth TO hosted",
            "ALTER DEFAULT PRIVILEGES FOR ROLE supabase_auth_admin IN SCHEMA auth "
            "GRANT ALL ON TABLES TO hosted",
        ):
            conn.exec_driver_sql(statement)
        for role in API_ROLES:
            conn.exec_driver_sql(f"CREATE ROLE {role}")
            conn.exec_driver_sql(
                "ALTER DEFAULT PRIVILEGES FOR ROLE hosted IN SCHEMA public "
                f"GRANT ALL ON TABLES TO {role}"
            )
    monkeypatch.setenv("POSTGRES_USER", "hosted")
    monkeypatch.setenv("POSTGRES_PASSWORD", password)
    monkeypatch.setenv("PRIVATE_DB_PASSWORD", token_hex(16))
    engine = sa.create_engine(maintenance_url(), poolclass=sa.NullPool)
    yield engine
    engine.dispose()


@contextmanager
def sign_in_server(
    monkeypatch: pytest.MonkeyPatch,
    sign_ups: bool,
    digits: int = 8,
    passkeys_at: str = "",
    robot_check: bool = False,
) -> Iterator[str]:
    """Supabase Auth, behind a stand-in for the gateway that checks API keys.

    With passkeys_at, a web address on this computer, it takes passkeys made there. With
    robot_check it refuses whoever brings no token, and nobody brings one here.
    """
    key = ec.generate_private_key(ec.SECP256R1())
    to_jwk = jwt.algorithms.ECAlgorithm.to_jwk
    named = {"kid": "current", "alg": "ES256"}
    public = to_jwk(key.public_key(), as_dict=True) | named
    private = to_jwk(key, as_dict=True) | named | {"key_ops": ["sign", "verify"]}
    monkeypatch.setenv("SUPABASE_PUBLIC_JWK", json.dumps(public))
    monkeypatch.setenv("SUPABASE_ISSUER", ISSUER)
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", PUBLISHABLE)

    port = os.environ["POSTGRES_PORT"]
    database = docker("ps", "-q", "--filter", f"publish={port}")
    host = docker(
        "inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}",
        database,
    )  # fmt: skip
    password = os.environ["POSTGRES_PASSWORD"]
    settings = {
        "GOTRUE_DB_DRIVER": "postgres",
        "DATABASE_URL": f"postgres://supabase_auth_admin:{password}@{host}/postgres",
        "GOTRUE_API_HOST": "0.0.0.0",
        "PORT": "9999",
        "API_EXTERNAL_URL": ISSUER,
        "GOTRUE_SITE_URL": "https://web.example",
        "GOTRUE_JWT_ISSUER": ISSUER,
        "GOTRUE_JWT_SECRET": token_hex(32),
        "GOTRUE_JWT_KEYS": json.dumps([private]),
        "GOTRUE_JWT_AUD": "authenticated",
        "GOTRUE_JWT_DEFAULT_GROUP_NAME": "authenticated",
        "GOTRUE_JWT_ADMIN_ROLES": "service_role",
        "GOTRUE_DISABLE_SIGNUP": str(not sign_ups).lower(),
        "GOTRUE_EXTERNAL_EMAIL_ENABLED": "true",
        "GOTRUE_EXTERNAL_PHONE_ENABLED": "false",
        "GOTRUE_MAILER_OTP_LENGTH": str(digits),
        "GOTRUE_MFA_TOTP_ENROLL_ENABLED": "true",
        "GOTRUE_MFA_TOTP_VERIFY_ENABLED": "true",
        # Its mail server does not exist, so a failed notice must not stop anyone.
        "GOTRUE_SMTP_HOST": "127.0.0.1",
        "GOTRUE_SMTP_PORT": "1",
        "GOTRUE_SMTP_ADMIN_EMAIL": "sender@example.test",
        "GOTRUE_MAILER_NOTIFICATIONS_MFA_FACTOR_ENROLLED_ENABLED": "true",
        "GOTRUE_SECURITY_CAPTCHA_ENABLED": str(robot_check).lower(),
        "GOTRUE_SECURITY_CAPTCHA_PROVIDER": "turnstile",
        "GOTRUE_SECURITY_CAPTCHA_SECRET": "synthetic",
    }
    if passkeys_at:
        settings |= {
            "GOTRUE_PASSKEY_ENABLED": "true",
            "GOTRUE_WEBAUTHN_RP_ID": "localhost",
            "GOTRUE_WEBAUTHN_RP_DISPLAY_NAME": "aadaa",
            "GOTRUE_WEBAUTHN_RP_ORIGINS": passkeys_at,
        }
    env = [
        part for name, value in settings.items() for part in ("-e", f"{name}={value}")
    ]
    container = docker("run", "--rm", "-d", *env, "-p", "127.0.0.1::9999", AUTH_IMAGE)
    try:
        address = "http://" + docker("port", container, "9999/tcp").splitlines()[0]
        upstream = httpx.Client(base_url=address, timeout=10)
        for _ in range(100):
            try:
                if upstream.get("/health").is_success:
                    break
            except httpx.TransportError:
                pass
            time.sleep(0.2)
        else:
            pytest.fail("The sign-in server did not start")
        role = {"role": "service_role", "aud": "authenticated", "iss": ISSUER}
        role_token = jwt.encode(
            role | {"exp": 4102444800, "sub": ""}, key, "ES256", {"kid": "current"}
        )

        class Gateway(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                headers = {
                    name: value
                    for name in ("Authorization", "Content-Type")
                    if (value := self.headers.get(name))
                }
                if self.headers["apikey"] == SECRET:
                    headers["Authorization"] = f"Bearer {role_token}"
                elif self.headers["apikey"] != PUBLISHABLE:
                    self.send_error(401)
                    return
                length = int(self.headers.get("Content-Length", 0))
                answer = upstream.request(
                    self.command,
                    self.path.removeprefix("/auth/v1"),
                    headers=headers,
                    content=self.rfile.read(length),
                )
                self.send_response(answer.status_code)
                self.allow_browsers()
                self.send_header("Content-Length", str(len(answer.content)))
                self.end_headers()
                self.wfile.write(answer.content)

            def allow_browsers(self) -> None:
                for name in ("Origin", "Methods", "Headers"):
                    also = ", Authorization" if name == "Headers" else ""
                    self.send_header(f"Access-Control-Allow-{name}", f"*{also}")

            def do_OPTIONS(self) -> None:
                self.send_response(204)
                self.allow_browsers()
                self.end_headers()

            do_POST = do_PUT = do_DELETE = do_GET

            def log_message(self, format: str, *args: object) -> None:
                pass

        gateway = ThreadingHTTPServer(("127.0.0.1", 0), Gateway)
        Thread(target=gateway.serve_forever, daemon=True).start()
        try:
            yield f"http://127.0.0.1:{gateway.server_port}/auth/v1"
        finally:
            gateway.shutdown()
            upstream.close()
    finally:
        docker("stop", container)


def counts(engine: Engine) -> dict[str, int]:
    tables = [*Base.metadata.tables, "auth.users", "auth.sessions"]
    with engine.connect() as conn:
        return {
            name: conn.scalar(text(f"SELECT count(*) FROM {name}")) or 0
            for name in tables
        }


def test_private_environment(
    hosted: Engine, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    with sign_in_server(monkeypatch, sign_ups=False) as auth:
        command.upgrade(Config("database/alembic.ini"), "head")
        with hosted.connect() as conn:
            assert conn.execute(PRIVILEGED, {"roles": list(API_ROLES)}).all()
        provision_private()
        with hosted.begin() as conn:
            assert not conn.execute(PRIVILEGED, {"roles": list(API_ROLES)}).all()
            # Someone who already uses the environment.
            invite.give_access(conn, ISSUER, uuid4())
            owner = conn.scalar(sa.select(Owner.id))
            conn.execute(
                sa.insert(AccountRow).values(
                    owner_id=owner,
                    id=REAL,
                    name="Synthetic real account",
                    kind="checking",
                    currency="USD",
                    source="manual",
                )
            )
        before = counts(hosted)

        monkeypatch.setenv("PRETEND_AUTH", auth)
        api = [sys.executable, "-c", API, "finance_api:app", "--host", "127.0.0.1"]
        # Like deploy-api.sh, which passes no administrator password.
        api_env = {k: v for k, v in os.environ.items() if k != "POSTGRES_PASSWORD"}
        with server(api, api_env) as url:
            env = check_private.Environment(auth, url, PUBLISHABLE, SECRET)
            check_private.run(env, hosted, ISSUER)
            shown = capsys.readouterr().out
            assert "The other person's account cannot be opened or changed" in shown
            assert "A reset ends every session at once" in shown
            assert "A session ends after 7 days, and not before" in shown
            assert "A password opens no data" in shown
            assert "A reset removes a password" in shown
            assert "A new code allows one export" in shown
            assert "Passkeys are off in Supabase" in shown
            assert counts(hosted) == before

            # A failed check still removes everything it added, or names what is left.
            def fail(*args: object) -> None:
                raise AssertionError("Synthetic failure")

            administer = env.administer
            failures = iter([True, False])

            def flaky(method: str, path: str, body: object = None) -> object:
                if method == "DELETE" and next(failures):
                    raise httpx.ConnectError("Synthetic outage")
                return administer(method, path, body)

            monkeypatch.setattr(check_private, "check_recovery", fail)
            with pytest.raises(AssertionError, match="Synthetic failure"):
                check_private.run(env, hosted, ISSUER)
            assert counts(hosted) == before

            capsys.readouterr()
            monkeypatch.setattr(env, "administer", flaky)
            with pytest.raises(AssertionError, match="Synthetic failure"):
                check_private.run(env, hosted, ISSUER)
            assert "Delete delivered+aadaa-" in capsys.readouterr().out
            after = counts(hosted)
            assert after.pop("auth.users") == before.pop("auth.users") + 1
            # Without its owner, the user who is left opens no data.
            assert after["identities"] == before["identities"]
            assert after["accounts"] == before["accounts"]


@pytest.mark.parametrize("robot_check", [False, True])
def test_the_check_tries_passkeys_where_they_are_on(
    hosted: Engine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    robot_check: bool,
) -> None:
    server_with = partial(sign_in_server, passkeys_at="https://localhost")
    with server_with(monkeypatch, sign_ups=False, robot_check=robot_check) as auth:
        command.upgrade(Config("database/alembic.ini"), "head")
        provision_private()
        before = counts(hosted)
        monkeypatch.setenv("PRETEND_AUTH", auth)
        api = [sys.executable, "-c", API, "finance_api:app", "--host", "127.0.0.1"]
        api_env = {k: v for k, v in os.environ.items() if k != "POSTGRES_PASSWORD"}
        with server(api, api_env) as url:
            env = check_private.Environment(auth, url, PUBLISHABLE, SECRET)
            check_private.run(env, hosted, ISSUER)
        shown = capsys.readouterr().out
        assert "A passkey that no code allowed opens no data" in shown
        assert "Removing it ends what it opened at once" in shown
        assert "A reset removes passkeys" in shown
        proof = "Only a person can ask for a code or use a passkey"
        assert (proof in shown) == robot_check
        assert counts(hosted) == before


def test_the_guides_have_the_views_of_today() -> None:
    guides = Path(__file__).parents[2] / "docs/adr"
    sessions = (guides / "0004-verified-sessions.md").read_text()
    assert ACTIVE_SESSION.strip() in sessions
    passkeys = (guides / "0036-passkeys.md").read_text()
    assert PASSKEYS.strip() in passkeys
    assert PASSKEY_RIGHTS.strip() in passkeys


def test_open_sign_ups_fail_the_check(
    hosted: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    with sign_in_server(monkeypatch, sign_ups=True) as auth:
        env = check_private.Environment(auth, "http://127.0.0.1:1", PUBLISHABLE, SECRET)
        with pytest.raises(AssertionError, match="Nobody can sign up"):
            check_private.run(env, hosted, ISSUER)


def test_short_emailed_codes_fail_the_check(
    hosted: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    with sign_in_server(monkeypatch, sign_ups=False, digits=6) as auth:
        env = check_private.Environment(auth, "http://127.0.0.1:1", PUBLISHABLE, SECRET)
        email = f"delivered+aadaa-{token_hex(6)}@resend.dev"
        user = env.administer("POST", "users", {"email": email, "email_confirm": True})
        with pytest.raises(AssertionError, match="at least 8 digits"):
            env.email_step(check_private.Person(UUID(user["id"]), email))


def test_access_needs_a_confirmed_authenticator(
    hosted: Engine, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    subject = uuid4()
    answer = "no"
    with sign_in_server(monkeypatch, sign_ups=False):
        command.upgrade(Config("database/alembic.ini"), "head")
    monkeypatch.setattr(invite, "hosted_issuer", lambda: ISSUER)
    monkeypatch.setattr("builtins.input", lambda _: answer)

    def mapped() -> int:
        with hosted.connect() as conn:
            return len(conn.execute(sa.select(Identity.subject)).all())

    with hosted.begin() as conn:
        conn.execute(
            text("INSERT INTO auth.users (id, email_confirmed_at) VALUES (:id, now())"),
            {"id": subject},
        )
        factor = text("""
            INSERT INTO auth.mfa_factors
                (id, user_id, friendly_name, factor_type, status, created_at,
                    updated_at)
            VALUES (:id, :user, 'Phone', 'totp', 'unverified', now(), now())
        """)
        conn.execute(factor, {"id": uuid4(), "user": subject})
    with pytest.raises(ValueError, match="authenticator"):
        invite.invite(subject)
    with hosted.begin() as conn:
        conn.exec_driver_sql("UPDATE auth.mfa_factors SET status = 'verified'")
    with pytest.raises(SystemExit, match="Nothing changed"):
        invite.invite(subject)
    assert "Phone (totp, verified" in capsys.readouterr().out
    assert mapped() == 0
    answer = "yes"
    invite.invite(subject)
    assert mapped() == 1
    with pytest.raises(sa.exc.IntegrityError):
        invite.invite(subject)
