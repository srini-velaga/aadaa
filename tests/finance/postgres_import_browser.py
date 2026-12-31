"""Uploading a CSV file as a signed-in owner, through Next.js and the private API."""

import os
import re
from uuid import UUID

import pytest
from playwright.sync_api import Browser, Locator, Page, Route, expect, sync_playwright
from postgres import add_account, admin, web_server  # noqa: F401
from postgres_ledger import CHECKING
from postgres_sign_in_browser import (  # noqa: F401
    USERS,
    PretendAuth,
    assert_fits,
    auth,
    running,
    sign_in,
)
from sqlalchemy import Engine, text

FIRST = UUID(int=11)
CLOSED = UUID(int=705)
BANK = "Synthetic manual 701"
CARD = "Synthetic manual 702"
SIGN = "An amount without a minus sign is"
MONEY = ("Money out", "Money in")
# Line 2 matches the stored -75 of March 1. Line 5 repeats line 4. Lines 6 and 7 are
# one row. Line 8 has no amount, and line 9 is not a date.
MARCH = b"""\xef\xbb\xbfPosted,Payee,Memo,Value
03/01/2026,Corner shop,,75.00
03/02/2026,Birch Books,,12.40
03/03/2026,Oak Coffee,,4.50
03/03/2026,Oak Coffee,,4.50
03/04/2026,"Cedar
Market",,31.10
03/05/2026,Fern Supply,,
Total,,,127.50
03/06/2026,Salary,,"-2,500.00"
"""


def button(page: Page, name: str) -> Locator:
    return page.get_by_role("main").get_by_role("button", name=name, exact=True)


def heading(page: Page, name: str) -> Locator:
    return page.get_by_role("main").get_by_role("heading", name=name, exact=True)


def upload(
    page: Page, content: bytes = MARCH, account: str = BANK, name: str = "March.csv"
) -> None:
    page.get_by_label("CSV file").set_input_files(
        {"name": name, "mimeType": "text/csv", "buffer": content}
    )
    page.get_by_label("Account", exact=True).select_option(label=account)
    button(page, "Continue").click()
    expect(heading(page, "Match the columns")).to_be_focused()


def match_columns(page: Page, sign: str = "Money out") -> None:
    for label, column in (
        ("Date", "Posted"),
        ("Amount", "Value"),
        ("Merchant", "Payee"),
    ):
        page.get_by_label(label, exact=True).select_option(column)
    page.get_by_label("Date format").select_option("MM/DD/YYYY")
    page.get_by_label(SIGN).select_option(label=sign)


def check(page: Page) -> None:
    button(page, "Check the file").click()
    expect(heading(page, "Review the rows")).to_be_focused()


def decide(page: Page) -> None:
    main = page.get_by_role("main")
    main.get_by_role("button", name="Skip all 2 rows that can’t be read").click()
    main.get_by_role("button", name="Skip all 2 possible duplicates").click()
    main.get_by_role("group", name="Cedar Market").get_by_label("Add").check()


def waiting_files(engine: Engine) -> int:
    with engine.connect() as conn:
        return conn.scalar(text("SELECT count(*) FROM import_previews")) or 0


def imported(engine: Engine) -> int:
    query = "SELECT count(*) FROM transactions WHERE import_id IS NOT NULL AND current"
    with engine.connect() as conn:
        return conn.scalar(text(query)) or 0


def signed_in(browser: Browser, url: str, width: int = 1280) -> Page:
    page = browser.new_page(viewport={"width": width, "height": 800})
    page.goto(url + "/transactions")
    sign_in(page, next(iter(USERS)))
    return page


def test_browser_import_and_undo(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, issuer = auth
    shots = os.environ.get("SCREENSHOTS")
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        with admin.begin() as conn:
            add_account(conn, FIRST, CLOSED.int, name="Closed")
            conn.execute(
                text("UPDATE accounts SET archived_at = now() WHERE id = :id"),
                {"id": CLOSED},
            )
        browser = playwright.chromium.launch()
        page = signed_in(browser, url, width=360)
        main = page.get_by_role("main")
        problems: list[str] = []
        page.on("pageerror", lambda error: problems.append(str(error)))

        def shot(name: str) -> None:
            assert_fits(page, name)
            if shots:
                page.screenshot(path=f"{shots}/{name}-360.png", full_page=True)
                page.set_viewport_size({"width": 1280, "height": 900})
                page.screenshot(path=f"{shots}/{name}-1280.png", full_page=True)
                page.set_viewport_size({"width": 360, "height": 800})

        rows = page.locator("[data-transaction-id]")
        expect(rows).to_have_count(1)
        expect(main.get_by_role("row").filter(has=rows)).to_contain_text("-$75.00")
        main.get_by_role("button", name="More", exact=True).click()
        main.get_by_role("link", name="Import transactions").click()
        expect(page).to_have_url(url + "/transactions/import")
        expect(heading(page, "Import transactions")).to_be_visible()
        expect(main).to_contain_text("after 24 hours at the latest")
        expect(main).to_contain_text("No imports yet")
        options = page.get_by_label("Account", exact=True).get_by_role("option")
        expect(options).to_have_text(["Choose…", BANK, CARD])
        shot("import-start")

        # With the keyboard alone up to the review.
        page.get_by_label("CSV file").set_input_files(
            {"name": "March.csv", "mimeType": "text/csv", "buffer": MARCH}
        )
        expect(main).to_contain_text("March.csv")
        expect(button(page, "Continue")).to_be_disabled()
        page.get_by_label("CSV file").focus()
        for key in ("Tab", "S", "Tab", "Enter"):
            page.keyboard.press(key)
        expect(heading(page, "Match the columns")).to_be_focused()
        assert waiting_files(admin) == 0
        # What the file makes clear is filled in and marked. The sign never is.
        merchant = page.get_by_label("Merchant", exact=True)
        for label, value in (
            ("Date", "Posted"),
            ("Amount", "Value"),
            ("Merchant", "Payee"),
            ("Date format", "MM/DD/YYYY"),
        ):
            field = page.get_by_label(label, exact=True)
            expect(field).to_have_value(value)
            expect(field).to_have_accessible_description(re.compile("^Suggested"))
        sample = main.get_by_role("region", name="How the first rows are read")
        expect(sample.get_by_role("listitem")).to_have_count(3)
        expect(sample).to_contain_text("Mar 1, 2026")
        expect(sample.get_by_text("In or out?")).to_have_count(3)
        expect(main).to_contain_text("Ignored and not saved: “Memo”")
        merchant.focus()
        page.keyboard.press("ArrowDown")
        expect(merchant).to_have_value("Memo")
        expect(merchant).to_have_accessible_description("In the first row: empty")
        expect(sample.get_by_text("Unknown merchant")).to_have_count(3)
        page.keyboard.press("ArrowUp")
        button(page, "Check the file").click()
        expect(main.locator("select[aria-invalid=true]")).to_have_count(1)
        expect(page.get_by_label(SIGN)).to_be_focused()
        page.keyboard.press("ArrowDown")
        page.keyboard.press("ArrowDown")
        expect(merchant).to_have_value("Payee")
        expect(sample).to_contain_text("-$75.00")
        expect(page.get_by_label("Date format")).to_have_value("MM/DD/YYYY")
        shot("import-columns")
        page.get_by_label(SIGN).focus()
        for key in ("Tab", "Tab", "Enter"):
            page.keyboard.press(key)
        expect(heading(page, "Review the rows")).to_be_focused()
        assert waiting_files(admin) == 1

        # Both totals show, so that a wrong sign is visible.
        expect(main).to_contain_text("+$2,500.00")
        expect(main).to_contain_text("-$127.50")
        expect(main).to_contain_text("Line 8")
        expect(main).to_contain_text("Line 9")
        expect(main.get_by_role("group", name="Corner shop")).to_contain_text(
            "Synthetic shop of owner 1"
        )
        expect(main.get_by_role("group", name="Oak Coffee")).to_contain_text("line 4")
        expect(main.get_by_role("group", name="Cedar Market")).to_contain_text(
            "Lines 6 to 7"
        )
        expect(main).to_contain_text("5 rows left to decide")
        expect(
            main.get_by_role("button", name=re.compile("^Add .* transactions?$"))
        ).to_be_disabled()
        shot("import-review")
        decide(page)
        expect(main).to_contain_text("Nothing left to decide")
        shot("import-decided")
        button(page, "Add 4 transactions").focus()
        page.keyboard.press("Enter")
        expect(heading(page, "4 transactions added")).to_be_focused()
        assert (waiting_files(admin), imported(admin)) == (0, 4)
        history = main.get_by_role("region", name="Earlier imports")
        expect(history.get_by_role("listitem")).to_have_count(1)
        expect(history).to_contain_text("March.csv")
        expect(history).to_contain_text(BANK)
        shot("import-done")

        # Transactions and Trends have the new figures.
        main.get_by_role("link", name="See your transactions").click()
        expect(rows).to_have_count(5)
        expect(rows.filter(has_text="Birch Books").first).to_be_visible()
        page.get_by_role("link", name="Trends").click()
        expect(heading(page, "Trends")).to_be_visible()
        expect(main).to_contain_text("$123.00")

        # The same file again is all duplicates.
        page.goto(url + "/transactions/import")
        upload(page)
        match_columns(page)
        check(page)
        expect(main.get_by_text("Already saved")).to_have_count(5)
        button(page, "Cancel").click()
        expect(heading(page, "Choose a file and account")).to_be_focused()
        expect(main).to_contain_text("The file was deleted")
        assert waiting_files(admin) == 0

        undo = history.get_by_role("button", name="Undo March.csv")
        undo.click()
        dialog = page.get_by_role("dialog", name="Undo this import?")
        expect(dialog).to_contain_text("4 transactions")
        assert dialog.evaluate("el => el.scrollWidth <= el.clientWidth")
        page.keyboard.press("Escape")
        expect(undo).to_be_focused()
        page.keyboard.press("Enter")
        page.route("**/v1/imports/*", lambda route: route.fulfill(status=503), times=1)
        dialog.get_by_role("button", name="Undo import").click()
        expect(dialog.get_by_role("alert")).to_contain_text("could not confirm")
        assert imported(admin) == 4
        dialog.get_by_role("button", name="Undo import").click()
        expect(dialog).to_be_hidden()
        expect(history.get_by_role("heading")).to_be_focused()
        expect(history).to_contain_text("Undone")
        expect(undo).to_have_count(0)
        assert imported(admin) == 0
        shot("import-undone")
        page.get_by_role("link", name="Transactions").click()
        expect(rows).to_have_count(1)
        expect(main.get_by_role("row").filter(has=rows)).to_contain_text("-$75.00")
        page.get_by_role("link", name="Trends").click()
        expect(heading(page, "Trends")).to_be_visible()
        expect(main).to_contain_text("$75.00")
        expect(main).not_to_contain_text("$123.00")
        page.get_by_role("link", name="Overview").click()
        expect(heading(page, "Overview")).to_be_visible()

        # From a manual account, which is then chosen already.
        main.get_by_role("link", name="Manage banks & accounts").click()
        card = page.get_by_role("dialog").get_by_role("article", name=CARD)
        card.get_by_role("link", name="Import transactions").click()
        chosen = page.get_by_label("Account", exact=True).locator("option:checked")
        expect(chosen).to_have_text(CARD)
        assert problems == []


def test_browser_import_problems(
    admin: Engine,  # noqa: F811
    auth: tuple[PretendAuth, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, issuer = auth
    with running(admin, issuer, monkeypatch) as url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = signed_in(browser, url)
        main = page.get_by_role("main")
        alert = main.get_by_role("alert")
        file = page.get_by_label("CSV file")

        def open_import() -> None:
            page.goto(url + "/transactions/import")
            expect(file).to_be_visible()

        # Files that can't be read are refused before anything is sent.
        open_import()
        for content, problem in (
            (b"", "no column names"),
            (b"Posted,Value\n\xff\xfe,1\n", "UTF-8"),
            (b"Posted,Value\n" + b"1" * 1_000_000, "larger than 1 MB"),
            (b"03/01/2026,-75.00,Oak\n03/02/2026,-1.00,Fir\n", "not column names"),
        ):
            file.set_input_files(
                {"name": "bad.csv", "mimeType": "text/csv", "buffer": content}
            )
            expect(alert).to_contain_text(problem)
            expect(button(page, "Continue")).to_be_disabled()

        # Names that can't be told apart, or are missing, are explained before that too.
        upload(page, b"Posted,Value,Value,Payee,\n03/01/2026,1,1,Oak,x\n")
        expect(main).to_contain_text("More than one column is called “Value”")
        expect(main).to_contain_text("One column has no name")
        expect(
            page.get_by_label("Amount", exact=True).get_by_role("option")
        ).to_have_text(["Choose…", "Posted", "Payee"])
        button(page, "Back").click()
        lines = b"Bank,March\n" + b"03/01/2026,1.00,Oak,\n" * 3
        upload(page, lines)
        expect(main).to_contain_text("don’t line up with the first row")
        expect(page.get_by_label("Date", exact=True)).to_have_value("")
        button(page, "Back").click()

        # A card's sign is suggested with its reason, for the owner to agree to.
        card = (
            b"Trans. Date,Post Date,Description,Amount,Category\n"
            b"03/01/2026,03/02/2026,CORNER SHOP,75.00,Supermarkets\n"
            b"03/02/2026,03/03/2026,BIRCH BOOKS,12.40,Merchandise\n"
            b"03/05/2026,03/05/2026,PAYMENT - THANK YOU,-250.00,Payments\n"
        )
        upload(page, card, CARD)
        sign = page.get_by_label(SIGN)
        expect(sign).to_have_value("")
        expect(sign).to_have_accessible_description(
            re.compile("Most amounts are positive, and this is a card")
        )
        if shots := os.environ.get("SCREENSHOTS"):
            for width in (360, 1280):
                page.set_viewport_size({"width": width, "height": 900})
                page.screenshot(path=f"{shots}/import-card-{width}.png", full_page=True)
        button(page, "Use money out").click()
        expect(sign).to_be_focused()
        expect(sign).to_have_value("money_out")
        expect(main).to_contain_text("+$250.00")
        # The reason was the kind of account, so another kind asks again, like another
        # amount does.
        button(page, "Back").click()
        page.get_by_label("Account", exact=True).select_option(label=BANK)
        button(page, "Continue").click()
        expect(sign).to_have_value("")
        amount = page.get_by_label("Amount", exact=True)
        expect(amount).to_have_value("Amount")
        sign.select_option("money_out")
        amount.select_option("Category")
        expect(sign).to_have_value("")
        sign.select_option("money_out")
        # A file chosen after it starts over.
        button(page, "Back").click()
        upload(page, card)
        expect(amount).to_have_value("Amount")
        expect(sign).to_have_value("")
        expect(button(page, "Use money out")).to_have_count(0)
        button(page, "Back").click()

        # A file with a column each for money out and money in needs no sign.
        two = (
            b"Transaction Date,Posted Date,Card No.,Description,Category,Debit,Credit\n"
            b"2026-02-01,2026-02-02,1001,CORNER SHOP,Merchandise,75.00,\n"
            b"2026-02-02,2026-02-03,1001,BIRCH BOOKS,Merchandise,12.40,0.00\n"
            b"2026-02-05,2026-02-05,1001,PAYMENT,Payment/Credit,,250.00\n"
            b"2026-02-06,2026-02-06,1001,OAK COFFEE,Dining,4.50,4.50\n"
        )
        upload(page, two, BANK)
        button(page, "Back").click()
        page.get_by_label("Account", exact=True).select_option(label=CARD)
        button(page, "Continue").click()
        layout = page.get_by_label("Amounts are")
        out, into = (page.get_by_label(name, exact=True) for name in MONEY)
        expect(layout).to_have_value("two")
        expect(out).to_have_value("Debit")
        expect(into).to_have_value("Credit")
        expect(sign).to_have_count(0)
        expect(main).to_contain_text("-$75.00")
        expect(main).to_contain_text("+$250.00")
        if shots:
            for width in (360, 1280):
                page.set_viewport_size({"width": width, "height": 900})
                page.screenshot(path=f"{shots}/import-two-{width}.png", full_page=True)
        into.select_option("Debit")
        button(page, "Check the file").click()
        expect(out).to_be_focused()
        expect(into).to_have_accessible_description(re.compile("different column"))
        into.select_option("Credit")
        check(page)
        expect(main).to_contain_text("+$250.00")
        expect(main).to_contain_text("-$87.40")
        expect(main).to_contain_text("both have an amount")
        expect(main).to_contain_text("exchange the columns for money out and money in")
        button(page, "Back").click()
        # The owner can say otherwise, and is then asked for the sign.
        layout.select_option("one")
        button(page, "Check the file").click()
        expect(page.get_by_label("Amount", exact=True)).to_be_focused()
        expect(sign).to_have_attribute("aria-invalid", "true")
        # Unlike a suggestion, their choice stays with another kind of account.
        amount.select_option("Credit")
        button(page, "Back").click()
        page.get_by_label("Account", exact=True).select_option(label=BANK)
        button(page, "Continue").click()
        expect(layout).to_have_value("one")
        expect(amount).to_have_value("Credit")
        layout.select_option("two")
        check(page)
        button(page, "Cancel").click()
        expect(main).to_contain_text("The file was deleted")
        assert waiting_files(admin) == 0

        # What the API refuses is shown beside its column, or above them all.
        path = "**/api/private/v1/imports/preview"
        upload(page)
        match_columns(page)
        detail = {
            "loc": ["body", "amount_column"],
            "msg": "No column in the file has this name",
            "type": "value_error",
        }
        page.route(
            path,
            lambda route: route.fulfill(status=422, json={"detail": [detail]}),
            times=1,
        )
        button(page, "Check the file").click()
        expect(amount).to_have_accessible_description(re.compile("No column in"))
        expect(amount).to_be_focused()
        button(page, "Back").click()
        upload(page, b'Posted,Value,Payee\n03/01/2026,1,"Oak\n')
        match_columns(page)
        button(page, "Check the file").click()
        expect(alert).to_contain_text("never closed")
        assert waiting_files(admin) == 0

        # Each value needs a column of its own.
        page.get_by_label("Date", exact=True).select_option("Value")
        button(page, "Check the file").click()
        expect(page.get_by_label("Date", exact=True)).to_be_focused()
        expect(amount).to_have_accessible_description(
            re.compile("Use a different column")
        )

        # A failed check keeps every choice.
        button(page, "Back").click()
        upload(page)
        match_columns(page)
        page.route(path, lambda route: route.fulfill(status=503), times=1)
        button(page, "Check the file").click()
        expect(alert).to_contain_text("Nothing was added")
        check(page)

        # Going back keeps the decisions until a column changes.
        decide(page)
        button(page, "Back").click()
        check(page)
        expect(main).to_contain_text("Nothing left to decide")
        button(page, "Back").click()
        page.get_by_label(SIGN).select_option(label="Money in")
        check(page)
        expect(main).to_contain_text("left to decide")
        expect(main).to_contain_text("-$2,500.00")
        button(page, "Back").click()
        page.get_by_label(SIGN).select_option(label="Money out")
        check(page)
        decide(page)

        # So does another account, whose file is the only one left waiting.
        for account in (CARD, BANK):
            button(page, "Back").click()
            button(page, "Back").click()
            page.get_by_label("Account", exact=True).select_option(label=account)
            button(page, "Continue").click()
            sign.select_option("money_out")
            with page.expect_response(
                lambda r: r.request.method == "DELETE" and r.status == 204
            ):
                check(page)
            expect(main).to_contain_text(re.compile("[45] rows left to decide"))
        expect(main.get_by_role("group", name="Corner shop")).to_be_visible()
        assert waiting_files(admin) == 1
        decide(page)

        # A row that became a duplicate meanwhile sends the file again and says why.
        with admin.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO transactions (owner_id, id, account_id, source_id,"
                    " currency, amount, posted_on, pending, merchant, current)"
                    " VALUES (:owner, gen_random_uuid(), :account, 'late', 'USD',"
                    " -12.40, '2026-03-02', false, 'Birch', true)"
                ),
                {"owner": FIRST, "account": CHECKING},
            )
        page.route(path, lambda route: route.fulfill(status=503), times=1)
        button(page, "Add 4 transactions").click()
        expect(alert).to_contain_text("Something in this account changed")
        expect(alert).to_contain_text("could not be checked")
        button(page, "Check the file again").click()
        expect(heading(page, "Review the rows")).to_be_focused()
        expect(main).to_contain_text("Something in this account changed")
        expect(main).to_contain_text("1 row left to decide")
        expect(main.get_by_role("group", name="Birch Books")).to_contain_text("Birch")
        assert imported(admin) == 0
        main.get_by_role("group", name="Birch Books").get_by_label("Add").check()

        # An answer that never arrives can be asked for again without adding twice.
        def lose_reply(route: Route) -> None:
            assert route.fetch().ok
            route.abort()

        confirm = "**/api/private/v1/imports/*/confirm"
        page.route(confirm, lose_reply, times=1)
        button(page, "Add 4 transactions").click()
        expect(alert).to_contain_text("could not confirm")
        assert imported(admin) == 4
        button(page, "Add 4 transactions").click()
        expect(heading(page, "4 transactions added")).to_be_focused()
        assert (waiting_files(admin), imported(admin)) == (0, 4)

        # Nor does anything else then add the rows twice, or undo them unasked.
        def other_choice() -> None:
            main.get_by_role("radio", name="Skip").first.check()
            button(page, "Add 1 transaction").click()

        def check_again() -> None:
            button(page, "Back").click()
            button(page, "Check the file").click()

        def fail_first() -> None:
            page.route(listed, lambda route: route.fulfill(status=503), times=1)
            button(page, "Cancel").click()
            expect(alert).to_contain_text("still can’t tell")
            button(page, "Cancel").click()

        listed = "**/api/private/v1/imports"
        twice = b"Posted,Value,Payee\n04/0%d/2026,1.00,Oak\n04/0%d/2026,1.00,Oak\n"
        for day, what_next in enumerate((other_choice, check_again, fail_first), 1):
            button(page, "Import another file").click()
            upload(page, twice % (day, day), name=f"April {day}.csv")
            match_columns(page)
            check(page)
            main.get_by_role("radio", name="Add").check()
            page.route(confirm, lose_reply, times=1)
            button(page, "Add 2 transactions").click()
            expect(alert).to_contain_text("could not confirm")
            what_next()
            expect(heading(page, "2 transactions added")).to_be_focused()
            expect(main).to_contain_text("Your earlier try went through")
            assert (waiting_files(admin), imported(admin)) == (0, 4 + 2 * day)

        # One that got nowhere can still be cancelled, and pressing twice sends one.
        button(page, "Import another file").click()
        upload(page, twice % (4, 4))
        match_columns(page)
        check(page)
        main.get_by_role("radio", name="Add").check()
        page.route(confirm, lambda route: route.fulfill(status=503), times=1)
        button(page, "Add 2 transactions").click()
        expect(alert).to_contain_text("could not confirm")
        button(page, "Cancel").click()
        expect(main).to_contain_text("The file was deleted")
        assert (waiting_files(admin), imported(admin)) == (0, 10)

        def cancel_in_card() -> None:
            button(page, "Back").click()
            page.get_by_label("Account", exact=True).select_option(label=CARD)
            button(page, "Continue").click()
            sign.select_option("money_out")
            check(page)
            button(page, "Cancel").click()
            expect(main).to_contain_text("If a copy of the file is still waiting")
            expect(main).not_to_contain_text("The file was deleted")
            assert waiting_files(admin) == 1

        # A copy whose check had no answer stays in the other account, so nothing
        # says that it was deleted.
        upload(page, twice % (4, 4))
        match_columns(page)
        page.route(path, lose_reply, times=1)
        button(page, "Check the file").click()
        expect(alert).to_contain_text("could not be checked")
        cancel_in_card()
        # The same goes for one that a lost confirmation may still add, and for one
        # that could not be deleted.
        for lost in (confirm, re.compile("/v1/imports/[0-9a-f-]{36}$")):
            upload(page, twice % (4, 4))
            match_columns(page)
            check(page)
            main.get_by_role("radio", name="Add").check()
            page.route(lost, lambda route: route.fulfill(status=503), times=1)
            if lost == confirm:
                button(page, "Add 2 transactions").click()
                expect(alert).to_contain_text("could not confirm")
            button(page, "Back").click()
            cancel_in_card()
        upload(page, twice % (4, 4))
        match_columns(page)
        check(page)
        main.get_by_role("radio", name="Add").check()
        sent: list[str] = []
        page.on("request", lambda r: sent.append(r.url) if "confirm" in r.url else None)
        button(page, "Add 2 transactions").evaluate("el => { el.click(); el.click() }")
        expect(heading(page, "2 transactions added")).to_be_focused()
        expect(main).to_contain_text("The file was deleted")
        assert (waiting_files(admin), len(sent), imported(admin)) == (0, 1, 12)

        # An undo that fails says so, even if its question was closed meanwhile.
        held: list[Route] = []
        page.route("**/api/private/v1/imports/*", held.append, times=1)
        main.get_by_role("button", name="Undo April 1.csv").click()
        dialog = page.get_by_role("dialog", name="Undo this import?")
        with page.expect_request("**/api/private/v1/imports/*"):
            dialog.get_by_role("button", name="Undo import").click()
        dialog.evaluate("el => el.close()")
        held.pop().fulfill(status=503)
        expect(dialog.get_by_role("alert")).to_contain_text("could not confirm")
        dialog.get_by_role("button", name="Keep it").click()
        assert imported(admin) == 12

        # Many rows of one kind are decided together, and few of them are drawn.
        many = b"Posted,Value,Payee\n" + b"03/09/2026,1.00,Oak\n" * 5000
        open_import()
        upload(page, many)
        match_columns(page)
        check(page)
        expect(main).to_contain_text("4,999 rows left to decide")
        assert main.get_by_role("listitem").count() < 100
        main.get_by_role("button", name=re.compile("^Show .* more")).first.click()
        expect(main.get_by_role("listitem").nth(25)).to_be_focused()
        main.get_by_role("button", name=re.compile("^Add all 4,999")).click()
        button(page, "Add 5,000 transactions").click()
        expect(heading(page, "5,000 transactions added")).to_be_focused()
        assert imported(admin) == 5012

        # Amounts are read in the account's currency, also for what is suggested.
        with admin.begin() as conn:
            add_account(conn, FIRST, 799, kind="credit_card", currency="KWD")
        open_import()
        rows = b"10.125,Oak\n20.125,Fir\n30.250,Elm\n-5.00,Ash\n-6.00,Yew\n"
        dinars = b"Amount,Payee\n" + rows
        upload(page, dinars, BANK)
        expect(amount).to_have_value("")
        merchant = page.get_by_label("Merchant", exact=True)
        expect(merchant).to_have_value("Payee")
        page.get_by_label("Date", exact=True).select_option("Payee")
        button(page, "Back").click()
        chosen = page.get_by_label("Account", exact=True)
        chosen.select_option(label="Synthetic manual 799")
        button(page, "Continue").click()
        expect(amount).to_have_value("Amount")
        button(page, "Use money out").click()
        # Another currency asks about the amounts again, and keeps the other choices.
        button(page, "Back").click()
        chosen.select_option(label=BANK)
        button(page, "Continue").click()
        expect(amount).to_have_value("")
        expect(sign).to_have_value("")
        expect(merchant).to_have_value("Payee")
        expect(page.get_by_label("Date", exact=True)).to_have_value("Payee")

        # While another file is still being opened, the one before it can't be used.
        button(page, "Back").click()
        page.evaluate(
            """() => {
              const open = File.prototype.arrayBuffer;
              const wait = new Promise((done) => { window.openFile = done; });
              File.prototype.arrayBuffer = async function () {
                await wait;
                return open.call(this);
              };
            }"""
        )
        file.set_input_files(
            {"name": "card.csv", "mimeType": "text/csv", "buffer": card}
        )
        expect(button(page, "Continue")).to_be_disabled()
        page.evaluate("() => window.openFile()")
        button(page, "Continue").click()
        expect(amount).to_have_value("Amount")
        expect(merchant).to_have_value("Description")
        expect(sign).to_have_value("")

        # Without an account there is nowhere to import to, but undoing still works.
        with admin.begin() as conn:
            conn.execute(
                text("UPDATE accounts SET archived_at = now() WHERE owner_id = :id"),
                {"id": FIRST},
            )
        page.goto(url + "/transactions/import")
        expect(main).to_contain_text("No account to import into")
        expect(main.get_by_role("link", name="Add an account")).to_be_visible()
        main.get_by_role("button", name="Undo April 1.csv").click()
        expect(dialog).to_contain_text("This account is archived")
        dialog.get_by_role("button", name="Undo import").click()
        expect(dialog).to_be_hidden()
        assert imported(admin) == 5010

        # Someone else sees none of it.
        page.get_by_role("button", name="Profile").click()
        page.get_by_role("button", name="Sign out", exact=True).click()
        page.get_by_text("You’re signed out.").wait_for()
        page.goto(url + "/transactions/import")
        expect(main.get_by_label("Email address")).to_be_visible()
        expect(file).to_have_count(0)
        sign_in(page, list(USERS)[1])
        expect(main).to_contain_text("No imports yet")


def test_browser_demo_has_no_import() -> None:
    with web_server("http://127.0.0.1:1") as url, sync_playwright() as playwright:
        page = playwright.chromium.launch().new_page()
        answer = page.goto(url + "/transactions/import")
        assert answer and answer.status == 404
        page.goto(url + "/transactions")
        expect(page.get_by_role("link", name="Import transactions")).to_have_count(0)
