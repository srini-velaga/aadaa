"""Hear about errors in people's browsers. See docs/adr/0027-failure-alerts.md."""

import logging
from collections import Counter
from threading import Lock
from time import monotonic
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .auth import MfaClaims
from .transactions import SIGN_IN

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/v1", responses={503: {"description": "Unavailable"}})

PER_HOUR = 20


class Reports:
    """Counts each person's reports. The API runs as one process, so memory is enough.

    A restart forgets the counts. They are never stored or logged.
    """

    def __init__(self, per_hour: int) -> None:
        self._per_hour = per_hour
        self._sent: Counter[UUID] = Counter()
        self._since = 0.0
        self._lock = Lock()

    def __len__(self) -> int:
        return len(self._sent)

    def clear(self) -> None:
        self._sent.clear()
        self._since = 0.0

    def allow(self, person: UUID) -> bool:
        with self._lock:
            now = monotonic()
            if now - self._since >= 3600:
                self._sent.clear()
                self._since = now
            if self._sent[person] >= self._per_hour:
                return False
            self._sent[person] += 1
            return True


reports = Reports(PER_HOUR)


class BrowserError(BaseModel):
    """Every value is on a list or has a strict shape, so no text gets through."""

    model_config = ConfigDict(extra="forbid")
    page: Literal[
        "home",
        "overview",
        "accounts",
        "transactions",
        "import",
        "investments",
        "trends",
        "settings",
        "sign-in",
        "other",
    ]
    type: Literal[
        "Error",
        "TypeError",
        "RangeError",
        "ReferenceError",
        "SyntaxError",
        "AbortError",
        "ChunkLoadError",
        "InvalidStateError",
        "NotFoundError",
        "QuotaExceededError",
        "SecurityError",
        "TimeoutError",
        "other",
    ]
    places: list[
        Annotated[
            str,
            StringConstraints(
                pattern=r"^(turbopack-)?[0-9a-z_-]{13}\.js:[0-9]{1,6}:[0-9]{1,8}$",
                max_length=50,
            ),
        ]
    ] = Field(
        max_length=10,
        description="File, line and column in the published code, innermost first.",
    )


@router.post(
    "/browser-errors",
    status_code=204,
    responses=SIGN_IN | {429: {"description": "Too many reports in one hour"}},
)
def report_browser_error(body: BrowserError, claims: MfaClaims) -> None:
    """Write an error that someone's browser ran into to the log, without the person."""
    if not reports.allow(claims.subject):
        raise HTTPException(429, "Too many reports")
    # The alert and scripts/list_problems.py read these lines. As an error, it would use
    # up the one email in 12 hours about failed requests.
    logger.warning(
        "Browser error on %s: %s", body.page, "\n  ".join([body.type, *body.places])
    )
