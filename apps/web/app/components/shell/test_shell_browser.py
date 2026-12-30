"""Playwright Chromium checks for the RKI-37 app shell.

Run from the repository root against the built Next.js app (no API or database):
    .venv/bin/python -m pytest -q apps/web/app/components/shell/test_shell_browser.py
"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from playwright.sync_api import (
    Browser,
    FloatRect,
    Locator,
    Page,
    expect,
    sync_playwright,
)

from tests.finance.postgres import web_server

ROUTES = [
    ("/overview", "Overview"),
    ("/trends", "Trends"),
    ("/transactions", "Transactions"),
]
# Pages that the menu does not name.
OTHERS = [
    ("/accounts", "Accounts"),
    ("/investments", "Investments"),
    ("/settings", "Settings"),
]
PREVIEWS = [
    "/preview/auth",
    "/preview/charts",
    "/preview/manual-accounts",
    "/preview/transactions",
]


@pytest.fixture(scope="module")
def base_url() -> Generator[str]:
    # Nothing listens on port 1, so the overview renders its unavailable state.
    with web_server("http://127.0.0.1:1") as url:
        yield url


@pytest.fixture(scope="module")
def browser() -> Generator[Browser]:
    with sync_playwright() as playwright:
        instance = playwright.chromium.launch()
        yield instance
        instance.close()


@pytest.fixture
def page(browser: Browser, base_url: str) -> Generator[Page]:
    context = browser.new_context(
        base_url=base_url, viewport={"width": 1280, "height": 800}
    )
    tab = context.new_page()
    problems: list[str] = []
    tab.on("pageerror", lambda error: problems.append(str(error)))
    tab.on(
        "console",
        lambda msg: problems.append(msg.text) if msg.type == "error" else None,
    )
    yield tab
    context.close()
    assert problems == []


def main_nav(page: Page) -> Locator:
    return page.get_by_role("navigation", name="Main")


def box(locator: Locator) -> FloatRect:
    bounds = locator.bounding_box()
    assert bounds is not None
    return bounds


@pytest.mark.parametrize("width", [320, 360, 768, 1280])
def test_every_route_fits_the_viewport(page: Page, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 800})
    for path, title in ROUTES + OTHERS:
        page.goto(path)
        expect(page.get_by_role("heading", level=1)).to_have_text(title)
        expect(page).to_have_title(f"{title} · aadaa")
        expect(page.get_by_role("img", name="aadaa", exact=True)).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth") <= width, path
        links = main_nav(page).get_by_role("link")
        expect(links).to_have_count(len(ROUTES))
        for link in links.all():
            bounds = box(link)
            assert bounds["x"] >= 0 and bounds["x"] + bounds["width"] <= width
            assert bounds["height"] >= 44
            assert link.evaluate("e => e.scrollWidth <= e.clientWidth"), path


@pytest.mark.parametrize("width", [320, 1024])
def test_large_text_does_not_scroll_sideways(page: Page, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 800})
    for path, _ in ROUTES[1:] + OTHERS:
        page.goto(path)
        page.add_style_tag(content="html { font-size: 200% }")
        assert page.evaluate("document.documentElement.scrollWidth") <= width, path


def test_large_text_fits_while_a_page_loads(browser: Browser, base_url: str) -> None:
    # Without scripts, what stands in for the page stays on screen.
    context = browser.new_context(
        base_url=base_url,
        viewport={"width": 320, "height": 800},
        java_script_enabled=False,
    )
    page = context.new_page()
    for path, _ in ROUTES + OTHERS:
        page.goto(path)
        # A style tag would wait for a script.
        page.evaluate("document.documentElement.style.fontSize = '200%'")
        assert page.evaluate("document.documentElement.scrollWidth") <= 320, path
    context.close()


@pytest.mark.parametrize("width", [360, 1280])
def test_current_page_is_visible_in_forced_colors(page: Page, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 800})
    page.emulate_media(forced_colors="active")
    page.goto("/transactions")
    background = page.evaluate("getComputedStyle(document.body).backgroundColor")
    for link in main_nav(page).get_by_role("link").all():
        edge = link.locator("span").first if width < 1024 else link
        color = edge.evaluate("e => getComputedStyle(e).borderTopColor")
        is_current = link.get_attribute("aria-current") is not None
        assert (color != background) is is_current


def test_menu_is_across_the_top_on_desktop(page: Page) -> None:
    page.goto("/transactions")
    nav, main = main_nav(page), page.get_by_role("main")
    assert box(nav)["y"] + box(nav)["height"] <= box(main)["y"]
    links = nav.get_by_role("link").all()
    assert len({box(link)["y"] for link in links}) == 1, "one row"
    colors = "e => [getComputedStyle(e).backgroundColor, getComputedStyle(e).color]"
    current = nav.get_by_role("link", name="Transactions")
    assert current.evaluate(colors) == ["rgb(11, 11, 11)", "rgb(255, 255, 255)"]
    assert nav.evaluate(colors)[0] == "rgb(255, 255, 255)"
    assert page.evaluate("getComputedStyle(document.body).backgroundColor") == (
        "rgb(238, 242, 240)"
    )


@pytest.mark.parametrize("text", ["100%", "200%"])
def test_menu_stays_at_the_bottom_of_a_phone(page: Page, text: str) -> None:
    page.set_viewport_size({"width": 360, "height": 640})
    page.goto("/settings", wait_until="networkidle")
    page.add_style_tag(content=f"html {{ font-size: {text} }}")
    nav = main_nav(page)
    assert len({box(link)["y"] for link in nav.get_by_role("link").all()}) == 1

    def bottom_edge() -> float:
        return box(nav)["y"] + box(nav)["height"]

    assert bottom_edge() == 640
    page.evaluate("scrollTo(0, document.documentElement.scrollHeight)")
    assert bottom_edge() == 640
    main = box(page.get_by_role("main"))
    assert main["y"] + main["height"] <= box(nav)["y"], "covers the end of the page"


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("size", [(320, 640), (740, 360), (820, 1180)])
def test_the_bottom_bar_has_three_equal_icons(
    page: Page, size: tuple[int, int], scheme: str
) -> None:
    page.set_viewport_size({"width": size[0], "height": size[1]})
    page.emulate_media(color_scheme="dark" if scheme == "dark" else "light")
    page.goto("/settings", wait_until="networkidle")
    places = []
    for path, title in ROUTES * 2:
        links = [main_nav(page).get_by_role("link", name=t) for _, t in ROUTES]
        main_nav(page).get_by_role("link", name=title, exact=True).click()
        page.wait_for_url(f"**{path}")
        page.mouse.move(size[0] / 2, 5)
        expect(main_nav(page).locator("[aria-current=page]")).to_have_count(1)
        places.append([box(link) for link in links])
        for (_, name), link in zip(ROUTES, links, strict=True):
            expect(link.get_by_text(name)).to_be_hidden()
            current = name == title
            pill = link.locator("span").first
            edge = pill.evaluate("e => getComputedStyle(e).borderTopColor")
            assert (edge != "rgba(0, 0, 0, 0)") is current
    assert all(place == places[0] for place in places), "nothing moves"
    assert len({round(place["width"], 1) for place in places[0]}) == 1
    assert min(min(p["width"], p["height"]) for p in places[0]) >= 44


@pytest.mark.parametrize("text", ["100%", "200%"])
def test_every_name_fits_a_narrow_phone(page: Page, text: str) -> None:
    page.set_viewport_size({"width": 320, "height": 640})
    page.goto("/settings", wait_until="networkidle")
    page.add_style_tag(content=f"html {{ font-size: {text} }}")
    for _, title in ROUTES:
        link = main_nav(page).get_by_role("link", name=title)
        link.hover()
        name = box(link.get_by_text(title))
        assert name["x"] >= 0 and name["x"] + name["width"] <= 320, title


def test_an_icon_tells_its_name_on_hover_and_focus(page: Page) -> None:
    page.set_viewport_size({"width": 360, "height": 640})
    page.goto("/settings", wait_until="networkidle")
    link = main_nav(page).get_by_role("link", name="Trends")
    name = link.get_by_text("Trends")
    link.hover()
    expect(name).to_be_visible()
    assert box(name)["y"] + box(name)["height"] <= box(link)["y"]
    # Someone can point at the name itself, and Escape puts it away.
    name.hover()
    expect(name).to_be_visible()
    page.keyboard.press("Escape")
    expect(name).to_be_hidden()
    # Pressed with no name showing, it keeps none back.
    page.mouse.move(180, 5)
    page.keyboard.press("Escape")
    link.hover()
    expect(name).to_be_visible()
    page.mouse.move(180, 5)
    page.get_by_role("link", name="aadaa", exact=True).focus()
    page.keyboard.press("Tab")
    page.keyboard.press("Tab")
    expect(link).to_be_focused()
    expect(name).to_be_visible()
    page.set_viewport_size({"width": 1280, "height": 800})
    for _, title in ROUTES:
        expect(main_nav(page).get_by_text(title)).to_be_visible()


def test_a_keyboard_on_the_screen_leaves_the_field_in_view(page: Page) -> None:
    # What is left of a phone above its keyboard, in browsers that shrink the page.
    page.set_viewport_size({"width": 360, "height": 340})
    page.goto("/settings", wait_until="networkidle")
    page.evaluate("""() => {
        const field = document.createElement("input");
        field.setAttribute("aria-label", "A field");
        document.querySelector("main").append(field);
    }""")
    field = page.get_by_label("A field")
    field.focus()
    assert box(field)["y"] + box(field)["height"] <= box(main_nav(page))["y"]


def test_menu_never_covers_the_focused_control(page: Page) -> None:
    page.set_viewport_size({"width": 360, "height": 640})
    page.goto("/settings", wait_until="networkidle")
    link = page.locator("summary").filter(has_text="Privacy policy")
    nav = main_nav(page)
    # The section above it is taller than this window.
    page.add_style_tag(content="#appearance { display: none }")
    # Inside the window but behind the menu, so a browser alone sees no need to scroll.
    down = box(nav)["y"] + 8 - box(link)["y"]
    page.add_style_tag(content=f"main {{ padding: {down}px 0 600px }}")
    assert box(link)["y"] + box(link)["height"] > box(nav)["y"]
    for _ in range(len(ROUTES) + 5):
        page.keyboard.press("Tab")
    expect(link).to_be_focused()
    assert box(link)["y"] + box(link)["height"] <= box(nav)["y"]


def test_menu_prints_once_above_the_page(page: Page) -> None:
    page.set_viewport_size({"width": 800, "height": 1000})
    page.emulate_media(media="print")
    page.goto("/settings")
    nav, main = main_nav(page), page.get_by_role("main")
    assert box(nav)["y"] + box(nav)["height"] <= box(main)["y"]


def test_menu_scrolls_away_in_a_very_short_window(page: Page) -> None:
    # A 1280 by 1024 window at 400% zoom.
    page.set_viewport_size({"width": 320, "height": 256})
    page.goto("/settings")
    nav, main = main_nav(page), page.get_by_role("main")
    assert box(nav)["y"] + box(nav)["height"] <= box(main)["y"]
    page.evaluate("scrollTo(0, document.documentElement.scrollHeight)")
    expect(nav).not_to_be_in_viewport()


@pytest.mark.parametrize("width", [360, 1280])
def test_keyboard_order_and_skip_link(page: Page, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 800})
    page.goto("/settings", wait_until="networkidle")
    skip = page.get_by_role("link", name="Skip to main content")
    demo = page.get_by_role("button", name="Demo", exact=True)
    built = page.get_by_role("link", name="How it was built")
    appearance, privacy = page.locator("summary").all()
    expect(skip).not_to_be_in_viewport()
    expect(built).to_be_hidden()
    assert box(demo)["height"] >= 44
    assert box(privacy)["height"] >= 44

    page.keyboard.press("Tab")
    expect(skip).to_be_focused()
    expect(skip).to_be_in_viewport(ratio=1)
    page.keyboard.press("Tab")
    home = page.get_by_role("link", name="aadaa", exact=True)
    expect(home).to_be_focused()
    assert box(home)["height"] >= 44
    assert home.evaluate("e => getComputedStyle(e).outlineStyle") != "none"
    for _, title in ROUTES:
        page.keyboard.press("Tab")
        link = main_nav(page).get_by_role("link", name=title)
        expect(link).to_be_focused()
        assert link.evaluate("e => getComputedStyle(e).outlineStyle") != "none"
    page.keyboard.press("Tab")
    expect(demo).to_be_focused()
    page.keyboard.press("Enter")
    expect(
        page.get_by_text("This demo uses made-up data.", exact=False)
    ).to_be_visible()
    assert box(built)["height"] >= 44
    page.keyboard.press("Tab")
    expect(built).to_be_focused()
    page.keyboard.press("Escape")
    expect(built).to_be_hidden()
    expect(demo).to_be_focused()
    page.keyboard.press("Tab")
    expect(page.get_by_role("button", name="Profile")).to_be_focused()
    page.keyboard.press("Tab")
    expect(appearance).to_be_focused()
    page.keyboard.press("Tab")
    expect(page.get_by_role("radio", name="System")).to_be_focused()
    page.keyboard.press("Tab")
    expect(privacy).to_be_focused()

    skip.focus()
    page.keyboard.press("Enter")
    expect(page.get_by_role("main")).to_be_focused()
    expect(skip).not_to_be_in_viewport()
    page.keyboard.press("Tab")
    expect(appearance).to_be_focused()
    page.keyboard.press("Tab")
    expect(page.get_by_role("radio", name="System")).to_be_focused()
    page.keyboard.press("Tab")
    expect(privacy).to_be_focused()


@pytest.mark.parametrize("width", [320, 1280])
def test_settings_sections_open_one_at_a_time(page: Page, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 800})
    page.goto("/settings", wait_until="networkidle")
    main = page.get_by_role("main")
    expect(main.get_by_role("heading", level=2)).to_have_text(
        ["Appearance", "Privacy policy"]
    )
    appearance = main.get_by_role("radio", name="System")
    privacy = main.get_by_role("link", name="Privacy policy")
    expect(appearance).to_be_visible()
    expect(privacy).to_be_hidden()
    first, second = main.locator("summary").all()
    for line in (first, second):
        assert box(line)["height"] >= 44
    second.focus()
    page.keyboard.press("Enter")
    expect(privacy).to_be_visible()
    expect(appearance).to_be_hidden()
    assert page.evaluate("document.documentElement.scrollWidth") <= width
    page.keyboard.press("Enter")
    expect(privacy).to_be_hidden()
    first.click()
    expect(appearance).to_be_visible()

    # A link to a section opens it, also from a page that is open already.
    page.goto("/settings#privacy")
    expect(privacy).to_be_visible()
    expect(appearance).to_be_hidden()
    expect(second).to_be_focused()

    # Nothing here is for operators or for someone who is signed in.
    for name in ("Check API", "Sign out", "Download my data", "Delete everything"):
        expect(page.get_by_text(name)).to_have_count(0)


def test_current_page_follows_client_navigation(page: Page) -> None:
    page.goto("/overview", wait_until="networkidle")
    page.evaluate("window.sameDocument = true")
    current = main_nav(page).locator("[aria-current]")
    for path, title in [*ROUTES[1:], ROUTES[0]]:
        link = main_nav(page).get_by_role("link", name=title)
        link.focus()
        page.keyboard.press("Enter")
        expect(page.get_by_role("heading", level=1)).to_have_text(title)
        expect(current).to_have_count(1)
        expect(current).to_have_text(title)
        expect(current).to_have_attribute("aria-current", "page")
        assert page.url.endswith(path)
    assert page.evaluate("window.sameDocument") is True, "layout must be shared"

    page.go_back()
    expect(current).to_have_text("Transactions")


@pytest.mark.parametrize("width", [320, 1280])
def test_profile_menu_in_the_demo(page: Page, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 640})
    page.goto("/overview", wait_until="networkidle")
    button = page.get_by_role("button", name="Profile")
    assert round(min(box(button)["width"], box(button)["height"])) >= 44
    settings = page.get_by_role("link", name="Settings", exact=True)
    privacy = page.get_by_role("link", name="Privacy", exact=True)

    button.press("Enter")
    expect(button).to_have_attribute("aria-expanded", "true")
    expect(privacy).to_be_visible()
    expect(page.get_by_role("button", name="Sign out")).to_have_count(0)
    for entry in (settings, privacy):
        bounds = box(entry)
        assert bounds["x"] >= 0 and bounds["x"] + bounds["width"] <= width
        assert round(bounds["height"]) >= 44
    page.keyboard.press("Tab")
    page.keyboard.press("Escape")
    expect(settings).to_have_count(0)
    expect(button).to_be_focused()

    button.click()
    page.mouse.click(5, 400)
    expect(settings).to_have_count(0)

    button.click()
    settings.click()
    heading = page.get_by_role("heading", level=1)
    expect(heading).to_have_text("Settings")
    expect(settings).to_have_count(0)
    button.click()
    page.go_back()
    expect(heading).to_have_text("Overview")
    expect(settings).to_have_count(0)


def test_an_installed_copy_opens_on_overview(page: Page) -> None:
    manifest = page.request.get("/manifest.webmanifest").json()
    # A new id would make browsers treat an installed copy as another app.
    assert (manifest["id"], manifest["start_url"]) == ("/", "/overview")


def test_previews_are_reachable_and_outside_the_shell(page: Page) -> None:
    page.goto("/overview")
    assert page.locator("a[href*='preview']").count() == 0
    for path in PREVIEWS:
        response = page.goto(path)
        assert response is not None and response.status == 200
        expect(page.get_by_role("img", name="aadaa", exact=True)).to_be_visible()
        expect(page.get_by_role("main")).to_have_count(1)
        expect(main_nav(page)).to_have_count(0)


def test_settings_give_very_large_text_the_whole_line(page: Page) -> None:
    page.set_viewport_size({"width": 360, "height": 800})
    page.goto("/settings", wait_until="networkidle")
    icon = page.locator("summary > span[aria-hidden]").first
    expect(icon).to_be_visible()
    page.add_style_tag(content="html { font-size: 200% }")
    expect(icon).to_be_hidden()
    assert page.evaluate("document.documentElement.scrollWidth") <= 360
