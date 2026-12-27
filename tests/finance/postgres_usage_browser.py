"""Opening pages in a real browser, and what is recorded about it."""

import pytest
from playwright.sync_api import Request, expect, sync_playwright
from postgres import admin  # noqa: F401
from postgres_linking import rows
from postgres_sign_in_browser import (  # noqa: F401
    USERS,
    PretendAuth,
    auth,
    running,
    sign_in,
)
from sqlalchemy import Engine

from database.models import PageOpening

PATH = "/v1/page-openings"


def test_browser_records_only_the_names_of_opened_pages(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, issuer = auth

    def names() -> list[str]:
        found = sorted(rows(admin, PageOpening), key=lambda row: row.opened_at)
        return [row.page for row in found]

    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        main = page.get_by_role("main")
        sent: list[Request] = []
        page.on("request", lambda r: sent.append(r) if r.url.endswith(PATH) else None)

        # Nothing before the sign-in is complete.
        page.goto(url)
        page.goto(url + "/transactions?search=coffee")
        expect(main.get_by_label("Email address")).to_be_visible()
        assert not sent
        with page.expect_response("**" + PATH):
            sign_in(page, next(iter(USERS)))
        with page.expect_response("**" + PATH):
            page.get_by_role("link", name="Accounts").click()
        with page.expect_response("**" + PATH) as answer:
            page.reload()
        assert answer.value.status == 204
        assert names() == ["transactions", "accounts", "accounts"]
        assert [request.post_data_json for request in sent] == [
            {"page": name} for name in names()
        ]

        # When it can't be recorded, the page looks and works the same.
        page.route("**" + PATH, lambda route: route.fulfill(status=503, json={}))
        with page.expect_response("**" + PATH):
            page.get_by_role("link", name="Overview").click()
        expect(main.get_by_role("region", name="Looking ahead")).to_contain_text(
            "Likely costs"
        )
        expect(page.get_by_role("link", name="Signed in")).to_be_visible()
        expect(main.get_by_role("alert")).to_have_count(0)
        assert len(names()) == 3
        browser.close()
