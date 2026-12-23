import os
from datetime import datetime

from fastapi import Response
from pydantic import BaseModel
from service_runtime import create_app
from sqlalchemy.exc import SQLAlchemyError

from database.demo import checking, reader_engine

app = create_app("Finance api")


class DemoChecking(BaseModel):
    name: str
    currency: str
    amount: str | None
    as_of: datetime | None


@app.get("/v1/demo/checking", responses={503: {"description": "Demo unavailable"}})
def demo_checking(response: Response) -> DemoChecking | None:
    response.headers["Cache-Control"] = "private, no-store"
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
