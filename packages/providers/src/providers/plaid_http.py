"""Send the adapter's requests to Plaid over HTTPS.

https://plaid.com/docs/api/ documents the hosts and headers.
"""

import os
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

import httpx

from providers.plaid import PlaidProvider, Reply

SANDBOX = "https://sandbox.plaid.com"
# The first request makes Plaid prepare the holdings, which can take a minute or longer:
# https://plaid.com/docs/link/initializing-products/
SLOW: Mapping[str, float] = {"/investments/holdings/get": 90}


@dataclass(frozen=True)
class HttpTransport:
    """Its errors and its repr hold no keys, tokens or bodies."""

    host: str
    client_id: str
    secret: str = field(repr=False)
    client: httpx.Client = field(
        default_factory=lambda: httpx.Client(timeout=10, trust_env=False), repr=False
    )
    # Seconds to wait before each further attempt in a brief outage.
    pauses: Sequence[float] = (0.5, 1)

    def post(self, path: str, body: Mapping[str, object]) -> Reply:
        """No request that the adapter makes does harm when it is repeated."""
        # A worker's run has a time limit. Its next refresh repeats a slow request.
        for pause in () if path in SLOW else self.pauses:
            try:
                reply = self._send(path, body)
                if reply.status < 500:
                    return reply
            except OSError:
                pass
            time.sleep(pause)
        return self._send(path, body)

    def _send(self, path: str, body: Mapping[str, object]) -> Reply:
        headers = {"PLAID-CLIENT-ID": self.client_id, "PLAID-SECRET": self.secret}
        try:
            response = self.client.post(
                self.host + path,
                json=body,
                headers=headers,
                timeout=SLOW.get(path, httpx.USE_CLIENT_DEFAULT),
            )
        except httpx.HTTPError:
            raise OSError("Plaid could not be reached") from None
        return Reply(response.status_code, response.content)


def plaid_from_env() -> PlaidProvider:
    """Raise ValueError unless the Sandbox settings are complete.

    Real banks need Plaid's approval and the owner's decision, so production is
    refused here on purpose. See docs/adr/0021-linking-a-bank.md.
    """
    if os.getenv("PLAID_ENV") != "sandbox":
        raise ValueError("Set PLAID_ENV=sandbox. No other environment is supported")
    client_id, secret = os.getenv("PLAID_CLIENT_ID"), os.getenv("PLAID_SECRET")
    if not client_id or not secret:
        raise ValueError("Set PLAID_CLIENT_ID and PLAID_SECRET")
    return PlaidProvider(
        HttpTransport(SANDBOX, client_id, secret),
        os.getenv("PLAID_WEBHOOK_URL") or None,
    )
