"""Explain rejected requests without repeating what was sent."""

from collections.abc import Mapping
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException


def _message(error: Mapping[str, Any]) -> str:
    message: str = error["msg"]
    context = error.get("ctx", {})
    if "tag" in context:
        return "Input should use one of the expected tags"
    # Parser details can quote the input. Our own validators pass an exception here.
    if isinstance(detail := context.get("error"), str):
        message = message.removesuffix(detail).rstrip(" ,:")
    return message


def _public(error: Mapping[str, Any]) -> dict[str, Any]:
    # An unknown field's name can hold half a surrogate pair, which UTF-8 cannot.
    loc = [
        part.encode(errors="replace").decode() if isinstance(part, str) else part
        for part in error["loc"]
    ]
    return {"type": error["type"], "loc": loc, "msg": _message(error)}


def _rejected(*errors: Mapping[str, Any]) -> Response:
    return JSONResponse({"detail": [_public(error) for error in errors]}, 422)


async def _invalid_request(request: Request, error: Exception) -> Response:
    assert isinstance(error, RequestValidationError)
    return _rejected(*error.errors())


async def _http_error(request: Request, error: Exception) -> Response:
    assert isinstance(error, HTTPException)
    # FastAPI answers 400 when a body fails to decode for any reason but its syntax:
    # invalid text encoding, an oversized number or nesting that is too deep.
    if error.status_code == 400 and isinstance(
        error.__cause__, ValueError | RecursionError
    ):
        return _rejected(
            {"type": "json_invalid", "loc": ("body",), "msg": "JSON decode error"}
        )
    return await http_exception_handler(request, error)


def handle_errors(app: FastAPI) -> None:
    """Apply one error format to every endpoint, including ones added later."""
    app.add_exception_handler(RequestValidationError, _invalid_request)
    app.add_exception_handler(HTTPException, _http_error)
    generate = app.openapi

    def openapi() -> dict[str, Any]:
        schema = generate()
        published = schema["components"]["schemas"]["ValidationError"]["properties"]
        for unused in ("ctx", "input"):
            published.pop(unused, None)
        return schema

    app.openapi = openapi  # type: ignore[method-assign]
