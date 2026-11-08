"""The control-panel home page `#/` (Playwright, headless). Fake voice service, gated fake thinking model, temp
database: no microphone, no model, no network. Screenshots of every ring state in both themes are saved to
tests/artifacts/panel/ for the owner (git-ignored; no pixel assertions)."""
import json
import math
import re
import threading
import time
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import sync_playwright

from tests.test_api_thinking import NAME, ThinkFake, _db
from tests.test_ui_icons import EMOJI
from tests.test_ui_voice import FakeVoice
from tests.ui_server import serve
from thesis_agent.config import Settings
from thesis_agent.providers import registry
from thesis_agent.voice.service import VoiceDeviceError

T = 10_000
ROOT = Path(__file__).parent.parent
STATIC = ROOT / "thesis_agent" / "static"
ARTIFACTS = Path(__file__).parent / "artifacts" / "panel"
SETTINGS = "/api/v1/panel/settings"
ASK = "What is the most used solver in these papers?"
TALK = ".panel-talk"
HEAD = "#voice-header .mic-btn"
LANG = '[data-knob="language"]'
MODE = '[data-knob="mode"]'


def lever(key):
    return f'[data-lever="{key}"]'


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def env(tmp_path):
    """A server with the fake voice service and a thinking model that waits on `gate`."""
    gate = threading.Event()
    registry.register(NAME, lambda settings, model: ThinkFake(model, gate=gate))
    _db(tmp_path / "t.db")
    voice = FakeVoice()
    base, server, app = serve(Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c", thinking_provider=NAME,
                                       thinking_model="think-m"), voice_service=voice)
    yield base, voice, gate, app
    gate.set()
    app.state.thinking.cancel_all()
    app.state.thinking.wait_idle(10)
    server.should_exit = True
    registry.unregister(NAME)


def open_panel(browser, base, hash_="#/", **ctx_kwargs):
    ctx = browser.new_context(viewport={"width": 1200, "height": 1000}, **ctx_kwargs)
    pg = ctx.new_page()
    pg.set_default_timeout(T)
    pg.problems, pg.urls, pg.puts = [], [], []
    pg.on("console", lambda m: pg.problems.append(m.text) if m.type == "error" and "status of" not in m.text else None)
    pg.on("pageerror", lambda e: pg.problems.append(str(e)))

    def seen(r):
        pg.urls.append(r.url)
        if r.method == "PUT" and r.url.endswith(SETTINGS):
            pg.puts.append(r.post_data_json)
    pg.on("request", seen)
    pg.goto(base + "/" + hash_)
    if hash_ == "#/":
        pg.wait_for_selector(".panel-home[data-ready='1']")
        pg.wait_for_function(f"!document.querySelector('{TALK}').dataset.checking")
    return pg


def stored(base):
    return httpx.get(base + SETTINGS).json()


def checked(pg, key):
    return pg.get_attribute(lever(key), "aria-checked")


def wait_puts(pg, n, timeout_s=10.0):
    """Deadline-based: until at least `n` PUTs to the settings were sent."""
    deadline = time.monotonic() + timeout_s
    while len(pg.puts) < n and time.monotonic() < deadline:
        pg.wait_for_timeout(50)
    assert len(pg.puts) >= n, pg.puts


def visible_text(pg, sel):
    """Text a sighted person sees inside `sel` (visually hidden screen-reader text excluded)."""
    return pg.evaluate("""(sel) => { const out = []; const root = document.querySelector(sel);
      const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
      for (let n = w.nextNode(); n; n = w.nextNode()) {
        const e = n.parentElement; if (!n.textContent.trim() || !e.checkVisibility()) continue;
        const r = e.getBoundingClientRect(); if (r.width <= 1 || r.height <= 1) continue;
        out.push(n.textContent.trim()); }
      return out.join(' '); }""", sel)


def ring_state(pg, name):
    pg.wait_for_function(f"document.querySelector('.panel-ring').dataset.state === '{name}'", timeout=T)


# ---- structure ------------------------------------------------------------------------------------

def test_home_route_shows_panel_with_talk_button_knobs_and_levers(browser, env):
    base, *_ = env
    pg = open_panel(browser, base)
    assert pg.is_visible(TALK) and pg.get_attribute(TALK, "aria-label")
    assert pg.locator(".panel-home [role=slider]").count() == 2
    assert pg.locator(".panel-home [role=switch]").count() == 6
    assert pg.locator(".panel-bank").nth(0).locator("[role=switch]").count() == 3
    assert pg.locator(".panel-plate").count() >= 3
    assert pg.locator(".panel-ring").evaluate("e => e.tagName") == "CANVAS"
    assert pg.locator(".panel-states [data-state-symbol]").count() == 4
    assert pg.get_attribute(".panel-live", "aria-live") == "polite"
    # agenda and dashboard: labelled, empty placeholders (no fake data)
    for sel in (".panel-agenda", ".panel-dashboard"):
        assert pg.get_attribute(sel, "aria-label")
        assert pg.inner_text(sel).strip() == ""
    # no visible words: the panel shows symbols only until the owner's own data arrives
    assert visible_text(pg, ".panel-home") == ""
    assert pg.inner_text(".panel-live") == "Ready"  # the screen-reader live region carries the state word
    assert not EMOJI.search(pg.inner_text("body"))
    assert not pg.is_visible(".app-header nav") and not pg.is_visible(".app-header h1")
    # the one Ask panel lives in the display strip; its typed field is hidden until the keyboard symbol is pressed
    assert pg.locator(".panel-strip #ask").count() == 1 and not pg.is_visible("#ask-input")
    # navigation stays reachable (symbols, words in tooltips)
    hrefs = pg.eval_on_selector_all(".panel-nav a", "as => as.map(a => [a.getAttribute('href'), a.getAttribute('aria-label')])")
    assert [h for h, _ in hrefs] == ["#/papers", "#/fields", "#/jobs"] and all(label for _, label in hrefs)
    assert pg.problems == []


def test_papers_route_still_shows_the_old_page_and_the_ask_panel_returns(browser, env):
    base, *_ = env
    pg = open_panel(browser, base)
    pg.click('.panel-nav a[href="#/papers"]')
    pg.wait_for_selector("#selall")
    assert pg.locator(".panel-home").count() == 0
    assert pg.evaluate("document.getElementById('ask').previousElementSibling.tagName") == "HEADER"
    assert pg.is_visible("#ask-input") and pg.is_visible("#ask .mic-btn") and pg.is_visible(".app-header nav")
    assert not pg.evaluate("document.body.classList.contains('on-panel')")
    pg.evaluate("location.hash = '#/'")
    pg.wait_for_selector(".panel-strip #ask", state="attached")
    pg2 = open_panel(browser, base, "#/papers")
    pg2.wait_for_selector("#selall")
    assert pg2.locator(".panel-home").count() == 0
    assert pg.problems == [] and pg2.problems == []


def test_knob_position_symbols_sit_outside_the_ring(browser, env):
    base, *_ = env
    pg = open_panel(browser, base)
    for knob in (LANG, MODE):
        ring = pg.locator(knob + " .panel-knob-ring").bounding_box()
        cx, cy, r = ring["x"] + ring["width"] / 2, ring["y"] + ring["height"] / 2, ring["width"] / 2
        labels = pg.locator(knob + " .panel-knob-pos")
        assert labels.count() == 3
        for i in range(3):
            b = labels.nth(i).bounding_box()
            nx, ny = min(max(cx, b["x"]), b["x"] + b["width"]), min(max(cy, b["y"]), b["y"] + b["height"])
            assert math.hypot(nx - cx, ny - cy) > r, (knob, i, b, ring)  # the whole label box is outside the ring
    symbols = pg.eval_on_selector_all(LANG + " .panel-knob-pos", "ls => ls.map(l => l.dataset.symbol)")
    assert symbols == ["letter-a", "letter-ae", "auto"]
    assert pg.eval_on_selector_all(MODE + " .panel-knob-pos", "ls => ls.map(l => l.dataset.symbol)") == ["rules", "brain", "calendar"]


# ---- settings -------------------------------------------------------------------------------------

def test_switches_load_stored_settings_and_save_changes(browser, env):
    base, *_ = env
    httpx.put(base + SETTINGS, json={"language": "de", "read_aloud": False, "mode": "rules", "show_sources": True})
    pg = open_panel(browser, base)
    assert pg.get_attribute(LANG, "aria-valuetext") == "German"
    assert pg.get_attribute(MODE, "aria-valuetext") == "Rules only"
    assert checked(pg, "read_aloud") == "false" and checked(pg, "read_quotes") == "false"
    assert checked(pg, "show_sources") == "true"
    pg.click(lever("read_quotes"))
    pg.wait_for_function(f"document.querySelector('{lever('read_quotes')}').getAttribute('aria-checked') === 'true'")
    wait_puts(pg, 1)
    pg.wait_for_function("fetch('/api/v1/panel/settings').then(r => r.json()).then(s => s.read_quotes === true)")
    pg.click(LANG + ' .panel-knob-pos[data-value="auto"]')
    wait_puts(pg, 2)
    pg.wait_for_function(f"document.querySelector('{LANG}').getAttribute('aria-valuetext') === 'Automatic language'")
    assert stored(base)["language"] == "auto"
    pg.reload()
    pg.wait_for_selector(".panel-home[data-ready='1']")
    assert checked(pg, "read_quotes") == "true" and pg.get_attribute(LANG, "aria-valuetext") == "Automatic language"
    assert pg.problems == []


def test_only_the_changed_key_is_put(browser, env):
    base, *_ = env
    pg = open_panel(browser, base)
    pg.click(lever("read_quotes"))
    wait_puts(pg, 1)
    pg.focus(MODE)
    pg.keyboard.press("ArrowLeft")
    wait_puts(pg, 2)
    pg.click(lever("show_sources"))
    wait_puts(pg, 3)
    # never the whole object: echoing the effective read_aloud back would pin the environment default
    assert pg.puts == [{"read_quotes": True}, {"mode": "rules"}, {"show_sources": True}]


def test_failed_save_rolls_back_and_says_why_plainly(browser, env):
    base, *_ = env
    pg = open_panel(browser, base)

    def refuse(route):
        if route.request.method == "PUT":
            route.fulfill(status=422, content_type="application/json",
                          body=json.dumps({"detail": "The language must be \"en\", \"de\" or \"auto\"."}))
        else:
            route.continue_()
    pg.route("**" + SETTINGS, refuse)
    pg.click(lever("read_quotes"))
    pg.wait_for_selector(".panel-message:not(:empty)")
    pg.wait_for_function(f"document.querySelector('{lever('read_quotes')}').getAttribute('aria-checked') === 'false'")
    msg = pg.inner_text(".panel-message")
    assert msg.startswith("Not saved:") and "The language must be" in msg
    assert pg.get_attribute(".panel-message", "role") == "alert"
    pg.unroute("**" + SETTINGS)
    pg.route("**" + SETTINGS, lambda r: r.abort() if r.request.method == "PUT" else r.continue_())
    before = pg.get_attribute(LANG, "aria-valuetext")
    pg.focus(LANG)
    pg.keyboard.press("ArrowLeft")
    pg.wait_for_function("document.querySelector('.panel-message').textContent.includes('Could not reach the server')")
    pg.wait_for_function(f"document.querySelector('{LANG}').getAttribute('aria-valuetext') === '{before}'")
    assert stored(base)["read_quotes"] is False and stored(base)["language"] == "auto"
    pg.unroute("**" + SETTINGS)
    pg.click(lever("read_quotes"))  # a later good save clears the message
    pg.wait_for_function("document.querySelector('.panel-message').textContent === ''")


# ---- keyboard --------------------------------------------------------------------------------------

def test_knob_operable_by_arrow_keys_and_announces_value(browser, env):
    base, *_ = env
    pg = open_panel(browser, base)
    knob = pg.locator(LANG)
    assert knob.get_attribute("aria-label") == "Language"
    assert knob.get_attribute("aria-valuetext") == "Automatic language"
    assert (knob.get_attribute("aria-valuemin"), knob.get_attribute("aria-valuemax")) == ("0", "2")
    knob.focus()
    pg.keyboard.press("ArrowLeft")
    assert knob.get_attribute("aria-valuetext") == "German" and knob.get_attribute("aria-valuenow") == "1"
    pg.keyboard.press("ArrowDown")
    assert knob.get_attribute("aria-valuetext") == "English"
    pg.keyboard.press("ArrowLeft")  # at the end: stays
    assert knob.get_attribute("aria-valuetext") == "English"
    pg.keyboard.press("ArrowUp")
    pg.keyboard.press("ArrowRight")
    assert knob.get_attribute("aria-valuetext") == "Automatic language"
    pg.keyboard.press("Home")
    assert knob.get_attribute("aria-valuetext") == "English"
    wait_puts(pg, 1)  # quick turns are sent one at a time per key; the last one wins
    pg.wait_for_function("fetch('/api/v1/panel/settings').then(r => r.json()).then(s => s.language === 'en')")
    # the lit position symbol follows the value
    assert pg.eval_on_selector_all(LANG + " .panel-knob-pos.on", "ls => ls.map(l => l.dataset.value)") == ["en"]
    assert pg.problems == []


def test_lever_toggles_by_space_and_enter_with_aria_checked(browser, env):
    base, *_ = env
    pg = open_panel(browser, base)
    sw = pg.locator(lever("read_quotes"))
    assert sw.get_attribute("aria-label") == "Read quotes aloud"
    sw.focus()
    pg.keyboard.press("Space")
    assert sw.get_attribute("aria-checked") == "true"
    pg.keyboard.press("Enter")
    assert sw.get_attribute("aria-checked") == "false"
    wait_puts(pg, 1)
    pg.wait_for_function("fetch('/api/v1/panel/settings').then(r => r.json()).then(s => s.read_quotes === false)")
    assert all(list(p) == ["read_quotes"] for p in pg.puts)
    assert pg.problems == []


def test_locked_and_coming_soon_controls_cannot_change_and_explain_why(browser, env):
    base, *_ = env
    pg = open_panel(browser, base)
    lock = pg.locator(lever("confirm_actions"))
    assert lock.get_attribute("aria-checked") == "true" and lock.get_attribute("aria-disabled") == "true"
    assert "locked" in lock.get_attribute("aria-label").lower()
    assert pg.evaluate(f"getComputedStyle(document.querySelector('{lever('confirm_actions')} .panel-pill')).borderStyle") == "dashed"
    for key in ("wake_word", "planner"):
        dim = pg.locator(lever(key))
        assert dim.get_attribute("aria-disabled") == "true" and dim.get_attribute("aria-checked") == "false"
        assert "coming soon" in dim.get_attribute("aria-label").lower()
    for key in ("confirm_actions", "wake_word", "planner"):
        pg.click(lever(key), force=True)  # aria-disabled: Playwright would wait for it to become enabled
        pg.focus(lever(key))
        pg.keyboard.press("Space")
        pg.keyboard.press("Enter")
    # the tooltip explains on focus, at once
    pg.focus(lever("planner"))
    pg.keyboard.press("Shift+Tab")
    pg.keyboard.press("Tab")
    pg.wait_for_selector('[role="tooltip"].show', timeout=1000)
    assert "coming soon" in pg.inner_text('[role="tooltip"]').lower()
    assert lock.get_attribute("aria-checked") == "true"
    assert pg.get_attribute(lever("wake_word"), "aria-checked") == "false"
    # the planner position of the mode knob cannot be chosen
    plan = pg.locator(MODE + ' .panel-knob-pos[data-value="plan"]')
    assert plan.get_attribute("aria-disabled") == "true" and "coming soon" in plan.get_attribute("aria-label").lower()
    plan.click(force=True)
    pg.focus(MODE)
    pg.keyboard.press("ArrowRight")
    pg.keyboard.press("End")
    assert pg.get_attribute(MODE, "aria-valuetext") == "Thinking mode"
    pg.wait_for_timeout(300)
    assert pg.puts == []
    assert pg.problems == []


# ---- talk button and ring ---------------------------------------------------------------------------

STATE_SYMBOL = {"ready": "microphone", "listening": "waveform", "thinking": "dots", "speaking": "speaker",
                "confirm": "shield-check", "error": "cross"}


def symbol(pg):
    return pg.get_attribute(TALK, "data-symbol")


def test_talk_button_drives_ring_state_and_symbol_for_each_voice_state(browser, env):
    base, voice, _, _ = env
    pg = open_panel(browser, base)
    ring_state(pg, "ready")
    assert symbol(pg) == "microphone" and pg.inner_text(".panel-live") == "Ready"
    pg.click(TALK)
    for name in ("listening", "thinking", "speaking"):
        voice.state = name
        ring_state(pg, name)
        assert symbol(pg) == STATE_SYMBOL[name]
        assert pg.get_attribute(".panel-states .on", "data-state-symbol") == name
        assert pg.eval_on_selector_all(".panel-states .on", "e => e.length") == 1
        assert pg.inner_text(".panel-live")
    voice.state = "idle"
    ring_state(pg, "ready")
    # an action waiting for a yes: the confirm symbol; answering it returns to ready
    voice.answer_extra = {"text": "Shall I extract paper 3?", "pending_action": {"description": "extract paper 3"}}
    pg.click(TALK)
    ring_state(pg, "listening")
    pg.click(TALK)
    pg.wait_for_selector(".panel-strip .confirm-card")
    ring_state(pg, "confirm")
    assert symbol(pg) == "shield-check"
    pg.route("**/api/v1/ask/confirm", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(
        {"conversation_id": "v-1", "language": "en", "text": "Not started.", "spoken": "x", "sources": [],
         "question": None, "options": [], "pending_action": None})))
    pg.click(".panel-strip .confirm-card button:text-is('No')")
    ring_state(pg, "ready")
    # an error: the cross symbol (shape, not colour), and the reason as the button's words
    voice.start_error = VoiceDeviceError("The microphone could not be used.")
    pg.click(TALK)
    ring_state(pg, "error")
    assert symbol(pg) == "cross"
    pg.wait_for_function("document.querySelector('.panel-message').textContent.includes('could not be used')")
    assert pg.get_attribute(TALK, "aria-describedby") == pg.get_attribute(".panel-message", "id")
    assert pg.get_attribute(TALK, "aria-label") == pg.get_attribute(HEAD, "aria-label")
    assert pg.problems == []


def test_ring_is_static_with_reduced_motion(browser, env):
    base, *_ = env
    still = open_panel(browser, base, reduced_motion="reduce")
    assert still.get_attribute(".panel-ring", "data-animating") == "0"
    a = still.evaluate("document.querySelector('.panel-ring').toDataURL()")
    still.wait_for_timeout(400)
    assert still.evaluate("document.querySelector('.panel-ring').toDataURL()") == a
    moving = open_panel(browser, base, reduced_motion="no-preference")
    assert moving.get_attribute(".panel-ring", "data-animating") == "1"
    a = moving.evaluate("document.querySelector('.panel-ring').toDataURL()")
    moving.wait_for_function("(a) => document.querySelector('.panel-ring').toDataURL() !== a", arg=a, timeout=T)


# ---- display strip ----------------------------------------------------------------------------------

def test_typed_field_reveals_with_keyboard_icon_and_enter_sends(browser, env):
    base, *_ = env
    pg = open_panel(browser, base)
    key = pg.locator(".panel-keyboard")
    assert key.get_attribute("aria-label") and key.get_attribute("aria-expanded") == "false"
    assert not pg.is_visible("#ask-input")
    key.focus()
    pg.keyboard.press("Enter")
    pg.wait_for_selector("#ask-input", state="visible")
    assert key.get_attribute("aria-expanded") == "true"
    assert pg.evaluate("document.activeElement.id") == "ask-input"
    with pg.expect_request(lambda r: r.url.endswith("/api/v1/ask") and r.method == "POST") as req:
        pg.keyboard.type("summarise paper 1")
        pg.keyboard.press("Enter")
    assert req.value.post_data_json["text"] == "summarise paper 1"
    pg.wait_for_selector(".panel-strip .answer-card")
    key.click()
    pg.wait_for_selector("#ask-input", state="hidden")
    assert key.get_attribute("aria-expanded") == "false"
    assert pg.problems == []


def test_answer_and_thinking_cards_render_in_the_display_strip(browser, env):
    base, voice, gate, _ = env
    src = {"paper_id": 1, "paper": "a.pdf", "field": "solver", "label": "Solver", "backs": "value",
           "evidence": [{"quote": "<img src=x onerror=window.__pwned=1>", "page": 3}]}
    voice.answer_extra = {"sources": [src]}
    pg = open_panel(browser, base)
    pg.click(TALK)
    ring_state(pg, "listening")
    pg.click(TALK)
    pg.wait_for_selector(".panel-strip .answer-card details.source")
    assert pg.evaluate("document.querySelector('.panel-strip details.source').open") is False  # show_sources off
    assert pg.locator(".panel-strip img").count() == 0 and pg.evaluate("window.__pwned === undefined")
    pg.click(lever("show_sources"))
    wait_puts(pg, 1)
    voice.state = "idle"
    pg.click(TALK)
    ring_state(pg, "listening")
    pg.click(TALK)
    pg.wait_for_function("document.querySelector('.panel-strip details.source')?.open === true")
    # a typed analytical question: the thinking card in the same strip; the ring thinks while it runs
    pg.click(".panel-keyboard")
    pg.fill("#ask-input", ASK)
    pg.press("#ask-input", "Enter")
    pg.wait_for_selector(".panel-strip .thinking-card")
    ring_state(pg, "thinking")
    gate.set()
    pg.wait_for_selector(".panel-strip .thinking-card .brainstorm-badge")
    ring_state(pg, "ready")
    assert pg.problems == []


# ---- one controller ----------------------------------------------------------------------------------

def test_header_mic_and_panel_button_never_disagree(browser, env):
    base, voice, _, _ = env
    pg = open_panel(browser, base)
    assert pg.is_visible(HEAD)

    def same():
        a = pg.evaluate(f"""() => {{ const t = document.querySelector('{TALK}'), h = document.querySelector('{HEAD}');
          return [[t.dataset.voiceState, t.getAttribute('aria-pressed'), t.getAttribute('aria-label'), t.disabled],
                  [h.dataset.state, h.getAttribute('aria-pressed'), h.getAttribute('aria-label'), h.disabled]]; }}""")
        assert a[0] == a[1], a
    same()
    pg.click(HEAD)  # the header starts it: the panel follows
    pg.wait_for_function(f"document.querySelector('{TALK}').dataset.voiceState === 'listening'")
    same()
    for name in ("thinking", "speaking", "idle"):
        voice.state = name
        pg.wait_for_function(f"document.querySelector('{TALK}').dataset.voiceState === '{name}'")
        same()
    pg.click(TALK)  # the panel starts it: the header follows
    pg.wait_for_function(f"document.querySelector('{HEAD}').dataset.state === 'listening'")
    same()
    assert pg.eval_on_selector(HEAD, "b => !/[\\u{1F000}-\\u{1FAFF}]/u.test(b.textContent)")
    assert pg.problems == []


# ---- Papers page model box -> panel `model` setting ----------------------------------------------------

def test_model_box_puts_only_the_model_and_reads_it_on_load(browser, env):
    base, *_ = env
    pg = open_panel(browser, base, "#/papers")
    pg.wait_for_selector("#model")
    pg.fill("#model", "qwen3:8b")
    pg.press("#model", "Tab")
    wait_puts(pg, 1)
    assert pg.puts == [{"model": "qwen3:8b"}]
    pg.wait_for_function("fetch('/api/v1/panel/settings').then(r => r.json()).then(s => s.model === 'qwen3:8b')")
    fresh = open_panel(browser, base, "#/papers")  # a new browser profile: nothing in localStorage
    fresh.wait_for_function("document.getElementById('model')?.value === 'qwen3:8b'")
    fresh.fill("#model", "")
    fresh.press("#model", "Tab")
    wait_puts(fresh, 1)
    assert fresh.puts == [{"model": None}]
    # the panel itself shows no model words
    home = open_panel(browser, base)
    assert "qwen3" not in home.inner_text("body")
    assert pg.problems == [] and fresh.problems == []


# ---- hygiene ------------------------------------------------------------------------------------------

def test_panel_page_has_no_console_errors_and_only_api_v1_calls(browser, env):
    base, *_ = env
    pg = open_panel(browser, base)
    pg.click(lever("read_quotes"))
    wait_puts(pg, 1)
    pg.click(".panel-keyboard")
    pg.fill("#ask-input", "summarise paper 1")
    pg.press("#ask-input", "Enter")
    pg.wait_for_selector(".panel-strip .answer-card")
    pg.click('[data-testid="legend-button"]')
    pg.locator("dialog[open]").wait_for()
    pg.keyboard.press("Escape")
    pg.wait_for_load_state("networkidle")
    for u in pg.urls:
        path = u.split("//", 1)[1].split("/", 1)[1]
        if path and not path.startswith(("static/", "#")):
            assert path.startswith("api/v1/"), path
    assert any(u.endswith(SETTINGS) for u in pg.urls)
    assert pg.problems == []


def test_theme_button_switches_and_remembers_the_theme(browser, env):
    base, *_ = env
    pg = open_panel(browser, base, color_scheme="dark")
    dark = pg.evaluate("getComputedStyle(document.body).backgroundColor")
    pg.click(".panel-theme")
    pg.wait_for_function("document.documentElement.dataset.theme === 'light'")
    assert pg.evaluate("getComputedStyle(document.body).backgroundColor") != dark
    pg.reload()
    pg.wait_for_selector(".panel-home[data-ready='1']")
    assert pg.evaluate("document.documentElement.dataset.theme") == "light"


NEW_FILES = [STATIC / "js" / "views" / "panel.js", STATIC / "js" / "components" / "panel" / "knob.js",
             STATIC / "js" / "components" / "panel" / "lever.js", STATIC / "js" / "components" / "panel" / "ring.js"]


def test_panel_files_use_text_content_only_and_no_emoji_or_literal_colours():
    for f in NEW_FILES + [STATIC / "js" / "components" / "voice-button.js", STATIC / "css" / "panel.css"]:
        text = f.read_text(encoding="utf-8")
        assert "innerHTML" not in text and "insertAdjacentHTML" not in text and "outerHTML =" not in text, f.name
        assert not EMOJI.search(text), f.name
        assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", text), f.name


def test_artifacts_folder_is_git_ignored():
    assert "tests/artifacts/" in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()


# ---- screenshots for the owner -----------------------------------------------------------------------

def test_light_and_dark_screenshots_saved(browser, env):
    base, voice, _, _ = env
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    saved = []
    for theme in ("dark", "light"):
        pg = open_panel(browser, base, color_scheme=theme, reduced_motion="reduce")
        voice.state, voice.start_error, voice.answer_extra = "idle", None, {}
        voice.calls.clear()
        pg.wait_for_function(f"document.querySelector('{TALK}').dataset.voiceState === 'idle'")

        def shot(name):
            path = ARTIFACTS / f"{theme}-{name}.png"
            pg.screenshot(path=str(path), full_page=True)
            saved.append(path)
        ring_state(pg, "ready")
        shot("ready")
        pg.click(TALK)
        for name in ("listening", "thinking", "speaking"):
            voice.state = name
            ring_state(pg, name)
            shot(name)
        voice.state = "idle"
        ring_state(pg, "ready")
        voice.answer_extra = {"text": "Shall I extract paper 3?", "pending_action": {"description": "extract paper 3"}}
        pg.click(TALK)
        ring_state(pg, "listening")
        pg.click(TALK)
        ring_state(pg, "confirm")
        shot("confirm")
        pg.route("**/api/v1/voice/start", lambda r: r.fulfill(status=503, content_type="application/json",
                                                             body=json.dumps({"detail": "No microphone."})))
        pg.click(TALK)
        ring_state(pg, "error")
        shot("error")
        pg.context.close()
    assert len(saved) == 12 and all(p.stat().st_size > 1000 for p in saved)
