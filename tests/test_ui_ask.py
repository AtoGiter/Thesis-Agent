"""Browser tests (Playwright, headless) for the typed Ask panel; the assistant is a scripted fake."""
import pytest
from playwright.sync_api import sync_playwright

from tests.ui_server import serve
from thesis_agent.assistant.types import Answer, Clarification, PendingAction, Source
from thesis_agent.config import Settings
from thesis_agent.core.schema import Evidence

EVIL = "<img src=x onerror=window.__pwned=1>"
T = 10_000


@pytest.fixture
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def env(tmp_path):
    clock = [0.0]
    base, server, app = serve(Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c"),
                              conversation_clock=lambda: clock[0])
    app.state.clock = clock
    app.state.script = []  # answers handed out in order
    app.state.seen = []

    def fake(conn, text, fields, language, last_paper_ids, clarification=None, **_):
        app.state.seen.append(text)
        return app.state.script.pop(0)
    app.state.answer_fn = fake
    app.state.execute_action = lambda action: "Cancelled the job."
    yield base, app
    server.should_exit = True


def src(backs="value", quote="solve a linear program"):
    return Source(1, "paper-a.pdf", "solver", "Solver", (Evidence(quote=quote, page=3),), backs=backs)


def page(browser, base):
    pg = browser.new_page()
    pg.problems, pg.urls = [], []
    pg.on("console", lambda m: pg.problems.append(m.text) if m.type == "error" else None)
    pg.on("pageerror", lambda e: pg.problems.append(str(e)))
    pg.on("request", lambda r: pg.urls.append(r.url) if not r.url.startswith("data:") else None)
    pg.goto(base + "/#/papers")
    return pg


def ask(pg, text):
    pg.fill("#ask-input", text)
    pg.press("#ask-input", "Enter")


def test_ask_panel_shows_answer_and_hidden_sources_until_arrow_click(browser, env):
    base, app = env
    app.state.script.append(Answer(text="Paper A uses HiGHS.", spoken="HiGHS", language="en", sources=(src(),)))
    pg = page(browser, base)
    ask(pg, "what solver?")
    pg.wait_for_selector(".answer-card", timeout=T)
    assert pg.inner_text(".answer-card .answer-text") == "Paper A uses HiGHS."
    assert pg.is_visible(".answer-card details summary")
    assert not pg.is_visible(".answer-card details blockquote")
    assert pg.inner_text("details summary").startswith("Sources")
    pg.click("details summary")
    assert pg.is_visible(".answer-card details blockquote")
    assert pg.inner_text("details blockquote") == "solve a linear program"
    assert "Page 3" in pg.inner_text("details .page")
    assert pg.input_value("#ask-input") == ""
    assert all("/api/v1/" in u or "/static/" in u or u.rstrip("/") == base or u.endswith("/health")
               for u in pg.urls), pg.urls
    assert pg.problems == []


def test_model_value_sources_say_they_do_not_back_the_edit(browser, env):
    base, app = env
    app.state.script.append(Answer(text="Edited value.", spoken="x", language="en", sources=(src("model_value"),)))
    pg = page(browser, base)
    ask(pg, "solver?")
    pg.wait_for_selector(".answer-card details", timeout=T)
    assert pg.inner_text("details summary").startswith("The model's sources")
    pg.click("details summary")
    assert "do not back" in pg.inner_text(".answer-card details").lower()


def test_clarification_buttons_send_the_chosen_option(browser, env):
    base, app = env
    app.state.script += [
        Answer(text="Which one?", spoken="x", language="en", question="Which one?", options=("a.pdf", "b.pdf"),
               clarification=Clarification("q", (1, 2))),
        Answer(text="b.pdf says HiGHS.", spoken="x", language="en")]
    pg = page(browser, base)
    ask(pg, "which solver in the mpc paper?")
    pg.wait_for_selector(".answer-card .options button", timeout=T)
    assert pg.locator(".answer-card .options button").all_inner_texts() == ["a.pdf", "b.pdf"]
    pg.click(".answer-card .options button:nth-child(2)")
    pg.wait_for_function("document.querySelector('.answer-card .answer-text')?.textContent === 'b.pdf says HiGHS.'", timeout=T)
    assert app.state.seen[-1] == "b.pdf"


def test_answer_card_escapes_html_in_values_and_quotes(browser, env):
    base, app = env
    app.state.script.append(Answer(text=EVIL, spoken="x", language="en", sources=(src(quote=EVIL),),
                                   question=EVIL, options=(EVIL,)))
    pg = page(browser, base)
    ask(pg, "hello")
    pg.wait_for_selector(".answer-card", timeout=T)
    pg.click("details summary")
    assert pg.inner_text("details blockquote") == EVIL
    assert pg.locator(".answer-card img").count() == 0
    assert pg.evaluate("window.__pwned === undefined")


def test_confirm_card_yes_and_no_buttons_call_confirm(browser, env):
    base, app = env
    for label, expected in (("Yes", "Cancelled the job."), ("No", "Okay, cancelled.")):
        app.state.script.append(Answer(text="I can cancel it.", spoken="x", language="en",
                                       pending_action=PendingAction("cancel the job")))
        pg = page(browser, base)
        ask(pg, "cancel the job")
        pg.wait_for_selector(".confirm-card", timeout=T)
        assert "Shall I cancel the job?" in pg.inner_text(".answer-card .answer-text")
        with pg.expect_request(lambda r: r.url.endswith("/api/v1/ask/confirm")) as info:
            pg.click(f".confirm-card button:text-is('{label}')")
        assert info.value.post_data_json["confirm"] is (label == "Yes")
        pg.wait_for_function(f"document.querySelector('.answer-card .answer-text')?.textContent === '{expected}'", timeout=T)
        assert pg.locator(".confirm-card").count() == 0
        pg.close()


def test_ask_panel_has_label_and_live_region(browser, env):
    pg = page(browser, env[0])
    assert pg.inner_text("label[for=ask-input]") == "Ask about your papers"
    assert pg.get_attribute("#ask .ask-out", "aria-live") == "polite"
    assert pg.get_attribute("#ask", "aria-live") is None
    assert pg.is_visible("#ask button:text-is('Send')")
    assert pg.inner_text("#ask .hint")
    assert pg.get_attribute("#ask-input", "maxlength") == "500"


def test_ask_error_is_plain_english(browser, env):
    base, _ = env
    pg = page(browser, base)
    pg.route("**/api/v1/ask", lambda route: route.fulfill(status=500, body="boom"))
    ask(pg, "hello")
    pg.wait_for_selector("#ask .ask-error", timeout=T)
    assert pg.inner_text("#ask .ask-error") == "Something went wrong. Please try again."
    pg.unroute("**/api/v1/ask")
    pg.route("**/api/v1/ask", lambda route: route.abort())
    ask(pg, "again")
    pg.wait_for_function("document.querySelector('#ask .ask-error')?.textContent.startsWith('Could not reach')", timeout=T)


def test_expired_conversation_on_confirm_is_explained_and_forgotten(browser, env):
    base, app = env
    app.state.script.append(Answer(text="x", spoken="x", language="en", pending_action=PendingAction("do it")))
    pg = page(browser, base)
    ask(pg, "go")
    pg.wait_for_selector(".confirm-card", timeout=T)
    app.state.clock[0] += 1801
    pg.click(".confirm-card button:text-is('Yes')")
    pg.wait_for_selector("#ask .ask-error", timeout=T)
    assert pg.inner_text("#ask .ask-error") == "This conversation has expired. Please ask again."
    app.state.script.append(Answer(text="fresh", spoken="x", language="en"))
    with pg.expect_request(lambda r: r.url.endswith("/api/v1/ask")) as info:
        ask(pg, "again")
    assert info.value.post_data_json["conversation_id"] is None  # the dead id was forgotten
    assert pg.evaluate("window.localStorage.length") == 0


def _active_in_panel(pg):
    return pg.evaluate("!!document.activeElement.closest('#ask')")


def test_focus_returns_to_the_panel_after_answer_option_confirm_and_error(browser, env):
    base, app = env
    app.state.script += [
        Answer(text="Which?", spoken="x", language="en", question="Which?", options=("a.pdf",)),
        Answer(text="Sure?", spoken="x", language="en", pending_action=PendingAction("go")),
        Answer(text="ok", spoken="x", language="en")]
    pg = page(browser, base)
    ask(pg, "q")
    pg.wait_for_selector(".options button", timeout=T)
    assert pg.evaluate("document.activeElement.id") == "ask-input"
    pg.click(".options button")
    pg.wait_for_selector(".confirm-card", timeout=T)
    assert _active_in_panel(pg) and pg.evaluate("document.activeElement !== document.body")
    pg.click(".confirm-card button:text-is('Yes')")
    pg.wait_for_function("document.querySelector('.answer-text')?.textContent === 'Cancelled the job.'", timeout=T)
    assert _active_in_panel(pg) and pg.evaluate("document.activeElement !== document.body")
    pg.route("**/api/v1/ask", lambda route: route.fulfill(status=500, body="boom"))
    ask(pg, "again")
    pg.wait_for_selector(".ask-error", timeout=T)
    assert pg.evaluate("document.activeElement.id") == "ask-input"


def test_input_is_kept_and_disabled_while_a_request_runs(browser, env):
    base, app = env
    pg = page(browser, base)
    release = []
    pg.route("**/api/v1/ask", lambda route: release.append(route))
    app.state.script.append(Answer(text="done", spoken="x", language="en"))
    ask(pg, "first question")
    pg.wait_for_function("document.getElementById('ask-input').disabled", timeout=T)
    assert pg.is_disabled("#ask button:text-is('Send')")
    pg.wait_for_function("true")
    while not release:
        pg.wait_for_timeout(50)
    release[0].continue_()
    pg.wait_for_function("!document.getElementById('ask-input').disabled", timeout=T)
    assert pg.input_value("#ask-input") == ""


def test_confirm_card_yes_starts_job_and_job_bar_shows_it(browser, tmp_path):
    """The real assistant and the real job runner with a gated fake model: the Yes button starts the job, and the
    job bar follows it without a page reload."""
    import json
    from tests.conftest import make_lang_pdf
    from tests.ui_server import GatedProvider
    from thesis_agent.stages.ingest import scan_folder
    from thesis_agent.store.db import connect
    settings = Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c")
    make_lang_pdf(tmp_path / "p" / "a.pdf", ["Method. We solve a linear program with the HiGHS solver over a rolling horizon of "
                                                "twenty-four hours."])
    conn = connect(settings.db_path)
    scan_folder(tmp_path / "p", conn)
    conn.close()
    provider = GatedProvider([json.dumps({"fields": {}, "limitations": [], "sector": None})])
    base, server, app = serve(settings, lambda model: provider)
    try:
        pg = page(browser, base)
        pg.wait_for_selector("#model", timeout=T)
        pg.fill("#model", "fake-model")
        pg.dispatch_event("#model", "change")
        with pg.expect_request(lambda r: r.url.endswith("/api/v1/ask")) as info:
            ask(pg, "extract paper 1")
        assert info.value.post_data_json["model"] == "fake-model"
        pg.wait_for_selector(".confirm-card", timeout=T)
        assert pg.inner_text(".answer-card .answer-text") == "Shall I extract paper 1 (a.pdf)?"
        assert pg.inner_text("#job-bar") == ""
        pg.click(".confirm-card button:text-is('Yes')")
        pg.wait_for_function("document.querySelector('.answer-card .answer-text')?.textContent === "
                             "'Started: reading paper 1. Watch the progress bar.'", timeout=T)
        pg.wait_for_function("(document.querySelector('#job-bar .job-text')?.textContent || '').includes('Paper 1 of 1')",
                             timeout=T)
        assert pg.is_visible("#job-bar button:text-is('Cancel')")
        provider.gate.set()
        pg.wait_for_function("(document.querySelector('#job-bar .job-text')?.textContent || '').startsWith('Done:')",
                             timeout=T)
        assert pg.problems == []
    finally:
        provider.gate.set()
        server.should_exit = True
