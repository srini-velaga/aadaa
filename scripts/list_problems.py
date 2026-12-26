"""List errors in browsers, failed requests and the slowest requests of a period.

Runs in Cloud Shell with nothing installed, so it uses only Python's own library and
nothing newer than Python 3.10. It leaves out what someone searched for and every ID.
See docs/alerts.md.
"""

import json
import re
import subprocess
import sys
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator
from http.client import HTTPException
from statistics import median
from typing import Any
from urllib.parse import urlsplit
from urllib.request import urlopen

# The bank worker has its own lines, and its requests are not made by people.
FILTER = """resource.type="cloud_run_revision"
AND resource.labels.service_name!="aadaa-worker"
AND (httpRequest.status>0 OR jsonPayload.message:"Browser error on "
OR textPayload:"Browser error on ")"""
FIELDS = (
    "json(httpRequest.requestMethod, httpRequest.requestUrl, httpRequest.status, "
    "httpRequest.latency, jsonPayload.message, textPayload)"
)
PLACE = r"(?:turbopack-)?[0-9a-z_-]{13}\.js:[0-9]+:[0-9]+"
PAGES = "home|overview|accounts|transactions|import|investments|settings|sign-in|other"
BROWSER_ERROR = re.compile(
    rf"Browser error on ((?:{PAGES}): [A-Za-z]{{1,30}})((?:\n  {PLACE})*)"
)
# Vercel serves our code from the first folder, and a local build from the second.
FOLDERS = ("immutable/chunks", "chunks")
# The most frequent errors come first. Made-up reports can name any number of files.
MAX_FILES = 40
ELSEWHERE = "another address"
DIGITS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"


def endpoint(url: str) -> str:
    """Name the endpoint of an address, without its IDs and what was searched for."""
    parts = urlsplit(url).path.strip("/").split("/")
    if parts[0] not in ("v1", "webhooks", "health", "ready"):
        return ELSEWHERE
    named = [
        part if re.fullmatch(r"[a-z][a-z-]*|v1", part) else "{id}" for part in parts
    ]
    return "/" + "/".join(named)


def _numbers(segment: str) -> list[int]:
    """Read one entry of a source map, whose numbers are written in Base64 VLQ."""
    numbers, value, shift = [], 0, 0
    for letter in segment:
        digit = DIGITS.index(letter)
        value |= (digit & 31) << shift
        shift += 5
        if not digit & 32:
            numbers.append(-(value >> 1) if value & 1 else value >> 1)
            value = shift = 0
    return numbers


def find(source_map: dict[str, Any], line: int, column: int) -> str | None:
    """Find the source and its line for a place, counted from 0, in published code."""
    for section in reversed(source_map.get("sections", [])):
        start = section["offset"]["line"], section["offset"]["column"]
        if start <= (line, column):
            if line == start[0]:
                column -= start[1]
            return find(section["map"], line - start[0], column)
    source = source_line = 0
    for number, text in enumerate(source_map.get("mappings", "").split(";")):
        at, found = 0, None
        for segment in filter(None, text.split(",")):
            step = _numbers(segment)
            at += step[0]
            if number == line and at > column:
                return found
            # Code that the build added comes from no source.
            found = None
            if len(step) > 1:
                source += step[1]
                source_line += step[2]
                name = source_map["sources"][source].split("[project]/")[-1]
                found = f"{name}:{source_line + 1}"
        if number == line:
            return found
    return None


class Maps:
    """Finds places in our code with the source maps that the website publishes."""

    def __init__(self, site: str) -> None:
        self.static = f"{site.rstrip('/')}/_next/static"
        self.known: dict[str, Any] = {}

    def _load(self, file: str) -> Any:
        for folder in FOLDERS:
            try:
                with urlopen(f"{self.static}/{folder}/{file}", timeout=10) as answer:
                    code = answer.read().decode()
                # The last line names the map, which is not called like the file.
                named = re.search(r"//# sourceMappingURL=([\w.-]+)\s*$", code)
                if not named:
                    return {}
                address = f"{self.static}/{folder}/{named[1]}"
                with urlopen(address, timeout=10) as answer:
                    return json.load(answer)
            # A missing file, no network, or a page in place of the file.
            except (OSError, ValueError, HTTPException):  # fmt: skip
                continue
        return {}

    def locate(self, place: str) -> str:
        """Say where a place is, or repeat it if the website has changed since."""
        file, line, column = place.split(":")
        if file not in self.known:
            if len(self.known) >= MAX_FILES:
                return place
            self.known[file] = self._load(file)
        return find(self.known[file], int(line) - 1, int(column) - 1) or place


def _requests(entries: list[dict[str, Any]]) -> Iterator[tuple[str, int, float | None]]:
    for entry in entries:
        request = entry.get("httpRequest")
        if not request:
            continue
        name = endpoint(request.get("requestUrl", ""))
        method = request.get("requestMethod", "")
        if name != ELSEWHERE and method.isalpha():
            name = f"{method} {name}"
        seconds = re.fullmatch(r"([0-9.]+)s", request.get("latency") or "")
        yield name, int(request["status"]), float(seconds[1]) if seconds else None


def report(entries: list[dict[str, Any]], locate: Callable[[str], str]) -> str:
    errors: Counter[tuple[str, str]] = Counter()
    for entry in entries:
        # Google may keep a line that holds only a message as plain text.
        message = (entry.get("jsonPayload") or {}).get("message")
        message = message or entry.get("textPayload") or ""
        if found := BROWSER_ERROR.fullmatch(message):
            errors[found[1], found[2]] += 1
    failed: Counter[tuple[int, str]] = Counter()
    durations: defaultdict[str, list[float]] = defaultdict(list)
    for name, status, seconds in _requests(entries):
        if status >= 400:
            failed[status, name] += 1
        if seconds is not None and name != ELSEWHERE:
            durations[name].append(seconds)

    lines = ["Errors in browsers, by page"]
    for (what, places), count in errors.most_common():
        lines.append(f"{count:6}  {what}")
        found_places = [locate(place) for place in places.split()]
        ours = [place for place in found_places if place.startswith("apps/web/")]
        lines += [f"            {place}" for place in ours or found_places]
    lines += [] if errors else ["  None"]
    lines += ["", "Failed requests, by status"]
    for (status, name), count in sorted(failed.items(), reverse=True):
        lines.append(f"{count:6}  {status}  {name}")
    lines += [] if failed else ["  None"]
    lines += ["", "Slowest requests, by endpoint", "   slowest   typical   requests"]
    for name, times in sorted(durations.items(), key=lambda item: -max(item[1])):
        lines.append(
            f"{max(times):8.2f} s{median(times):8.2f} s{len(times):11}  {name}"
        )
    lines += [] if durations else ["  None"]
    return "\n".join(lines)


def main() -> None:
    if len(sys.argv) not in (3, 4):
        print(f"usage: {sys.argv[0]} GOOGLE_PROJECT WEBSITE [PERIOD]", file=sys.stderr)
        sys.exit(2)
    project, site, period = [*sys.argv[1:], "7d"][:3]
    command = ["gcloud", "logging", "read", FILTER, "--freshness", period]
    command += ["--format", FIELDS, "--project", project]
    result = subprocess.run(command, stdout=subprocess.PIPE, check=False)
    if result.returncode:
        sys.exit(result.returncode)
    print(f"The last {period}\n")
    print(report(json.loads(result.stdout), Maps(site).locate))


if __name__ == "__main__":
    main()
