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


CONTEXTS = []


@pytest.fixture(autouse=True)
def _close_contexts():
    """Every browser context opened by open_panel is closed after its test."""
    yield
    while CONTEXTS:
        try:
            CONTEXTS.pop().close()
        except Exception:
            pass


def open_panel(browser, base, hash_="#/", before=None, storage=None, **ctx_kwargs):
    """`before(page)` runs before the first navigation (routes); `storage` seeds localStorage."""
    ctx = browser.new_context(viewport={"width": 1200, "height": 1000}, **ctx_kwargs)
    CONTEXTS.append(ctx)
    if storage:
        ctx.add_init_script("(s => { for (const [k, v] of Object.entries(s)) localStorage.setItem(k, v); })(%s)"
                            % json.dumps(storage))
    pg = ctx.new_page()
    pg.set_default_timeout(T)
    pg.problems, pg.urls, pg.puts = [], [], []
    # a request the test makes fail on purpose logs "Failed to load resource": expected, not a page problem
    pg.on("console", lambda m: pg.problems.append(m.text)
          if m.type == "error" and "Failed to load resource" not in m.text else None)
    pg.on("pageerror", lambda e: pg.problems.append(str(e)))

    def seen(r):
        pg.urls.append(r.url)
        if r.method == "PUT" and r.url.endswith(SETTINGS):
            pg.puts.append(r.post_data_json)
    pg.on("request", seen)
    if before:
        before(pg)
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
        const g = document.createRange(); g.selectNodeContents(n);
        const r = g.getBoundingClientRect(), b = e.getBoundingClientRect();  // sr-only box or zero-size text
        if (r.width <= 1 || r.height <= 1 || b.width <= 1 || b.height <= 1) continue;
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
    # agenda (task PL2: open tasks as symbol rows, titles as data) and the dashboard area are labelled
    for sel in (".panel-agenda", ".panel-dashboard"):
        assert pg.get_attribute(sel, "aria-label")
    # no visible words: the panel shows symbols only (the dashboard widgets are the one exception, spec section 11;
    # the agenda's task codes and titles are the owner's data, [data-data])
    pg.wait_for_selector(".panel-dashboard .dash-board[data-ready='1']")
    assert pg.evaluate("""() => { const c = document.querySelector('.panel-home').cloneNode(true);
      c.querySelectorAll('.dash-board, [data-data]').forEach(b => b.remove()); document.body.append(c); c.id = 'probe-home';
      return true; }""")
    assert visible_text(pg, "#probe-home") == ""
    pg.evaluate("document.getElementById('probe-home').remove()")
    assert pg.inner_text(".panel-live") == ""  # nothing announced on mount (never "Ready")
    assert not EMOJI.search(pg.inner_text("body"))
    assert not pg.is_visible(".app-header nav") and not pg.is_visible(".app-header h1")
    # the one Ask panel lives in the display strip; its typed field is hidden until the keyboard symbol is pressed
    assert pg.locator(".panel-strip #ask").count() == 1 and not pg.is_visible("#ask-input")
    # navigation stays reachable (symbols, words in tooltips)
    hrefs = pg.eval_on_selector_all(".panel-nav a", "as => as.map(a => [a.getAttribute('href'), a.getAttribute('aria-label')])")
    assert [h for h, _ in hrefs] == ["#/papers", "#/fields", "#/jobs", "#/tasks", "#/timeline", "#/dashboard/research", "#/dashboard/thesis"]
    assert all(label for _, label in hrefs)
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
    assert pg.locator(".panel-message svg").count() == 1  # the reason comes with a cross symbol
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
    assert pg.problems == []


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
    assert symbol(pg) == "microphone" and pg.inner_text(".panel-live") == ""  # not announced on mount
    pg.click(TALK)
    for name in ("listening", "thinking", "speaking"):
        voice.state = name
        ring_state(pg, name)
        assert symbol(pg) == STATE_SYMBOL[name]
        assert pg.get_attribute(".panel-states .on", "data-state-symbol") == name
        assert pg.eval_on_selector_all(".panel-states .on", "e => e.length") == 1
        assert pg.inner_text(".panel-live") == ""  # the voice controller announces its own states
    voice.state = "idle"
    ring_state(pg, "ready")
    # an action waiting for a yes: the confirm symbol; answering it returns to ready
    voice.answer_extra = {"text": "Shall I extract paper 3?", "pending_action": {"description": "extract paper 3"}}
    pg.click(TALK)
    ring_state(pg, "listening")
    pg.click(TALK)
    pg.wait_for_selector(".panel-strip .confirm-card")
    ring_state(pg, "confirm")
    assert symbol(pg) == "shield-check" and pg.inner_text(".panel-live") == "Waiting for your yes or no"
    pg.route("**/api/v1/ask/confirm", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(
        {"conversation_id": "v-1", "language": "en", "text": "Not started.", "spoken": "x", "sources": [],
         "question": None, "options": [], "pending_action": None})))
    pg.click(".panel-strip .confirm-card button[aria-label='No']")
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
             STATIC / "js" / "components" / "panel" / "lever.js", STATIC / "js" / "components" / "panel" / "ring.js",
             STATIC / "js" / "components" / "panel" / "sym.js"]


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


# ---- symbols instead of words in the hosted cards and the job bar ---------------------------------------

JOB = {"id": 7, "type": "extract", "status": "running", "error": None,
       "progress": {"paper": 2, "papers": 3, "chunks": 4, "chunk": 1, "current": "b_battery.pdf", "results": []}}
SRC = [{"paper_id": 1, "paper": "a.pdf", "field": "solver", "label": "Solver", "backs": "value",
        "evidence": [{"quote": "we use HiGHS", "page": 3}]},
       {"paper_id": 2, "paper": "b.pdf", "field": "solver", "label": "Solver", "backs": "model_value",
        "evidence": [{"quote": "Gurobi solves it", "page": 7}]}]
CONFIRM = {"text": "Shall I extract paper 3?", "pending_action": {"description": "extract paper 3"},
           "sources": SRC, "question": "Which one?", "options": ["a.pdf", "b.pdf"]}
DATA_ONLY = r"/^[\d\s\/.,:%+\-–—]*$/"


def running_job(pg):
    pg.route(re.compile(r".*/api/v1/jobs\?limit=1$"), lambda r: r.fulfill(
        status=200, content_type="application/json", body=json.dumps([JOB])))
    pg.route(re.compile(r".*/api/v1/jobs/7$"), lambda r: r.fulfill(
        status=200, content_type="application/json", body=json.dumps(JOB)))


def words_on(pg):
    """Visible text that is neither owner data ([data-data]), an error reason ([role=alert]), the dashboard widgets
    (words allowed there, spec section 11) nor numbers."""
    return pg.evaluate("""(re) => { const bad = []; const ok = new RegExp(re.slice(1, -1));
      const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      for (let n = w.nextNode(); n; n = w.nextNode()) {
        const t = n.textContent.trim(), e = n.parentElement;
        if (!t || !e.checkVisibility()) continue;
        const g = document.createRange(); g.selectNodeContents(n);
        const r = g.getBoundingClientRect(), b = e.getBoundingClientRect();  // sr-only box or zero-size text
        if (r.width <= 1 || r.height <= 1 || b.width <= 1 || b.height <= 1) continue;
        if (e.closest('[data-data], [role=alert], .dash-board') || ok.test(t)) continue;
        bad.push(t); }
      return bad; }""", DATA_ONLY)


def spoken_answer(pg, voice, extra):
    voice.state, voice.answer_extra = "idle", extra
    pg.click(TALK)
    ring_state(pg, "listening")
    pg.click(TALK)


def test_no_visible_words_on_the_panel_with_an_answer_card_a_confirm_card_a_thinking_card_and_a_running_job(browser, env):
    base, voice, gate, _ = env
    pg = open_panel(browser, base, before=running_job)
    pg.wait_for_selector("#job-bar .job-progress")
    spoken_answer(pg, voice, CONFIRM)
    pg.wait_for_selector(".panel-strip .confirm-card")
    pg.evaluate("document.querySelectorAll('.panel-strip details').forEach(d => d.open = true)")
    assert words_on(pg) == []
    # the data is there and visible
    text = pg.inner_text("body")
    for d in ("what solver?", "Shall I extract paper 3?", "extract paper 3", "a.pdf — Solver", "we use HiGHS", "b_battery.pdf", "2/3"):
        assert d in text, d
    pg.click(".panel-keyboard")
    pg.fill("#ask-input", ASK)
    pg.press("#ask-input", "Enter")
    pg.wait_for_selector(".panel-strip .thinking-card[aria-busy='true']")
    assert words_on(pg) == []
    gate.set()
    pg.wait_for_selector(".panel-strip .thinking-card .brainstorm-badge")
    pg.evaluate("document.querySelectorAll('.panel-strip details').forEach(d => d.open = true)")
    assert words_on(pg) == []
    # an error reason is the one allowed sentence: with a cross symbol and role=alert
    pg.route("**/api/v1/ask", lambda r: r.fulfill(status=500, body="boom"))
    pg.fill("#ask-input", "anything")
    pg.press("#ask-input", "Enter")
    pg.wait_for_selector(".panel-strip .ask-error")
    assert pg.get_attribute(".panel-strip .ask-error", "role") == "alert"
    assert pg.locator(".panel-strip .ask-error [data-symbol='cross']").is_visible()
    assert words_on(pg) == []
    assert pg.problems == []


def test_the_old_papers_page_keeps_its_words(browser, env):
    base, voice, _, _ = env
    pg = open_panel(browser, base, "#/papers", before=running_job)
    pg.wait_for_selector("#job-bar .job-text")
    pg.wait_for_function("!document.querySelector('#ask .mic-btn').dataset.checking")
    voice.answer_extra = CONFIRM
    pg.click("#ask .mic-btn")
    pg.wait_for_function("document.querySelector('#ask .mic-btn').dataset.state === 'listening'")
    pg.click("#ask .mic-btn")
    pg.wait_for_selector("#ask .confirm-card")
    pg.evaluate("document.querySelectorAll('#ask details').forEach(d => d.open = true)")
    text = pg.inner_text("body")
    for w in ("I heard: what solver?", "Sources: a.pdf — Solver", "The model's sources: b.pdf — Solver", "Page 3",
              "You edited this value.", "Yes", "No", "Paper 2 of 3, chunk 1 of 4 — b_battery.pdf", "Cancel"):
        assert w in text, w
    assert pg.locator(".sym-only:visible").count() == 0
    assert pg.problems == []


def tip_word(pg, sel):
    pg.locator(sel).scroll_into_view_if_needed()
    pg.mouse.move(2, 2)
    pg.hover(sel)
    pg.wait_for_selector('[role="tooltip"].show', timeout=2500)
    word = pg.inner_text('[role="tooltip"]')
    pg.mouse.move(2, 2)
    return word


def test_answer_and_confirm_cards_show_symbols_with_words_in_tooltips(browser, env):
    base, voice, _, _ = env
    pg = open_panel(browser, base)
    spoken_answer(pg, voice, CONFIRM)
    pg.wait_for_selector(".panel-strip .confirm-card")
    pg.evaluate("document.querySelectorAll('.panel-strip details').forEach(d => d.open = true)")
    yes, no = ".panel-strip .confirm-card button.primary", ".panel-strip .confirm-card button:not(.primary)"
    assert pg.locator(yes + " [data-symbol='check']").is_visible() and pg.locator(no + " [data-symbol='cross']").is_visible()
    assert (pg.get_attribute(yes, "aria-label"), pg.get_attribute(no, "aria-label")) == ("Yes", "No")
    assert tip_word(pg, yes) == "Yes"
    strip = pg.locator(".panel-strip")
    assert strip.locator("summary [data-symbol='source']").first.is_visible()
    assert strip.locator("summary [data-symbol='edit']").first.get_attribute("aria-label") == "The model's sources"
    note = strip.locator(".source-note [data-symbol='info']")
    assert note.is_visible() and note.get_attribute("tabindex") == "0" and "You edited this value" in note.get_attribute("aria-label")
    page = strip.locator(".page").first
    assert page.locator("[data-symbol='page']").is_visible() and visible_text(pg, ".panel-strip .page") == "3"
    heard = strip.locator(".heard")
    assert heard.locator("[data-symbol='ear']").get_attribute("aria-label") == "I heard" and visible_text(pg, ".panel-strip .heard") == "what solver?"
    assert tip_word(pg, ".panel-strip .heard [data-symbol='ear']") == "I heard"
    voice.heard = ""
    spoken_answer(pg, voice, {})
    pg.wait_for_selector(".panel-strip .heard [data-symbol='ear-off']")
    assert visible_text(pg, ".panel-strip .heard") == ""
    assert "did not hear" in pg.get_attribute(".panel-strip .heard [data-symbol='ear-off']", "aria-label")
    assert pg.problems == []


def test_thinking_card_shows_symbols_with_words_in_tooltips(browser, env):
    base, _, gate, app = env
    pg = open_panel(browser, base)
    pg.click(".panel-keyboard")
    pg.fill("#ask-input", ASK)
    pg.press("#ask-input", "Enter")
    card = ".panel-strip .thinking-card"
    pg.wait_for_selector(card + " [data-symbol='dots']")
    assert visible_text(pg, card + " .answer-text") == ""  # "Thinking…" only for screen readers
    assert pg.text_content(card + " .answer-text").strip() == "Thinking…"
    assert pg.inner_text(".panel-live") == "Thinking now"  # a typed question's thinking: the panel announces it
    cancel = card + " button"
    assert pg.locator(cancel + " [data-symbol='stop']").is_visible() and pg.get_attribute(cancel, "aria-label") == "Cancel"
    pg.click(cancel)
    pg.wait_for_selector(card + " .answer-text [data-symbol='stop']")
    assert pg.get_attribute(card + " .answer-text [data-symbol='stop']", "aria-label") == "Stopped"
    assert visible_text(pg, card + " .answer-text") == ""
    gate.set()  # the cancelled job ends; the next question runs straight through
    app.state.thinking.wait_idle(5)
    pg.fill("#ask-input", ASK)
    pg.press("#ask-input", "Enter")
    badge = card + " .brainstorm-badge [data-symbol='brain']"
    pg.wait_for_selector(badge)
    assert pg.get_attribute(badge, "aria-label") == "Brainstorm, not verified" and pg.get_attribute(badge, "tabindex") == "0"
    assert visible_text(pg, card + " .brainstorm-badge") == ""
    assert pg.locator(card + " details summary [data-symbol='source']").get_attribute("aria-label") == "Material the brainstorm used"
    assert visible_text(pg, card + " details summary") == ""
    assert tip_word(pg, badge) == "Brainstorm, not verified"
    assert pg.problems == []


def test_job_bar_shows_symbols_and_numbers_on_the_panel(browser, env):
    base, *_ = env
    state = {"job": JOB}

    def routes(pg):
        pg.route(re.compile(r".*/api/v1/jobs\?limit=1$"), lambda r: r.fulfill(
            status=200, content_type="application/json", body=json.dumps([JOB])))
        pg.route(re.compile(r".*/api/v1/jobs/7$"), lambda r: r.fulfill(
            status=200, content_type="application/json", body=json.dumps(state["job"])))
    pg = open_panel(browser, base, before=routes)
    bar = "#job-bar"
    pg.wait_for_selector(bar + " .job-progress")
    assert pg.locator(bar + " [data-symbol='layers']").is_visible()
    assert visible_text(pg, bar).split() == ["2/3", "1/4", "b_battery.pdf"]
    assert pg.text_content(bar + " .job-text") == "Paper 2 of 3, chunk 1 of 4 — b_battery.pdf"  # for screen readers
    assert pg.locator(bar + " button [data-symbol='stop']").is_visible() and pg.get_attribute(bar + " button", "aria-label") == "Cancel"
    state["job"] = {**JOB, "status": "done", "progress": {**JOB["progress"], "results": [
        {"status": "done"}, {"status": "done"}, {"status": "failed"}, {"status": "skipped_scanned"}]}}
    pg.wait_for_selector(bar + " [data-symbol='check']", timeout=T)
    assert visible_text(pg, bar).split() == ["2", "1", "1"]
    assert pg.locator(bar + " [data-symbol='skip']").is_visible()
    assert pg.text_content(bar + " .job-text").startswith("Done: 2 extracted, 1 failed, 1 skipped")
    assert words_on(pg) == []
    assert pg.problems == []


def test_a_failed_job_shows_a_cross_and_its_reason(browser, env):
    base, *_ = env
    failed = {**JOB, "status": "failed", "error": "The model is not downloaded."}

    def routes(pg):
        pg.route(re.compile(r".*/api/v1/jobs\?limit=1$"), lambda r: r.fulfill(
            status=200, content_type="application/json", body=json.dumps([JOB])))
        pg.route(re.compile(r".*/api/v1/jobs/7$"), lambda r: r.fulfill(
            status=200, content_type="application/json", body=json.dumps(failed)))
    pg = open_panel(browser, base, before=routes)
    err = "#job-bar [role=alert]"
    pg.wait_for_selector(err)
    assert visible_text(pg, err) == "The model is not downloaded."  # "Failed: " is a label: only on old pages
    assert pg.text_content(err) == "Failed: The model is not downloaded."
    assert pg.locator(err + " [data-symbol='cross']").is_visible()
    assert words_on(pg) == []


def test_typed_ask_errors_are_announced_once(browser, env):
    base, *_ = env
    pg = open_panel(browser, base)
    pg.route("**/api/v1/ask", lambda r: r.fulfill(status=500, body="boom"))
    pg.click(".panel-keyboard")
    pg.fill("#ask-input", "hello")
    pg.press("#ask-input", "Enter")
    pg.wait_for_selector(".ask-error")
    assert pg.evaluate("""() => { const e = document.querySelector('.ask-error');
      return e.getAttribute('role') === 'alert' && e.parentElement.closest('[aria-live], [role=alert]') === null; }""")
    assert pg.locator(".ask-error").count() == 1


# ---- model: one model for typed and spoken turns ---------------------------------------------------------

def test_a_model_remembered_in_this_browser_is_stored_once_when_the_server_has_none(browser, env):
    base, *_ = env
    pg = open_panel(browser, base, "#/papers", storage={"thesis-agent.model": "local:1b"})
    wait_puts(pg, 1)
    assert pg.puts == [{"model": "local:1b"}]
    pg.wait_for_function("fetch('/api/v1/panel/settings').then(r => r.json()).then(s => s.model === 'local:1b')")
    again = open_panel(browser, base, "#/papers", storage={"thesis-agent.model": "other:1b"})
    again.wait_for_function("document.getElementById('model')?.value === 'local:1b'")  # the stored one wins
    again.wait_for_timeout(300)
    assert again.puts == []


def test_typed_questions_send_a_model_only_when_the_box_changed_in_this_session(browser, env):
    base, *_ = env
    httpx.put(base + SETTINGS, json={"model": "srv:1b"})
    pg = open_panel(browser, base, storage={"thesis-agent.model": "stale:1b"})
    pg.click(".panel-keyboard")
    with pg.expect_request(lambda r: r.url.endswith("/api/v1/ask") and r.method == "POST") as req:
        pg.fill("#ask-input", "summarise paper 1")
        pg.press("#ask-input", "Enter")
    assert req.value.post_data_json["model"] is None  # the server uses the stored model, as for a spoken turn
    pg.evaluate("location.hash = '#/papers'")
    pg.wait_for_selector("#model")
    pg.fill("#model", "chosen:1b")
    pg.press("#model", "Tab")
    with pg.expect_request(lambda r: r.url.endswith("/api/v1/ask") and r.method == "POST") as req:
        pg.fill("#ask-input", "summarise paper 1")
        pg.press("#ask-input", "Enter")
    assert req.value.post_data_json["model"] == "chosen:1b"


def test_show_sources_applies_when_the_session_starts_on_the_papers_page(browser, env):
    base, voice, _, _ = env
    httpx.put(base + SETTINGS, json={"show_sources": True})
    pg = open_panel(browser, base, "#/papers")
    pg.wait_for_function("!document.querySelector('#ask .mic-btn').dataset.checking")
    voice.answer_extra = {"sources": SRC[:1]}
    pg.click("#ask .mic-btn")
    pg.wait_for_function("document.querySelector('#ask .mic-btn').dataset.state === 'listening'")
    pg.click("#ask .mic-btn")
    pg.wait_for_selector("#ask details.source")
    assert pg.evaluate("document.querySelector('#ask details.source').open") is True
