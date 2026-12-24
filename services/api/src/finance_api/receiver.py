"""The webhook receiver as its own service: uvicorn finance_api.receiver:app.

It shares the API's image, but gets neither the private login nor BANK_TOKEN_KEYS.
"""

import os

from providers.plaid_http import plaid_from_env

from database.connection import service_engine
from database.provision_worker import RECEIVER

from .webhooks import create_receiver

app = create_receiver(
    service_engine(RECEIVER, os.environ["WEBHOOK_DB_PASSWORD"]),
    plaid_from_env().webhook_key,
)
