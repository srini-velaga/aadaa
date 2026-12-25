"""Open the stored bank tokens for the worker's jobs. See ADR 0021."""

from uuid import UUID

from providers.contracts import Provider, Secret
from sqlalchemy import Engine

from database.connection import owner_transaction
from database.credentials import TokenKeys, load_credential

from .jobs import Access


def stored_access(engine: Engine, provider: Provider, keys: TokenKeys) -> Access:
    def access(owner_id: UUID, connection_id: UUID) -> tuple[Provider, Secret]:
        with owner_transaction(engine, owner_id) as conn:
            token = load_credential(conn, keys, owner_id, connection_id)
        return provider, Secret(token)

    return access
