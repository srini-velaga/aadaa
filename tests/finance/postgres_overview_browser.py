"""The overview through Next.js, the demo API and PostgreSQL."""

import os
import re
import sys
from datetime import date
from decimal import Decimal
from uuid import UUID

from incomplete_sample import add_pending, lose_balance
from playwright.sync_api import expect, sync_playwright
from postgres import (  # noqa: F401
    admin,
    assert_stable_layout,
    demo,
    observe_layout_shifts,
    server,
    web_server,
)
from postgres_ledger import record
from sqlalchemy import Engine

from database.balances import record_balance
from database.demo import DEMO
from database.history import CHECKING, SAVINGS, seed_history
from database.seed import seed


def test_cash_flow_breakdown(demo: Engine) -> None:  # noqa: F811
    seed(demo)
    seed_history(demo)
    api = [sys.executable, "-m", "uvicorn", "finance_api:app", "--host", "127.0.0.1"]
    with (
        server(api, dict(os.environ)) as api_url,
        web_server(api_url) as url,
        sync_playwright() as playwright,
    ):
        browser = playwright.chromium.launch()
        page = browser.new_page()
        page.goto(url + "/trends")
        page.get_by_role("button", name="History", exact=True).click()
        page.get_by_text("Period totals", exact=True).click()
        page.get_by_role("button", name="Expand cash flow").click()
        view = page.get_by_role("dialog", name="Cash flow")
        expect(view).to_contain_text("December 2025")
        expect(view).to_contain_text("$1,516.87")
        view.get_by_role("button", name=re.compile("^Transport")).click()
        expect(view.get_by_role("region", name="Transport")).to_contain_text(
            "$1,043.35"
        )
        view.get_by_role("button", name=re.compile("Oak Auto")).click()
        expect(view.get_by_text("Dec 5", exact=True)).to_be_visible()
        expect(view.locator("li li").filter(has_text="Dec 5")).to_contain_text(
            "$965.40"
        )
        view.get_by_role("button", name="Compare").click()
        expect(view).to_contain_text("$1,099.66")
        expect(view).to_contain_text("more spent than November")
        expect(
            view.get_by_role("button", name=re.compile("^Transport.*more"))
        ).to_be_visible()
        view.get_by_role("button", name=re.compile("^Transport.*more")).click()
        view.get_by_role("link", name=re.compile("^View .*purchases?")).click()
        expect(page).to_have_url(re.compile("/transactions"))
        page.go_back()
        expect(view).to_contain_text("Transport")
        view.get_by_role("button", name="Back to Trends").click()
        expect(page.get_by_role("group", name="Rolling period")).to_be_visible()
        browser.close()


def test_trends(demo: Engine) -> None:  # noqa: F811
    seed(demo)
    seed_history(demo)
    with demo.begin() as conn:
        record(conn, DEMO, "earlier", account_id=CHECKING, posted_on=date(2024, 12, 1))
    api = [sys.executable, "-m", "uvicorn", "finance_api:app", "--host", "127.0.0.1"]
    with (
        server(api, dict(os.environ)) as api_url,
        web_server(api_url) as url,
        sync_playwright() as playwright,
    ):
        browser = playwright.chromium.launch()
        for width in (360, 1280):
            page = browser.new_page(
                viewport={"width": width, "height": 900}, has_touch=width == 360
            )
            page.goto(url + "/overview")
            page.get_by_role("link", name="Trends").click()
            main = page.get_by_role("main")
            result = main.get_by_role("region", name="Amount spent")
            expect(result).to_contain_text("$3,283.13")
            merchants = main.get_by_role("region", name="Merchants")
            repair = merchants.get_by_role("button", name=re.compile("oak auto", re.I))
            repair.click()
            paid = merchants.get_by_role("listitem").filter(has_text="Dec 5")
            expect(paid.last).to_contain_text("$965.40")
            # The history and December cover the same accounts, so it is said once.
            covered = main.get_by_text("5 of 5 accounts included").filter(visible=True)
            expect(main.get_by_text("Loading account coverage…")).to_have_count(0)
            expect(covered).to_have_count(1)
            main.get_by_role("button", name="Cash flow", exact=True).click()
            expect(covered).to_have_count(1)
            main.get_by_role("button", name="Spending", exact=True).click()
            main.get_by_role("button", name="History", exact=True).click()
            for interval, latest, earlier in (
                ("Month", "December 2025", "November 2025"),
                ("Quarter", "Q4 2025", "Q3 2025"),
                ("Year", "2025", "2024"),
            ):
                main.get_by_role("button", name=interval, exact=True).click()
                expect(result.get_by_role("heading")).to_have_text(
                    re.compile("^" + latest)
                )
                main.get_by_role("button", name="Earlier", exact=True).click()
                expect(result).to_contain_text(earlier)
                row = (
                    main.get_by_role("list", name="Spending by category")
                    .get_by_role("button")
                    .first
                )
                if interval == "Year":
                    expect(result).to_contain_text("Partial")
                assert page.evaluate(
                    "document.documentElement.scrollWidth <= innerWidth"
                )
                row.click()
                trend = main.get_by_role("slider", name=re.compile(" spending$"))
                expect(trend).to_have_attribute(
                    "aria-valuetext", re.compile("^" + earlier)
                )
                assert page.evaluate(
                    "document.documentElement.scrollWidth <= innerWidth"
                )
                main.get_by_role("button", name="Back", exact=True).click()
                expect(row).to_be_focused()
                expect(result).to_contain_text(earlier)
                main.get_by_role("button", name="Later").click()
                expect(result).to_contain_text(latest)
                expect(main.get_by_role("button", name="Later")).to_be_disabled()
            main.get_by_role("button", name="Month", exact=True).click()
            transport = main.locator('[data-line="transport"]')
            transport.click()
            detail = main.get_by_role("region", name="Transport")
            slider = detail.get_by_role("slider")
            # Opening moves focus and may scroll, so a tap before that can miss.
            expect(
                detail.get_by_role("button", name="Back", exact=True)
            ).to_be_focused()
            if width == 360:
                slider.get_by_text("Nov", exact=True).tap()
            else:
                slider.press("ArrowLeft")
            expect(slider).to_have_attribute("aria-valuetext", re.compile("^November"))
            # Enter leaves at once, so send it from the keyboard to the focused link.
            detail.get_by_role("link").focus()
            page.keyboard.press("Enter")
            expect(page).to_have_url(
                url + "/transactions?start=2025-11-01&end=2025-12-01&category=transport"
            )
            page.go_back()
            expect(slider).to_have_attribute("aria-valuetext", re.compile("^November"))
            detail.get_by_role("button", name="Back", exact=True).click()
            expect(transport).to_be_focused()
            expect(result).to_contain_text("December 2025")
            main.get_by_role("button", name="Year", exact=True).click()
            main.get_by_role("button", name="Cash flow", exact=True).click()
            expect(
                main.get_by_role("button", name="Year", exact=True)
            ).to_have_attribute("aria-pressed", "true")
            main.get_by_role("button", name="Month", exact=True).click()
            flow = main.get_by_role("region", name="Cash flow", exact=True)
            shown = main.get_by_role("combobox", name="Period shown")
            expect(shown).to_have_value("2025-12")
            expect(flow).to_contain_text("Kept$1,516.87")
            expect(flow).to_contain_text("$3,283.13")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            main.get_by_role("button", name="Compare").click()
            expect(flow).to_contain_text("Compared with November")
            expect(flow).to_contain_text("more than November")
            expect(main.get_by_role("region", name="December recap")).to_have_count(0)
            main.get_by_role("button", name="Flow", exact=True).click()
            recap = main.get_by_role("region", name="December recap")
            expect(recap).to_contain_text("What changed since November")
            # The same comparison, with the merchants and purchases of both months.
            recap.get_by_text(re.compile("^Transport rose")).click()
            car = recap.get_by_role("button", name="See both months").filter(
                visible=True
            )
            car.click()
            view = page.get_by_role("dialog", name="Cash flow")
            expect(view.get_by_role("button", name="Compare")).to_have_attribute(
                "aria-pressed", "true"
            )
            both = view.get_by_role("region", name="Transport")
            expect(both).to_contain_text("above November")
            view.get_by_role("button", name="Back to Cash flow").click()
            expect(car).to_be_focused()
            main.get_by_role("button", name="Earlier").click()
            expect(shown).to_have_value("2025-11")
            recap = main.get_by_role("region", name="November recap")
            # Leaving for each of the figures and going back keeps the month.
            for link, address in (
                ("View November transactions", "/transactions?start=2025-11-01"),
                ("Net worth change", "/overview"),
                ("Card rewards", "/overview#accounts"),
            ):
                recap.get_by_role("link", name=link).focus()
                page.keyboard.press("Enter")
                page.wait_for_url(url + address + "*")
                page.go_back()
                expect(shown).to_have_value("2025-11")
                expect(recap).to_be_visible()
            if width == 1280:
                # The full screen view can move to a year, but it was opened for
                # November.
                main.get_by_role("button", name="Expand cash flow").click()
                view.get_by_role("button", name="Year", exact=True).click()
                view.get_by_role("button", name=re.compile("^Transport")).click()
                view.get_by_role("link", name=re.compile("^View .*purchases?")).click()
                page.wait_for_url(url + "/transactions*")
                page.go_back()
                view.get_by_role("button", name="Back to Cash flow").click()
                expect(shown).to_have_value("2025-11")
            # A category goes to its transactions, and Back opens it again.
            flow.get_by_role("button", name=re.compile("^Transport")).click()
            flow.get_by_role("link", name=re.compile("^View .*purchases?")).click()
            page.wait_for_url(url + "/transactions*")
            page.go_back()
            expect(flow.get_by_role("region", name="Transport")).to_be_visible()
            expect(shown).to_have_value("2025-11")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            main.get_by_role("button", name="Forecast").click()
            expect(
                main.get_by_text(re.compile("Likely costs in .* [0-9]{4}"))
            ).to_be_visible()
            expect(main.get_by_role("group", name="Period")).to_have_count(0)
            # Net worth is on Overview alone.
            expect(
                main.get_by_role("group", name="Trends").get_by_role("button")
            ).to_have_text(["Spending", "Cash flow", "Forecast"])
            expect(page).to_have_url(url + "/trends")
            # Links from before the review moved here open the finished month.
            page.goto(url + "/trends#review")
            expect(shown).to_have_value("2025-12")
            expect(main.get_by_role("region", name="December recap")).to_be_visible()
            page.close()
        browser.close()


def test_browser_overview(demo: Engine) -> None:  # noqa: F811
    api = [sys.executable, "-m", "uvicorn", "finance_api:app", "--host", "127.0.0.1"]
    with (
        server(api, dict(os.environ)) as api_url,
        web_server(api_url) as url,
        sync_playwright() as playwright,
    ):
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 360, "height": 800})
        requests: list[str] = []
        page.on("request", lambda request: requests.append(request.url))
        page.goto(url + "/overview")
        main = page.get_by_role("main")
        expect(main.get_by_role("heading", name="No accounts yet")).to_be_visible()
        for role in ("article", "table", "link"):
            expect(main.locator(".bg-mint").get_by_role(role)).to_have_count(0)
        expect(main).not_to_contain_text("Unavailable")
        expect(main.get_by_role("region", name="Alerts")).to_have_count(0)
        seed(demo)
        seed_history(demo)
        lose_balance(demo, SAVINGS, date(2025, 8, 31))
        add_pending(demo)
        for width in (1440, 390):
            tab = browser.new_page(viewport={"width": width, "height": 900})
            observe_layout_shifts(tab)
            tab.goto(url + "/overview")
            expect(tab.get_by_role("region", name="Balances")).to_contain_text(
                "Brokerage unavailable"
            )
            expect(
                tab.get_by_role("main").get_by_text("View all alerts")
            ).to_be_visible()
            expect(tab.get_by_role("region", name="Accounts")).to_be_visible()
            recent = tab.get_by_role("region", name="Recent activity")
            expect(recent).to_be_visible()
            # The same as on Trends.
            expect(tab.get_by_role("main")).to_contain_text("Kept$1,516.87")
            expect(tab.get_by_role("button", name="Add account")).to_have_count(0)
            for name in ("Spending", "Cash flow", "Looking ahead", "Alerts"):
                expect(tab.get_by_role("region", name=name, exact=True)).to_have_count(
                    0
                )
            assert_stable_layout(tab)
            tab.close()
        page.reload()
        balances = main.get_by_role("region", name="Balances", exact=True)
        flow = main.get_by_role("region", name="Cash flow", exact=True)
        costs = main.get_by_role("region", name="Spending", exact=True)
        ahead = main.get_by_role("region", name="Forecast", exact=True)
        headline = balances.locator(".scene")
        expect(headline).to_contain_text("$9,143.32")
        expect(headline.get_by_text("since Dec 31, 2024")).to_be_visible()
        expect(headline).to_contain_text("As of Jan 1, 2026 · 4 of 5 accounts included")
        summary = headline.locator("summary").first
        expect(summary).to_have_text("Brokerage unavailable")
        expect(summary).to_be_visible()
        assert summary.evaluate("el => el.offsetHeight >= 44 && el.offsetWidth >= 44")
        facts: list[str | re.Pattern[str]] = [
            "1 account has no known balance and is left out.",
            "Accounts: Brokerage",
            "Net worth is unknown in 1 period of this range.",
            "Oldest included balance Jan 1, 2026",
            re.compile(r"Read .*\d+:\d\d [AP]M UTC"),
        ]
        expect(headline.locator("details").first).not_to_have_attribute("open", "")
        for fact in facts:
            expect(headline.get_by_text(fact)).to_be_hidden()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        summary.press("Enter")
        for fact in facts:
            expect(headline.get_by_text(fact)).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        summary.press("Space")
        expect(headline.locator("details[open]")).to_have_count(0)
        trend = balances.get_by_role("slider")
        chart = flow.get_by_role("slider").first
        figtree = re.compile("figtree", re.I)
        for element in (
            main.get_by_role("heading", name="Overview", exact=True),
            headline.locator("h2"),
            headline.locator("summary").first,
        ):
            expect(element).to_have_css("font-family", figtree)
        expect(headline.locator("h2")).to_have_css("font-weight", "600")
        expect(headline.locator(".figure").first).to_have_css(
            "font-variant-numeric", "tabular-nums"
        )
        trend.press("Home")
        trend.press("ArrowRight")
        expect(trend).to_have_attribute("aria-valuetext", re.compile("Feb 2025"))
        expect(headline.locator("h2")).to_have_text("Known net worth")
        expect(headline.locator("[data-part=picked]")).to_contain_text("Feb 2025")
        trend.press("Escape")
        period = main.get_by_role("group", name="Period", exact=True)
        # In December the year to date is the whole year.
        expect(period.get_by_role("button")).to_have_count(3)
        for name, since in (
            ("1M", "Nov 30, 2025"),
            ("3M", "Sep 30, 2025"),
            ("1Y", "Dec 31, 2024"),
        ):
            period.get_by_role("button", name=name).press("Enter")
            expect(headline).to_contain_text(f"since {since}")
            expect(headline).to_contain_text("As of Jan 1, 2026")
        page.goto(url + "/trends")
        main.get_by_role("button", name="History", exact=True).click()
        main.get_by_text("Period totals", exact=True).click()
        expect(flow).to_contain_text("$41,400.00")
        costs.locator("summary").last.press("Enter")
        expect(costs.get_by_text("3 transactions are not counted")).to_be_visible()
        expect(flow.get_by_role("slider")).to_have_count(1)
        expect(chart.locator("svg text").first).to_have_css("font-family", figtree)
        expect(chart.locator("svg text").first).to_have_css(
            "font-variant-numeric", "tabular-nums"
        )
        chart.press("Home")
        tip = chart.locator("strong").first
        expect(tip).to_be_visible()
        expect(tip).to_have_css("font-family", figtree)
        expect(tip).to_have_css("font-variant-numeric", "tabular-nums")
        chart.press("Escape")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

        rolling = main.get_by_role("group", name="Rolling period")
        for name, first, month in (
            ("1M", "Dec", 12),
            ("3M", "Oct", 10),
            ("YTD", "Jan", 1),
        ):
            rolling.get_by_role("button", name=name).press("Enter")
            for region in (flow, costs):
                expect(region).to_contain_text(f"{first} 1, 2025 to Dec 31, 2025")
            expect(
                costs.get_by_role("link", name="See transactions")
            ).to_have_attribute(
                "href", f"/transactions?start=2025-{month:02}-01&end=2026-01-01"
            )
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        link = "/transactions?start=2025-01-01&end=2026-01-01"
        income = flow.get_by_role("link", name="$41,400.00")
        spending = costs.get_by_role("link", name="See transactions")
        expect(income).to_have_attribute("href", link + "&category=income")
        expect(spending).to_have_attribute("href", link)
        entries = costs.get_by_role("list", name="Spending by category")
        expect(entries.get_by_role("link")).to_have_count(5)
        more = entries.get_by_role("button", name=re.compile(r"^\d+ more"))
        more.press("Enter")
        expect(more).to_have_attribute("aria-expanded", "true")
        page.keyboard.press("Tab")
        expect(entries.get_by_role("link").nth(5)).to_be_focused()
        more.press("Enter")
        expect(entries.get_by_role("link")).to_have_count(5)
        groceries = entries.get_by_role("link", name=re.compile("^Groceries"))
        page.evaluate("window.overviewNavigation = true")
        groceries.press("Enter")
        expect(page).to_have_url(url + link + "&category=groceries")
        expect(main.locator("[data-transaction-id]:visible").first).to_be_visible()
        expect(main.get_by_role("searchbox")).to_have_css("font-family", figtree)
        assert all(request.startswith(url + "/") for request in requests)
        assert page.evaluate("window.overviewNavigation")

        page.goto(url + "/trends")
        main.get_by_role("button", name="Forecast", exact=True).click()
        expect(ahead.get_by_role("link", name="All recurring")).to_have_attribute(
            "href", "/overview/recurring"
        )
        expect(ahead.locator(".figure")).to_have_text("$2,319")
        expect(ahead.get_by_role("listitem").first).to_contain_text("Cedar Apartments")
        # What the other part is made of, down to the purchases of one month.
        ahead.get_by_role("button", name=re.compile("^Other spending")).click()
        other = page.get_by_role("dialog", name="Other spending")
        expect(other).to_contain_text("$617.54")
        expect(other.get_by_text("Middle", exact=True)).to_have_count(2)
        other.locator("summary").first.click()
        other.get_by_role("button", name=re.compile("^See ")).click()
        expect(other.locator("details[open] > div > ul").nth(1)).to_be_visible()
        other.get_by_role("button", name="Close").click()
        expect(other).to_have_count(0)
        saved = ahead.get_by_role("button", name=re.compile(r"Saved in November"))
        saved.press("Enter")
        dialog = page.get_by_role("dialog", name="Cash flow")
        expect(dialog).to_contain_text("November 2025")
        expect(dialog.get_by_role("button", name="Flow", exact=True)).to_have_attribute(
            "aria-pressed", "true"
        )
        page.keyboard.press("Escape")
        expect(saved).to_be_focused()
        with demo.begin() as conn:
            conn.exec_driver_sql(
                "REVOKE SELECT ON transactions FROM finance_demo_reader"
            )
        page.goto(url + "/overview")
        expect(headline).to_contain_text("$9,143.32")
        # The questions come from the report of the month.
        retry = main.get_by_role("button", name="Try again: This month")
        expect(retry).to_be_visible()
        again = main.get_by_role("button", name="Try again: Alerts")
        expect(again).to_be_visible()
        with demo.begin() as conn:
            conn.exec_driver_sql("GRANT SELECT ON transactions TO finance_demo_reader")
        retry.press("Enter")
        expect(retry).to_have_count(0)
        again.press("Enter")
        expect(main.get_by_text("View all alerts")).to_be_visible()
        expect(headline).to_contain_text("$9,143.32")

        # Three assets and a card with a positive amount owed.
        def update(day: int, amounts: tuple[int | None, ...]) -> None:
            with demo.begin() as conn:
                for number, amount in enumerate(amounts, 101):
                    value = None if amount is None else Decimal(amount)
                    record_balance(
                        conn, DEMO, UUID(int=number), "USD", value, date(2026, 2, day)
                    )
            page.reload()

        update(1, (1000, 500, 200, 0))
        expect(headline).to_contain_text("$1,300.00")
        update(2, (0, 0, 0, 0))
        expect(headline).to_contain_text("$0.00")
        update(3, (None, None, None, None))
        expect(headline).to_contain_text("Unavailable")
        expect(headline).not_to_contain_text("$0.00")
        expect(headline).to_contain_text("0 of 5 accounts included")
        expect(summary).to_have_text("5 accounts are not included")
        summary.press("Enter")
        expect(headline.get_by_text("5 accounts have no known balance")).to_be_visible()

        with demo.begin() as conn:
            conn.exec_driver_sql("REVOKE SELECT ON accounts FROM finance_demo_reader")
        page.reload()
        alerts = main.get_by_role("alert")
        expect(alerts.filter(has_text="Net worth could not be loaded.")).to_be_visible()
        expect(balances).to_have_count(0)
        expect(
            alerts.filter(has_text="This month could not be loaded.")
        ).to_be_visible()
        expect(main.locator("time")).to_have_count(0)
        expect(main).not_to_contain_text("$")
        browser.close()


def test_demo_alerts(demo: Engine) -> None:  # noqa: F811
    seed(demo)
    seed_history(demo)
    api = [sys.executable, "-m", "uvicorn", "finance_api:app", "--host", "127.0.0.1"]
    with (
        server(api, dict(os.environ)) as api_url,
        web_server(api_url) as url,
        sync_playwright() as playwright,
    ):
        browser = playwright.chromium.launch()
        page = browser.new_page()
        posts: list[str] = []
        page.on(
            "request", lambda r: posts.append(r.url) if r.method == "POST" else None
        )
        page.goto(url + "/overview")
        tile = page.get_by_role("region", name="Alerts", exact=True)
        all_alerts = page.get_by_role("main").get_by_text("View all alerts")
        all_alerts.press("Enter")
        cross = tile.get_by_role("button", name="Mark as read").first
        for text in (
            "Transport is $968 above usual",
            "Shopping is $110 above usual",
            "Groceries hit its usual month",
            "Paycheck arrived",
            "Streaming went up by $2",
        ):
            expect(tile).to_contain_text(text)
            cross.click()
        quarter = tile.get_by_role("link", name=re.compile("New 5% categories Jan 1"))
        expect(quarter).to_contain_text("Quarterly Cash. Activate and add yours.")
        cross.click()
        expect(tile.get_by_role("button", name="Read", exact=True)).to_have_count(6)
        tile.get_by_role("button", name="Restore alerts").click()
        expect(all_alerts).to_be_focused()
        expect(tile.get_by_role("button", name="Mark as read")).to_have_count(6)
        assert not posts
        front = tile.get_by_role("link", name="Transport is $968 above usual")
        front.click()
        expect(page).to_have_url(url + "/trends#cash-flow")
        expect(
            page.get_by_role("button", name="Compare", exact=True)
        ).to_have_attribute("aria-pressed", "true")
        panel = page.get_by_role("region", name="Transport")
        expect(panel).to_contain_text("Usual")
        expect(panel).to_contain_text("$75.15")
        page.goto(url + "/overview")
        all_alerts.click()
        puts: list[str] = []
        page.on("request", lambda r: puts.append(r.url) if r.method == "PUT" else None)
        page.emulate_media(reduced_motion="reduce")
        tile.get_by_role("link", name="Streaming went up by $2").click()
        expect(page).to_have_title("Recurring payments · aadaa")
        expect(page.get_by_role("link", name="Overview", exact=True)).to_have_attribute(
            "aria-current", "true"
        )
        row = page.get_by_role("button", name=re.compile("^Streaming"))
        expect(row).to_have_attribute("aria-expanded", "true")
        expect(row).to_be_focused()
        page.get_by_role("button", name="Not recurring").click()
        expect(page.get_by_role("button", name="Bring back Streaming")).to_be_focused()
        expect(row).to_have_count(0)
        page.reload()
        expect(row).to_be_visible()
        assert not puts

        page.set_viewport_size({"width": 360, "height": 800})
        page.goto(url + "/overview")
        all_alerts.click()
        expect(quarter).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        quarter.press("Enter")
        main = page.get_by_role("dialog", name="Accounts")
        line = main.get_by_role("button", name="About $149 earned in 2025, $95 fee")
        expect(line).to_have_attribute("aria-expanded", "true")
        wholesale = main.get_by_text("Wholesale clubs", exact=True).locator("..")
        expect(wholesale).not_to_contain_text("$")
        expect(main.get_by_role("button", name="Remove Dining, 5%")).to_have_count(0)
        form = main.get_by_role("form", name="Add a category")
        expect(form.get_by_role("button", name="Dining")).to_be_focused()
        expect(form.get_by_label("Rate", exact=True)).to_have_value("5")
        expect(form.get_by_label("From")).to_have_value("2026-01-01")
        expect(form.get_by_label("Until")).to_have_value("2026-03-31")
        writes: list[str] = []
        page.on(
            "request",
            lambda r: (
                writes.append(r.url)
                if r.method in {"PUT", "POST", "PATCH", "DELETE"}
                else None
            ),
        )
        form.get_by_role("button", name="Gas", exact=True).press("Space")
        form.get_by_role("button", name="Add", exact=True).press("Enter")
        remove = main.get_by_role("button", name="Remove Gas, 5%")
        expect(remove).to_be_visible()
        expect(line).to_be_visible()
        assert not writes
        # What was tried here is gone with the page.
        page.reload()
        line.click()
        expect(wholesale).to_be_visible()
        expect(remove).to_have_count(0)
        browser.close()
