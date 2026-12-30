"""Downloading the list on Transactions, through Next.js and the private API."""

import csv
import io
import json
import os
import re

import pytest
from playwright.sync_api import Route, expect, sync_playwright
from postgres import admin  # noqa: F401
from postgres_ledger import record
from postgres_sign_in_browser import (  # noqa: F401
    MFA_CODE,
    USERS,
    PretendAuth,
    assert_fits,
    auth,
    running,
    sign_in,
)
from sqlalchemy import Engine

SHOTS = os.getenv("SCREENSHOTS")


def test_browser_downloads(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, issuer = auth
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        with admin.begin() as conn:
            owner = conn.exec_driver_sql(
                "SELECT owner_id FROM identities ORDER BY subject LIMIT 1"
            ).scalar_one()
            # More than one page of the list.
            for i in range(60):
                record(conn, owner, f"cafe-{i}", "-4.50", merchant="Synthetic café")
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 360, "height": 800})
        asked: list[str] = []
        page.on("request", lambda request: asked.append(request.url))

        def shot(name: str) -> None:
            if SHOTS:
                page.wait_for_timeout(300)
                page.screenshot(path=f"{SHOTS}/{name}.png")

        page.goto(url + "/sign-in")
        sign_in(page, next(iter(USERS)))
        page.goto(url + "/transactions")
        page.get_by_role("button", name="More", exact=True).click()
        results = page.get_by_role("main")
        start = results.get_by_role("button", name="Download", exact=True)
        code = results.get_by_label("New code from your authenticator app")
        save = results.get_by_role("button", name="Download file")
        # The list waits for a pause in typing, and also has 50 before it is filtered.
        with page.expect_response(lambda response: "search=CAF" in response.url):
            page.get_by_label("Search").fill("CAFÉ")
        expect(page.locator("[data-transaction-id]")).to_have_count(50)
        expect(results.get_by_text("Showing 50 of ")).to_be_visible()
        shot("download-closed-phone")

        start.click()
        title = results.get_by_role("heading", name="Download this list")
        expect(title).to_be_focused()
        expect(results).to_contain_text("Money in is positive and money out is neg")
        assert_fits(page, "the download")
        shot("download-phone")
        results.get_by_role("button", name="Cancel").click()
        expect(start).to_be_focused()

        # With the keyboard alone. The file has all 60, not only the first page.
        page.keyboard.press("Enter")
        expect(title).to_be_focused()
        page.keyboard.press("Tab")
        expect(results.get_by_label("CSV, for a spreadsheet")).to_be_focused()
        page.keyboard.press("Tab")
        expect(code).to_be_focused()
        page.keyboard.type("000000")
        page.keyboard.press("Enter")
        expect(results.get_by_role("alert")).to_contain_text("did not match")
        code.fill(MFA_CODE)
        with page.expect_download() as download:
            page.keyboard.press("Enter")
        name = download.value.suggested_filename
        assert re.fullmatch(r"aadaa-transactions-\d{4}-\d\d-\d\d\.csv", name)
        content = download.value.path().read_bytes().decode()
        assert content[0] == "\ufeff"
        rows = list(csv.DictReader(io.StringIO(content[1:], newline="")))
        assert len(rows) == 60
        assert {(r["merchant"], r["amount"]) for r in rows} == {
            ("Synthetic café", "-4.50")
        }
        expect(results.get_by_text(f"60 transactions in {name}")).to_be_visible()
        expect(start).to_be_focused()
        shot("downloaded-phone")

        def next_code() -> None:
            # An app shows a new one every 30 seconds. Here one a second is enough.
            page.wait_for_timeout(1100)
            code.fill(MFA_CODE)

        page.set_viewport_size({"width": 1280, "height": 900})
        start.click()
        results.get_by_label("JSON, for other programs").check()
        shot("download-desktop")
        next_code()
        with page.expect_download() as download:
            save.click()
        assert download.value.suggested_filename.endswith(".json")
        found = json.loads(download.value.path().read_text())
        assert len(found) == 60 and found[0]["amount"] == "-4.50"

        # An answer that was cut off becomes a message and never a file.
        def cut_off(route: Route) -> None:
            # A click on plain text moves the focus to the page, but not the person.
            results.get_by_text("Money in is positive").click()
            answer = route.fetch()
            route.fulfill(
                status=200,
                content_type="application/json",
                headers={
                    k: v
                    for k, v in answer.headers.items()
                    if k.startswith("access-control")
                },
                body=answer.text()[:900],
            )

        saved: list[object] = []
        page.on("download", saved.append)
        page.route("**/v1/transactions/download", cut_off)
        start.click()
        next_code()
        save.click()
        expect(results.get_by_role("alert")).to_contain_text("could not be made")
        assert not saved
        expect(code).to_be_focused()
        page.unroute("**/v1/transactions/download")

        def click_text(route: Route) -> None:
            # What becomes of the file is told in the panel, so it stays open meanwhile.
            page.get_by_role("button", name="More", exact=True).click(force=True)
            results.get_by_text("Money in is positive").click()
            route.continue_()

        page.route("**/v1/transactions/download", click_text)
        next_code()
        with page.expect_download():
            save.click()
        expect(start).to_be_focused()
        page.unroute("**/v1/transactions/download")
        start.click()

        # The person goes on while the file is prepared. They still get the answer.
        def slow(route: Route) -> None:
            page.get_by_label("Search").fill("nothing like this")
            expect(results.get_by_text("No matching transactions")).to_be_visible()
            route.continue_()

        page.route("**/v1/transactions/download", slow)
        next_code()
        with page.expect_download():
            save.click()
        expect(results.get_by_text("60 transactions in")).to_be_visible()
        expect(page.get_by_label("Search")).to_be_focused()

        # A refusal leaves them there too.
        def refused(route: Route) -> None:
            page.get_by_label("Search").fill("nothing like that")
            route.fulfill(status=503)

        page.unroute("**/v1/transactions/download")
        page.route("**/v1/transactions/download", refused)
        start.click()
        next_code()
        save.click()
        expect(results.get_by_role("alert")).to_contain_text("could not be made")
        expect(page.get_by_label("Search")).to_be_focused()

        # Nothing to download, so nothing to press.
        page.reload()
        page.get_by_role("button", name="More", exact=True).click()
        expect(start).to_be_visible()
        page.get_by_label("Search").fill("nothing like this")
        expect(results.get_by_text("No matching transactions")).to_be_visible()
        expect(start).to_have_count(0)
        # No search text is in an address, which servers keep a record of.
        ours = [u for u in asked if "/transactions/download" in u]
        assert ours and not [u for u in ours if "?" in u]
        browser.close()
