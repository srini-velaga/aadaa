"""Open every demo address of an API and require an answer. Reads only."""

import sys
import time

import httpx

from database.portfolio import BROKERAGE

# What the addresses with a required value are asked for. A new one needs a line here.
# November is a full month of the sample.
VALUES = {
    "account_id": str(BROKERAGE),
    "month": "2025-11",
    "period": "2025-11",
    "category": "groceries",
}


def check_pages(client: httpx.Client) -> int:
    """Return how many addresses answered. Stop at the first that did not."""
    # The API's own list, so an older version is asked only for what it has.
    paths = client.get("/openapi.json").raise_for_status().json()["paths"]
    pages = [path for path in paths if path.startswith("/v1/demo/")]
    if len(pages) < 10:
        raise SystemExit(f"The API lists only {len(pages)} demo addresses.")
    for path in pages:
        parameters = paths[path]["get"].get("parameters", [])
        needed = [p["name"] for p in parameters if p["required"]]
        missing = [name for name in needed if name not in VALUES]
        if missing:
            raise SystemExit(f"Add {missing} of {path} to {__file__}.")
        page = path.format_map(VALUES)
        query = {n: VALUES[n] for n in needed if f"{{{n}}}" not in path}
        answer = client.get(page, params=query)
        if answer.status_code != 200 or not answer.json():
            raise SystemExit(f"{page} answered {answer.status_code}.")
    # The demo has no sign-in, so private data must stay closed.
    private = client.get("/v1/accounts").status_code
    if private != 401:
        raise SystemExit(f"/v1/accounts answered {private} without a session.")
    return len(pages)


def check_demo(url: str, wait: float = 60) -> None:
    with httpx.Client(base_url=url, timeout=30) as client:
        deadline = time.monotonic() + wait
        while True:
            try:
                if client.get("/health").status_code == 200:
                    break
            except httpx.TransportError:
                pass
            if time.monotonic() > deadline:
                raise SystemExit(f"{url} did not start.")
            time.sleep(1)
        pages = check_pages(client)
    print(f"{url} answers on all {pages} demo addresses.", flush=True)


if __name__ == "__main__":
    check_demo(sys.argv[1])
