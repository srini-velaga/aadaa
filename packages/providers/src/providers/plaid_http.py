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
PRODUCTION = "https://production.plaid.com"
HOSTS = {"sandbox": SANDBOX, "production": PRODUCTION}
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
        token = body.get("access_token")
        # Production never knows a pretend bank that is left over from the Sandbox. It
        # would refuse the token each day, and the owner could never be deleted.
        if (
            self.host == PRODUCTION
            and isinstance(token, str)
            and token.startswith("access-sandbox-")
        ):
            return Reply(400, b'{"error_code": "ITEM_NOT_FOUND"}')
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
    """Raise ValueError unless the settings are complete."""
    environment = os.getenv("PLAID_ENV", "")
    host = HOSTS.get(environment)
    if host is None:
        raise ValueError(f"Set PLAID_ENV to one of: {', '.join(HOSTS)}")
    # A real bank that is linked elsewhere has no worker to end its access.
    if environment != "sandbox" and not os.getenv("K_SERVICE"):
        raise ValueError("Real banks work only in the hosted services")
    client_id, secret = os.getenv("PLAID_CLIENT_ID"), os.getenv("PLAID_SECRET")
    if not client_id or not secret:
        raise ValueError("Set PLAID_CLIENT_ID and PLAID_SECRET")
    return PlaidProvider(
        HttpTransport(host, client_id, secret),
        os.getenv("PLAID_WEBHOOK_URL") or None,
    )
