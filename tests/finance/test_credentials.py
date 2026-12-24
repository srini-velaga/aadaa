"""Sealing the tokens that open a bank connection."""

from base64 import b64encode
from uuid import UUID

import pytest

from database.credentials import KeyRing, Unreadable

OWNER, CONNECTION = UUID(int=1), UUID(int=2)
TOKEN = "access-sandbox-synthetic"
OLD, NEW = b64encode(b"o" * 32).decode(), b64encode(b"n" * 32).decode()


def test_a_sealed_token_opens_only_for_its_own_connection() -> None:
    ring = KeyRing.parse(f"old:{OLD}")
    key_id, sealed = ring.seal(TOKEN, OWNER, CONNECTION)
    assert TOKEN.encode() not in sealed
    assert ring.open(key_id, sealed, OWNER, CONNECTION) == TOKEN
    assert ring.seal(TOKEN, OWNER, CONNECTION)[1] != sealed
    changed = sealed[:-1] + bytes([sealed[-1] ^ 1])
    for args in (
        (key_id, sealed, UUID(int=9), CONNECTION),
        (key_id, sealed, OWNER, UUID(int=9)),
        (key_id, changed, OWNER, CONNECTION),
        (key_id, b"", OWNER, CONNECTION),
        ("other", sealed, OWNER, CONNECTION),
    ):
        with pytest.raises(Unreadable):
            ring.open(*args)


def test_a_new_key_seals_while_the_old_one_still_opens() -> None:
    before = KeyRing.parse(f"old:{OLD}").seal(TOKEN, OWNER, CONNECTION)
    ring = KeyRing.parse(f"new:{NEW},old:{OLD}")
    assert ring.open(*before, OWNER, CONNECTION) == TOKEN
    assert ring.seal(TOKEN, OWNER, CONNECTION)[0] == "new"


@pytest.mark.parametrize(
    "text",
    ["", "old", f":{OLD}", "old:not base64", "old:c2hvcnQ=", f"a:{OLD},a:{NEW}"],
)
def test_unusable_keys_are_refused_without_quoting_them(text: str) -> None:
    with pytest.raises(ValueError) as error:
        KeyRing.parse(text)
    assert OLD not in str(error.value) and error.value.__cause__ is None


def test_keys_stay_out_of_reprs() -> None:
    ring = KeyRing.parse(f"old:{OLD}")
    assert "oooo" not in repr(ring) and OLD not in repr(ring)
