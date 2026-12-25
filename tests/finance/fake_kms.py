"""A stand-in for Google Cloud KMS, reached through httpx."""

import json
import os
from base64 import b64decode, b64encode

import httpx
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from database.kms import KmsKey

KEY = "projects/synthetic/locations/us-east5/keyRings/aadaa/cryptoKeys/bank-tokens"


class FakeKms:
    def __init__(self) -> None:
        self._key = AESGCM(AESGCM.generate_key(256))
        self.requests: list[httpx.Request] = []
        # Answers to give before the real ones, a status or an error for each. A
        # disabled version answers 400.
        self.failures: list[int | Exception] = []

    def answer(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "metadata.google.internal":
            assert request.headers["Metadata-Flavor"] == "Google"
            return httpx.Response(200, json={"access_token": "synthetic-google"})
        self.requests.append(request)
        assert request.headers["Authorization"] == "Bearer synthetic-google"
        if self.failures:
            failure = self.failures.pop(0)
            if isinstance(failure, Exception):
                raise failure
            status = "FAILED_PRECONDITION" if failure == 400 else "SYNTHETIC"
            error = {"code": failure, "status": status}
            return httpx.Response(failure, json={"error": error})
        name, _, action = str(request.url).rpartition(":")
        assert name == f"https://cloudkms.googleapis.com/v1/{KEY}"
        body = json.loads(request.content)
        place = b64decode(body["additionalAuthenticatedData"])
        if action == "encrypt":
            nonce = os.urandom(12)
            text = b64decode(body["plaintext"])
            sealed = nonce + self._key.encrypt(nonce, text, place)
            return httpx.Response(200, json={"ciphertext": b64encode(sealed).decode()})
        assert action == "decrypt"
        sealed = b64decode(body["ciphertext"])
        try:
            text = self._key.decrypt(sealed[:12], sealed[12:], place)
        except InvalidTag, ValueError:
            error = {"code": 400, "status": "INVALID_ARGUMENT"}
            return httpx.Response(400, json={"error": error})
        return httpx.Response(200, json={"plaintext": b64encode(text).decode()})

    def key(self, name: str = KEY) -> KmsKey:
        client = httpx.Client(transport=httpx.MockTransport(self.answer))
        return KmsKey(name, client, pause=0)
