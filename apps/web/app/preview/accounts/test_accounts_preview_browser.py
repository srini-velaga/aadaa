"""Exercise the accounts of the built Overview with a delayed synthetic API response."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread

from playwright.sync_api import expect, sync_playwright

from tests.finance.postgres import web_server


def test_accounts_preview_browser() -> None:
    ready = Event()
    name = "Synthetic" * 10

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            # The totals fail, and the accounts still show.
            if self.path != "/v1/demo/accounts":
                self.send_error(404)
                return
            ready.wait(timeout=8)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            account = {
                "id": "00000000-0000-0000-0000-000000000105",
                "name": name,
                "kind": "investment",
                "currency": "USD",
                "source": "synthetic",
                "institution_name": None,
                "archived_at": None,
                "balance": None,
            }
            self.wfile.write(json.dumps([account]).encode())

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as api:
        thread = Thread(target=api.serve_forever)
        thread.start()
        try:
            with (
                web_server(f"http://127.0.0.1:{api.server_port}") as url,
                sync_playwright() as playwright,
            ):
                browser = playwright.chromium.launch()
                page = browser.new_page(viewport={"width": 360, "height": 800})
                page.goto(url + "/accounts", wait_until="commit")
                main = page.get_by_role("dialog", name="Accounts")
                loading = main.get_by_text("Loading accounts…", exact=True)
                expect(loading).to_be_visible()
                ready.set()
                accounts = main.get_by_role("list", name="Investments", exact=True)
                expect(
                    accounts.get_by_role("heading", name=name, exact=True)
                ).to_be_visible()
                expect(loading).not_to_be_visible()
                expect(accounts.get_by_text("Unavailable", exact=True)).to_be_visible()
                expect(accounts.locator("time")).to_have_count(0)
                assert page.evaluate(
                    "document.documentElement.scrollWidth <= innerWidth"
                )
                main.get_by_role("button", name="Close").focus()
                page.keyboard.press("Tab")
                link = main.get_by_role("link", name="View investments", exact=True)
                expect(link).to_be_focused()
                expect(link).to_have_attribute("href", "/investments")
                browser.close()
        finally:
            ready.set()
            api.shutdown()
            thread.join()
