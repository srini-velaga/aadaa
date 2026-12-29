"""Try the hosted sign-in and API with two test users, then delete them.

It covers what ADRs 0015, 0020, 0022 and 0036 want proven on a real project and a person
cannot see on the screen. Real accounts are never read or changed.
"""

import base64
import hashlib
import hmac
import json
import os
import struct
import sys
import time
from dataclasses import dataclass, field, replace
from datetime import date
from io import BytesIO
from secrets import token_bytes, token_hex
from typing import Any
from uuid import UUID, uuid4
from zipfile import ZipFile

import httpx
import sqlalchemy as sa
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from fido2 import cbor
from sqlalchemy import Engine, text

from database.connection import maintenance_url
from database.invite import authenticators, give_access, hosted_issuer
from database.models import (
    AccountRow,
    Confirmation,
    Identity,
    Observation,
    Owner,
    Passkey,
    PasskeySession,
)

READS = (
    "accounts",
    "overview",
    "cash-flow",
    "transactions",
    "connections",
    "connections/links",
)
# The same statements as in docs/deployment.md, Reset a lost authenticator.
RESET = (
    "DELETE FROM auth.mfa_factors WHERE user_id = :id",
    "DELETE FROM auth.webauthn_credentials WHERE user_id = :id",
    "DELETE FROM auth.sessions WHERE user_id = :id",
    # Nobody signs in with one. Only somebody who stole a session would set it.
    "UPDATE auth.users SET encrypted_password = NULL WHERE id = :id",
)


def check(passed: bool, what: str) -> None:
    if not passed:
        raise AssertionError(what)
    print(f"✓ {what}", flush=True)


def one_time_code(secret: str) -> str:
    """The code an authenticator app shows now, from RFC 6238."""
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    digest = hmac.digest(key, struct.pack(">Q", int(time.time()) // 30), hashlib.sha1)
    start = digest[-1] & 15
    number = int.from_bytes(digest[start : start + 4]) & 0x7FFFFFFF
    return f"{number % 1_000_000:06}"


def base64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class Device:
    """Makes and uses one passkey like a phone, at the address that Supabase names."""

    def __init__(self) -> None:
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.credential = token_bytes(20)

    def _answer(
        self, kind: str, options: dict[str, Any], address: str, more: bytes = b""
    ) -> tuple[bytes, bytes]:
        page = {
            "type": f"webauthn.{kind}",
            "challenge": options["challenge"],
            "origin": f"https://{address}",
            "crossOrigin": False,
        }
        # The person is there and was recognized, and a new passkey follows or not.
        flags = 0x01 | 0x04 | (0x40 if more else 0)
        data = hashlib.sha256(address.encode()).digest() + bytes([flags]) + bytes(4)
        return json.dumps(page).encode(), data + more

    def make(self, options: dict[str, Any]) -> dict[str, Any]:
        public = self.key.public_key().public_numbers()
        x, y = (number.to_bytes(32) for number in (public.x, public.y))
        # An elliptic curve key for ES256 on P-256, as devices write it (COSE).
        key = cbor.encode({1: 2, 3: -7, -1: 1, -2: x, -3: y})
        size = len(self.credential).to_bytes(2)
        new = bytes(16) + size + self.credential + key
        page, data = self._answer("create", options, options["rp"]["id"], new)
        made = cbor.encode({"fmt": "none", "attStmt": {}, "authData": data})
        return self._credential(clientDataJSON=page, attestationObject=made)

    def use(self, options: dict[str, Any], user: UUID) -> dict[str, Any]:
        page, data = self._answer("get", options, options["rpId"])
        signed = data + hashlib.sha256(page).digest()
        signature = self.key.sign(signed, ec.ECDSA(hashes.SHA256()))
        return self._credential(
            clientDataJSON=page,
            authenticatorData=data,
            signature=signature,
            # Supabase gave the device the ID as text.
            userHandle=str(user).encode(),
        )

    def _credential(self, **response: bytes) -> dict[str, Any]:
        name = base64url(self.credential)
        answer = {key: base64url(value) for key, value in response.items()}
        return {"id": name, "rawId": name, "type": "public-key", "response": answer}


@dataclass
class Person:
    id: UUID
    email: str
    owner: UUID | None = None
    account: UUID = field(default_factory=uuid4)
    token: str = ""
    factor: str = ""
    setup_key: str = ""


class Environment:
    def __init__(self, auth: str, api: str, publishable: str, secret: str) -> None:
        self.auth = httpx.Client(base_url=auth, timeout=30)
        self.api = httpx.Client(base_url=api, timeout=30)
        self.publishable, self.secret = publishable, secret

    def sign_in_server(
        self, method: str, path: str, token: str = "", body: Any = None
    ) -> httpx.Response:
        headers = {"apikey": self.publishable}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return self.auth.request(method, path, headers=headers, json=body)

    def administer(self, method: str, path: str, body: Any = None) -> dict[str, Any]:
        response = self.auth.request(
            method, f"/admin/{path}", headers={"apikey": self.secret}, json=body
        )
        response.raise_for_status()
        return dict(response.json())

    def private(
        self, person: Person, method: str, path: str, body: Any = None
    ) -> httpx.Response:
        headers = {"Authorization": f"Bearer {person.token}"}
        return self.api.request(method, f"/v1/{path}", headers=headers, json=body)

    def email_step(self, person: Person) -> str:
        """Sign in with an email code. Asking as administrator sends no email."""
        link = {"type": "magiclink", "email": person.email}
        code = self.administer("POST", "generate_link", link)["email_otp"]
        # Until someone has an authenticator, this code alone is enough to add one.
        if len(code) < 8:
            raise AssertionError("An emailed code needs at least 8 digits")
        body = {"type": "email", "email": person.email, "token": code}
        response = self.sign_in_server("POST", "/verify", body=body)
        response.raise_for_status()
        return str(response.json()["access_token"])

    def unchecked(self, path: str, body: dict[str, Any]) -> httpx.Response:
        """As administrator, who needs no check for robots, so only the rest counts."""
        return self.auth.post(path, headers={"apikey": self.secret}, json=body)

    def password_step(self, person: Person, password: str) -> httpx.Response:
        body = {"email": person.email, "password": password}
        return self.unchecked("/token?grant_type=password", body)

    def add_authenticator(self, token: str) -> httpx.Response:
        body = {"factor_type": "totp", "friendly_name": token_hex(4), "issuer": "aadaa"}
        return self.sign_in_server("POST", "/factors", token, body)

    def enter_code(self, person: Person, token: str) -> None:
        """Enter a new authenticator code in a session, which gets a new token."""
        path = f"/factors/{person.factor}"
        challenge = self.sign_in_server("POST", f"{path}/challenge", token)
        challenge.raise_for_status()
        body = {
            "challenge_id": challenge.json()["id"],
            "code": one_time_code(person.setup_key),
        }
        verified = self.sign_in_server("POST", f"{path}/verify", token, body)
        verified.raise_for_status()
        person.token = str(verified.json()["access_token"])

    def first_sign_in(self, person: Person) -> None:
        token = self.email_step(person)
        added = self.add_authenticator(token)
        added.raise_for_status()
        factor = added.json()
        person.factor, person.setup_key = factor["id"], factor["totp"]["secret"]
        self.enter_code(person, token)


def check_settings(env: Environment) -> bool:
    """Whether passkeys are on."""
    response = env.sign_in_server("GET", "/settings")
    response.raise_for_status()
    settings = response.json()
    check(settings["disable_signup"] is True, "Nobody can sign up")
    ways = [name for name, on in settings["external"].items() if on]
    check(ways == ["email"], "Email is the only way to sign in")
    check(not settings["mailer_autoconfirm"], "An email address must be confirmed")
    return bool(settings.get("passkeys_enabled"))


def check_robots(env: Environment) -> None:
    """Try both ways in like a script would, for an address without an account."""
    body = {"email": f"nobody-{token_hex(6)}@example.com", "create_user": False}
    answers = [
        env.sign_in_server("POST", "/otp", body=body),
        env.sign_in_server("POST", "/passkeys/authentication/options", body={}),
    ]
    refused = [a.json().get("error_code") == "captcha_failed" for a in answers]
    if refused[0]:
        # Without passkeys the second one is refused for that.
        passkeys_off = answers[1].json().get("error_code") == "passkey_disabled"
        check(
            refused[1] or passkeys_off,
            "Only a person can ask for a code or use a passkey",
        )
    else:
        # Anything else, such as too many tries, says nothing about it.
        known = answers[0].json().get("error_code") == "otp_disabled"
        check(known, "The robot check could be looked at")
        print("- The robot check is off")


def check_sign_in(env: Environment, person: Person) -> None:
    person.token = env.email_step(person)
    refused = env.private(person, "GET", "accounts").status_code
    check(refused == 403, "An email code alone opens no data")
    env.first_sign_in(person)
    refused = env.private(person, "GET", "accounts").status_code
    check(refused == 401, "A signed-in person without access gets nothing")


def check_isolation(env: Environment, first: Person, second: Person) -> None:
    today = date.today().isoformat()
    for person in (first, second):
        opening = {"amount": "10.25", "as_of": today}
        body = {
            "request_id": str(person.account),
            "name": f"Test {person.account}",
            "kind": "checking",
            "currency": "USD",
            "opening_balance": opening,
        }
        created = env.private(person, "POST", "accounts", body)
        check(created.status_code == 201, "A person can add an account")
    for person, other in ((first, second), (second, first)):
        answers = [env.private(person, "GET", path) for path in READS]
        check(all(a.status_code == 200 for a in answers), "A person can read their own")
        check(str(person.account) in answers[0].text, "Their account is there")
        seen = "".join(a.text for a in answers)
        check(str(other.account) not in seen, "The other person's account is not")
        path = f"accounts/{other.account}"
        entry = {
            "request_id": str(uuid4()),
            "currency": "USD",
            "amount": "1",
            "as_of": today,
        }
        attempts = [
            env.private(person, "GET", path),
            env.private(person, "GET", f"{path}/balances"),
            env.private(person, "PATCH", path, {"name": "Taken"}),
            env.private(person, "POST", f"{path}/archive", {"archived": True}),
            env.private(person, "POST", f"{path}/balances", entry),
        ]
        check(
            [a.status_code for a in attempts] == [404] * len(attempts),
            "The other person's account cannot be opened or changed",
        )
    for person in (first, second):
        account = env.private(person, "GET", f"accounts/{person.account}").json()
        balances = env.private(person, "GET", f"accounts/{person.account}/balances")
        check(
            account["name"] == f"Test {person.account}"
            and account["archived_at"] is None
            and balances.text.count('"amount"') == 1,
            "Nothing changed after those attempts",
        )


def check_password(env: Environment, person: Person) -> str:
    """Whoever steals a session can set a password, which must not open anything."""
    password = token_hex(16)
    env.administer("PUT", f"users/{person.id}", {"password": password})
    begun = env.password_step(person, password)
    begun.raise_for_status()
    thief = replace(person)
    env.enter_code(thief, begun.json()["access_token"])
    refused = env.private(thief, "GET", "accounts").status_code
    check(refused == 401, "A password opens no data, not even with an authenticator")
    return password


def check_recovery(env: Environment, admin: Engine, person: Person) -> None:
    for change, expected in (("-", 401), ("+", 200)):
        with admin.begin() as conn:
            moved = f"created_at = created_at {change} interval '7 days'"
            conn.execute(
                text(f"UPDATE auth.sessions SET {moved} WHERE user_id = :id"),
                {"id": person.id},
            )
        answer = env.private(person, "GET", "accounts").status_code
        check(answer == expected, "A session ends after 7 days, and not before")
    password = check_password(env, person)
    stolen = env.email_step(person)
    refused = env.add_authenticator(stolen).status_code
    check(refused in (401, 403), "An email code alone cannot add an authenticator")
    # Setting a password ended the earlier session, and the reset has to end a live one.
    env.enter_code(person, stolen)
    opened = env.private(person, "GET", "accounts").status_code
    check(opened == 200, "The person is signed in before the reset")
    with admin.begin() as conn:
        for statement in RESET:
            conn.execute(text(statement), {"id": person.id})
    ended = env.private(person, "GET", "accounts").status_code
    check(ended == 401, "A reset ends every session at once")
    begun = env.password_step(person, password)
    check(begun.status_code == 400, "A reset removes a password")
    env.first_sign_in(person)
    opened = env.private(person, "GET", "accounts").status_code
    check(opened == 200, "After a reset the person can set up again")


def check_export(env: Environment, person: Person, other: Person) -> None:
    """The person has just set up again, so their authenticator is new."""

    def ask() -> dict[str, str]:
        asked = env.private(person, "POST", "me/confirmations", {"action": "export"})
        asked.raise_for_status()
        return {"confirmation_id": asked.json()["id"]}

    asked = ask()
    env.enter_code(person, person.token)
    refused = env.private(person, "POST", "me/export", asked).status_code
    check(refused == 403, "A session cannot confirm with an authenticator it added")
    env.enter_code(person, env.email_step(person))
    # Supabase reports whole seconds, so let the code of this sign-in become older.
    time.sleep(1.5)
    asked = ask()
    refused = env.private(person, "POST", "me/export", asked).status_code
    check(refused == 403, "An export needs a new code")
    env.enter_code(person, person.token)
    answer = env.private(person, "POST", "me/export", asked)
    again = env.private(person, "POST", "me/export", asked).status_code
    check((answer.status_code, again) == (200, 403), "A new code allows one export")
    with ZipFile(BytesIO(answer.content)) as archive:
        exported = b"".join(archive.read(name) for name in archive.namelist())
    check(
        str(person.account).encode() in exported
        and str(other.account).encode() not in exported,
        "It holds their own data and nothing of the other person",
    )


def check_passkeys(env: Environment, admin: Engine, person: Person) -> None:
    """Supabase accepts any passkey of the account. Our API must insist on a code."""
    device = Device()

    def add() -> str:
        begun = env.sign_in_server(
            "POST", "/passkeys/registration/options", person.token, {}
        )
        begun.raise_for_status()
        made = env.sign_in_server(
            "POST",
            "/passkeys/registration/verify",
            person.token,
            {
                "challenge_id": begun.json()["challenge_id"],
                "credential": device.make(begun.json()["options"]),
            },
        )
        made.raise_for_status()
        return str(made.json()["id"])

    def sign_in() -> tuple[Person, httpx.Response]:
        path = "/passkeys/authentication"
        begun = env.unchecked(f"{path}/options", {})
        begun.raise_for_status()
        proof = device.use(begun.json()["options"], person.id)
        body = {"challenge_id": begun.json()["challenge_id"], "credential": proof}
        opened = env.sign_in_server("POST", f"{path}/verify", body=body)
        if not opened.is_success:
            return person, opened
        visitor = replace(person, token=str(opened.json()["access_token"]))
        answer = proof["response"]
        body = {
            "credential_id": proof["id"],
            "authenticator_data": answer["authenticatorData"],
            "client_data": answer["clientDataJSON"],
            "signature": answer["signature"],
        }
        return visitor, env.private(visitor, "POST", "auth/passkey", body)

    passkey = add()
    visitor, proven = sign_in()
    refused = env.private(visitor, "GET", "accounts").status_code
    check(
        (proven.status_code, refused) == (401, 401),
        "A passkey that no code allowed opens no data",
    )
    # A code counts once, and Supabase reports whole seconds.
    time.sleep(1.5)
    asked = env.private(person, "POST", "me/confirmations", {"action": "add_passkey"})
    asked.raise_for_status()
    body = {"passkey_id": passkey, "confirmation_id": asked.json()["id"]}
    refused = env.private(person, "POST", "me/passkeys", body).status_code
    env.enter_code(person, person.token)
    allowed = env.private(person, "POST", "me/passkeys", body).status_code
    check((refused, allowed) == (403, 204), "A new code allows one passkey")
    visitor, proven = sign_in()
    opened = env.private(visitor, "GET", "accounts").status_code
    check((proven.status_code, opened) == (204, 200), "It opens the person's data")
    removed = env.private(person, "DELETE", f"me/passkeys/{passkey}").status_code
    ended = env.private(visitor, "GET", "accounts").status_code
    check((removed, ended) == (204, 401), "Removing it ends what it opened at once")
    with admin.begin() as conn:
        for statement in RESET:
            conn.execute(text(statement), {"id": person.id})
    _, begun = sign_in()
    check(begun.is_client_error, "A reset removes passkeys")


def remove(env: Environment, admin: Engine, people: list[Person]) -> bool:
    """Delete everything this run added. Name what is left instead of raising, so that
    the failure that came first stays visible."""
    owners = [person.owner for person in people if person.owner]
    done = True
    try:
        with admin.begin() as conn:
            for table in (
                PasskeySession,
                Passkey,
                Confirmation,
                Observation,
                AccountRow,
                Identity,
            ):
                conn.execute(sa.delete(table).where(table.owner_id.in_(owners)))
            conn.execute(sa.delete(Owner).where(Owner.id.in_(owners)))
    except sa.exc.SQLAlchemyError:
        done = False
        print(f"✗ Delete these test owners: {', '.join(map(str, owners))}")
    for person in people:
        try:
            env.administer("DELETE", f"users/{person.id}")
        except httpx.HTTPError:
            done = False
            print(f"✗ Delete {person.email} under Authentication → Users")
    return done


def run(env: Environment, admin: Engine, issuer: str) -> None:
    passkeys = check_settings(env)
    check_robots(env)
    demo = env.api.get("/v1/demo/overview").status_code
    check(demo == 503, "The private API has no demo data")
    people: list[Person] = []
    try:
        for _ in range(2):
            # Resend accepts and discards mail for this address.
            email = f"delivered+aadaa-{token_hex(6)}@resend.dev"
            body = {"email": email, "email_confirm": True}
            user = env.administer("POST", "users", body)
            people.append(Person(UUID(user["id"]), email))
        first, second = people
        for person in people:
            check_sign_in(env, person)
            with admin.begin() as conn:
                authenticators(conn, person.id)
                person.owner = give_access(conn, issuer, person.id)
        check_isolation(env, first, second)
        check_recovery(env, admin, first)
        check_export(env, first, second)
        if passkeys:
            check_passkeys(env, admin, first)
        else:
            print("Passkeys are off in Supabase, so they were not tried", flush=True)
        left = env.private(second, "POST", "auth/sign-out").status_code
        ended = env.private(second, "GET", "accounts").status_code
        check((left, ended) == (204, 401), "Signing out ends the session at once")
    finally:
        removed = remove(env, admin, people)
    check(removed, "The test users are deleted")


def main() -> None:
    issuer = hosted_issuer()
    publishable = os.environ["SUPABASE_PUBLISHABLE_KEY"]
    secret = os.environ["SUPABASE_SECRET_KEY"]
    env = Environment(issuer, os.environ["API_BASE_URL"], publishable, secret)
    # The Data API would be a second way to the tables, past our own checks.
    rest = issuer.removesuffix("/auth/v1") + "/rest/v1/accounts"
    answer = httpx.get(rest, headers={"apikey": publishable}, timeout=30)
    check(not answer.is_success, "Supabase's Data API gives no data")
    run(env, sa.create_engine(maintenance_url(), hide_parameters=True), issuer)


if __name__ == "__main__":
    try:
        main()
    except AssertionError as failed:
        sys.exit(f"✗ {failed}")
    except httpx.HTTPStatusError as error:
        # The address and status only. A body can hold a code or a token.
        sys.exit(f"✗ {error.request.url.path} answered {error.response.status_code}")
    except httpx.TransportError as error:
        sys.exit(f"✗ {error.request.url.host} could not be reached")
