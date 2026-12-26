"""What a hosted service writes to Google's log. See docs/adr/0027-failure-alerts.md."""

import json
import logging
import sys
import threading
import traceback

# Our own packages never put an error's text into a message. Others do, and only speak
# up about problems.
OURS = ("database", "finance_api", "finance_worker", "providers", "uvicorn")
logger = logging.getLogger("uvicorn.error")


def describe(error: BaseException) -> str:
    """Name an error, its causes and their places in the code, but never their text.

    The text can quote a row, a request or a token.
    """
    lines: list[str] = []
    waiting: list[BaseException | None] = [error]
    seen: set[int] = set()
    while waiting:
        found = waiting.pop(0)
        if found is None or id(found) in seen:
            continue
        seen.add(id(found))
        # Our own errors about a bank also carry the provider's code for it.
        code = getattr(found, "provider_code", None)
        lines.append(type(found).__name__ + (f", {code}" if code else ""))
        for place in traceback.extract_tb(found.__traceback__):
            lines.append(f"  {place.filename}:{place.lineno} in {place.name}")
        waiting.append(found.__cause__ or found.__context__)
        if isinstance(found, BaseExceptionGroup):
            waiting.extend(found.exceptions)
    return "\n".join(lines)


class GoogleFormatter(logging.Formatter):
    """One JSON object on one line, with the severity that Google's alerts read."""

    def format(self, record: logging.LogRecord) -> str:
        if record.name.split(".")[0] in OURS:
            message = record.getMessage().strip()
        else:
            message = f"Message from {record.name}, {record.pathname}:{record.lineno}"
        if record.exc_info and record.exc_info[1]:
            message += "\n" + describe(record.exc_info[1])
        return json.dumps({"severity": record.levelname, "message": message})


def write_for_google() -> None:
    """Replace the output that uvicorn set up before it started the app."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(GoogleFormatter())
    logging.basicConfig(level=logging.WARNING, handlers=[handler], force=True)
    for name in OURS:
        ours = logging.getLogger(name)
        ours.handlers.clear()
        ours.propagate = True
        ours.setLevel(logging.INFO)
    # Cloud Run writes a line for each request itself.
    access = logging.getLogger("uvicorn.access")
    access.handlers.clear()
    access.propagate = False
    # Python would print the text of these.
    sys.excepthook = lambda kind, error, trace: _uncaught(error)
    threading.excepthook = lambda args: _uncaught(args.exc_value)
    sys.unraisablehook = lambda args: _uncaught(args.exc_value)
    logging.captureWarnings(True)


def _uncaught(error: BaseException | None) -> None:
    logger.critical("Uncaught error\n%s", describe(error) if error else "")
