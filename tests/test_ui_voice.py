"""Browser tests (Playwright, headless) for the microphone button; the voice service is a fake, no microphone."""
import json
import time

import pytest
from playwright.sync_api import sync_playwright

from tests.ui_server import serve
from thesis_agent.config import Settings
from thesis_agent.voice.service import VoiceBusyError, VoiceDeviceError, VoiceResult, VoiceStatus

T = 10_000
HINT = ("The microphone could not be used. Check System Settings > Privacy & Security > Microphone and allow the "
        "Terminal app.")


def answer_dict(cid, text="a.pdf uses HiGHS.", **extra):
    base = {"conversation_id": cid, "language": "en", "text": text, "spoken": "x", "sources": [], "question": None,
            "options": [], "pending_action": None}
    return {**base, **extra}


class FakeVoice:
    def __init__(self, reason=None):
        self.reason, self.state, self.last_error = reason, "idle", None
        self.calls, self.start_cids = [], []
        self.heard, self.answer_extra = "what solver?", {}
        self.start_error = None
        self.cid = self.force_cid = None

    def status(self):
        return VoiceStatus(available=self.reason is None, reason=self.reason, state=self.state, model_loaded=False,
                           voices={"en": "Stephanie (Enhanced)", "de": "Markus (Enhanced)"}, last_error=self.last_error)

    def start(self, conversation_id):
        self.calls.append("start")
        self.start_cids.append(conversation_id)
        if self.start_error:
            raise self.start_error
        if self.state == "speaking":
            raise VoiceBusyError("Busy answering the last question.")
        self.state, self.cid = "listening", conversation_id or "v-1"
        return self.cid

    def stop(self):
        self.calls.append("stop")
        self.state = "idle"
        cid = self.force_cid or self.cid
        return VoiceResult(cid, self.heard, "en", answer_dict(cid, **self.answer_extra))

    def interrupt(self):
        self.calls.append("interrupt")
        self.state = "idle"


@pytest.fixture
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def env(tmp_path):
    voice = FakeVoice()
    base, server, app = serve(Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c"), voice_service=voice)
    yield base, voice, app
    server.should_exit = True


def page(browser, base):
    pg = browser.new_page()
    pg.problems = []
    pg.on("console", lambda m: pg.problems.append(m.text) if m.type == "error" and "status of" not in m.text else None)
    pg.on("pageerror", lambda e: pg.problems.append(str(e)))
    pg.goto(base + "/#/papers")
    pg.wait_for_function("!document.querySelector('#ask .mic-btn')?.dataset.checking", timeout=T)
    return pg


MAIN = "#ask .mic-btn"
HEAD = "#voice-header .mic-btn"


def state_is(pg, name):
    pg.wait_for_function(f"document.querySelector('{MAIN}').dataset.state === '{name}'", timeout=T)


def test_mic_button_disabled_with_reason_when_unavailable(browser, tmp_path):
    reason = "The speech model file was not found. Download it once by running: python scripts/download_whisper_model.py"
    base, server, _ = serve(Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c"), voice_service=FakeVoice(reason))
    try:
        pg = page(browser, base)
        for sel in (MAIN, HEAD):
            assert pg.is_disabled(sel)
        assert pg.inner_text("#ask .voice-note") == reason
        pg.fill("#ask-input", "hello")  # typing keeps working
        assert pg.is_enabled("#ask-input") and pg.is_enabled("#ask button:text-is('Send')")
        assert pg.problems == []
    finally:
        server.should_exit = True


def test_click_start_then_stop_shows_heard_text_and_answer(browser, env):
    base, voice, _ = env
    pg = page(browser, base)
    assert pg.get_attribute(MAIN, "aria-pressed") == "false"
    pg.click(MAIN)
    state_is(pg, "listening")
    assert "Listening… press again to send" in pg.inner_text("#ask .voice-note")
    pg.click(MAIN)
    pg.wait_for_selector(".answer-card", timeout=T)
    assert pg.inner_text("#ask .heard") == "I heard: what solver?"
    assert pg.inner_text(".answer-card .answer-text") == "a.pdf uses HiGHS."
    assert voice.calls.count("start") == 1 and voice.calls.count("stop") == 1
    state_is(pg, "idle")
    assert pg.problems == []


def test_button_states_and_labels_follow_the_service(browser, env):
    base, voice, _ = env
    pg = page(browser, base)
    seen = {}
    pg.click(MAIN)
    for name in ("listening", "thinking", "speaking", "idle"):
        voice.state = name
        state_is(pg, name)
        seen[name] = (pg.get_attribute(MAIN, "aria-pressed"), pg.get_attribute(MAIN, "aria-label"),
                      pg.get_attribute(HEAD, "aria-label"), pg.get_attribute(MAIN, "aria-disabled"))
    assert seen["listening"][0] == "true"
    for name in ("thinking", "speaking", "idle"):
        assert seen[name][0] == "false"
    labels = [v[1] for v in seen.values()]
    assert len(set(labels)) == 4 and all(labels)
    assert all(v[1] == v[2] for v in seen.values())  # the header button never disagrees with the main one
    assert seen["thinking"][3] == "true"
    assert pg.problems == []


def test_live_region_announces_changes_not_every_poll(browser, env):
    base, voice, _ = env
    pg = page(browser, base)
    pg.evaluate("""() => { window.__log = [];
        new MutationObserver(() => window.__log.push(document.getElementById('voice-live').textContent))
          .observe(document.getElementById('voice-live'), {childList: true, characterData: true, subtree: true}); }""")
    assert pg.get_attribute("#voice-live", "aria-live") == "polite"
    pg.click(MAIN)
    state_is(pg, "listening")
    pg.wait_for_timeout(1500)  # several polls, same state
    log = pg.evaluate("window.__log")
    assert len(log) == 1 and "Listening" in log[0], log


def test_keyboard_space_toggles_and_escape_interrupts(browser, env):
    base, voice, _ = env
    pg = page(browser, base)
    pg.focus(MAIN)
    pg.keyboard.press("Space")
    state_is(pg, "listening")
    pg.keyboard.press("Enter")
    pg.wait_for_selector(".answer-card", timeout=T)
    assert voice.calls.count("stop") == 1
    voice.state = "speaking"
    state_is(pg, "speaking")
    pg.keyboard.press("Escape")
    state_is(pg, "idle")
    assert voice.calls[-1] == "interrupt" and voice.state == "idle"


def test_pressing_while_speaking_interrupts_first_then_listens(browser, env):
    base, voice, _ = env
    pg = page(browser, base)
    pg.click(MAIN)
    state_is(pg, "listening")
    voice.state = "speaking"
    state_is(pg, "speaking")
    voice.calls.clear()
    pg.click(MAIN)
    state_is(pg, "listening")
    assert voice.calls == ["interrupt", "start"]
    assert pg.inner_text("#ask .voice-note") != "Busy answering the last question."


def test_busy_and_not_listening_errors_are_plain(browser, env):
    base, voice, _ = env
    pg = page(browser, base)
    voice.start_error = VoiceBusyError("Busy answering the last question.")
    pg.click(MAIN)
    pg.wait_for_function("document.querySelector('#ask .voice-note').textContent === 'Busy answering the last question.'", timeout=T)
    state_is(pg, "idle")
    voice.start_error = None
    pg.click(MAIN)
    state_is(pg, "listening")
    pg.route("**/api/v1/voice/stop", lambda r: r.fulfill(status=409, content_type="application/json",
                                                         body=json.dumps({"detail": "Not listening."})))
    pg.click(MAIN)
    pg.wait_for_function("document.querySelector('#ask .voice-note').textContent === 'Not listening.'", timeout=T)
    state_is(pg, "idle")
    pg.unroute("**/api/v1/voice/stop")
    pg.route("**/api/v1/voice/start", lambda r: r.fulfill(status=500, body="boom"))
    pg.click(MAIN)
    pg.wait_for_function("document.querySelector('#ask .voice-note').textContent.startsWith('Something went wrong')", timeout=T)
    pg.unroute("**/api/v1/voice/start")
    pg.route("**/api/v1/voice/start", lambda r: r.abort())
    pg.click(MAIN)
    pg.wait_for_function("document.querySelector('#ask .voice-note').textContent.startsWith('Could not reach')", timeout=T)


def test_microphone_error_message_includes_settings_hint(browser, env):
    base, voice, _ = env
    voice.start_error = VoiceDeviceError(HINT)
    pg = page(browser, base)
    pg.click(MAIN)
    pg.wait_for_function("document.querySelector('#ask .voice-note').textContent.includes('System Settings')", timeout=T)
    assert pg.inner_text("#ask .voice-note") == HINT
    state_is(pg, "idle")
    assert pg.is_enabled(MAIN)  # a denial is not permanent: the owner can fix it and press again


def test_last_error_from_status_is_shown(browser, env):
    base, voice, _ = env
    voice.last_error = "The answer could not be spoken."
    pg = page(browser, base)
    assert pg.inner_text("#ask .voice-note") == "The answer could not be spoken."


def test_spoken_style_confirmation_flow_with_buttons_still_works(browser, env):
    base, voice, _ = env
    voice.answer_extra = {"text": "I can cancel it.", "pending_action": {"description": "cancel the job"}}
    pg = page(browser, base)
    pg.click(MAIN)
    state_is(pg, "listening")
    pg.click(MAIN)
    pg.wait_for_selector(".confirm-card", timeout=T)
    seen = []

    def confirm(route):
        seen.append(route.request.post_data_json)
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(answer_dict("v-1", text="Cancelled the job.")))
    pg.route("**/api/v1/ask/confirm", confirm)
    pg.click(".confirm-card button:text-is('Yes')")
    pg.wait_for_function("document.querySelector('.answer-text')?.textContent === 'Cancelled the job.'", timeout=T)
    assert seen == [{"confirm": True, "conversation_id": "v-1"}]


def test_spoken_answer_renders_options_and_model_value_label(browser, env):
    base, voice, _ = env
    src = {"paper_id": 1, "paper": "a.pdf", "field": "solver", "label": "Solver", "backs": "model_value",
           "evidence": [{"quote": "<img src=x onerror=window.__pwned=1>", "page": 3}]}
    voice.answer_extra = {"sources": [src], "question": "Which?", "options": ["a.pdf", "b.pdf"]}
    pg = page(browser, base)
    pg.click(MAIN)
    state_is(pg, "listening")
    pg.click(MAIN)
    pg.wait_for_selector(".answer-card .options button", timeout=T)
    assert pg.inner_text("details summary").startswith("The model's sources")
    assert pg.locator(".answer-card img").count() == 0
    assert pg.evaluate("window.__pwned === undefined")


def test_nothing_heard_says_so_and_asks_nothing(browser, env):
    base, voice, _ = env
    voice.heard = ""
    pg = page(browser, base)
    pg.click(MAIN)
    state_is(pg, "listening")
    pg.click(MAIN)
    pg.wait_for_selector("#ask .heard", timeout=T)
    assert "did not hear" in pg.inner_text("#ask .heard")
    assert pg.locator(".answer-card").count() == 0


def test_voice_and_typed_panel_share_one_conversation(browser, env):
    base, voice, app = env
    from thesis_agent.assistant.types import Answer
    app.state.answer_fn = lambda conn, text, fields, language, last, clarification=None, **_: Answer(
        text="typed answer", spoken="x", language="en")
    pg = page(browser, base)
    pg.fill("#ask-input", "hello")
    with pg.expect_response(lambda r: r.url.endswith("/api/v1/ask")) as info:
        pg.press("#ask-input", "Enter")
    typed_cid = info.value.json()["conversation_id"]
    pg.wait_for_selector(".answer-card", timeout=T)
    pg.click(MAIN)
    state_is(pg, "listening")
    assert voice.start_cids == [typed_cid]  # the spoken turn continues the typed conversation
    pg.click(HEAD)  # the header button stops it: one controller
    pg.wait_for_selector("#ask .heard", timeout=T)
    voice.force_cid, voice.heard = "v-9", "second question"
    pg.click(MAIN)
    state_is(pg, "listening")
    pg.click(MAIN)
    pg.wait_for_function("document.querySelector('#ask .heard')?.textContent === 'I heard: second question'", timeout=T)
    state_is(pg, "idle")
    pg.fill("#ask-input", "again")
    with pg.expect_request(lambda r: r.url.endswith("/api/v1/ask")) as req:
        pg.press("#ask-input", "Enter")
    assert req.value.post_data_json["conversation_id"] == "v-9"  # and a typed turn continues the spoken one
    assert pg.evaluate("window.localStorage.length + window.sessionStorage.length") == 0
    assert pg.evaluate("document.cookie") == ""


def test_pagehide_interrupts_a_listening_microphone(browser, env):
    base, voice, _ = env
    pg = page(browser, base)
    pg.click(MAIN)
    state_is(pg, "listening")
    before = voice.calls.count("interrupt")
    with pg.expect_request(lambda r: r.url.endswith("/api/v1/voice/interrupt"), timeout=T):
        pg.evaluate("window.dispatchEvent(new Event('pagehide'))")
    deadline = time.time() + 10
    while voice.calls.count("interrupt") == before and time.time() < deadline:
        time.sleep(0.05)
    assert voice.calls.count("interrupt") == before + 1
    assert voice.state == "idle"


def test_polling_only_while_active(browser, env):
    base, voice, _ = env
    pg = page(browser, base)
    hits = []
    pg.on("request", lambda r: hits.append(r.url) if r.url.endswith("/voice/status") else None)
    pg.wait_for_timeout(1200)
    assert hits == []  # idle: no polling after the first read
    pg.click(MAIN)
    state_is(pg, "listening")
    pg.wait_for_function("true")
    deadline = time.time() + 10
    while len(hits) < 2 and time.time() < deadline:
        pg.wait_for_timeout(100)
    assert len(hits) >= 2


def test_mic_buttons_have_names_and_header_one_is_compact(browser, env):
    base, _, _ = env
    pg = page(browser, base)
    assert pg.get_attribute(MAIN, "aria-label") and pg.get_attribute(HEAD, "aria-label")
    assert pg.get_attribute(MAIN, "type") == "button"
    assert pg.is_visible(HEAD) and pg.locator("#voice-header .voice-note").count() == 0


def test_slow_status_poll_answered_after_stop_does_not_overwrite_newer_state(browser, env):
    base, voice, _ = env
    pg = page(browser, base)
    held = []
    pg.route("**/api/v1/voice/status", lambda r: held.append(r))
    pg.click(MAIN)
    state_is(pg, "listening")
    deadline = time.time() + 10
    while not held and time.time() < deadline:
        pg.wait_for_timeout(50)
    assert held, "no poll was in flight"
    pg.click(MAIN)  # stop: the answer arrives, the button shows speaking
    state_is(pg, "speaking")
    stale = {"available": True, "reason": None, "state": "listening", "model_loaded": False,
             "voices": {"en": "a", "de": "b"}, "last_error": None}
    held[0].fulfill(status=200, content_type="application/json", body=json.dumps(stale))
    pg.wait_for_timeout(150)  # less than one poll interval: only the stale answer could have changed it
    assert pg.get_attribute(MAIN, "data-state") == "speaking"
    pg.unroute("**/api/v1/voice/status")
    for r in held[1:]:
        r.continue_()
    state_is(pg, "idle")


def test_idle_press_does_not_interrupt_and_shows_already_listening(browser, env):
    base, voice, _ = env
    voice.start_error = VoiceBusyError("Already listening.")
    pg = page(browser, base)
    pg.click(MAIN)
    pg.wait_for_function("document.querySelector('#ask .voice-note').textContent === 'Already listening.'", timeout=T)
    assert "interrupt" not in voice.calls
    state_is(pg, "idle")


def test_live_region_ends_with_the_error(browser, env):
    base, voice, _ = env
    pg = page(browser, base)
    pg.click(MAIN)
    state_is(pg, "listening")
    pg.route("**/api/v1/voice/stop", lambda r: r.fulfill(status=409, content_type="application/json",
                                                         body=json.dumps({"detail": "Not listening."})))
    pg.click(MAIN)
    pg.wait_for_function("document.querySelector('#ask .voice-note').textContent === 'Not listening.'", timeout=T)
    state_is(pg, "idle")
    assert pg.inner_text("#voice-live") == "Not listening."


def test_three_failed_polls_say_contact_was_lost(browser, env):
    base, voice, _ = env
    pg = page(browser, base)
    pg.click(MAIN)
    state_is(pg, "listening")
    pg.route("**/api/v1/voice/status", lambda r: r.abort())
    pg.wait_for_function("document.querySelector('#ask .voice-note').textContent === 'Lost contact with the server.'", timeout=T)
    state_is(pg, "idle")


def test_failed_first_status_read_is_retried_when_the_button_is_pressed(browser, env):
    base, voice, _ = env
    pg = browser.new_page()
    pg.route("**/api/v1/voice/status", lambda r: r.abort())
    pg.goto(base + "/#/papers")
    pg.wait_for_function("document.querySelector('#ask .voice-note')?.textContent.startsWith('Could not reach')", timeout=T)
    assert pg.is_enabled(MAIN)
    pg.unroute("**/api/v1/voice/status")
    pg.click(MAIN)
    state_is(pg, "listening")
    assert voice.calls == ["start"]
