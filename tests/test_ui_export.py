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
