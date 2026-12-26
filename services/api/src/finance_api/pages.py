"""Record which pages people open. See docs/adr/0032-usage.md."""

from fastapi import APIRouter, HTTPException
from financial_core.activity import Page
from pydantic import BaseModel, ConfigDict

from database.usage import record_page

from .auth import MfaClaims, private_transaction
from .browser_errors import Reports
from .transactions import SIGN_IN

router = APIRouter(prefix="/v1", responses={503: {"description": "Unavailable"}})

# Nobody opens a page more than once in twelve seconds for an hour.
openings = Reports(300)


class Opening(BaseModel):
    model_config = ConfigDict(extra="forbid")
    page: Page


@router.post(
    "/page-openings",
    status_code=204,
    responses=SIGN_IN | {429: {"description": "Too many pages in one hour"}},
)
def open_page(body: Opening, claims: MfaClaims) -> None:
    """Record that the signed-in person opened a page, by its name only."""
    if not openings.allow(claims.subject):
        raise HTTPException(429, "Too many pages")
    with private_transaction(claims) as (conn, owner):
        record_page(conn, owner, body.page)
