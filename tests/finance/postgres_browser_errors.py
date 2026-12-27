"""A page that breaks in a real browser, from the crash to the line in the log."""

import os
import re
from pathlib import Path

import pytest
from playwright.sync_api import Request, Route, expect, sync_playwright
from postgres import admin  # noqa: F401
from postgres_sign_in_browser import (  # noqa: F401
    USERS,
    PretendAuth,
    assert_fits,
    auth,
    running,
    sign_in,
)
from sqlalchemy import Engine

from scripts.list_problems import BROWSER_ERROR, Maps


def test_browser_error_is_reported_without_what_the_page_held(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    _, issuer = auth
    shots = os.environ.get("SCREENSHOTS")
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 360, "height": 800})
        reports: list[Request] = []
        page.on(
            "request",
            lambda r: reports.append(r) if r.url.endswith("/browser-errors") else None,
        )
        console: list[str] = []
        page.on("console", lambda message: console.append(message.text))
        page.goto(url + "/sign-in")
        sign_in(page, next(iter(USERS)))

        def break_text(route: Route) -> None:
            # React can't show this as a merchant, and its error quotes the coffee.
            found = route.fetch().json()
            for item in found["items"]:
                item["merchant"] = {"coffee 4.50": 1}
            route.fulfill(json=found)

        overview = "**/api/private/v1/overview*"
        page.route(overview, lambda route: route.fulfill(json={}))
        main = page.get_by_role("main")
        failed = main.get_by_role("heading", name="Something went wrong")
        with page.expect_response("**/v1/browser-errors") as answer:
            page.goto(url + "/overview?search=coffee")
        assert answer.value.status == 204
        expect(failed).to_be_visible()
        assert_fits(page, "error page")
        if shots:
            page.screenshot(path=f"{shots}/error-phone.png")
            page.set_viewport_size({"width": 1280, "height": 800})
            page.screenshot(path=f"{shots}/error-desktop.png")
        # The menu still works.
        page.get_by_role("link", name="Settings").click()
        expect(main.get_by_role("heading", name="Settings")).to_be_attached()
        expect(failed).to_have_count(0)

        # Trying again loads the page anew.
        page.unroute(overview)
        transactions = "**/api/private/v1/transactions*"
        page.route(transactions, break_text)
        with page.expect_response("**/v1/browser-errors") as answer:
            page.goto(url + "/transactions")
        assert answer.value.status == 204
        expect(failed).to_be_visible()
        page.unroute(transactions)
        main.get_by_role("button", name="Try again").click()
        expect(failed).to_have_count(0)
        expect(main).to_contain_text("Synthetic shop of owner 1")

        assert "coffee" in "".join(console)
        # The guide's own test, on another page.
        guide = Path("docs/alerts.md").read_text()
        made_up = guide.split("```js\n")[1].split("```")[0]
        page.goto(url + "/settings")
        expect(page.get_by_role("link", name="Signed in")).to_be_visible()
        # The code that listens for errors may arrive after the session.
        page.wait_for_load_state("networkidle")
        with page.expect_response("**/v1/browser-errors") as answer:
            page.evaluate(f"() => {{ {made_up} }}")
        assert answer.value.status == 204

        # The app around the page can't be drawn, so none of its effects run.
        page.add_init_script("""
            const map = Array.prototype.map;
            Array.prototype.map = function (...args) {
                if (this[0]?.href === "/overview") throw new TypeError("coffee");
                return map.apply(this, args);
            };
        """)
        with page.expect_response("**/v1/browser-errors") as answer:
            page.goto(url + "/investments")
        assert answer.value.status == 204
        expect(failed).to_be_visible()

        for request in reports:
            assert request.post_data
            assert not re.search(r"coffee|4\.50|search|http", request.post_data)
        logs = "".join(capfd.readouterr())
        (first, second, third, last) = found = list(BROWSER_ERROR.finditer(logs))
        assert len(reports) == 4 and first[0] != second[0]
        assert first[1].startswith("overview: ")
        assert "coffee" not in "".join(match[0] for match in found)
        # The published source maps lead back to our code.
        places = [Maps(url).locate(place) for place in first[2].split()]
        assert any(re.match(r"apps/web/app/.*\.tsx?:\d+$", x) for x in places), places
        assert third[1] == "settings: TypeError"
        assert ":1:9999" in third[2] and ":1:9999" not in Maps(url).locate(
            third[2].strip()
        )
        assert last[1] == "investments: TypeError"
        browser.close()
