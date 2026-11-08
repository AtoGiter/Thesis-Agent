"""Browser tests (Playwright, headless) for the thinking card; the model is a gated fake in the provider registry."""
import json
import threading
import time

import pytest
from playwright.sync_api import sync_playwright

from tests.test_api_thinking import NAME, REPLY, HOSTILE, ThinkFake, _db, claim
from tests.test_ui_voice import FakeVoice
from tests.ui_server import serve
from thesis_agent.config import Settings
from thesis_agent.providers import registry

T = 10_000
EVIL = "<img src=x onerror=window.__pwned=1>"
ASK = "What is the most used solver in these papers?"


@pytest.fixture
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def env(tmp_path):
    """A server whose thinking model waits on `gate`; `holder['kwargs']` shapes the fake provider."""
    gate = threading.Event()
    holder = {"kwargs": {"gate": gate}, "built": []}

    def factory(settings, model):
        p = ThinkFake(model, **holder["kwargs"])
        holder["built"].append(p)
        return p
    registry.register(NAME, factory)
    _db(tmp_path / "t.db")
    voice = FakeVoice()
    base, server, app = serve(Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c", thinking_provider=NAME,
                                       thinking_model="think-m"), voice_service=voice)
    yield base, gate, holder, app, voice
    gate.set()
    app.state.thinking.cancel_all()
    app.state.thinking.wait_idle(10)
    server.should_exit = True
    registry.unregister(NAME)


def page(browser, base):
    pg = browser.new_page()
    pg.problems, pg.urls, pg.polls = [], [], []
    pg.on("console", lambda m: pg.problems.append(m.text) if m.type == "error" and "status of" not in m.text else None)
    pg.on("pageerror", lambda e: pg.problems.append(str(e)))

    def seen(r):
        if r.url.startswith("data:"):
            return
        pg.urls.append(r.url)
        if "/ask/thinking/" in r.url and r.method == "GET":
            pg.polls.append(time.monotonic())
    pg.on("request", seen)
    pg.goto(base + "/#/papers")
    return pg


def ask(pg, text=ASK):
    pg.fill("#ask-input", text)
    pg.press("#ask-input", "Enter")


def only_api(pg, base):
    assert all("/api/v1/" in u or "/static/" in u or u.rstrip("/") == base or u.endswith("/health") for u in pg.urls), pg.urls


def wait_done(pg):
    pg.wait_for_selector(".thinking-card .brainstorm-badge", timeout=T)


def test_thinking_card_appears_then_result_with_badge(browser, env):
    base, gate, _, _, _ = env
    pg = page(browser, base)
    ask(pg)
    pg.wait_for_selector(".thinking-card", timeout=T)
    assert "Thinking" in pg.inner_text(".thinking-card .answer-text")
    assert pg.is_visible(".thinking-card button")
    assert not pg.query_selector(".brainstorm-badge")  # the label is only for a finished reply
    assert (pg.text_content("#thinking-live") if pg.query_selector("#thinking-live") else "") == ""  # nothing announced yet
    gate.set()
    wait_done(pg)
    assert pg.inner_text(".brainstorm-badge") == "Brainstorm, not verified"
    assert "Gurobi is used most" in pg.inner_text(".thinking-card .answer-text")
    assert "Gurobi is used most" in pg.text_content("#thinking-live")
    assert not pg.query_selector(".thinking-card button")
    only_api(pg, base)
    assert pg.problems == []


def test_material_details_hidden_until_clicked(browser, env):
    base, gate, _, _, _ = env
    gate.set()
    pg = page(browser, base)
    ask(pg)
    wait_done(pg)
    assert pg.inner_text(".thinking-card details summary") == "Material the brainstorm used"
    assert not pg.is_visible(".thinking-card details blockquote")
    pg.click(".thinking-card details summary")
    assert pg.is_visible(".thinking-card details blockquote")
    assert "we solve it with Gurobi" in pg.inner_text(".thinking-card details")
    assert "Page 4" in pg.inner_text(".thinking-card details")


def test_cancel_button_cancels_and_polling_stops(browser, env):
    base, gate, _, app, _ = env
    pg = page(browser, base)
    ask(pg)
    pg.wait_for_selector(".thinking-card button", timeout=T)
    pg.focus(".thinking-card button")  # keyboard reachable
    pg.keyboard.press("Enter")
    pg.wait_for_function("document.querySelector('.thinking-card .answer-text')?.textContent === 'Stopped.'", timeout=T)
    assert not pg.query_selector(".brainstorm-badge")
    assert pg.evaluate("document.activeElement.classList.contains('thinking-card')")
    gate.set()
    n = len(pg.polls)
    pg.wait_for_timeout(1300)
    assert len(pg.polls) == n  # no polling after cancel
    only_api(pg, base)
    assert pg.problems == []


def test_no_polling_after_done(browser, env):
    base, gate, _, _, _ = env
    pg = page(browser, base)
    ask(pg)
    pg.wait_for_selector(".thinking-card", timeout=T)
    deadline = time.monotonic() + 5
    while len(pg.polls) < 2 and time.monotonic() < deadline:
        pg.wait_for_timeout(50)
    assert len(pg.polls) >= 2
    gap = pg.polls[1] - pg.polls[0]
    assert 0.3 < gap < 1.2  # about every 500 ms
    gate.set()
    wait_done(pg)
    n = len(pg.polls)
    pg.wait_for_timeout(1300)
    assert len(pg.polls) == n


def test_stale_poll_after_cancel_is_ignored(browser, env):
    base, gate, _, _, _ = env
    pg = page(browser, base)
    # hold the first poll answer, then release it after cancel with a stale "running"/"done" body
    held = {}

    def handler(route):
        if route.request.method == "GET" and "held" not in held:
            held["held"] = route
        else:
            route.continue_()
    pg.route("**/api/v1/ask/thinking/*", handler)
    ask(pg)
    deadline = time.monotonic() + 5
    while "held" not in held and time.monotonic() < deadline:
        pg.wait_for_timeout(50)
    assert "held" in held
    pg.click(".thinking-card button")
    pg.wait_for_function("document.querySelector('.thinking-card .answer-text')?.textContent === 'Stopped.'", timeout=T)
    held["held"].fulfill(status=200, content_type="application/json", body=json.dumps(
        {"state": "done", "text": "LATE", "spoken": "", "sources": [], "label": "Brainstorm, not verified",
         "error": None}))
    pg.wait_for_timeout(500)
    assert pg.inner_text(".thinking-card .answer-text") == "Stopped."
    assert "LATE" not in pg.inner_text("#ask")


def test_failed_thinking_shows_plain_message(browser, env):
    base, gate, holder, _, _ = env
    from thesis_agent.providers.base import ProviderUnavailable
    holder["kwargs"]["error"] = ProviderUnavailable("model exploded")
    gate.set()
    pg = page(browser, base)
    ask(pg)
    pg.wait_for_selector(".thinking-card .ask-error", timeout=T)
    assert "model exploded" in pg.inner_text(".thinking-card .ask-error")
    assert not pg.query_selector(".brainstorm-badge")
    assert "Gurobi" not in pg.inner_text(".thinking-card")
    assert pg.problems == []


def test_hostile_text_and_quotes_stay_text(browser, env, tmp_path):
    base, gate, holder, _, _ = env
    holder["kwargs"]["reply"] = json.dumps({"answer": EVIL + " [paper 1]", "cited": [1]})
    gate.set()
    from thesis_agent.store.db import connect
    conn = connect(tmp_path / "t.db")  # the stored quotes are hostile too
    conn.execute("UPDATE evidence SET quote = ?", (EVIL,))
    conn.commit()
    conn.close()
    pg = page(browser, base)
    ask(pg)
    wait_done(pg)
    assert EVIL in pg.inner_text(".thinking-card .answer-text")
    pg.click(".thinking-card details summary")
    assert EVIL in pg.inner_text(".thinking-card details")
    assert pg.evaluate("window.__pwned") is None
    assert pg.query_selector(".thinking-card img") is None
    assert pg.problems == []


def test_409_while_thinking_is_a_plain_message(browser, env):
    base, gate, _, _, _ = env
    pg = page(browser, base)
    ask(pg)
    pg.wait_for_selector(".thinking-card", timeout=T)
    ask(pg, "Why is Gurobi the most common solver across papers?")
    pg.wait_for_selector(".ask-error", timeout=T)
    assert pg.inner_text(".ask-error") == "Still thinking about the last question."
    assert not pg.query_selector(".thinking-card")
    n = len(pg.polls)
    pg.wait_for_timeout(1300)
    assert len(pg.polls) <= n + 1  # the replaced card's timer is gone (at most one poll was in flight)
    assert pg.problems == [] or all("409" in p for p in pg.problems)


def test_voice_result_with_thinking_shows_the_card(browser, env):
    base, gate, _, app, voice = env
    job = app.state.thinking.start(ASK, "en", [], None)
    voice.answer_extra = {"thinking": {"id": job}, "text": "Let me think about that."}
    pg = page(browser, base)
    pg.wait_for_function("!document.querySelector('#ask .mic-btn')?.dataset.checking", timeout=T)
    pg.click("#ask .mic-btn")
    pg.wait_for_function("document.querySelector('#ask .mic-btn').dataset.state === 'listening'", timeout=T)
    pg.click("#ask .mic-btn")
    pg.wait_for_selector(".thinking-card", timeout=T)
    gate.set()
    wait_done(pg)
    assert pg.inner_text(".brainstorm-badge") == "Brainstorm, not verified"


def test_forgotten_job_is_plain_message(browser, env):
    base, gate, _, _, _ = env
    gate.set()
    pg = page(browser, base)
    pg.route("**/api/v1/ask/thinking/*", lambda r: r.fulfill(status=404, content_type="application/json",
                                                           body=json.dumps({"detail": "There is no such thinking job."})))
    ask(pg)
    pg.wait_for_selector(".thinking-card .ask-error", timeout=T)
    assert "no longer" in pg.inner_text(".thinking-card .ask-error")


def test_reply_not_read_aloud_says_so_as_plain_text(browser, env):
    base, gate, _, _, _ = env
    gate.set()
    pg = page(browser, base)
    body = {"state": "done", "text": "Gurobi is used most.", "spoken": "Gurobi is used most.", "sources": [],
            "label": "Brainstorm, not verified", "error": None, "read_aloud": False}
    pg.route("**/api/v1/ask/thinking/*", lambda r: r.fulfill(status=200, content_type="application/json",
                                                           body=json.dumps(body)))
    ask(pg)
    wait_done(pg)
    assert pg.inner_text(".thinking-card .hint") == "Not read aloud: voice was busy."
    body.update(read_aloud=True)
    ask(pg)
    pg.wait_for_function("!document.querySelector('.thinking-card .hint')"
                         " || document.querySelector('.thinking-card .hint').textContent !== "
                         "'Not read aloud: voice was busy.'", timeout=T)
    wait_done(pg)
    assert "Not read aloud" not in pg.inner_text(".thinking-card")
    assert pg.problems == []


def finish_spoken_job(pg, voice):
    """The server starts reading a finished voice reply on its own: the fake voice is 'speaking' and the poll says so."""
    body = {"state": "done", "text": "Gurobi is used most.", "spoken": "Gurobi is used most.", "sources": [],
            "label": "Brainstorm, not verified", "error": None, "read_aloud": True}

    def answer(route):
        voice.state = "speaking"
        route.fulfill(status=200, content_type="application/json", body=json.dumps(body))
    pg.route("**/api/v1/ask/thinking/*", answer)
    ask(pg)
    wait_done(pg)


MIC = "#ask .mic-btn"


def test_page_follows_server_speech_of_a_finished_reply_escape_interrupts(browser, env):
    base, gate, _, _, voice = env
    pg = page(browser, base)
    pg.wait_for_function(f"!document.querySelector('{MIC}')?.dataset.checking", timeout=T)
    finish_spoken_job(pg, voice)
    pg.wait_for_function(f"document.querySelector('{MIC}').dataset.state === 'speaking'", timeout=T)
    pg.keyboard.press("Escape")
    pg.wait_for_function(f"document.querySelector('{MIC}').dataset.state === 'idle'", timeout=T)
    assert voice.calls[-1] == "interrupt" and voice.state == "idle"
    assert pg.problems == []


def test_mic_button_interrupts_then_starts_after_server_speech(browser, env):
    base, gate, _, _, voice = env
    pg = page(browser, base)
    pg.wait_for_function(f"!document.querySelector('{MIC}')?.dataset.checking", timeout=T)
    finish_spoken_job(pg, voice)
    pg.wait_for_function(f"document.querySelector('{MIC}').dataset.state === 'speaking'", timeout=T)
    pg.click(MIC)
    pg.wait_for_function(f"document.querySelector('{MIC}').dataset.state === 'listening'", timeout=T)
    assert voice.calls[-2:] == ["interrupt", "start"]
    assert not pg.query_selector(".voice-error, [role=alert]") or not pg.inner_text(".voice-error, [role=alert]").strip()
    assert pg.problems == []


def test_mic_button_recovers_from_a_busy_409_by_interrupting_once(browser, env):
    base, gate, _, _, voice = env
    pg = page(browser, base)
    pg.wait_for_function(f"!document.querySelector('{MIC}')?.dataset.checking", timeout=T)
    voice.state = "speaking"  # the page has not looked yet: it thinks the voice is idle
    pg.click(MIC)
    pg.wait_for_function(f"document.querySelector('{MIC}').dataset.state === 'listening'", timeout=T)
    assert voice.calls == ["start", "interrupt", "start"]  # refused once, interrupted once, retried once
    assert pg.problems == [] or all("409" in p for p in pg.problems)


def test_cancelled_and_poll_problems_are_not_announced(browser, env):
    base, gate, _, _, _ = env
    pg = page(browser, base)
    ask(pg)
    pg.click(".thinking-card button")
    pg.wait_for_function("document.querySelector('.thinking-card .answer-text')?.textContent === 'Stopped.'", timeout=T)
    assert (pg.text_content("#thinking-live") if pg.query_selector("#thinking-live") else "") == ""
