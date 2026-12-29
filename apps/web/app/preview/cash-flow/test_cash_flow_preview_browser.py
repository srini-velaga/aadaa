"""The synthetic cash flow preview against a built Next.js app."""

from __future__ import annotations

import os
import re
import socket
import subprocess
import time
import urllib.request
from collections.abc import Generator
from pathlib import Path

import pytest
from playwright.sync_api import (
    Browser,
    Locator,
    Page,
    ViewportSize,
    expect,
    sync_playwright,
)

WEB_DIR = Path(__file__).resolve().parents[3]
NEXT_BIN = WEB_DIR / "node_modules" / ".bin" / "next"
BLOCKED_ENV = ("POSTGRES_", "DEMO_DB_", "PRIVATE_DB_")
MOBILE = ViewportSize(width=360, height=800)
DESKTOP = ViewportSize(width=1280, height=900)


@pytest.fixture(scope="module")
def preview_url() -> Generator[str]:
    if not (WEB_DIR / ".next").exists():
        pytest.fail("apps/web/.next not found; run next build before browser tests")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}/preview/cash-flow"
    server = subprocess.Popen(
        [str(NEXT_BIN), "start", "-H", "127.0.0.1", "-p", str(port)],
        cwd=WEB_DIR,
        env={k: v for k, v in os.environ.items() if not k.startswith(BLOCKED_ENV)},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(80):
            try:
                with urllib.request.urlopen(url, timeout=2):
                    break
            except OSError:
                time.sleep(0.25)
        else:
            pytest.fail("Preview server did not start")
        yield url
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()


@pytest.fixture(scope="module")
def browser() -> Generator[Browser]:
    with sync_playwright() as playwright:
        chromium = playwright.chromium.launch()
        yield chromium
        chromium.close()


@pytest.fixture
def page(browser: Browser, preview_url: str) -> Generator[Page]:
    """A loaded preview that must stay free of errors and outside requests."""
    context = browser.new_context(viewport=DESKTOP)
    tab = context.new_page()
    problems: list[str] = []
    origin = preview_url.removesuffix("/preview/cash-flow")
    tab.on("pageerror", lambda error: problems.append(str(error)))
    tab.on(
        "console",
        lambda message: (
            problems.append(message.text) if message.type == "error" else None
        ),
    )
    tab.on(
        "request",
        lambda request: (
            problems.append(request.url) if not request.url.startswith(origin) else None
        ),
    )
    tab.goto(preview_url, wait_until="networkidle")
    yield tab
    context.close()
    assert problems == []


def button(scope: Page | Locator, name: str) -> Locator:
    return scope.get_by_role("button", name=re.compile("^" + re.escape(name), re.I))


def open_view(page: Page, fixture: str = "normal") -> Locator:
    page.get_by_role("link", name=fixture, exact=True).click()
    button(page, "Expand cash flow").click()
    dialog = page.get_by_role("dialog", name="Cash flow")
    expect(dialog).to_be_visible()
    return dialog


def fits(dialog: Locator) -> None:
    assert dialog.evaluate("el => el.scrollWidth <= el.clientWidth")


def test_history(page: Page, preview_url: str) -> None:
    page.goto(preview_url + "#tile")
    expand = button(page, "Expand cash flow")
    dialog = page.get_by_role("dialog")
    for how in ("close", "escape", "back", "close"):
        expand.press("Enter")
        expect(dialog).to_be_visible()
        assert page.url == preview_url + "#tile"
        if how == "close":
            button(dialog, "Back to Overview").press("Enter")
        elif how == "escape":
            page.keyboard.press("Escape")
        else:
            page.go_back()
        expect(dialog).to_be_hidden()
        expect(expand).to_be_focused()
        assert page.url == preview_url + "#tile"
    # A browser may close it by itself, without asking the page first.
    expand.press("Enter")
    dialog.evaluate("el => el.close()")
    expect(dialog).to_be_hidden()
    expect(expand).to_be_focused()
    for _ in range(20):
        if not page.evaluate("history.state?.cashFlow"):
            break
        page.wait_for_timeout(100)
    page.go_back()
    expect(page).to_have_url(preview_url)


@pytest.mark.parametrize("viewport", [MOBILE, DESKTOP])
def test_keyboard(page: Page, viewport: ViewportSize) -> None:
    page.set_viewport_size(viewport)
    page.emulate_media(reduced_motion="reduce")
    view = open_view(page, "overspent")
    expect(view).to_contain_text("more out than in")
    expect(view.get_by_role("img")).to_be_visible()
    assert view.evaluate("el => el.getAnimations({subtree:true}).length===0")
    fits(view)
    transport = button(view, "Transport")
    transport.press("Enter")
    back = view.get_by_role("button", name="Back", exact=True)
    if viewport == MOBILE:
        expect(back).to_be_focused()
        expect(transport).to_be_hidden()
    else:
        expect(transport).to_be_focused()
        expect(transport).to_have_attribute("aria-expanded", "true")
    button(view, "City Gas").press("Space")
    expect(view.get_by_text("Dec 1", exact=True)).to_be_visible()
    expect(view.get_by_text("Nov 1", exact=True)).to_have_count(0)
    view.get_by_text("View data").click()
    table = view.get_by_role("table")
    expect(table.get_by_role("row").filter(has_text="August")).to_contain_text(
        "No transactions"
    )
    view.get_by_text("View data").click()
    slider = view.get_by_role("slider")
    slider.get_by_text("Aug", exact=False).hover()
    expect(slider).to_have_attribute("aria-valuetext", "August 2025, No transactions")
    expect(view.get_by_role("link")).to_have_count(0)
    slider.get_by_text("Dec", exact=True).hover()
    expect(view.get_by_role("link", name="View 1 purchase")).to_be_visible()
    fits(view)
    back.press("Enter")
    expect(transport).to_be_focused()
    button(view, "Compare").press("Enter")
    button(view, "5 about the same").press("Enter")
    expect(button(view, "Housing")).to_be_visible()
    button(view, "Transport, $4,130.00 more").press("Enter")
    button(view, "City Gas").press("Enter")
    expect(view.get_by_text("Nov 1", exact=True)).to_be_visible()
    slider = view.get_by_role("slider")
    slider.press("ArrowLeft")
    expect(slider).to_have_attribute(
        "aria-valuetext", re.compile(r"November 2025, \$60")
    )
    expect(view).to_contain_text("$60.00 in October")
    expect(button(view, "City Gas")).to_be_visible()
    button(view, "Earlier").press("Enter")
    expect(back).to_be_hidden()
    button(view, "Later").press("Enter")
    button(view, "Quarter").press("Enter")
    expect(view).to_contain_text("Q4 2025")
    button(view, "Year").press("Enter")
    expect(view).to_contain_text("than 2024")
    fits(view)


@pytest.mark.parametrize("viewport", [MOBILE, DESKTOP])
def test_smaller(page: Page, viewport: ViewportSize) -> None:
    page.set_viewport_size(viewport)
    view = open_view(page, "many")
    page.evaluate("document.documentElement.style.fontSize='200%'")
    fits(view)
    button(view, "Weekend trips").click()
    expect(
        view.get_by_role("heading", name="Weekend trips with friends and family")
    ).to_be_visible()
    fits(view)
    back = view.get_by_role("button", name="Back", exact=True)
    back.click()
    smaller = button(view, "4 smaller")
    smaller.click()
    item = button(view, "Fees")
    item.click()
    expect(view.get_by_role("heading", name="Fees")).to_be_visible()
    back.click()
    expect(item).to_be_focused()
    back.click()
    expect(smaller).to_be_focused()
    button(view, "Compare").click()
    fits(view)


def test_retry(page: Page) -> None:
    view = open_view(page, "failing")
    button(view, "Try again").click()
    button(view, "Transport").click()
    button(view, "Try again").click()
    expect(button(view, "City Gas")).to_be_visible()


def test_late_answers(page: Page) -> None:
    view = open_view(page, "slow")
    expect(view.get_by_role("status")).to_have_text("Loading cash flow…")
    button(view, "Quarter").click()
    expect(view).to_contain_text("Q4 2025")
    button(view, "Transport").click()
    expect(view.get_by_role("status")).to_be_visible()
    button(view, "Housing").click()
    expect(button(view, "Rent")).to_be_visible()
    page.wait_for_timeout(1400)
    expect(view).to_contain_text("Q4 2025")
    expect(button(view, "City Gas")).to_have_count(0)
    button(view, "Month").click()
    expect(view).to_contain_text("December 2025")
    button(view, "Transport").click()
    button(view, "Earlier").click()
    page.wait_for_timeout(1400)
    expect(view).to_contain_text("November 2025")
    expect(button(view, "City Gas")).to_have_count(0)


def test_missing_and_partial(page: Page) -> None:
    view = open_view(page, "empty")
    expect(view).to_contain_text("No transactions")
    expect(view.get_by_role("img")).to_have_count(0)
    page.keyboard.press("Escape")
    expect(view).to_be_hidden()
    view = open_view(page, "first")
    button(view, "Compare").click()
    expect(view).to_contain_text("Nothing earlier to compare with.")
    page.keyboard.press("Escape")
    expect(view).to_be_hidden()
    view = open_view(page, "unfinished")
    expect(view).to_contain_text("so far")
    button(view, "Compare").click()
    expect(view).to_contain_text("less spent than Nov 1 to 12")
    button(view, "Transport").click()
    expect(view).to_contain_text("$60.00 from Nov 1 to 12")
