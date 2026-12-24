"""Pack, encrypt and store a synthetic copy, without a database or Google."""

import base64
import hashlib

import httpx
import pyrage
import pytest

from database.backup import seal, store
from database.restore import new_key, open_copy, public_half, rows

COPY = {"public/owners.csv": b"id\nsynthetic-owner\n", "taken-at.txt": b"2026-01-01"}


def test_only_the_private_key_opens_a_copy() -> None:
    key, other = (pyrage.x25519.Identity.generate() for _ in range(2))
    sealed = seal(COPY, str(key.to_public()))
    assert b"synthetic-owner" not in sealed and b"owners.csv" not in sealed
    assert open_copy(sealed, str(key)) == COPY
    with pytest.raises(ValueError, match="does not open"):
        open_copy(sealed, str(other))
    with pytest.raises(ValueError, match="does not open"):
        open_copy(sealed[:-20], str(key))
    # The job is given the public half only, and refuses the other one.
    with pytest.raises(pyrage.RecipientError):
        seal(COPY, str(key))


def test_a_long_field_can_be_read() -> None:
    assert rows(b"id,lines\n1," + b"7" * 200_000 + b"\n")[0]["lines"] == "7" * 200_000


def test_a_new_key_counts_only_once_it_was_saved(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    pasted: list[str] = []

    def paste(_: str) -> str:
        shown = capsys.readouterr().out
        (key,) = [w for w in shown.split() if w.startswith("AGE-SECRET-KEY-")]
        pasted.append(key)
        return f" {key}\n"

    monkeypatch.setattr("database.restore.getpass", paste)
    new_key()
    shown = capsys.readouterr().out
    assert public_half(pasted[0]) in shown
    assert "AGE-SECRET-KEY-" not in shown
    monkeypatch.setattr("database.restore.getpass", lambda _: "something else")
    with pytest.raises(SystemExit, match="not the same"):
        new_key()
    assert "age1" not in capsys.readouterr().out


def google(status: int = 200, checksum: str | None = None) -> httpx.Client:
    stored = {}

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.host == "metadata.google.internal":
            assert request.headers["Metadata-Flavor"] == "Google"
            return httpx.Response(200, json={"access_token": "synthetic"})
        assert request.headers["Authorization"] == "Bearer synthetic"
        assert request.url.path == "/upload/storage/v1/b/synthetic-backups/o"
        # Without this, a second upload could replace a copy.
        assert request.url.params["ifGenerationMatch"] == "0"
        stored[request.url.params["name"]] = request.content
        found = base64.b64encode(hashlib.md5(request.content).digest()).decode()
        return httpx.Response(status, json={"md5Hash": checksum or found})

    return httpx.Client(transport=httpx.MockTransport(answer))


def test_a_copy_is_stored_once_and_compared() -> None:
    store(google(), "synthetic-backups", "one.age", b"sealed")
    for client in (google(412), google(403), google(503)):
        with pytest.raises(httpx.HTTPStatusError):
            store(client, "synthetic-backups", "one.age", b"sealed")
    with pytest.raises(RuntimeError, match="differs"):
        store(google(checksum="other"), "synthetic-backups", "one.age", b"sealed")
