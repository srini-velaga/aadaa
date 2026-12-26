"""The command that lists what went wrong and what was slow, with made-up log lines."""

import ast
import json
import subprocess
import sys
from http.client import IncompleteRead
from pathlib import Path
from typing import Any

import pytest

from scripts import list_problems
from scripts.list_problems import Maps, endpoint, find, report

PLACE = "0hc5zsreujg2c.js:1:15"


def request(url: str, status: int = 200, latency: str = "0.200s") -> dict[str, Any]:
    return {
        "httpRequest": {
            "requestMethod": "GET",
            "requestUrl": "https://api.example" + url,
            "status": status,
            "latency": latency,
        }
    }


def browser(text: str) -> dict[str, Any]:
    return {"jsonPayload": {"message": "Browser error on " + text}}


def test_it_lists_errors_failures_and_slow_requests() -> None:
    account = "/v1/accounts/6d969617-a273-4927-817d-4f94fd2d0e96"
    entries = [
        browser(f"transactions: TypeError\n  {PLACE}"),
        {"textPayload": f"Browser error on transactions: TypeError\n  {PLACE}"},
        browser("accounts: other"),
        request("/v1/transactions?search=coffee&limit=50", latency="3.250s"),
        request("/v1/transactions?search=tea"),
        request("/v1/transactions", 503, "0.100s"),
        request(account, 404),
        # Google leaves the duration out of some lines.
        request("/v1/overview", latency=""),
        {"textPayload": "coffee"},
    ]
    shown = report(entries, lambda place: f"found {place}")
    lines = [" ".join(line.split()) for line in shown.splitlines()]
    assert "2 transactions: TypeError" in lines
    assert f"found {PLACE}" in lines
    assert "1 accounts: other" in lines
    assert "1 503 GET /v1/transactions" in lines
    assert "1 404 GET /v1/accounts/{id}" in lines
    assert "3.25 s 0.20 s 3 GET /v1/transactions" in lines
    # The slowest comes first.
    assert shown.index("3.25 s") < shown.rindex("GET /v1/accounts/{id}")
    assert "coffee" not in shown and "tea" not in shown and "6d96" not in shown


def test_it_says_when_there_was_nothing() -> None:
    assert report([], str).count("None") == 3


def test_a_log_line_cannot_smuggle_text_onto_the_screen() -> None:
    entries = [
        browser("transactions: TypeError\n  \x1b[2Jcoffee"),
        browser("coffee: 4.50"),
        request("/v1/\x1b[2J"),
        request("/wp-login.php?coffee", 404),
        request("/coffee/latte", 404),
    ]
    shown = report(entries, str)
    assert "\x1b" not in shown and "coffee" not in shown and "wp-" not in shown
    assert endpoint("https://api.example/v1/me/export?x=1") == "/v1/me/export"
    assert endpoint("https://hook.example/webhooks/plaid") == "/webhooks/plaid"


# Two pieces, as Turbopack writes them. In the second, column 10 comes from line 41.
MAP = {
    "version": 3,
    "sections": [
        {
            "offset": {"line": 0, "column": 0},
            "map": {
                "sources": ["turbopack:///[project]/node_modules/x/index.js"],
                "mappings": "AAAA",
            },
        },
        {
            "offset": {"line": 0, "column": 5},
            "map": {
                "sources": [
                    "turbopack:///[project]/apps/web/app/a.ts",
                    "turbopack:///[project]/apps/web/app/b.ts",
                ],
                # Column 0 is a.ts line 1. Column 9 is b.ts line 41. Column 11 is
                # a.ts line 40.
                "mappings": "AAAA,SCwCA,EDDA",
            },
        },
    ],
}


def test_a_place_is_found_in_our_own_code() -> None:
    assert find(MAP, 0, 2) == "node_modules/x/index.js:1"
    assert find(MAP, 0, 5) == "apps/web/app/a.ts:1"
    assert find(MAP, 0, 14) == "apps/web/app/b.ts:41"
    assert find(MAP, 0, 15) == "apps/web/app/b.ts:41"
    assert find(MAP, 0, 16) == "apps/web/app/a.ts:40"
    assert find(MAP, 3, 0) is None
    assert find({"sources": [], "mappings": ""}, 0, 0) is None


def test_code_that_the_build_added_has_no_place() -> None:
    added = {"sources": ["apps/web/app/a.ts"], "mappings": "AAAA,K,EACA"}
    assert find(added, 0, 4) == "apps/web/app/a.ts:1"
    assert find(added, 0, 5) is None
    assert find(added, 0, 7) == "apps/web/app/a.ts:2"
    # Nor does a line before its first entry, or without any.
    lines = {"sources": ["apps/web/app/a.ts"], "mappings": "AAAA;;KACA"}
    assert find(lines, 0, 9) == "apps/web/app/a.ts:1"
    assert find(lines, 1, 0) is None
    assert find(lines, 2, 4) is None
    assert find(lines, 2, 5) == "apps/web/app/a.ts:2"


@pytest.mark.parametrize("where", ["immutable/chunks", "chunks"])
def test_a_place_from_an_older_website_stays_as_it_is(
    tmp_path: Path, where: str
) -> None:
    folder = tmp_path / "_next/static" / where
    folder.mkdir(parents=True)
    code = "void 0\n\n//# sourceMappingURL=2_other-name3.js.map"
    (folder / "0hc5zsreujg2c.js").write_text(code)
    (folder / "2_other-name3.js.map").write_text(json.dumps(MAP))
    maps = Maps(tmp_path.as_uri())
    assert maps.locate(PLACE) == "apps/web/app/b.ts:41"
    gone = "1hc5zsreujg2c.js:1:15"
    assert maps.locate(gone) == gone


def test_made_up_reports_cannot_hold_it_up(monkeypatch: pytest.MonkeyPatch) -> None:
    asked = []

    def cut_off(address: str, timeout: int) -> None:
        asked.append(address)
        raise IncompleteRead(b"")

    monkeypatch.setattr(list_problems, "urlopen", cut_off)
    maps = Maps("https://web.example")
    for number in range(1000):
        place = f"{number:013}.js:1:1"
        assert maps.locate(place) == place
    assert len(asked) < 100


def test_it_asks_google_for_one_period(tmp_path: Path) -> None:
    log = tmp_path / "log"
    stub = tmp_path / "gcloud"
    answer = tmp_path / "answer"
    answer.write_text(json.dumps([browser(f"overview: Error\n  {PLACE}")]))
    stub.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$@\" > '{log}'\ncat '{answer}'\n")
    stub.chmod(0o700)
    command = [sys.executable, list_problems.__file__, "aadaa-private"]
    result = subprocess.run(
        [*command, tmp_path.as_uri(), "30d"],
        env={"PATH": f"{tmp_path}:/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=True,
    )
    assert "overview: Error" in result.stdout and PLACE in result.stdout
    asked = log.read_text().splitlines()
    assert asked[asked.index("--freshness") + 1] == "30d"
    assert asked[asked.index("--project") + 1] == "aadaa-private"
    # The address of whoever asked is never downloaded onto the screen.
    assert "remoteIp" not in log.read_text()
    refused = subprocess.run(command, capture_output=True, check=False)
    assert refused.returncode == 2


def test_cloud_shell_can_run_it() -> None:
    """Its Python is older than ours, and nothing is installed there."""
    tree = ast.parse(Path(list_problems.__file__).read_text(), feature_version=(3, 10))
    used = {
        name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import | ast.ImportFrom)
        for name in (
            [node.module or ""]
            if isinstance(node, ast.ImportFrom)
            else [alias.name for alias in node.names]
        )
    }
    assert used <= sys.stdlib_module_names
