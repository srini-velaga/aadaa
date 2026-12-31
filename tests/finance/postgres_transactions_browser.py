"""Transactions through Next.js and the local demo API."""

import os
import sys
from datetime import timedelta

from financial_core.accounts import Account, AccountType
from financial_core.cash_flow import cash_flow
from incomplete_sample import PENDING, add_pending
from playwright.sync_api import expect, sync_playwright
from postgres import admin, demo, server, web_server  # noqa: F401
from sqlalchemy import Engine

from database.demo import DEMO
from database.history import BROKERAGE, seed_history, transactions
from database.seed import ACCOUNTS, seed


def test_browser_transactions(demo: Engine) -> None:  # noqa: F811
    api = [sys.executable, "-m", "uvicorn", "finance_api:app", "--host", "127.0.0.1"]
    with (
        server(api, dict(os.environ)) as api_url,
        web_server(api_url) as url,
        sync_playwright() as playwright,
    ):
        browser = playwright.chromium.launch()
        page = browser.new_page()
        direct = []
        page.on("request", lambda r: direct.append(r.url) if "/v1/" in r.url else None)
        route = url + "/transactions"
        page.goto(route)
        expect(page.get_by_text("No transactions yet")).to_be_visible()
        seed(demo)
        seed_history(demo)
        add_pending(demo)
        page.set_viewport_size({"width": 360, "height": 780})
        page.reload()
        rows = page.locator("[data-transaction-id]")
        ordered = sorted(
            [*transactions(), *PENDING],
            key=lambda r: (r.pending, r.posted_on, r.id),
            reverse=True,
        )
        owned = [account for account in ACCOUNTS if account.owner_id == DEMO]
        owned.append(Account(DEMO, BROKERAGE, AccountType.INVESTMENT, "USD", None))
        pairs = cash_flow(DEMO, owned, ordered).transfers.matched
        position = {row.id: index for index, row in enumerate(ordered)}
        hidden = {
            max(position[pair.outflow_id], position[pair.inflow_id]) for pair in pairs
        }

        def visible(limit: int) -> list[str]:
            return [
                str(row.id)
                for index, row in enumerate(ordered[:limit])
                if index not in hidden
            ]

        first_page = visible(50)
        expect(page.get_by_role("searchbox")).to_be_in_viewport()
        expect(page.locator(".scene")).to_have_count(0)
        first = page.locator("tr:has([data-transaction-id])").first
        expect(first).to_be_in_viewport(ratio=1)
        assert first.evaluate("""row => {
          const r = row.getBoundingClientRect();
          const hit = document.elementFromPoint(r.left+16,r.bottom-5);
          return scrollY === 0 && row.contains(hit)
        }""")
        page.set_viewport_size({"width": 1280, "height": 900})
        assert len(ordered) > 50
        more = page.get_by_role("button", name="Load more", exact=True)
        for offset in range(0, len(ordered), 50):
            if offset:
                more.click()
            prefix = visible(offset + 50)
            expect(rows).to_have_count(len(prefix))
            assert (
                rows.evaluate_all("els => els.map(e => e.dataset.transactionId)")
                == prefix
            )
            expect(page).to_have_url(route)
        expect(more).to_have_count(0)
        expect(
            page.get_by_text("51 moves between your accounts", exact=False)
        ).to_be_visible()
        expect(
            page.get_by_role("row").filter(has_text="Card payment").first
        ).to_contain_text("Moved $528.67")
        rows.first.click()
        detail = page.get_by_role("dialog")
        expect(detail).to_contain_text("Category edits are not available yet")
        expect(detail.get_by_role("combobox")).to_have_count(0)
        expect(
            detail.get_by_role("button", name="Don’t count in spending")
        ).to_have_count(0)
        page.keyboard.press("Escape")

        checking = [r for r in ordered if r.account_id.int == 101]
        name = "Main checking"
        row = page.get_by_role("row").filter(
            has=page.locator(f'[data-transaction-id="{checking[0].id}"]')
        )
        expect(row).to_contain_text(name)
        page.get_by_role("button", name="Filters", exact=True).click()
        page.get_by_label("Account", exact=True).select_option(label=name)
        expect(page).to_have_url(route + f"?account_id={checking[0].account_id}")
        expect(rows).to_have_count(len(checking[:50]))
        assert rows.evaluate_all("els => els.map(e => e.dataset.transactionId)") == [
            str(r.id) for r in checking[:50]
        ]

        payment = page.get_by_role("row").filter(has_text="Card payment").first
        expect(payment).to_contain_text("To Rewards card")
        expect(payment).to_contain_text("Money out -$528.67")
        day = ordered[0].posted_on
        day_link = route + f"?start={day}&end={day + timedelta(days=1)}"
        page.goto(day_link + "&cursor=ignored&status=invalid")
        expect(page).to_have_url(day_link)
        expect(page.get_by_label("To", exact=True)).to_have_value(str(day))
        expect(rows).to_have_count(sum(row.posted_on == day for row in ordered))

        # Trends opens on the pace and keeps the history. Filter handoffs still focus
        # results.
        page.goto(url + "/trends")
        scene = page.get_by_role("main").locator(".scene").first
        expect(scene).to_contain_text("Spent by Dec 31, 2025")
        expect(scene).to_contain_text("$3,283.13")
        expect(scene).to_contain_text("the usual")
        expect(scene.get_by_role("slider", name="Spending by day")).to_be_visible()
        page.get_by_role("button", name="History", exact=True).click()
        expect(scene).to_contain_text("Spent in Dec 2025")
        expect(scene).to_contain_text("$3,283.13")
        expect(scene).to_contain_text("$4,800.00 came in")
        slider = scene.get_by_role("slider", name="Spending by month")
        slider.press("End")
        expect(scene.locator("[data-part=selected]")).to_be_visible()
        slider.press("Escape")
        expect(scene.locator("[data-part=selected]")).to_have_count(0)
        scene.get_by_text("View data").click()
        expect(scene.get_by_role("table")).to_contain_text("$3,283.13")
        page.goto(route + "?start=2025-12-01&end=2026-01-01&category=groceries")
        expect(rows.first).to_be_visible()
        expect(page.get_by_role("heading", name="Results")).to_be_focused()
        expect(page.get_by_role("search")).to_be_in_viewport()
        for cell in page.get_by_role("cell", name="Groceries", exact=True).all():
            expect(cell).to_be_visible()
        expect(scene).to_have_count(0)

        # Every match counts, as Trends counts them, and Back brings them back.
        groceries = -sum(
            r.amount.amount
            for r in ordered
            if r.category == "groceries"
            and str(r.posted_on) >= "2025-12-01"
            and not r.pending
        )
        totals = page.get_by_label("Totals of all matches")
        spent = f"${groceries:,.2f} spent"
        expect(totals).to_contain_text(spent)
        page.set_viewport_size({"width": 360, "height": 780})
        page.evaluate("scrollTo(0, 0)")
        expect(first).to_be_in_viewport(ratio=1)
        page.set_viewport_size({"width": 1280, "height": 900})
        page.goto(route)
        expect(rows).to_have_count(len(first_page))
        expect(totals).to_have_count(0)
        page.go_back()
        expect(totals).to_contain_text(spent)

        link = route + "?status=pending&search=cafe"
        page.goto(link)
        expect(rows).to_have_count(1)
        search = page.get_by_role("searchbox")
        page.get_by_role("navigation", name="Main").get_by_role(
            "link", name="Transactions"
        ).click()
        expect(page).to_have_url(route)
        expect(search).to_have_value("")
        expect(page.get_by_label("Status", exact=True)).to_have_value("")
        expect(rows).to_have_count(len(first_page))
        page.go_back()
        expect(page).to_have_url(link)
        expect(rows).to_have_count(1)
        search.fill("no such merchant")
        expect(page.get_by_text("No matching transactions")).to_be_visible()
        empty = route + "?status=pending&search=no+such+merchant"
        expect(page).to_have_url(empty)
        expect(search).to_be_focused()
        page.reload()
        expect(search).to_have_value("no such merchant")
        expect(page.get_by_text("No matching transactions")).to_be_visible()
        page.go_back()
        expect(search).to_have_value("cafe")
        expect(page.get_by_label("Status", exact=True)).to_have_value("pending")
        expect(rows).to_have_count(1)
        page.go_forward()
        expect(page.get_by_text("No matching transactions")).to_be_visible()

        page.goto(route + "?account_id=00000000-0000-0000-0000-000000000000")
        alert = page.get_by_role("region", name="Results").get_by_role("alert")
        expect(alert).to_contain_text("Account not found")
        expect(page.get_by_text("No matching transactions")).to_have_count(0)
        page.get_by_role("button", name="Clear filters").click()
        expect(page).to_have_url(route)
        expect(rows).to_have_count(len(first_page))
        with demo.begin() as conn:
            conn.exec_driver_sql("REVOKE SELECT ON accounts FROM finance_demo_reader")
        page.reload()
        expect(alert).to_contain_text("Transactions could not be loaded")
        with demo.begin() as conn:
            conn.exec_driver_sql("GRANT SELECT ON accounts TO finance_demo_reader")
        page.get_by_role("button", name="Try again", exact=True).click()
        expect(rows).to_have_count(len(first_page))
        page.get_by_role("button", name="Needs review").click()
        review = page.get_by_role("button", name="Try again: Questions to review")
        review.click()
        expect(review).to_have_count(0)
        assert not direct
        browser.close()
