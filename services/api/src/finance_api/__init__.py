import os
from datetime import datetime

from fastapi import Request, Response
from pydantic import BaseModel
from service_runtime import create_app
from sqlalchemy.exc import SQLAlchemyError
from starlette.middleware.base import RequestResponseEndpoint

from database.demo import checking, reader_engine

from .accounts import demo_router, router
from .alerts import router as alerts
from .bill_schedules import router as bill_schedules
from .breakdown import router as breakdown
from .browser_errors import router as browser_errors
from .bulk_categories import router as bulk_categories
from .card_rewards import demo_router as demo_card_rewards
from .card_rewards import router as card_rewards
from .cash_ahead import router as cash_ahead
from .category_rules import router as category_rules
from .connections import router as connections
from .downloads import router as downloads
from .errors import handle_errors
from .goals import router as goals
from .holdings import router as holdings
from .imports import router as imports
from .limits import BodyLimit
from .linking import router as linking
from .looking_ahead import router as looking_ahead
from .monthly_plan import router as monthly_plan
from .overview import router as overview
from .own_categories import router as own_categories
from .pace import router as pace
from .pages import router as pages
from .passkeys import router as passkeys
from .paydays import router as paydays
from .privacy import router as privacy
from .recap import router as recap
from .recurring import router as recurring
from .review import router as review
from .transactions import router as transactions
from .watches import router as watches

app = create_app("Finance api")
app.include_router(router)
app.include_router(demo_router)
app.include_router(transactions)
app.include_router(bulk_categories)
app.include_router(downloads)
app.include_router(category_rules)
app.include_router(own_categories)
app.include_router(watches)
app.include_router(holdings)
app.include_router(overview)
app.include_router(review)
app.include_router(breakdown)
app.include_router(pace)
app.include_router(alerts)
app.include_router(recap)
app.include_router(recurring)
app.include_router(bill_schedules)
app.include_router(paydays)
app.include_router(cash_ahead)
app.include_router(goals)
app.include_router(monthly_plan)
app.include_router(looking_ahead)
app.include_router(card_rewards)
app.include_router(demo_card_rewards)
app.include_router(imports)
app.include_router(connections)
app.include_router(privacy)
app.include_router(passkeys)
app.include_router(linking)
app.include_router(browser_errors)
app.include_router(pages)
handle_errors(app)


@app.middleware("http")
async def private_responses(
    request: Request, call_next: RequestResponseEndpoint
) -> Response:
    response = await call_next(request)
    if request.url.path.startswith("/v1/"):
        response.headers["Cache-Control"] = "private, no-store"
    return response


# Added last, so it comes before everything else.
app.add_middleware(BodyLimit)


class DemoChecking(BaseModel):
    name: str
    currency: str
    amount: str | None
    as_of: datetime | None


@app.get("/v1/demo/checking", responses={503: {"description": "Demo unavailable"}})
def demo_checking(response: Response) -> DemoChecking | None:
    if not os.getenv("DEMO_DB_PASSWORD"):
        response.status_code = 503
        return None
    try:
        account = checking(reader_engine())
    except SQLAlchemyError, PermissionError, KeyError, ValueError:
        response.status_code = 503
        return None
    if account is None:
        return None
    return DemoChecking(
        name=account.name,
        currency=account.currency,
        amount=format(account.amount, "f") if account.amount is not None else None,
        as_of=account.as_of,
    )
