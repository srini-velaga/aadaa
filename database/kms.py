"""Seal bank tokens with a key in Google Cloud KMS. See ADR 0021.

https://docs.cloud.google.com/kms/docs/reference/rest/v1/projects.locations.keyRings.cryptoKeys
"""

import os
import re
import time
from base64 import b64decode, b64encode
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from uuid import UUID

import httpx

from database.credentials import (
    KeyRing,
    KeyUnavailable,
    TokenKeys,
    Unreadable,
    place,
)

API = "https://cloudkms.googleapis.com/v1"
NAME = re.compile(r"projects/[^/:]+/locations/[^/:]+/keyRings/[^/:]+/cryptoKeys/[^/:]+")
# Google gives a service's own access token to code that runs inside it.
TOKEN = (
    "http://metadata.google.internal/computeMetadata/v1/"
    "instance/service-accounts/default/token"
)


def service_token(client: httpx.Client) -> str:
    answer = client.get(TOKEN, headers={"Metadata-Flavor": "Google"})
    answer.raise_for_status()
    return str(answer.json()["access_token"])


@dataclass(frozen=True)
class KmsKey:
    """One symmetric key, which never leaves Google. Its versions share this name."""

    # projects/PROJECT/locations/REGION/keyRings/RING/cryptoKeys/KEY
    name: str
    # Short, because a request to the API waits for it, sometimes in a transaction.
    client: httpx.Client = field(
        default_factory=lambda: httpx.Client(timeout=5, trust_env=False)
    )
    sign_in: Callable[[httpx.Client], str] = field(default=service_token, repr=False)
    pause: float = 0.5

    def __post_init__(self) -> None:
        if not NAME.fullmatch(self.name):
            raise ValueError("Expected the full name of a KMS key")

    def seal(
        self, token: str, owner_id: UUID, connection_id: UUID
    ) -> tuple[str, bytes]:
        """Return the key's name and the encrypted token."""
        text = token.encode()
        try:
            sealed = self._ask(
                "encrypt", "ciphertext", owner_id, connection_id, plaintext=text
            )
            # Nobody could end the access at the bank with a token that does not open.
            opened = self.open(self.name, sealed, owner_id, connection_id)
        except Unreadable:
            opened = ""
        if opened != token:
            raise KeyUnavailable("A sealed token did not open again")
        return self.name, sealed

    def open(
        self, key_id: str, sealed: bytes, owner_id: UUID, connection_id: UUID
    ) -> str:
        if key_id != self.name:
            raise Unreadable
        opened = self._ask(
            "decrypt", "plaintext", owner_id, connection_id, ciphertext=sealed
        )
        return opened.decode()

    def _ask(
        self,
        action: str,
        wanted: str,
        owner_id: UUID,
        connection_id: UUID,
        **body: bytes,
    ) -> bytes:
        body["additionalAuthenticatedData"] = place(owner_id, connection_id)
        encoded = {name: b64encode(value).decode() for name, value in body.items()}
        for last in (False, True):
            try:
                response = self.client.post(
                    f"{API}/{self.name}:{action}",
                    json=encoded,
                    headers={"Authorization": f"Bearer {self.sign_in(self.client)}"},
                )
                response.raise_for_status()
                return b64decode(response.json()[wanted], validate=True)
            except httpx.HTTPStatusError as error:
                failure = _failure(error.response)
            except httpx.TransportError as error:
                failure = KeyUnavailable(type(error).__name__, temporary=True)
            except ValueError, KeyError:
                failure = KeyUnavailable("Not the expected answer")
            if last or not (isinstance(failure, KeyUnavailable) and failure.temporary):
                break
            time.sleep(self.pause)
        # Outside of the handlers, so that the request is not kept with it.
        raise failure


def _failure(response: httpx.Response) -> KeyUnavailable | Unreadable:
    code = response.status_code
    if code == httpx.codes.BAD_REQUEST:
        # A version that is disabled or waits to be destroyed also answers 400, and
        # its tokens open again once it is restored.
        with suppress(ValueError, KeyError, TypeError):
            if response.json()["error"]["status"] == "INVALID_ARGUMENT":
                return Unreadable()
    temporary = code == httpx.codes.TOO_MANY_REQUESTS or code >= 500
    return KeyUnavailable(f"HTTP {code}", temporary)


def keys_from_env() -> TokenKeys:
    """Use the key at Google if there is one, as wherever this is hosted."""
    name = os.getenv("BANK_TOKEN_KMS_KEY")
    return KmsKey(name) if name else KeyRing.from_env()
