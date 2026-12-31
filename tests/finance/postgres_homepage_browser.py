"""The homepage's saved excerpts against the demo that they link to."""

import json
import os
import sys
from pathlib import Path
from typing import Any

from playwright.sync_api import expect, sync_playwright
from postgres import admin, demo, server, web_server  # noqa: F401
from sqlalchemy import Engine

from database.history import seed_history
from database.portfolio import seed_portfolio
from database.seed import seed

EXCERPTS = Path("apps/web/app/components/home/excerpts.json")


# The website changes when RKI-259 merges, and the demo's database only once the owner
# approves it. Until RKI-260, the homepage keeps the figures the demo had before.
BEFORE = {
    ("overview", "net_worth"),
    ("overview", "coverage"),
    ("accounts", "Vacation savings"),
    ("trends", "coverage"),
    ("trends", "months"),
    ("transactions", "Pharmacy"),
}


def settled(saved: Any) -> Any:
    """What the homepage saved, without the figures that RKI-259 changes."""
    return {
        part: {k: v for k, v in rows.items() if (part, k) not in BEFORE}
        if isinstance(rows, dict)
        else [
            row
            for row in rows
            if (part, row.get("name") or row["merchant"]) not in BEFORE
        ]
        for part, rows in saved.items()
    }


def shown(saved: Any, served: Any) -> Any:
    """The part of the API's answer that the homepage repeats."""
    if isinstance(saved, dict) and isinstance(served, dict):
        return {key: shown(value, served.get(key)) for key, value in saved.items()}
    if isinstance(saved, list) and isinstance(served, list):
        for key in ("id", "security_id"):
            if saved and key in saved[0]:
                rows = {row[key]: row for row in served}
                return [shown(row, rows.get(row[key])) for row in saved]
        return [shown(*pair) for pair in zip(saved, served, strict=True)]
    return served


def test_browser_homepage_matches_the_demo(demo: Engine) -> None:  # noqa: F811
    seed(demo)
    seed_history(demo)
    seed_portfolio(demo)
    saved = json.loads(EXCERPTS.read_text())
    period = saved["trends"]["months"][0]["period"]
    saved = settled(saved)
    cafe = next(row for row in saved["transactions"] if row["merchant"] == "Cafe")
    cafe["merchant"] = "Café"
    api = [sys.executable, "-m", "uvicorn", "finance_api:app", "--host", "127.0.0.1"]
    with (
        server(api, dict(os.environ)) as api_url,
        web_server(api_url) as url,
        sync_playwright() as playwright,
    ):
        browser = playwright.chromium.launch()
        page = browser.new_page()

        def ask(path: str) -> Any:
            answer = page.request.get(f"{api_url}/v1/demo/{path}")
            assert answer.ok
            return answer.json()

        served = {
            "overview": ask("overview"),
            "transactions": ask("transactions")["items"],
            "accounts": ask("accounts"),
            # Trends opens at the latest month with transactions.
            "trends": ask(f"cash-flow?start={period}"),
        }
        assert shown(saved, served) == saved

        for title, figures in (
            ("Overview", ("$642.18 owed",)),
            ("Trends", ("$3,283.13", "$1,043.35")),
            ("Transactions", ("Main checking to Rewards card",)),
        ):
            page.goto(url)
            card = page.get_by_role("article").filter(
                has=page.get_by_text(title, exact=True)
            )
            for figure in figures:
                expect(card).to_contain_text(figure)
            card.click()
            expect(page.get_by_role("heading", level=1)).to_have_text(title)
            for figure in figures:
                expect(page.get_by_role("main")).to_contain_text(figure)
            if title == "Overview":
                main = page.get_by_role("main")
                main.get_by_text("View all alerts").click()
                expect(
                    main.get_by_role("region", name="Alerts", exact=True)
                ).to_contain_text("above usual")
                expect(
                    main.get_by_role("region", name="Accounts", exact=True)
                ).to_have_count(0)
