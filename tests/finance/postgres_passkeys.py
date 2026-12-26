"""Signing in with a passkey, against a pretend device. Run by make check-database.

The device signs like a real one. Supabase's own server is tried in
postgres_passkeys_browser.py.
"""

import json
import time
from base64 import urlsafe_b64decode, urlsafe_b64encode
from collections.abc import Callable, Iterator
from hashlib import sha256
from secrets import token_bytes, token_hex
from typing import Any
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import (
    decode_dss_signature,
    encode_dss_signature,
)
from fastapi.testclient import TestClient
from fido2 import cbor
from finance_api import app
from postgres import admin, invite_two_owners  # noqa: F401
from sqlalchemy import Engine, text

from database.private import private_engine
from database.provision_private import provision_private

ACCOUNTS, MINE, SIGN_IN = "/v1/accounts", "/v1/me/passkeys", "/v1/auth/passkey"
PRESENT, VERIFIED = 0x01, 0x04


def encode(data: bytes) -> str:
    return urlsafe_b64encode(data).rstrip(b"=").decode()


def decode(text: str) -> bytes:
    return urlsafe_b64decode(text + "=" * (-len(text) % 4))


class Device:
    """A passkey that Supabase has stored for a user."""

    def __init__(self, admin: Engine, user: int) -> None:  # noqa: F811
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.id, self.credential = uuid4(), token_bytes(20)
        public = self.key.public_key().public_numbers()
        x, y = (n.to_bytes(32) for n in (public.x, public.y))
        # A key as devices give it, in COSE: an elliptic curve key for ES256 on P-256.
        stored = cbor.encode({1: 2, 3: -7, -1: 1, -2: x, -3: y})
        with admin.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO auth.webauthn_credentials "
                    "VALUES (:id, :user, :credential, :public)"
                ),
                {
                    "id": self.id,
                    "user": UUID(int=user),
                    "credential": self.credential,
                    "public": stored,
                },
            )

    def sign(
        self,
        flags: int = PRESENT | VERIFIED,
        kind: str = "webauthn.get",
        **more: object,
    ) -> dict[str, str]:
        page = {
            "type": kind,
            "challenge": encode(token_bytes(32)),
            "origin": "https://web.example",
            "crossOrigin": False,
        }
        client = json.dumps(page | more).encode()
        data = sha256(b"web.example").digest() + bytes([flags]) + bytes(4)
        signed = data + sha256(client).digest()
        return {
            "credential_id": encode(self.credential),
            "authenticator_data": encode(data),
            "client_data": encode(client),
            "signature": encode(self.key.sign(signed, ec.ECDSA(hashes.SHA256()))),
        }


class Api:
    def __init__(self, admin: Engine, token: Callable[..., str]) -> None:  # noqa: F811
        self.admin, self.token = admin, token
        self.client = TestClient(app, raise_server_exceptions=False)
        self.code_at = int(time.time())

    def session(self, user: int = 1) -> UUID:
        """What Supabase stores when a passkey was accepted."""
        new = uuid4()
        with self.admin.begin() as conn:
            conn.execute(
                text("INSERT INTO auth.sessions (id, user_id) VALUES (:id, :user)"),
                {"id": new, "user": UUID(int=user)},
            )
        return new

    def send(
        self,
        method: str,
        path: str,
        status: int,
        body: object = None,
        *,
        user: int = 1,
        session: UUID | None = None,
        by: tuple[str, ...] = ("otp", "totp"),
    ) -> Any:
        methods = [{"method": name, "timestamp": self.code_at} for name in by]
        bearer = self.token(
            user,
            aal="aal2" if "totp" in by else "aal1",
            amr=methods,
            session_id=str(session or UUID(int=100 + user)),
        )
        answer = self.client.request(
            method, path, headers={"Authorization": f"Bearer {bearer}"}, json=body
        )
        assert answer.status_code == status, answer.text
        return answer.json() if answer.content else None

    def allow(self, device: Device, status: int = 204, user: int = 1) -> None:
        asked = self.send(
            "POST", "/v1/me/confirmations", 201, {"action": "add_passkey"}, user=user
        )
        # A code counts once, so each one needs a second of its own.
        self.code_at += 1
        body = {"passkey_id": str(device.id), "confirmation_id": asked["id"]}
        self.send("POST", MINE, status, body, user=user)

    def prove(
        self, session: UUID, proof: object, status: int = 204, user: int = 1
    ) -> None:
        only = ("passkey",)
        self.send("POST", SIGN_IN, status, proof, session=session, by=only, user=user)

    def opens(self, session: UUID, user: int = 1) -> bool:
        """Whether the session of a passkey can read the accounts."""
        bearer = self.token(
            user,
            aal="aal1",
            amr=[{"method": "passkey", "timestamp": 1}],
            session_id=str(session),
        )
        answer = self.client.get(
            ACCOUNTS, headers={"Authorization": f"Bearer {bearer}"}
        )
        assert answer.status_code in (200, 401), answer.text
        return bool(answer.status_code == 200)


@pytest.fixture
def api(
    admin: Engine,  # noqa: F811
    token: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Api]:
    command.upgrade(Config("database/alembic.ini"), "head")
    with admin.begin() as conn:
        invite_two_owners(conn)
        conn.exec_driver_sql("UPDATE auth.mfa_factors SET created_at = '2026-01-01'")
    monkeypatch.setenv("PRIVATE_DB_PASSWORD", token_hex(16))
    provision_private()
    private_engine.cache_clear()
    yield Api(admin, token)
    private_engine().dispose()
    private_engine.cache_clear()


def test_a_passkey_opens_the_data(api: Api, admin: Engine) -> None:  # noqa: F811
    device = Device(admin, 1)
    session = api.session()
    # Supabase accepts it, but nobody allowed it with a code.
    api.prove(session, device.sign(), 401)
    assert not api.opens(session)

    api.allow(device)
    assert [row["id"] for row in api.send("GET", MINE, 200)] == [str(device.id)]
    assert not api.opens(session)
    proof = device.sign()
    api.prove(session, proof)
    # The first answer can get lost.
    api.prove(session, proof)
    assert api.opens(session)
    with admin.connect() as conn:
        log = text("SELECT action FROM activity_events ORDER BY happened_at")
        assert conn.scalars(log).all() == ["signed_in", "passkey_added", "signed_in"]


def test_a_proof_opens_one_session(api: Api, admin: Engine) -> None:  # noqa: F811
    device = Device(admin, 1)
    api.allow(device)
    first, second = api.session(), api.session()
    proof = device.sign()
    api.prove(first, proof)
    api.prove(second, proof, 401)
    assert api.opens(first) and not api.opens(second)
    # The same proof with the other signature that is right for it.
    r, s = decode_dss_signature(decode(proof["signature"]))
    order = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
    twin = encode(encode_dss_signature(r, order - s))
    api.prove(second, proof | {"signature": twin}, 401)
    assert not api.opens(second)
    # A session keeps its first proof, and another good one changes nothing.
    api.prove(first, device.sign(), 401)
    assert api.opens(first)


def test_only_a_checked_person_counts(api: Api, admin: Engine) -> None:  # noqa: F811
    device, other = Device(admin, 1), Device(admin, 1)
    api.allow(device)
    session = api.session()
    good = device.sign()
    for name, proof in {
        "nobody touched it": device.sign(VERIFIED),
        "no look, fingerprint or PIN": device.sign(PRESENT),
        "made while adding a passkey": device.sign(kind="webauthn.create"),
        "asked for inside another site": device.sign(crossOrigin=True),
        "a passkey that is not allowed": other.sign(),
        "another key": other.sign() | {"credential_id": good["credential_id"]},
        "another answer": good | {"client_data": device.sign()["client_data"]},
        "cut off": good | {"authenticator_data": encode(b"short")},
        "no JSON": good | {"client_data": encode(b"{")},
    }.items():
        api.prove(session, proof, 401)
        assert not api.opens(session), name
    for field in good:
        api.prove(session, good | {field: "not base64url!"}, 422)
        api.prove(session, good | {field: "A"}, 422)
    api.prove(session, good)
    assert api.opens(session)


def test_a_new_authenticator_allows_no_passkey(
    api: Api,
    admin: Engine,  # noqa: F811
) -> None:
    with admin.begin() as conn:
        conn.exec_driver_sql("UPDATE auth.mfa_factors SET created_at = now()")
    # Refused before the device makes one that could never open anything.
    body = {"action": "add_passkey"}
    refused = api.send("POST", "/v1/me/confirmations", 403, body)
    assert "Sign in again" in refused["detail"]


def test_a_passkey_belongs_to_one_person(api: Api, admin: Engine) -> None:  # noqa: F811
    mine, theirs = Device(admin, 1), Device(admin, 2)
    api.allow(theirs, 404)
    api.allow(theirs, user=2)
    api.allow(mine)
    session = api.session()
    api.prove(session, theirs.sign(), 401)
    # Someone else's session, with a passkey of its own person or of another one.
    api.prove(api.session(2), theirs.sign(), 401)
    assert not api.opens(session)
    api.send("DELETE", f"{MINE}/{theirs.id}", 404)
    [row] = api.send("GET", MINE, 200, user=2)
    assert row["id"] == str(theirs.id)


def test_removing_a_passkey_ends_its_sessions(
    api: Api,
    admin: Engine,  # noqa: F811
) -> None:
    lost, kept = Device(admin, 1), Device(admin, 1)
    sessions = {}
    for device in (lost, kept):
        api.allow(device)
        sessions[device] = api.session()
        api.prove(sessions[device], device.sign())
        assert api.opens(sessions[device])
    api.send("DELETE", f"{MINE}/{lost.id}", 204)
    api.send("DELETE", f"{MINE}/{lost.id}", 404)
    assert not api.opens(sessions[lost]) and api.opens(sessions[kept])
    # Supabase may still have it.
    api.prove(api.session(), lost.sign(), 401)
    api.send("GET", ACCOUNTS, 200)


def test_adding_a_passkey_needs_a_new_code(
    api: Api,
    admin: Engine,  # noqa: F811
) -> None:
    device = Device(admin, 1)
    passkey = str(device.id)
    api.send(
        "POST", MINE, 403, {"passkey_id": passkey, "confirmation_id": str(uuid4())}
    )
    # A code for something else.
    asked = api.send("POST", "/v1/me/confirmations", 201, {"action": "export"})
    api.code_at += 1
    api.send("POST", MINE, 403, {"passkey_id": passkey, "confirmation_id": asked["id"]})
    # Whoever stole a session can add an authenticator of their own to it.
    asked = api.send("POST", "/v1/me/confirmations", 201, {"action": "add_passkey"})
    with admin.begin() as conn:
        conn.exec_driver_sql("UPDATE auth.mfa_factors SET created_at = now()")
    api.code_at += 1
    api.send("POST", MINE, 403, {"passkey_id": passkey, "confirmation_id": asked["id"]})
    assert api.send("GET", MINE, 200) == []


def test_a_passkey_session_still_needs_codes_for_the_rest(
    api: Api,
    admin: Engine,  # noqa: F811
) -> None:
    device = Device(admin, 1)
    api.allow(device)
    session = api.session()
    api.prove(session, device.sign())

    def ask() -> str:
        action = {"action": "export"}
        path = "/v1/me/confirmations"
        by = ("passkey",)
        return str(api.send("POST", path, 201, action, session=session, by=by)["id"])

    path, body = "/v1/me/export", {"confirmation_id": ask()}
    api.send("POST", path, 403, body, session=session, by=("passkey",))
    with admin.begin() as conn:
        conn.execute(
            text("UPDATE auth.sessions SET factor_id = :factor WHERE id = :id"),
            {"factor": UUID(int=201), "id": session},
        )
        conn.exec_driver_sql("UPDATE auth.mfa_factors SET created_at = '2026-01-01'")
    api.code_at += 5
    both = ("passkey", "totp")
    answer = api.client.post(
        path,
        json=body,
        headers={
            "Authorization": "Bearer "
            + api.token(
                1,
                amr=[{"method": name, "timestamp": api.code_at} for name in both],
                session_id=str(session),
            )
        },
    )
    assert answer.status_code == 200, answer.text


def test_a_password_never_counts(api: Api, admin: Engine) -> None:  # noqa: F811
    device = Device(admin, 1)
    api.allow(device)
    session = api.session()
    api.prove(session, device.sign())
    for by in (("passkey", "password"), ("password",), ("passkey", "password", "totp")):
        api.send("GET", ACCOUNTS, 401, session=session, by=by)
        api.send("POST", SIGN_IN, 401, device.sign(), session=session, by=by)
    # Nor does the proof help a session that began with an emailed code.
    api.send("POST", SIGN_IN, 401, device.sign(), by=("otp",))
    api.send("GET", ACCOUNTS, 403, by=("otp",))


def test_the_login_cannot_change_a_proof(api: Api, admin: Engine) -> None:  # noqa: F811
    device = Device(admin, 1)
    api.allow(device)
    api.prove(api.session(), device.sign())
    for statement in (
        "UPDATE passkey_sessions SET session_id = gen_random_uuid()",
        "DELETE FROM passkey_sessions",
        "UPDATE passkeys SET added_at = now()",
        "SELECT * FROM auth.webauthn_credentials",
    ):
        with (
            pytest.raises(sa.exc.ProgrammingError, match="permission denied"),
            private_engine().begin() as conn,
        ):
            conn.exec_driver_sql(statement)
