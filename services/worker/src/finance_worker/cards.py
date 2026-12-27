"""Refresh the public list of credit cards once a week. See ADR 0046."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime

from providers.card_list import CardListUnavailable, read_cards
from service_runtime.logs import describe
from sqlalchemy import Engine

from database.card_list import claim_refresh, list_is_old, save_cards

logger = logging.getLogger(__name__)


def refresh_cards(engine: Engine, download: Callable[[], bytes]) -> None:
    """Do nothing unless the list is due. A failure is logged and never raised.

    The last good list stays until a whole new one is stored.
    """
    try:
        with engine.begin() as conn:
            if not claim_refresh(conn):
                return
        try:
            cards = read_cards(download())
        except CardListUnavailable as error:
            with engine.begin() as conn:
                old = list_is_old(conn)
            # Only an error sends an email, and a short outage repairs itself.
            level = logging.ERROR if old else logging.WARNING
            logger.log(level, "Could not fetch the card list: %s", describe(error))
            return
        with engine.begin() as conn:
            save_cards(conn, cards, datetime.now(UTC).date())
    except Exception as error:
        logger.error("Could not refresh the card list: %s", describe(error))
    else:
        logger.info("The card list has %s cards", len(cards))
