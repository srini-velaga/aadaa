"""Encrypt and store the tokens that open bank connections. See ADR 0021."""

import os
from base64 import b64decode
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol, Self
from uuid import UUID

import sqlalchemy as sa
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import Connection, select

from database.models import ConnectionCredential

NONCE = 12


class Unreadable(Exception):
    """The stored token was changed or moved, or its key is missing."""


class KeyUnavailable(Exception):
    """The key could not be used now. The stored token may be fine.

    The reason never holds anything secret, so it can be logged.
    """

    def __init__(self, reason: str, temporary: bool = False) -> None:
        super().__init__(reason)
        # Waiting may help. Otherwise somebody has to repair the key or its roles.
        self.temporary = temporary


class TokenKeys(Protocol):
    def seal(
        self, token: str, owner_id: UUID, connection_id: UUID
    ) -> tuple[str, bytes]:
        """Return the key's ID and the encrypted token."""

    def open(
        self, key_id: str, sealed: bytes, owner_id: UUID, connection_id: UUID
    ) -> str: ...


@dataclass(frozen=True)
class KeyRing:
    """AES-256-GCM keys by ID, for development. New tokens use the current one."""

    keys: Mapping[str, bytes] = field(repr=False)
    current: str

    @classmethod
    def parse(cls, text: str) -> Self:
        """Read "id:base64,older-id:base64". The first key is the current one."""
        keys: dict[str, bytes] = {}
        for entry in text.split(","):
            key_id, _, encoded = entry.strip().partition(":")
            try:
                key = b64decode(encoded, validate=True)
            except ValueError:
                key = b""
            if not key_id or key_id in keys or len(key) != 32:
                raise ValueError("Expected ID:KEY pairs with 32 bytes in Base64")
            keys[key_id] = key
        return cls(keys, next(iter(keys)))

    @classmethod
    def from_env(cls) -> Self:
        return cls.parse(os.environ["BANK_TOKEN_KEYS"])

    def seal(
        self, token: str, owner_id: UUID, connection_id: UUID
    ) -> tuple[str, bytes]:
        """Return the key's ID and the encrypted token."""
        nonce = os.urandom(NONCE)
        sealed = AESGCM(self.keys[self.current]).encrypt(
            nonce, token.encode(), place(owner_id, connection_id)
        )
        return self.current, nonce + sealed

    def open(
        self, key_id: str, sealed: bytes, owner_id: UUID, connection_id: UUID
    ) -> str:
        key = self.keys.get(key_id)
        if key is None:
            raise Unreadable
        nonce, text = sealed[:NONCE], sealed[NONCE:]
        try:
            opened = AESGCM(key).decrypt(nonce, text, place(owner_id, connection_id))
        except InvalidTag, ValueError:
            raise Unreadable from None
        return opened.decode()


def place(owner_id: UUID, connection_id: UUID) -> bytes:
    """Ties a token to its row, so that a copy in another row does not open."""
    return owner_id.bytes + connection_id.bytes


def store_credential(
    conn: Connection, keys: TokenKeys, owner_id: UUID, connection_id: UUID, token: str
) -> None:
    key_id, sealed = keys.seal(token, owner_id, connection_id)
    conn.execute(
        sa.insert(ConnectionCredential).values(
            owner_id=owner_id,
            connection_id=connection_id,
            key_id=key_id,
            sealed=sealed,
        )
    )


def forget_credential(conn: Connection, owner_id: UUID, connection_id: UUID) -> None:
    """Delete the token once access has ended. Nobody can use that access after it."""
    conn.execute(
        sa.delete(ConnectionCredential).where(
            ConnectionCredential.owner_id == owner_id,
            ConnectionCredential.connection_id == connection_id,
        )
    )


def load_credential(
    conn: Connection, keys: TokenKeys, owner_id: UUID, connection_id: UUID
) -> str:
    """Return the token. Wrap it in a Secret at once, so that no log can show it."""
    row = conn.execute(
        select(ConnectionCredential.key_id, ConnectionCredential.sealed).where(
            ConnectionCredential.owner_id == owner_id,
            ConnectionCredential.connection_id == connection_id,
        )
    ).one_or_none()
    if row is None:
        raise Unreadable
    return keys.open(row.key_id, row.sealed, owner_id, connection_id)
