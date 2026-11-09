"""Browser tests (Playwright, headless, bounded): Export to Word on the papers page."""
import pytest
from docx import Document
from playwright.sync_api import sync_playwright

from tests.test_ui_results import Env, page_of


@pytest.fixture
def make_env(tmp_path):
    envs = []

    def make(**kw):
        env = Env(tmp_path, **kw)
        envs.append(env)
        return env
    yield make
    for e in envs:
        e.stop()


@pytest.fixture
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def open_papers(browser, env, **kw):
    pg = page_of(browser, env, **kw)
    pg.wait_for_selector("#rows input[type=checkbox]")
    return pg


def headings(path):
    return [p.text for p in Document(str(path)).paragraphs if p.style.name == "Heading 2"]


def text_of(path):
    return "\n".join(p.text for p in Document(str(path)).paragraphs)


def test_export_button_downloads_a_docx_for_selected_papers(make_env, browser, tmp_path):
    env = make_env(papers=2, extracted=1)
    pg = open_papers(browser, env, accept_downloads=True)
    errors = []
    pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    pg.locator("#rows input[type=checkbox]").nth(0).check()
    with pg.expect_download() as dl:
        pg.click("#bulk-export")
    out = tmp_path / "saved.docx"
    dl.value.save_as(out)
    assert dl.value.suggested_filename.startswith("thesis-results-") and dl.value.suggested_filename.endswith(".docx")
    assert headings(out) == ["a.pdf"]
    assert "HiGHS0" in text_of(out)
    assert errors == []


def test_export_all_button_exports_every_paper_with_results(make_env, browser, tmp_path):
    env = make_env(papers=2, extracted=1)
    pg = open_papers(browser, env, accept_downloads=True)
    with pg.expect_download() as dl:
        pg.click("#export-all")
    out = tmp_path / "all.docx"
    dl.value.save_as(out)
    assert headings(out) == ["a.pdf"]


def test_include_quotes_checkbox_changes_the_document(make_env, browser, tmp_path):
    env = make_env(extracted=1)
    pg = open_papers(browser, env, accept_downloads=True)
    assert pg.is_checked("#export-quotes")
    assert pg.locator("label[for=export-quotes]").inner_text() == "Include quotes and page numbers"
    with pg.expect_download() as dl:
        pg.click("#export-all")
    dl.value.save_as(tmp_path / "with.docx")
    assert "(p. 1)" in text_of(tmp_path / "with.docx")
    pg.uncheck("#export-quotes")
    with pg.expect_download() as dl:
        pg.click("#export-all")
    dl.value.save_as(tmp_path / "without.docx")
    assert "(p. 1)" not in text_of(tmp_path / "without.docx") and "HiGHS0" in text_of(tmp_path / "without.docx")
    pg.reload()
    pg.wait_for_selector("#rows input[type=checkbox]")
    assert not pg.is_checked("#export-quotes")  # remembered


def test_plain_message_when_nothing_to_export(make_env, browser):
    env = make_env(papers=2, extracted=0)
    pg = open_papers(browser, env)
    pg.locator("#rows input[type=checkbox]").nth(0).check()
    pg.click("#bulk-export")
    pg.wait_for_selector("#msg.error:has-text('No papers with results to export.')")
    pg.click("#export-all")
    pg.wait_for_selector("#msg.error:has-text('No papers with results to export.')")


def test_button_disabled_while_exporting(make_env, browser):
    env = make_env(extracted=1)
    pg = open_papers(browser, env, accept_downloads=True)
    pg.evaluate("""() => { const f = window.fetch;
      window.fetch = (u, o) => String(u).includes('/exports/docx')
        ? new Promise((r) => setTimeout(r, 1500)).then(() => f(u, o)) : f(u, o); }""")
    with pg.expect_download():
        pg.click("#export-all")
        assert pg.is_disabled("#export-all")
        assert pg.is_disabled("#bulk-export")
    pg.wait_for_function("!document.getElementById('export-all').disabled")


def test_export_message_shows_counts(make_env, browser):
    env = make_env(papers=3, extracted=1)
    pg = open_papers(browser, env, accept_downloads=True)
    pg.locator("#rows input[type=checkbox]").nth(0).check()
    pg.locator("#rows input[type=checkbox]").nth(1).check()
    with pg.expect_download() as dl:
        pg.click("#bulk-export")
    pg.wait_for_selector("#msg:has-text('Saved " + dl.value.suggested_filename + ". 1 paper exported, 1 skipped (no results yet).')")
    with pg.expect_download() as dl:
        pg.click("#export-all")
    pg.wait_for_selector("#msg:has-text('1 paper exported, 0 skipped (no results yet).')")


def test_focus_returns_to_the_button_that_was_pressed(make_env, browser):
    env = make_env(papers=2, extracted=1)
    pg = open_papers(browser, env, accept_downloads=True)
    pg.locator("#rows input[type=checkbox]").nth(0).check()
    with pg.expect_download():
        pg.click("#bulk-export")
    pg.wait_for_function("document.activeElement && document.activeElement.id === 'bulk-export'")
    with pg.expect_download():
        pg.click("#export-all")
    pg.wait_for_function("document.activeElement && document.activeElement.id === 'export-all'")


def test_exported_count_comes_from_the_server_header(make_env, browser):
    env = make_env(papers=3, extracted=1)
    pg = open_papers(browser, env, accept_downloads=True)
    pg.evaluate("""() => { const f = window.fetch;
      window.fetch = (u, o) => String(u).includes('/exports/docx')
        ? f(u, o).then((r) => new Response(r.body, { status: r.status, headers: (() => {
            const h = new Headers(r.headers); h.set('X-Exported-Papers', '7'); return h; })() })) : f(u, o); }""")
    with pg.expect_download():
        pg.click("#export-all")
    pg.wait_for_selector("#msg:has-text('7 papers exported, 0 skipped (no results yet).')")


# ---- Export PDF on the timeline page (spec section 15, task PL5) -------------------------------------------
# The plan comes from a route fixture (the owner's seed, tests/test_ui_timeline.api_plan) and POST /api/v1/plan/pdf
# from a route fixture that answers a tiny PDF (or a 503), except in the one end-to-end test, which lets the real
# server make the PDF with its own headless Chromium into a temporary export folder.
import json as _json
import re as _re
from datetime import date as _date
from urllib.parse import quote as _quote

from tests.test_plan_pdf import _MISSING as _NO_CHROMIUM
from tests.test_ui_timeline import api_plan
from tests.test_ui_voice import FakeVoice
from tests.ui_server import serve
from thesis_agent.config import Settings

PDF_RE = _re.compile(r".*/api/v1/plan/pdf$")
PLAN_RE = _re.compile(r".*/api/v1/plan$")
TINY_PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
SAVED = "/Users/owner/Documents/ThesisAgent/exports/Zeitplan-Bachelorarbeit-2026-11-09-de.pdf"
TL = 10_000


@pytest.fixture
def tl_server(tmp_path):
    settings = Settings(db_path=tmp_path / "pdf.db", cache_dir=tmp_path / "c", plan_today=_date(2026, 11, 9),
                        export_dir=tmp_path / "exports")
    url, server, _ = serve(settings, voice_service=FakeVoice())
    yield url, settings
    server.should_exit = True


def open_timeline(browser, base, pdf=None, lang=None, scheme="dark"):
    """The timeline page with the seed plan; `pdf`: (status, body, headers) the PDF route answers (None: real)."""
    ctx = browser.new_context(viewport={"width": 1400, "height": 1000}, accept_downloads=True, color_scheme=scheme,
                              reduced_motion="reduce")
    pg = ctx.new_page()
    pg.set_default_timeout(TL)
    pg.problems, pg.urls, pg.posts = [], [], []
    pg.on("console", lambda m: pg.problems.append(m.text) if m.type == "error" else None)
    pg.on("pageerror", lambda e: pg.problems.append(str(e)))
    pg.on("request", lambda r: pg.urls.append(r.url))
    pg.add_init_script("window.__printed = 0; window.print = () => { window.__printed += 1; };")
    pg.route(PLAN_RE, lambda route: route.fulfill(status=200, content_type="application/json",
                                                   body=_json.dumps(api_plan())))

    def answer(route):
        pg.posts.append(_json.loads(route.request.post_data or "null"))
        if pdf is None:
            route.fallback()
            return
        status, body, headers = pdf
        route.fulfill(status=status, body=body, headers=headers)
    pg.route(PDF_RE, answer)
    pg.goto(base + "/#/timeline")
    pg.wait_for_selector(".tl-page[data-ready='1']")
    if lang:  # the interface language (the page retitles its symbols when it changes)
        pg.evaluate(f"document.documentElement.lang = '{lang}'")
    return pg


def ok_pdf(path=SAVED, name="Zeitplan-Bachelorarbeit-2026-11-09-de.pdf"):
    return (200, TINY_PDF, {"Content-Type": "application/pdf", "Content-Disposition": f'attachment; filename="{name}"',
                            "X-Saved-To": _quote(path, safe="/ :._-~()+,@")})


def problems(pg):
    return [p for p in pg.problems if "Failed to load resource" not in p]


def test_export_button_is_a_symbol_with_a_tooltip_word_and_an_accessible_name(browser, tl_server):
    pg = open_timeline(browser, tl_server[0], ok_pdf())
    btn = pg.locator(".tl-page .panel-tools .tl-export")
    assert btn.count() == 1 and btn.locator("svg.panel-icon").count() == 1
    page_icon = pg.evaluate("import('/static/js/components/panel/icons.js')"
                            ".then(m => [...m.icon('page').querySelectorAll('path')].map(p => p.getAttribute('d')))")
    assert btn.locator("svg.panel-icon path").evaluate_all("ps => ps.map(p => p.getAttribute('d'))") == page_icon
    assert btn.inner_text().strip() == ""
    assert btn.get_attribute("aria-label") == "Export PDF" and btn.get_attribute("aria-haspopup") == "dialog"
    btn.focus()
    pg.wait_for_selector(".panel-tip.show")
    assert pg.inner_text(".panel-tip.show") == "Export PDF"
    assert problems(pg) == []


def test_export_dialog_lets_choose_language_and_downloads(browser, tl_server, tmp_path):
    pg = open_timeline(browser, tl_server[0], ok_pdf(path="/Users/owner/Prüfung exports/Zeitplan-Bachelorarbeit-2026-11-09-de.pdf"))
    pg.click(".tl-export")
    dlg = pg.locator("dialog.tl-export-dialog[open]")
    dlg.wait_for()
    assert dlg.get_attribute("aria-labelledby") and pg.locator("#" + dlg.get_attribute("aria-labelledby")).inner_text()
    # the plan's current language is chosen; the focus is on it
    assert pg.is_checked("input[name='tl-pdf-lang'][value='en']")
    assert pg.evaluate("document.activeElement.name") == "tl-pdf-lang"
    assert pg.locator("label:has(input[value='de'])").inner_text().strip() == "Deutsch"
    assert pg.locator("label:has(input[value='en'])").inner_text().strip() == "English"
    assert pg.is_checked("input[name='include_progress']") and pg.is_checked("input[name='include_today']")
    pg.check("input[name='tl-pdf-lang'][value='de']")
    pg.uncheck("input[name='include_progress']")
    with pg.expect_download() as dl:
        pg.click(".tl-export-go")
    assert dl.value.suggested_filename == "Zeitplan-Bachelorarbeit-2026-11-09-de.pdf"
    out = tmp_path / "got.pdf"
    dl.value.save_as(out)
    assert out.read_bytes() == TINY_PDF
    assert pg.posts == [{"lang": "de", "include_progress": False, "include_today": True}]
    msg = pg.locator(".tl-export-msg")
    msg.wait_for()
    assert "/Users/owner/Prüfung exports/Zeitplan-Bachelorarbeit-2026-11-09-de.pdf" in msg.inner_text()
    assert pg.locator(".tl-export-print").is_hidden()
    assert all(u.startswith(tl_server[0]) or u.startswith("blob:") for u in pg.urls), pg.urls
    assert problems(pg) == []


def test_export_dialog_keeps_focus_inside_closes_on_escape_and_cancel_and_returns_focus(browser, tl_server):
    pg = open_timeline(browser, tl_server[0], ok_pdf())
    pg.focus(".tl-export")
    pg.keyboard.press("Enter")
    pg.wait_for_selector("dialog.tl-export-dialog[open]")
    for _ in range(12):
        pg.keyboard.press("Tab")
        assert pg.evaluate("document.querySelector('dialog.tl-export-dialog').contains(document.activeElement)")
    for _ in range(12):
        pg.keyboard.press("Shift+Tab")
        assert pg.evaluate("document.querySelector('dialog.tl-export-dialog').contains(document.activeElement)")
    pg.keyboard.press("Escape")
    pg.wait_for_selector("dialog.tl-export-dialog", state="detached")
    assert pg.evaluate("document.activeElement.classList.contains('tl-export')")
    pg.click(".tl-export")
    pg.click(".tl-export-cancel")
    pg.wait_for_selector("dialog.tl-export-dialog", state="detached")
    assert pg.evaluate("document.activeElement.classList.contains('tl-export')")
    pg.click(".tl-export")
    pg.click(".tl-export-dialog .dash-dialog-close")
    pg.wait_for_selector("dialog.tl-export-dialog", state="detached")
    assert pg.posts == [] and problems(pg) == []


def test_print_fallback_button_present_when_503(browser, tl_server):
    detail = ('The PDF export needs Playwright with its Chromium browser, which is not installed. Install it with '
              '`pip install ".[pdf]"` and then `playwright install chromium`, or print the page from the browser.')
    pg = open_timeline(browser, tl_server[0], (503, _json.dumps({"detail": detail}),
                                               {"Content-Type": "application/json"}))
    pg.click(".tl-export")
    pg.click(".tl-export-go")
    msg = pg.locator(".tl-export-msg")
    pg.wait_for_function("document.querySelector('.tl-export-msg').textContent.includes('pip install')")
    assert 'pip install ".[pdf]"' in msg.inner_text() and "playwright install chromium" in msg.inner_text()
    btn = pg.locator(".tl-export-print")
    assert btn.is_visible() and btn.inner_text().strip() == "Print from the browser"
    btn.click()
    pg.wait_for_selector("dialog.tl-export-dialog", state="detached")
    pg.wait_for_function("window.__printed === 1")
    assert problems(pg) == []


def test_other_failures_show_the_plain_message_without_the_print_button(browser, tl_server):
    pg = open_timeline(browser, tl_server[0], (409, _json.dumps({"detail": "A PDF export is already running."}),
                                               {"Content-Type": "application/json"}))
    pg.click(".tl-export")
    pg.click(".tl-export-go")
    pg.wait_for_function("document.querySelector('.tl-export-msg').textContent.includes('already running')")
    assert pg.locator(".tl-export-print").is_hidden()
    assert pg.locator("dialog.tl-export-dialog[open]").count() == 1 and not pg.is_disabled(".tl-export-go")


def test_export_dialog_words_follow_the_page_language(browser, tl_server):
    pg = open_timeline(browser, tl_server[0], ok_pdf(), lang="de")
    pg.wait_for_function("document.querySelector('.tl-export').getAttribute('aria-label') === 'PDF exportieren'")
    pg.click(".tl-export")
    dlg = pg.locator("dialog.tl-export-dialog[open]")
    assert "Exportieren" in pg.locator(".tl-export-go").inner_text()
    assert "Abbrechen" in pg.locator(".tl-export-cancel").inner_text()
    assert "Fortschritt" in dlg.inner_text()


def test_print_media_prints_the_timeline_black_on_white(browser, tl_server):
    pg = open_timeline(browser, tl_server[0], ok_pdf(), scheme="dark")
    pg.evaluate("document.documentElement.dataset.theme = 'dark'")
    pg.emulate_media(media="print")
    rgb = lambda sel, prop: pg.eval_on_selector(sel, f"e => getComputedStyle(e).{prop}")
    assert rgb("body", "backgroundColor") == "rgb(255, 255, 255)"
    assert rgb(".tl-cab", "backgroundColor") in ("rgb(255, 255, 255)", "rgba(0, 0, 0, 0)")
    ink = [int(x) for x in _re.findall(r"\d+", rgb(".tl-title", "color"))[:3]]
    assert max(ink) < 40, ink
    assert pg.locator(".tl-export").is_hidden() and pg.is_visible(".tl-chart") and pg.is_visible(".tl-t-wp")


def test_export_dialog_file_has_no_inner_html_and_builds_with_text_only():
    from pathlib import Path
    src = (Path(__file__).parent.parent / "thesis_agent" / "static" / "js" / "components" / "panel"
           / "export-dialog.js").read_text(encoding="utf-8")
    assert "innerHTML" not in src and "insertAdjacentHTML" not in src and "outerHTML" not in src
    assert "textContent" in src or "el(" in src


@pytest.mark.skipif(_NO_CHROMIUM is not None, reason=f"{_NO_CHROMIUM}; run `playwright install chromium`")
def test_real_export_end_to_end_saves_a_pdf_in_the_export_folder(browser, tl_server, tmp_path):
    base, settings = tl_server
    pg = open_timeline(browser, base, None)
    pg.click(".tl-export")
    with pg.expect_download(timeout=60_000) as dl:
        pg.click(".tl-export-go")
    assert dl.value.suggested_filename == "Thesis-Schedule-2026-11-09-en.pdf"
    saved = settings.export_dir / "Thesis-Schedule-2026-11-09-en.pdf"
    assert saved.read_bytes().startswith(b"%PDF")
    pg.wait_for_function("document.querySelector('.tl-export-msg').textContent.includes('Thesis-Schedule')")
    assert str(saved) in pg.locator(".tl-export-msg").inner_text()
    assert all(u.startswith(base) or u.startswith("blob:") for u in pg.urls), pg.urls
    assert problems(pg) == []
