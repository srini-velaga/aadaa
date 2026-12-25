"""What the hosted services write to Google's log, which the email alerts read."""

import json
import logging
import logging.config
import sys
import threading
import warnings
from collections.abc import Iterator
from contextlib import contextmanager

import pytest
import uvicorn.config
from service_runtime import create_app
from service_runtime.logs import OURS, describe


@contextmanager
def hosted(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Start as uvicorn does on Cloud Run: its own settings first, then our app."""
    names = ("", *OURS, "uvicorn.access", "uvicorn.error")
    loggers = [logging.getLogger(name) for name in names]
    before = [(x, x.handlers[:], x.level, x.propagate) for x in loggers]
    logging.config.dictConfig(uvicorn.config.LOGGING_CONFIG)
    monkeypatch.setenv("K_SERVICE", "aadaa-worker")
    create_app("Synthetic")
    try:
        yield
    finally:
        for logger, handlers, level, propagate in before:
            logger.handlers[:] = handlers
            logger.setLevel(level)
            logger.propagate = propagate
        logging.captureWarnings(False)


def test_each_line_has_a_severity_that_an_alert_can_use(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    with hosted(monkeypatch):
        logging.getLogger("finance_worker.jobs").info("Job %s: succeeded", 1)
        logging.getLogger("database.jobs").error("Job 2 never reported back\nat all")
        logging.getLogger("uvicorn.error").warning("Synthetic")
        # Cloud Run logs each request itself, and other libraries are noisy.
        logging.getLogger("uvicorn.access").info("GET /synthetic")
        logging.getLogger("httpx").info("GET /synthetic")
    shown = capsys.readouterr()
    assert [json.loads(line) for line in shown.out.splitlines()] == [
        {"severity": "INFO", "message": "Job 1: succeeded"},
        {"severity": "ERROR", "message": "Job 2 never reported back\nat all"},
        {"severity": "WARNING", "message": "Synthetic"},
    ]
    assert shown.err == ""


def test_a_crash_shows_where_it_happened_and_never_what_it_held(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def crash() -> None:
        try:
            raise ValueError("Failing row contains (coffee, -4.50)")
        except ValueError as cause:
            raise RuntimeError("coffee costs 4.50") from cause

    with hosted(monkeypatch):
        try:
            crash()
        except RuntimeError:
            logging.getLogger("uvicorn.error").exception("Exception in the app\n")
    (line,) = capsys.readouterr().out.splitlines()
    entry = json.loads(line)
    assert entry["severity"] == "ERROR"
    assert "coffee" not in line and "4.50" not in line
    assert "RuntimeError" in entry["message"] and "ValueError" in entry["message"]
    assert "test_logs.py" in entry["message"] and "in crash" in entry["message"]


def test_text_from_elsewhere_stays_out(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def crash() -> None:
        raise ValueError("coffee")

    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    monkeypatch.setattr(sys, "unraisablehook", sys.unraisablehook)

    class Careless:
        def __del__(self) -> None:
            raise ValueError("coffee")

    with hosted(monkeypatch):
        # As asyncio and psycopg do.
        logging.getLogger("asyncio").error("Never retrieved: %r", ValueError("coffee"))
        thread = threading.Thread(target=crash)
        thread.start()
        thread.join()
        Careless()
        # As pydantic does.
        with warnings.catch_warnings():
            warnings.simplefilter("always")
            warnings.warn("coffee", stacklevel=1)
    shown = capsys.readouterr()
    first, second, third, last = map(json.loads, shown.out.splitlines())
    assert first["severity"] == "ERROR" and "asyncio" in first["message"]
    assert second["severity"] == "CRITICAL" and "in crash" in second["message"]
    assert third["severity"] == "CRITICAL" and "in __del__" in third["message"]
    assert last["severity"] == "WARNING" and "py.warnings" in last["message"]
    assert "coffee" not in shown.out + shown.err


def test_groups_and_circles_of_errors_are_described() -> None:
    first, second = ValueError("coffee"), KeyError("coffee")
    first.__context__, second.__context__ = second, first
    group = ExceptionGroup("coffee", [first, OSError("coffee")])
    assert describe(group).split() == [
        "ExceptionGroup",
        "ValueError",
        "OSError",
        "KeyError",
    ]


def test_a_local_service_keeps_readable_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("K_SERVICE", raising=False)
    before = logging.getLogger().handlers[:]
    create_app("Synthetic")
    assert logging.getLogger().handlers == before
