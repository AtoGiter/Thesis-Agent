"""UI shell, tokens and modules: static checks plus browser tests (Playwright, headless)."""
import json
import re
import socket
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn
from playwright.sync_api import sync_playwright

from tests.conftest import make_lang_pdf
from tests.fakes import FakeProvider
from thesis_agent.api import create_app
from thesis_agent.config import Settings
from thesis_agent.fields import load_fields
from thesis_agent.stages.extract import extract_paper
from thesis_agent.stages.ingest import scan_folder
from thesis_agent.store.db import connect

STATIC = Path(__file__).parent.parent / "thesis_agent" / "static"
PAGE = "Method. We solve a linear program with the HiGHS solver over a rolling horizon of twenty-four hours."
EVIL_QUOTE = "<img src=x onerror=alert(1)>"


def _serve(settings):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(create_app(settings), host="127.0.0.1", port=port, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    for _ in range(50):
        try:
            httpx.get(base + "/health")
            break
        except httpx.HTTPError:
            time.sleep(0.1)
    return base, server


@pytest.fixture
def base_url(tmp_path):
    base, server = _serve(Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c"))
    yield base
    server.should_exit = True


@pytest.fixture
def evil_url(tmp_path):
    settings = Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c")
    make_lang_pdf(tmp_path / "p" / "a.pdf", [PAGE])
    conn = connect(settings.db_path)
    scan_folder(tmp_path / "p", conn)
    reply = json.dumps({"fields": {"solver": {"value": "<b>bold</b>", "evidence": [
        {"quote": "solve a linear program with the HiGHS solver", "page": 1}]}}, "limitations": [], "sector": None})
    extract_paper(conn, 1, FakeProvider([reply]), settings,
                  fields=load_fields(settings.fields_path), template=settings.template_path.read_text())
    # the stored quote is hostile text (it is displayed, never interpreted)
    conn.execute("UPDATE evidence SET quote = ?", (EVIL_QUOTE,))
    conn.commit()
    conn.close()
    base, server = _serve(settings)
    yield base
    server.should_exit = True


@pytest.fixture
def browser_page():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        yield browser
        browser.close()


# ---- static checks ----

def test_no_inline_script_or_style_in_shell():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert "<style" not in html.lower()
    assert not re.search(r"\son[a-z]+\s*=", html, re.I)
    scripts = re.findall(r"<script\b[^>]*>", html, re.I)
    assert len(scripts) == 1
    assert 'type="module"' in scripts[0] and "src=" in scripts[0]
    assert re.search(r"<script[^>]*></script>", html, re.I)


def _blocks(css):
    light = re.search(r":root\s*\{(.*?)\}", css, re.S).group(1)
    media = re.search(r"@media \(prefers-color-scheme: dark\)\s*\{\s*:root:not\(\[data-theme=\"light\"\]\)\s*\{(.*?)\}\s*\}", css, re.S)
    forced = re.search(r":root\[data-theme=\"dark\"\]\s*\{(.*?)\}", css, re.S)
    return light, media, forced


def _props(block):
    return dict(re.findall(r"(--[\w-]+)\s*:\s*([^;]+);", block))


def test_tokens_define_dark_mode():
    css = (STATIC / "css" / "tokens.css").read_text(encoding="utf-8")
    light, media, forced = _blocks(css)
    assert media and forced
    light_p, dark_p, forced_p = _props(light), _props(media.group(1)), _props(forced.group(1))
    assert dark_p == forced_p
    assert set(dark_p) <= set(light_p)
    colour = {k for k, v in light_p.items() if re.search(r"#[0-9a-fA-F]{3,8}|rgba?\(", v)}
    assert colour <= set(dark_p), colour - set(dark_p)
    for k in ("--bg", "--surface", "--text", "--accent", "--radius", "--font", "--space-4"):
        assert k in light_p


NAMED_COLOURS = "white|black|red|blue|green|gray|grey|yellow|orange|purple"


def test_components_css_uses_no_hard_coded_colours():
    css = (STATIC / "css" / "components.css").read_text(encoding="utf-8")
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", css)
    assert not re.search(rf"(?<![\w-])({NAMED_COLOURS})(?![\w-])", re.sub(r"/\*.*?\*/", "", css, flags=re.S))
    assert "var(--" in css


def test_every_var_used_in_components_css_is_defined_in_tokens():
    tokens = (STATIC / "css" / "tokens.css").read_text(encoding="utf-8")
    defined = set(_props(_blocks(tokens)[0]))
    used = set(re.findall(r"var\((--[\w-]+)", (STATIC / "css" / "components.css").read_text(encoding="utf-8")))
    assert used and used <= defined, used - defined


def test_components_css_has_no_hard_coded_sizes():
    css = (STATIC / "css" / "components.css").read_text(encoding="utf-8")
    body = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    body = re.sub(r"@media[^{]*\{", "{", body)  # breakpoints may be literal
    assert not re.findall(r"(?<![\w.-])(?:\d*\.\d+|\d+(?:px|em|rem))(?:px|em|rem)?\b", re.sub(r"var\([^)]*\)", "", body)), \
        "move sizes into tokens.css"


def test_js_uses_no_hard_coded_colours():
    for f in (STATIC / "js").rglob("*.js"):
        text = f.read_text(encoding="utf-8")
        assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", text), f.name
        for m in re.finditer(r"style\.[\w]+\s*=\s*[\"']([^\"']*)[\"']|style\.cssText[^;]*", text):
            assert not re.search(rf"(?<![\w-])({NAMED_COLOURS})(?![\w-])", m.group(0)), f"{m.group(0)} in {f.name}"


def test_no_innerhtml_in_static_js():
    files = list((STATIC / "js").rglob("*.js"))
    assert files
    for f in files:
        text = f.read_text(encoding="utf-8")
        for bad in ("innerHTML", "insertAdjacentHTML", "outerHTML", "document.write", "createContextualFragment",
                    "DOMParser", "eval(", "new Function", 'setAttribute("on', "setAttribute('on"):
            assert bad not in text, f"{bad} in {f.name}"


def test_static_serves_js_and_css_with_right_types(base_url):
    js = httpx.get(base_url + "/static/js/main.js")
    css = httpx.get(base_url + "/static/css/tokens.css")
    assert js.status_code == 200 and js.headers["content-type"].startswith("text/javascript")
    assert css.status_code == 200 and css.headers["content-type"].startswith("text/css")
    assert httpx.get(base_url + "/").text.count("/static/js/main.js") == 1


@pytest.mark.parametrize("path", ["/static/../api/app.py", "/static/%2e%2e/api/app.py",
                                  "/static/..%2fapi/app.py", "/static/js/../../api/app.py",
                                  "/static/%2e%2e%2fapi%2fapp.py"])
def test_static_path_traversal_refused(base_url, path):
    r = httpx.get(base_url + path)
    assert r.status_code in (400, 404)
    assert "create_app" not in r.text


# ---- browser tests ----

def test_quote_with_html_renders_as_text(evil_url, browser_page):
    pg = browser_page.new_page()
    pg.goto(evil_url + "/#/papers")
    pg.click("text=View results")
    pg.wait_for_selector(".field")
    assert pg.url.endswith("#/papers/1")
    solver = pg.locator(".field", has_text="solver").first
    solver.locator("details.evidence summary").click()
    assert "<b>bold</b>" in solver.locator(".fval").first.inner_text()
    assert solver.locator("b").count() == 0
    assert pg.locator("#results img").count() == 0
    assert EVIL_QUOTE in solver.locator("blockquote.quote").inner_text()
    assert pg.locator("img").count() == 0


def test_router_unknown_route_falls_back_to_the_home_panel(base_url, browser_page):
    pg = browser_page.new_page()
    pg.goto(base_url + "/#/nonsense")
    pg.wait_for_selector(".panel-home")
    assert pg.locator("#rows").count() == 0


def test_fields_route_shows_fields_editor_and_jobs_route_shows_jobs(base_url, browser_page):
    pg = browser_page.new_page()
    pg.goto(base_url + "/#/fields")
    pg.wait_for_selector("#fe-list .field-row")
    pg.goto(base_url + "/#/jobs")
    pg.wait_for_selector("#job-rows")
    assert "No jobs yet" in pg.locator("#job-rows").inner_text()
    assert pg.locator(".app-header nav a[aria-current=page]").inner_text() == "Jobs"
    pg.evaluate("location.hash = '#/papers'")
    pg.wait_for_selector("#selall")


def test_page_uses_only_api_v1_calls(evil_url, browser_page, tmp_path, monkeypatch):
    import thesis_agent.api.routes_papers as routes_papers
    monkeypatch.setattr(routes_papers, "pick_folder", lambda: str(tmp_path / "p"))
    pg = browser_page.new_page()
    urls = []
    pg.on("request", lambda r: urls.append(r.url))
    pg.goto(evil_url + "/#/papers")
    pg.wait_for_selector("#rows input[type=checkbox]")
    pg.click("#browse")
    pg.wait_for_function("document.getElementById('folder').value !== ''")
    pg.click("#scan")
    pg.wait_for_selector("#msg:has-text('Scan finished')")
    pg.click("text=View results")
    pg.wait_for_selector(".field")
    pg.go_back()
    pg.wait_for_selector("#rows input[type=checkbox]")
    pg.locator("#rows input[type=checkbox]").first.check()
    pg.click("#bulk-conf")
    pg.wait_for_selector("#msg:has-text('Saved')")
    api = [u for u in urls if "/api/v1/" in u]
    for needle in ("/papers", "/pick-folder", "/scan", "/models", "/papers/1/extraction", "/papers/1/runs",
                   "/papers/confidentiality"):
        assert any(u.split("?")[0].endswith("/api/v1" + needle) for u in api), needle
    for u in urls:
        path = u.split("//", 1)[1].split("/", 1)[1]
        if path and not path.startswith(("static/", "#")) and not path.endswith("favicon.ico"):
            assert path.startswith("api/v1/"), path


def _bg(pg):
    return pg.evaluate("getComputedStyle(document.body).backgroundColor")


def test_dark_mode_applies(base_url, browser_page):
    light = browser_page.new_page(color_scheme="light")
    light.goto(base_url + "/#/papers")
    dark = browser_page.new_page(color_scheme="dark")
    dark.goto(base_url + "/#/papers")
    assert _bg(light) != _bg(dark)


def test_data_theme_attribute_forces_theme(base_url, browser_page):
    pg = browser_page.new_page(color_scheme="dark")
    pg.goto(base_url + "/#/papers")
    dark_bg = _bg(pg)
    pg.evaluate("document.documentElement.setAttribute('data-theme', 'light')")
    assert _bg(pg) != dark_bg
    light_bg = _bg(pg)
    pg2 = browser_page.new_page(color_scheme="light")
    pg2.goto(base_url + "/#/papers")
    pg2.evaluate("document.documentElement.setAttribute('data-theme', 'dark')")
    assert _bg(pg2) == dark_bg and light_bg != dark_bg


@pytest.mark.parametrize("button,expected", [("OK", True), ("Cancel", False)])
def test_dialog_resolves_true_on_confirm_and_false_on_cancel(base_url, browser_page, button, expected):
    pg = browser_page.new_page()
    pg.goto(base_url + "/#/papers")
    pg.wait_for_selector("#selall")
    pg.evaluate("""async () => {
        const m = await import('/static/js/components/dialog.js');
        window.__result = undefined;
        m.openDialog({title: 'Sure?', body: 'Really?', confirmText: 'OK'}).then((r) => { window.__result = r; });
    }""")
    pg.wait_for_selector("dialog[open]")
    pg.locator("dialog button", has_text=button).click()
    pg.wait_for_function("window.__result !== undefined")
    assert pg.evaluate("window.__result") is expected
    assert pg.locator("dialog").count() == 0


@pytest.mark.parametrize("hash_", ["#/papers/%", "#/papers/abc", "#/papers/a%2Fb", "#/papers/1.5",
                                   "#/papers/" + "9" * 30])
def test_router_invalid_paper_id_falls_back_to_papers_list(evil_url, browser_page, hash_):
    pg = browser_page.new_page()
    urls, errors = [], []
    pg.on("request", lambda r: urls.append(r.url))
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    pg.goto(evil_url + "/" + hash_)
    pg.wait_for_selector("#rows input[type=checkbox]")
    assert pg.locator("#app").inner_text().strip()
    assert not errors, errors
    assert not [u for u in urls if re.search(r"/api/v1/papers/(?!\d{1,9}(/|$|\?))", u)], urls
    assert pg.locator("#results").count() == 0


def test_router_numeric_id_opens_results(evil_url, browser_page):
    pg = browser_page.new_page()
    pg.goto(evil_url + "/#/papers/1")
    pg.wait_for_selector("#results .field")
    assert pg.locator("#rows").count() == 0


def _open_dialog(pg, **opts):
    pg.evaluate("""async (opts) => {
        const m = await import('/static/js/components/dialog.js');
        window.__result = undefined;
        m.openDialog(opts).then((r) => { window.__result = r; });
    }""", {"title": "Sure?", "body": "Really?", **opts})
    pg.wait_for_selector("dialog[open]")


def test_dialog_escape_and_backdrop_click_resolve_false(base_url, browser_page):
    pg = browser_page.new_page()
    pg.goto(base_url + "/#/papers")
    pg.wait_for_selector("#selall")
    _open_dialog(pg)
    pg.keyboard.press("Escape")
    pg.wait_for_function("window.__result !== undefined")
    assert pg.evaluate("window.__result") is False
    _open_dialog(pg)
    pg.mouse.click(2, 2)  # outside the dialog box: the backdrop
    pg.wait_for_function("window.__result !== undefined")
    assert pg.evaluate("window.__result") is False


def test_dialog_titles_are_unique_and_destructive_focuses_cancel(base_url, browser_page):
    pg = browser_page.new_page()
    pg.goto(base_url + "/#/papers")
    pg.wait_for_selector("#selall")
    _open_dialog(pg)
    assert pg.evaluate("document.activeElement.textContent") == "OK"
    pg.evaluate("window.__result = undefined")
    _open_dialog(pg, destructive=True, confirmText="Delete")
    ids = pg.evaluate("[...document.querySelectorAll('dialog')].map(d => d.getAttribute('aria-labelledby'))")
    assert len(ids) == 2 and len(set(ids)) == 2
    for i in ids:
        assert pg.locator("#" + i).count() == 1
    assert pg.evaluate("document.activeElement.textContent") == "Cancel"
    pg.keyboard.press("Enter")  # a stray Enter must not confirm the destructive dialog
    pg.wait_for_function("window.__result !== undefined")
    assert pg.evaluate("window.__result") is False
