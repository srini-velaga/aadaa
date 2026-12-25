"""Sealing bank tokens with a key that stays at Google."""

import logging
from base64 import b64encode
from uuid import UUID

import httpx
import pytest
from fake_kms import KEY, FakeKms

from database.credentials import KeyRing, KeyUnavailable, Unreadable
from database.kms import KmsKey, keys_from_env

OWNER, CONNECTION = UUID(int=1), UUID(int=2)
TOKEN = "access-sandbox-synthetic"
DOWN = httpx.ConnectTimeout("synthetic")


def test_a_sealed_token_opens_only_for_its_own_connection() -> None:
    kms = FakeKms()
    key = kms.key()
    key_id, sealed = key.seal(TOKEN, OWNER, CONNECTION)
    assert key_id == KEY and TOKEN.encode() not in sealed
    assert key.open(key_id, sealed, OWNER, CONNECTION) == TOKEN
    changed = sealed[:-1] + bytes([sealed[-1] ^ 1])
    for args in (
        (key_id, sealed, UUID(int=9), CONNECTION),
        (key_id, sealed, OWNER, UUID(int=9)),
        (key_id, changed, OWNER, CONNECTION),
        (key_id, b"", OWNER, CONNECTION),
    ):
        with pytest.raises(Unreadable):
            key.open(*args)


def test_a_token_of_another_key_is_not_sent_to_google() -> None:
    kms = FakeKms()
    with pytest.raises(Unreadable):
        kms.key().open("k1", b"sealed by the old key", OWNER, CONNECTION)
    assert not kms.requests


@pytest.mark.parametrize("failure", [DOWN, 429, 500, 503])
def test_one_failure_is_tried_again(failure: int | Exception) -> None:
    kms = FakeKms()
    kms.failures = [failure]
    sealed = kms.key().seal(TOKEN, OWNER, CONNECTION)
    kms.failures = [failure]
    assert kms.key().open(*sealed, OWNER, CONNECTION) == TOKEN


@pytest.mark.parametrize(
    "failures, reason, temporary",
    [
        ([DOWN, DOWN], "ConnectTimeout", True),
        ([503, 503], "HTTP 503", True),
        ([403], "HTTP 403", False),
        ([400], "HTTP 400", False),
    ],
)
def test_a_key_that_cannot_be_used_is_not_an_unreadable_token(
    failures: list[int | Exception], reason: str, temporary: bool
) -> None:
    kms = FakeKms()
    sealed = kms.key().seal(TOKEN, OWNER, CONNECTION)
    kms.failures = list(failures)
    with pytest.raises(KeyUnavailable) as error:
        kms.key().open(*sealed, OWNER, CONNECTION)
    assert (str(error.value), error.value.temporary) == (reason, temporary)
    assert not kms.failures


def test_a_token_that_would_not_open_again_is_refused() -> None:
    """Nothing here could end that access at the bank later."""

    class Broken(FakeKms):
        def answer(self, request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith(":encrypt"):
                wrong = b64encode(b"damaged on the way").decode()
                return httpx.Response(200, json={"ciphertext": wrong})
            return super().answer(request)

    with pytest.raises(KeyUnavailable):
        Broken().key().seal(TOKEN, OWNER, CONNECTION)


def test_errors_and_logs_show_no_token(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    kms = FakeKms()
    kms.key().seal(TOKEN, OWNER, CONNECTION)
    kms.failures = [DOWN, DOWN]
    with pytest.raises(KeyUnavailable) as error:
        kms.key().seal(TOKEN, OWNER, CONNECTION)
    assert error.value.__cause__ is None and error.value.__context__ is None
    encoded = b64encode(TOKEN.encode()).decode()
    for secret in (TOKEN, encoded, "synthetic-google"):
        assert secret not in caplog.text


def test_the_key_at_google_comes_before_one_in_the_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("BANK_TOKEN_KMS_KEY", raising=False)
    monkeypatch.delenv("BANK_TOKEN_KEYS", raising=False)
    with pytest.raises(KeyError):
        keys_from_env()
    monkeypatch.setenv("BANK_TOKEN_KEYS", "k1:" + b64encode(b"k" * 32).decode())
    assert isinstance(keys_from_env(), KeyRing)
    monkeypatch.setenv("BANK_TOKEN_KMS_KEY", KEY)
    assert isinstance(keys_from_env(), KmsKey)


@pytest.mark.parametrize("name", ["", "bank-tokens", f"{KEY}/cryptoKeyVersions/1"])
def test_anything_but_the_full_name_of_a_key_is_refused(name: str) -> None:
    with pytest.raises(ValueError):
        KmsKey(name)
