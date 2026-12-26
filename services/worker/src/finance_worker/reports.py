"""Say why a bank did not answer as hoped. See docs/adr/0027-failure-alerts.md."""

import logging
from uuid import UUID

from providers.contracts import (
    ConnectionClosed,
    ProviderUnavailable,
    ReauthRequired,
    SyncRestartRequired,
)
from service_runtime.logs import describe

from database.sync import ConsentWithdrawn, UnknownAccount

logger = logging.getLogger(__name__)
# What a bank or an owner can cause. Any other answer means that Plaid refused our
# request or that we could not read its reply, and waiting does not repair that.
EXPECTED = (
    ProviderUnavailable,
    SyncRestartRequired,
    ReauthRequired,
    ConnectionClosed,
    UnknownAccount,
    ConsentWithdrawn,
)


def report(connection_id: UUID, error: Exception, part: str = "") -> None:
    """Log an error. Only one that somebody has to act on sends an email."""
    level = logging.INFO if isinstance(error, EXPECTED) else logging.ERROR
    logger.log(level, "Connection %s%s: %s", connection_id, part, describe(error))
