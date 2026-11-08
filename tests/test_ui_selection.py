"""Browser tests for the papers page (Playwright, headless, against a real local server)."""
import socket
import threading
import time

import httpx
import pytest
import uvicorn
from playwright.sync_api import sync_playwright

from tests.conftest import EN, make_pdf
from thesis_agent.api import create_app
from thesis_agent.config import Settings


@pytest.fixture
def page_url(tmp_path):
    for i in range(1, 6):
        make_pdf(tmp_path / "papers" / f"p{i}.pdf", EN + f" unique {i}")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    app = create_app(Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c"))
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    for _ in range(50):
        try:
            httpx.get(base + "/health")
            break
        except httpx.HTTPError:
            time.sleep(0.1)
    httpx.post(base + "/scan", json={"folder": str(tmp_path / "papers")}).raise_for_status()
    yield base
    server.should_exit = True


@pytest.fixture
def page(page_url):
    with sync_playwright() as p:
        browser = p.chromium.launch()
        pg = browser.new_page()
        pg.goto(page_url + "/#/papers")
        pg.wait_for_selector("#rows input[type=checkbox]")
        yield pg
        browser.close()


def _checked(pg):
    return [pg.locator("#rows input[type=checkbox]").nth(i).is_checked() for i in range(5)]


def test_select_all_checkbox_selects_every_paper(page):
    page.check("#selall")
    assert _checked(page) == [True] * 5
    assert page.inner_text("#selcount") == "5 papers selected"
    page.uncheck("#selall")
    assert _checked(page) == [False] * 5


def test_shift_click_selects_range(page):
    boxes = page.locator("#rows input[type=checkbox]")
    boxes.nth(1).click()
    boxes.nth(3).click(modifiers=["Shift"])
    assert _checked(page) == [False, True, True, True, False]
    assert page.inner_text("#selcount") == "3 papers selected"


def test_shift_click_range_works_upwards(page):
    boxes = page.locator("#rows input[type=checkbox]")
    boxes.nth(4).click()
    boxes.nth(2).click(modifiers=["Shift"])
    assert _checked(page) == [False, False, True, True, True]


def test_shift_click_unticks_range(page):
    page.check("#selall")
    boxes = page.locator("#rows input[type=checkbox]")
    boxes.nth(1).click()  # untick row 2, becomes the anchor
    boxes.nth(3).click(modifiers=["Shift"])  # untick through row 4
    assert _checked(page) == [True, False, False, False, True]


def test_shift_click_without_anchor_acts_like_plain_click(page):
    page.locator("#rows input[type=checkbox]").nth(2).click(modifiers=["Shift"])
    assert _checked(page) == [False, False, True, False, False]


def test_browse_button_fills_folder_field(page, monkeypatch):
    page.route(
        "**/pick-folder",
        lambda route: route.fulfill(json={"folder": "/Users/me/Desktop/Papers"}),
    )
    page.click("#browse")
    page.wait_for_function("document.getElementById('folder').value !== ''")
    assert page.input_value("#folder") == "/Users/me/Desktop/Papers"


def test_browse_cancel_keeps_field(page):
    page.fill("#folder", "/keep/me")
    page.route("**/pick-folder", lambda route: route.fulfill(json={"folder": None}))
    page.click("#browse")
    page.wait_for_timeout(300)
    assert page.input_value("#folder") == "/keep/me"
