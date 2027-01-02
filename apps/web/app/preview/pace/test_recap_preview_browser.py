"""Exercise Cash flow in Trends, with its finished months, on synthetic data."""

import re

import pytest
from playwright.sync_api import Locator, Page, expect
from test_pace_preview_browser import browser, fits, page, preview_url  # noqa: F401

WIDTHS = pytest.mark.parametrize("width", [360, 1280])


def cash_flow(page: Page, url: str, name: str) -> Locator:  # noqa: F811
    page.goto(f"{url}?recap={name}", wait_until="networkidle")
    page.get_by_role("group", name="Trends").get_by_role(
        "button", name="Cash flow"
    ).press("Enter")
    shown = page.get_by_role("region", name="Cash flow", exact=True)
    expect(shown).to_be_visible()
    return shown


def period(page: Page) -> Locator:  # noqa: F811
    return page.get_by_role("combobox", name="Period shown")


def button(scope: Page | Locator, name: str) -> Locator:
    return scope.get_by_role("button", name=re.compile("^" + re.escape(name)))


def pick_november(page: Page) -> Locator:  # noqa: F811
    period(page).select_option("2026-11")
    return page.get_by_role("region", name="November recap")


@WIDTHS
def test_a_finished_month_says_what_was_kept_once(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
    width: int,
) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    shown = cash_flow(page, preview_url, "normal")
    tabs = page.get_by_role("group", name="Trends").get_by_role("button")
    expect(tabs).to_have_text(["Spending", "Cash flow", "Forecast"])
    expect(page.get_by_role("combobox")).to_have_count(1)

    # It opens on what goes on now, which is no recap.
    expect(period(page).locator("option:checked")).to_have_text("December so far")
    expect(shown).to_contain_text("$2,659.20")
    expect(shown).not_to_contain_text("of income")
    expect(page.get_by_role("region", name=re.compile("recap$"))).to_have_count(0)

    button(page, "View November recap").press("Enter")
    expect(period(page)).to_be_focused()
    expect(period(page)).to_have_value("2026-11")
    expect(shown).to_contain_text("You kept$2,488.0052% of incomeNov 1–30, 2026")
    recap = page.get_by_role("region", name="November recap")
    expect(recap).to_contain_text("What changed since October")
    expect(recap).to_contain_text("You kept $468 more")
    expect(recap).not_to_contain_text("2,488")
    expect(button(page, "View November recap")).to_have_count(0)

    # What is behind a change opens in place, and a category in both months.
    recap.get_by_text("Groceries fell by $98").press("Enter")
    expect(recap).to_contain_text("Maple Market accounted for $72.00.")
    both = recap.get_by_role("button", name="See both months")
    both.press("Enter")
    dialog = page.get_by_role("dialog", name="Cash flow")
    expect(button(dialog, "Compare")).to_have_attribute("aria-pressed", "true")
    button(dialog, "Back to Cash flow").click()
    expect(both).to_be_focused()

    fits(page)
    page.add_style_tag(content="html { font-size: 200% }")
    fits(page)


@WIDTHS
def test_the_ribbons_and_the_lists_reconcile(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
    width: int,
) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    shown = cash_flow(page, preview_url, "normal")
    ribbons = shown.locator("[data-ribbons]")
    if width == 1280:
        heights = ribbons.locator("[data-end]").evaluate_all(
            "all => Object.fromEntries("
            "all.map(e => [e.dataset.end, +e.getAttribute('height')]))"
        )
        assert heights["income"] == pytest.approx(heights["spending"] + heights["kept"])
        assert heights["spending"] / heights["income"] == pytest.approx(
            2140.80 / 4800, abs=0.001
        )
    else:
        expect(ribbons).to_be_hidden()
        # The totals are said once, above the lists.
        expect(shown.get_by_text("$2,140.80").filter(visible=True)).to_have_count(1)
    names = shown.get_by_role("heading", level=3)
    expect(names).to_have_text(["Where it went", "Where it came from"])

    # A category opens its merchants, and Back returns to its row.
    row = button(shown, "Groceries")
    row.press("Enter")
    back = shown.get_by_role("button", name="Back", exact=True)
    expect(back).to_be_focused()
    expect(button(shown, "Maple Market")).to_be_visible()
    expect(shown.get_by_text("Where it came from")).to_have_count(0)
    if width == 1280:
        expect(row).to_be_visible()
        expect(row).to_have_attribute("aria-expanded", "true")
    else:
        expect(row).to_be_hidden()
    fits(page)
    back.press("Enter")
    expect(row).to_be_focused()
    expect(shown.get_by_text("Where it came from")).to_be_visible()


def test_the_full_screen_view_follows_the_page(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
) -> None:
    shown = cash_flow(page, preview_url, "normal")
    pick_november(page)
    expand = button(shown, "Expand cash flow")
    expand.press("Enter")
    dialog = page.get_by_role("dialog", name="Cash flow")
    expect(dialog.get_by_text("November 2026").first).to_be_visible()
    expect(dialog.get_by_role("img", name=re.compile("^Money in"))).to_be_visible()
    page.go_back()
    expect(dialog).to_have_count(0)
    expect(expand).to_be_focused()
    expect(period(page)).to_have_value("2026-11")


@WIDTHS
def test_compare_ranks_the_changes_and_names_both_periods(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
    width: int,
) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    shown = cash_flow(page, preview_url, "normal")
    recap = pick_november(page)
    expect(recap).to_be_visible()
    button(page, "Compare").press("Enter")
    expect(recap).to_have_count(0)
    expect(shown).to_contain_text(
        "Compared with October · $468.00 higher net cash flow"
    )
    expect(shown.locator("[data-line]")).to_contain_text(
        ["Groceries$98.00 less", "Dining$39.80 less", "Transport$16.00 less"]
    )
    income = shown.locator("section").filter(has_text="$300.00 more than October")
    expect(income).to_contain_text("November$4,800.00October$4,500.00")
    fits(page)
    page.add_style_tag(content="html { font-size: 200% }")
    fits(page)


@WIDTHS
def test_a_shortfall_has_no_percentage(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
    width: int,
) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    shown = cash_flow(page, preview_url, "overspent")
    expect(shown).to_contain_text("Spent above income$340.80")
    recap = pick_november(page)
    expect(shown).to_contain_text("Spent above income$512.00")
    expect(shown).not_to_contain_text("of income")
    expect(recap).to_contain_text("Cash flow fell by $2,532")
    if width == 1280:
        ends = shown.locator("[data-end]").evaluate_all(
            "all => all.map(e => e.dataset.end)"
        )
        assert ends == ["income", "shortfall", "spending"]
    fits(page)


def test_partial_coverage_shows_only_what_is_known(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
) -> None:
    shown = cash_flow(page, preview_url, "missing")
    recap = pick_november(page)
    expect(shown).to_contain_text("Recorded spending$892.40Partial coverage")
    expect(shown).to_contain_text(
        "Recorded income $2,400.00. Activity from Synthetic travel card starts Nov 18."
    )
    expect(shown.locator("[data-ribbons]")).to_have_count(0)
    expect(button(page, "Compare")).to_have_count(0)
    expect(shown).not_to_contain_text("kept$")
    expect(recap).to_contain_text("We can’t compare full months")
    recap.get_by_text("Net worth change unavailable").click()
    expect(recap).to_contain_text("needed on Oct 31 and Nov 30")


def test_a_gap_is_compared_with_nothing(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
) -> None:
    """A bank stopped answering in November, which only its recap knows."""
    shown = cash_flow(page, preview_url, "stopped")
    expect(shown).to_contain_text("You kept$2,659.20")
    expect(button(page, "View November recap")).to_be_visible()
    expect(button(page, "Compare")).to_have_count(0)
    button(shown, "Groceries").click()
    detail = shown.get_by_role("region", name="Groceries")
    expect(detail).to_contain_text("No comparison")
    detail.get_by_role("button", name="Back", exact=True).click()
    button(page, "Quarter").click()
    expect(shown).to_contain_text("Recorded spending")
    expect(shown).to_contain_text("Part of Q4 is missing from Synthetic travel card.")
    # The full screen view says the same, also when it opens from another place.
    button(page, "Spending").click()
    page.get_by_role("button", name="History", exact=True).click()
    page.get_by_text("Period totals", exact=True).click()
    button(page, "Expand cash flow").filter(visible=True).click()
    dialog = page.get_by_role("dialog", name="Cash flow")
    expect(dialog).to_contain_text("December 2026")
    button(dialog, "Earlier").click()
    expect(dialog).to_contain_text("Recorded spending")
    expect(button(dialog, "Compare")).to_have_count(0)
    # A quarter that takes a while leaves the words about the month as they are.
    page.evaluate("() => { window.slowly = 800 }")
    button(dialog, "Quarter").click()
    expect(dialog).to_contain_text("November 2026")
    expect(dialog).to_contain_text("Recorded spending")
    expect(dialog).to_contain_text("Q4 2026")
    # The same goes for a comparison that was asked for and could not be made.
    page.evaluate("() => { delete window.slowly }")
    button(dialog, "Month").click()
    for _ in range(2):
        button(dialog, "Earlier").click()
    button(dialog, "Compare").click()
    expect(dialog).to_contain_text("Nothing earlier to compare with")
    for _ in range(2):
        button(dialog, "Later").click()
    expect(dialog).to_contain_text("kept")
    page.evaluate("() => { window.slowly = 800 }")
    button(dialog, "Year").click()
    expect(dialog).to_contain_text("December 2026")
    expect(dialog).to_contain_text("kept")
    expect(dialog).not_to_contain_text("spent than")


def test_a_first_day_shows_no_zero_and_no_recap(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
) -> None:
    shown = cash_flow(page, preview_url, "empty")
    expect(shown).to_contain_text("Recorded spending$53.60")
    expect(shown).to_contain_text(
        "Activity from Synthetic travel card and Synthetic checking starts Dec 29."
    )
    expect(shown).not_to_contain_text("$0.00")
    expect(shown.locator("[data-ribbons]")).to_have_count(0)
    expect(page.get_by_text("recap", exact=False).filter(visible=True)).to_have_count(0)


def test_imported_history_counts_on_the_first_day(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
) -> None:
    shown = cash_flow(page, preview_url, "signup")
    expect(period(page).locator("option")).to_have_count(24)
    expect(shown.locator("[data-ribbons]")).to_be_visible()
    expect(button(page, "Compare")).to_be_visible()
    recap = pick_november(page)
    expect(recap).to_contain_text("You kept $468 more")
    # One balance is not enough for this, and nothing else waits for it.
    expect(recap).to_contain_text("Net worth change unavailable")


def test_an_import_shows_without_a_reload(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
) -> None:
    page.clock.install()
    shown = cash_flow(page, preview_url, "importing")
    expect(shown).to_contain_text("Recorded spending$53.60")
    leave_and_return(page)
    expect(shown).to_contain_text("You kept$2,659.20")
    expect(button(page, "View November recap")).to_be_visible()


def leave_and_return(page: Page) -> None:  # noqa: F811
    turn = """hidden => {
        Object.defineProperty(document, "visibilityState",
            { value: hidden ? "hidden" : "visible", configurable: true })
        document.dispatchEvent(new Event("visibilitychange"))
    }"""
    page.evaluate(turn, True)
    page.clock.fast_forward(120_000)
    page.evaluate(turn, False)


def test_a_refresh_that_arrives_halfway_vouches_for_nothing(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
) -> None:
    page.clock.install()
    shown = cash_flow(page, preview_url, "halfway")
    period(page).select_option("2026-11")
    expect(shown).to_contain_text("52% of income")
    leave_and_return(page)
    expect(shown).to_contain_text("Recorded spending$2,312.00")
    button(page, "Try again: Monthly recap").click()
    expect(shown).to_contain_text("52% of income")


def test_figures_stay_together_while_offline(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
) -> None:
    page.clock.install()
    shown = cash_flow(page, preview_url, "normal")
    period(page).select_option("2026-11")
    expect(shown).to_contain_text("52% of income")
    page.evaluate("window.offline = true")
    leave_and_return(page)
    page.wait_for_timeout(300)
    # Two old answers still belong together.
    expect(shown).to_contain_text("52% of income")
    expect(button(page, "Try again: Monthly recap")).to_have_count(0)


def test_spending_stays_together_while_offline(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
) -> None:
    page.clock.install()
    page.goto(preview_url, wait_until="networkidle")
    merchants = page.get_by_role("region", name="Merchants")
    expect(merchants).to_contain_text("Maple Market")
    page.evaluate("window.offline = true")
    leave_and_return(page)
    page.wait_for_timeout(300)
    expect(merchants).to_contain_text("Maple Market")
    expect(page.get_by_role("region", name="Where it went")).to_contain_text("Housing")
    expect(button(page, "Try again")).to_have_count(0)


def test_trying_again_keeps_the_figures(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
) -> None:
    page.clock.install()
    shown = cash_flow(page, preview_url, "no-refresh")
    period(page).select_option("2026-11")
    expect(shown).to_contain_text("52% of income")
    leave_and_return(page)
    again = button(page, "Try again: Monthly recap")
    expect(again).to_be_visible()
    page.evaluate("window.offline = true")
    again.click()
    expect(again).to_be_visible()
    expect(shown).to_contain_text("Recorded spending$2,312.00")
    page.evaluate("delete window.offline")
    again.click()
    expect(shown).to_contain_text("52% of income")


@pytest.mark.parametrize(
    ("name", "tile"), [("old-merchants", "Merchants"), ("old-flow", "Where it went")]
)
def test_old_and_new_spending_never_stand_together(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
    name: str,
    tile: str,
) -> None:
    page.clock.install()
    page.goto(preview_url + "?recap=" + name, wait_until="networkidle")
    shown = page.get_by_role("region", name=tile)
    expect(shown).to_contain_text("Maple Market" if tile == "Merchants" else "Housing")
    before = shown.inner_text()
    leave_and_return(page)
    expect(page.get_by_role("alert").filter(has_text="could not")).to_be_visible()
    expect(page.get_by_role("main").get_by_text(re.compile("^Housing"))).to_have_count(
        0 if tile == "Where it went" else 1
    )
    button(page, "Try again").click()
    expect(shown).to_have_text(before, use_inner_text=True)


def test_a_link_waits_while_this_month_is_shown(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
) -> None:
    page.add_init_script("window.slowly = 800")
    page.goto(preview_url + "#review", wait_until="commit")
    tabs = page.get_by_role("group", name="Trends")
    expect(button(tabs, "Cash flow")).to_have_attribute("aria-pressed", "true")
    button(tabs, "Spending").click()
    went = page.get_by_role("region", name="Where it went")
    expect(went).to_contain_text("December so far")
    button(tabs, "Cash flow").click()
    expect(period(page)).to_have_value("2026-11")


def test_going_on_before_back_is_there_keeps_the_choice(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
) -> None:
    page.goto(preview_url + "?recap=normal", wait_until="networkidle")
    views = page.get_by_role("group", name="Spending view")
    button(views, "History").click()
    period(page).select_option("2026-10")
    button(views, "This month").click()
    button(page, "Groceries").click()
    panel = page.get_by_role("region", name="Groceries")
    panel.get_by_role("link", name=re.compile("^View ")).click()
    page.wait_for_url("**/transactions?*")
    page.evaluate("window.slowly = 1_500")
    page.go_back()
    button(views, "History").click()
    expect(period(page)).to_have_value("2026-10")
    expect(panel).to_have_count(0)


def test_a_newer_scene_reads_the_rest_again(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
) -> None:
    # The scene fails first, and an import ends before it is asked for again.
    page.goto(
        preview_url + "?fixture=failing&recap=importing", wait_until="networkidle"
    )
    button(page, "This month").click()
    went = page.get_by_role("region", name="Where it went")
    expect(went).to_contain_text("$53.60")
    button(page, "Try again: Spending this month").click()
    expect(went).to_contain_text("December so far")
    expect(went).not_to_contain_text("$53.60")


def test_history_says_when_gaps_are_unchecked(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
) -> None:
    page.goto(preview_url + "?recap=failing", wait_until="networkidle")
    button(page, "History").click()
    period(page).select_option("2026-11")
    spent = page.get_by_role("region", name="Amount spent")
    expect(spent).to_contain_text("We couldn’t check it for gaps.")
    button(page, "Try again: Monthly recap").click()
    expect(spent).not_to_contain_text("gaps")


def test_an_open_category_survives_an_undone_import(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
) -> None:
    page.clock.install()
    shown = cash_flow(page, preview_url, "undoing")
    button(shown, "Groceries").click()
    expect(shown.get_by_role("region", name="Groceries")).to_be_visible()
    leave_and_return(page)
    expect(shown).to_contain_text("Posted transactions will appear here.")


def test_a_picked_day_ends_with_its_month(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
) -> None:
    page.clock.install()
    page.goto(preview_url + "?fixture=february", wait_until="networkidle")
    slider = page.get_by_role("slider", name="Spending by day")
    slider.press("ArrowLeft")
    expect(slider).to_have_attribute("aria-valuetext", re.compile("^Feb 27, 2027"))
    leave_and_return(page)
    expect(slider).to_have_attribute(
        "aria-valuetext", re.compile(r"^Dec 1, 2026, \$1,500.00 spent")
    )


def test_a_failed_recap_leaves_the_cash_flow(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
) -> None:
    shown = cash_flow(page, preview_url, "failing")
    # Nobody knows yet whether November has a gap.
    expect(button(page, "Compare")).to_have_count(0)
    expect(button(page, "Try again: Monthly recap")).to_be_visible()
    period(page).select_option("2026-11")
    expect(shown).to_contain_text("Recorded spending$2,312.00")
    expect(shown).to_contain_text("We couldn’t check it for gaps.")
    expect(shown).not_to_contain_text("Partial")
    expect(shown).not_to_contain_text("kept$")
    button(page, "Try again: Monthly recap").click()
    expect(page.get_by_role("region", name="November recap")).to_be_visible()
    expect(shown).to_contain_text("52% of income")


def test_an_outdated_recap_vouches_for_nothing(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
) -> None:
    shown = cash_flow(page, preview_url, "outdated")
    period(page).select_option("2026-11")
    expect(shown).to_contain_text("Recorded spending$2,312.00")
    expect(button(page, "Try again: Monthly recap")).to_be_visible()


def test_spending_can_ask_for_the_recaps_too(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
) -> None:
    page.goto(preview_url + "?recap=failing", wait_until="networkidle")
    again = button(page, "Try again")
    expect(again).to_have_count(0)
    page.locator('[data-line="groceries"]').click()
    detail = page.get_by_role("region", name="Groceries")
    expect(detail).to_contain_text("No comparison")
    again.click()
    expect(detail).to_contain_text("below November")


def test_a_failed_flow_can_be_asked_for_again(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
) -> None:
    shown = cash_flow(page, preview_url, "no-flow")
    expect(shown.get_by_role("alert")).to_have_text("Cash flow could not be loaded.")
    expect(period(page)).to_be_disabled()
    button(shown, "Try again").click()
    expect(shown).to_contain_text("You kept$2,659.20")


def test_an_older_api_still_compares_spending(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
) -> None:
    shown = cash_flow(page, preview_url, "older-api")
    button(page, "Compare").click()
    expect(shown).to_contain_text("Compared with November")
    expect(shown).to_contain_text("than November")
    expect(shown.get_by_role("heading", name="Income")).to_have_count(0)


def test_the_link_to_the_recap_keeps_a_choice(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
) -> None:
    page.goto(preview_url + "?recap=slow#review", wait_until="commit")
    period(page).select_option("2026-10")
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(2_000)
    expect(period(page)).to_have_value("2026-10")
    # Going on to another section, or into a category, is a choice as well.
    page.goto("about:blank")
    page.goto(preview_url + "?recap=slow#review", wait_until="commit")
    button(page, "Spending").click()
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(2_000)
    button(page, "Cash flow").click()
    expect(period(page)).to_have_value("2026-12")
    # Where the recaps fail, the link still gets there once they are read again.
    page.goto("about:blank")
    page.goto(preview_url + "?recap=failing#review", wait_until="networkidle")
    button(page, "Try again: Monthly recap").click()
    expect(period(page)).to_have_value("2026-11")
    expect(page.get_by_role("region", name="November recap")).to_be_visible()


@pytest.mark.parametrize("fragment", ["review", "recap"])
def test_an_old_link_opens_the_finished_month(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
    fragment: str,
) -> None:
    page.goto(preview_url + "#" + fragment, wait_until="networkidle")
    expect(period(page)).to_have_value("2026-11")
    expect(page.get_by_role("region", name="November recap")).to_be_visible()


@WIDTHS
@pytest.mark.parametrize(
    "name",
    [
        "even",
        "no-income",
        "refunds",
        "unsaved",
        "quiet",
        "copies",
        "undecided",
        "currencies",
        "left_out",
        "stale",
        "old-parts",
    ],
)
def test_every_state_fits(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
    width: int,
    name: str,
) -> None:
    page.set_viewport_size({"width": width, "height": 800})
    shown = cash_flow(page, preview_url, name)
    fits(page)
    if name == "even":
        expect(shown).to_contain_text("You kept$0.00")
    if name == "no-income":
        expect(shown).to_contain_text("Spent above income$2,140.80")
        expect(shown.locator("[data-ribbons]")).to_have_count(0)
    if name == "refunds":
        expect(shown).to_contain_text("Shopping refunds$300.00")
    expect(pick_november(page)).to_be_visible()
    fits(page)


@pytest.mark.parametrize(("name", "links"), [("normal", 1), ("own-income", 0)])
def test_income_opens_only_where_one_category_has_all_of_it(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
    name: str,
    links: int,
) -> None:
    shown = cash_flow(page, preview_url, name)
    expect(shown).to_contain_text("Where it came from")
    link = shown.get_by_role("link", name="View income transactions")
    expect(link).to_have_count(links)


def test_figures_that_arrive_late_are_better_than_none(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
) -> None:
    page.clock.install()
    page.add_init_script("window.slowly = 130_000")
    page.goto(preview_url + "#cash-flow")
    shown = page.get_by_role("region", name="Cash flow", exact=True)
    expect(shown).to_contain_text("Loading")
    page.wait_for_timeout(300)
    page.evaluate("window.offline = true")
    leave_and_return(page)
    # What was asked for on return fails, and the first answer comes after that.
    expect(shown).to_contain_text("Cash flow could not be loaded.")
    page.clock.run_for(20_000)
    expect(shown).to_contain_text("Where it went")


def test_the_same_address_leads_to_the_recap_again(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
) -> None:
    page.goto(preview_url + "#review", wait_until="networkidle")
    expect(period(page)).to_have_value("2026-11")
    period(page).select_option("2026-10")
    page.evaluate("location.hash = ''")
    expect(period(page)).to_have_value("2026-10")
    page.evaluate("location.hash = '#review'")
    expect(period(page)).to_have_value("2026-11")


def test_new_figures_wait_for_their_recap(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
) -> None:
    page.clock.install()
    shown = cash_flow(page, preview_url, "slow-recap")
    period(page).select_option("2026-11")
    expect(shown).to_contain_text("52% of income")
    leave_and_return(page)
    page.wait_for_timeout(300)
    expect(shown).to_contain_text("52% of income")
    page.clock.run_for(6_000)
    expect(shown).to_contain_text("Partial coverage")


def test_the_link_to_the_recap_shows_a_month(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
) -> None:
    page.goto(preview_url + "#cash-flow", wait_until="networkidle")
    button(page, "Quarter").click()
    page.evaluate("location.hash = '#review'")
    expect(period(page)).to_have_value("2026-11")
    expect(button(page, "Month")).to_have_attribute("aria-pressed", "true")


def test_a_period_from_two_readings_ago_waits(
    page: Page,  # noqa: F811
    preview_url: str,  # noqa: F811
) -> None:
    page.clock.install()
    shown = cash_flow(page, preview_url, "slow-recap")
    button(page, "Quarter").click()
    for _ in range(2):
        leave_and_return(page)
        page.clock.run_for(6_000)
    page.evaluate("window.slowly = 5_000")
    button(page, "Month").click()
    period(page).select_option("2026-11")
    expect(shown).to_contain_text("Loading")
    expect(shown).not_to_contain_text("You kept")
    page.clock.run_for(6_000)
    expect(shown).to_contain_text("Partial coverage")
