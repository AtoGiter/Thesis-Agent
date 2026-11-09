"""The two dashboards (spec sections 11 and 13) on the home page and on their full pages (Playwright, headless).
Fake voice service, temp database; GET /api/v1/dashboards is answered with fixed fake data (a gauge with a target,
a gauge without a fraction, a gauge whose value is null, plain readouts, a date, a solver name, a missing input,
a hidden widget and a hostile manual label), except the empty-database test which reads the real API."""
import copy
import json
import re
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from tests.test_ui_icons import EMOJI
from tests.test_ui_voice import FakeVoice
from tests.ui_server import serve
from thesis_agent.config import Settings

T = 10_000
STATIC = Path(__file__).parent.parent / "thesis_agent" / "static"
DASH_FILES = [STATIC / "js" / "views" / "dashboard.js"] + [
    STATIC / "js" / "components" / "panel" / f for f in ("gauge.js", "readout.js", "widget.js")]
HOSTILE = '<img src=x onerror="window.__pwned=1">'
API = re.compile(r".*/api/v1/dashboards(/(research|thesis))?$")


def widget(wid, key, display, value, *, n=None, of=None, text=None, missing=None, unit=None, target=None,
           low=None, high=None, en=None, de=None, label=None, visible=True, hint=None, avg4=None):
    return {"id": wid, "key": key, "source": "manual" if key.startswith("manual:") else "builtin", "position": wid,
            "visible": visible, "display": display, "label": label, "title_en": en or key, "title_de": de or key,
            "target": target, "scale_min": low, "scale_max": high, "unit": unit, "config": {}, "manual_value": None,
            "manual_note": None, "updated_at": "2026-11-09T10:00:00",
            "hint": hint or {"en": "", "de": ""},
            "value": {"value": value, "n": n, "of": of, "text": text, "missing": missing, "avg4": avg4}}


PAPERS = {"en": "papers", "de": "Paper"}
DAYS = {"en": "days", "de": "Tage"}


RESEARCH = {"kind": "research", "name": "Research", "today": "2026-11-09", "catalog": [], "widgets": [
    widget(1, "reading_target", "gauge", 25.0, n=10, of=40, unit="%", target=80, low=0, high=100,
           en="Reading target", de="Leseziel", hint={"en": "papers read / target", "de": "gelesene Paper / Ziel"}),
    widget(2, "reading_pace", "gauge", 2, n=2, avg4=1.25, unit="/wk", low=0, high=5,
           en="Reading pace", de="Lesetempo", hint={"en": "papers per week", "de": "Paper pro Woche"}),
    widget(3, "quotes_verified", "gauge", None, unit="%", low=0, high=100, en="Quotes verified", de="Zitate geprüft"),
    widget(4, "papers_total", "digital", 7, unit=PAPERS, en="Papers", de="Papers",
           hint={"en": "in the library", "de": "in der Bibliothek"}),
    widget(5, "last_extraction", "digital", None, text="07.11", en="Last extraction", de="Letzte Extraktion"),
    widget(6, "top_solver", "digital", 3, n=3, of=7, text="Gurobi", unit=PAPERS, en="Most used solver",
           de="Meistgenutzter Solver"),
    widget(7, "answers", "digital", 12, unit={"en": "answers", "de": "Antworten"}, en="Answers", de="Antworten", visible=False),
    widget(8, "manual:1", "digital", 2, n=2, of=6, unit={"en": "chapters", "de": "Kapitel"}, label=HOSTILE, en=HOSTILE, de=HOSTILE),
]}
THESIS = {"kind": "thesis", "name": "Thesis", "today": "2026-11-09", "catalog": [], "widgets": [
    widget(11, "time_used", "gauge", None, missing="no_plan", unit="%", low=0, high=100,
           en="Time used", de="Zeit verbraucht"),
    widget(12, "schedule_performance", "gauge", 104.5, n=30, of=28.7, unit="%", target=100, low=0, high=150,
           en="Schedule performance", de="Termintreue"),
    widget(13, "days_left", "digital", 147, unit=DAYS, en="Days left", de="Tage übrig"),
    widget(14, "deadline", "digital", None, text="05.04.27", en="Deadline", de="Abgabe"),
    widget(15, "tasks_open", "digital", None, missing="no_dates", unit={"en": "tasks", "de": "Aufgaben"}, en="Open tasks",
           de="Offene Aufgaben"),
]}


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def base(tmp_path):
    url, server, _ = serve(Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c"), voice_service=FakeVoice())
    yield url
    server.should_exit = True


CONTEXTS = []


@pytest.fixture(autouse=True)
def _close_contexts():
    yield
    while CONTEXTS:
        try:
            CONTEXTS.pop().close()
        except Exception:
            pass


def fake_api(pg, research=RESEARCH, thesis=THESIS):
    """Answer the dashboard GETs with the fixtures; `pg.dash_gets` counts them."""
    pg.dash_gets = []

    def answer(route):
        url = route.request.url
        pg.dash_gets.append(url)
        if url.endswith("/research"):
            body = research
        elif url.endswith("/thesis"):
            body = thesis
        else:
            body = {"dashboards": [research, thesis]}
        route.fulfill(status=200, content_type="application/json", body=json.dumps(body))
    pg.route(API, answer)


def open_page(browser, base, hash_="#/", fake=True, **ctx_kwargs):
    ctx = browser.new_context(viewport={"width": 1200, "height": 1000}, **ctx_kwargs)
    CONTEXTS.append(ctx)
    pg = ctx.new_page()
    pg.set_default_timeout(T)
    pg.problems, pg.urls = [], []
    pg.on("console", lambda m: pg.problems.append(m.text) if m.type == "error" else None)
    pg.on("pageerror", lambda e: pg.problems.append(str(e)))
    pg.on("request", lambda r: pg.urls.append(r.url))
    if fake:
        fake_api(pg)
    pg.goto(base + "/" + hash_)
    pg.wait_for_selector(".dash-board[data-ready='1']")
    return pg


def W(key):
    return f".dash-widget[data-key='{key}']"


def visible_text(pg, sel, skip=None):
    """Text a sighted person sees inside `sel` (visually hidden text excluded; text inside `skip` excluded)."""
    return pg.evaluate("""([sel, skip]) => { const out = []; const root = document.querySelector(sel);
      const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
      for (let n = w.nextNode(); n; n = w.nextNode()) {
        const e = n.parentElement; if (!n.textContent.trim() || !e.checkVisibility()) continue;
        if (skip && e.closest(skip)) continue;
        const g = document.createRange(); g.selectNodeContents(n);
        const r = g.getBoundingClientRect(), b = e.getBoundingClientRect();
        if (r.width <= 1 || r.height <= 1 || b.width <= 1 || b.height <= 1) continue;
        out.push(n.textContent.trim()); }
      return out.join(' '); }""", [sel, skip])


# ---- the home page ---------------------------------------------------------------------------------------

def test_home_bottom_shows_research_dashboard_by_default_and_switches_to_thesis(browser, base):
    pg = open_page(browser, base)
    home = ".panel-dashboard"
    assert pg.get_attribute(home + " .dash-board", "data-kind") == "research"
    research, thesis = home + " [data-dash='research']", home + " [data-dash='thesis']"
    assert pg.get_attribute(research, "aria-pressed") == "true" and pg.get_attribute(thesis, "aria-pressed") == "false"
    # the switch is two symbols (magnifier, book) with words only as names and tooltips
    assert pg.locator(research + " svg").count() == 1 and pg.locator(thesis + " svg").count() == 1
    assert pg.inner_text(research).strip() == "" and pg.inner_text(thesis).strip() == ""
    assert pg.get_attribute(research, "aria-label") == "Research" and pg.get_attribute(thesis, "aria-label") == "Thesis"
    assert pg.get_attribute(home + " .dash-open", "href") == "#/dashboard/research"
    assert pg.get_attribute(home + " .dash-open", "aria-label")
    assert pg.locator(home + " " + W("reading_target")).count() == 1
    pg.click(thesis)
    assert pg.get_attribute(home + " .dash-board", "data-kind") == "thesis"
    assert pg.get_attribute(thesis, "aria-pressed") == "true" and pg.get_attribute(research, "aria-pressed") == "false"
    assert pg.get_attribute(home + " .dash-open", "href") == "#/dashboard/thesis"
    assert pg.locator(home + " " + W("days_left")).count() == 1 and pg.locator(home + " " + W("reading_target")).count() == 0
    # the choice is kept in memory: leaving the page and coming back keeps Thesis; nothing in localStorage
    pg.evaluate("location.hash = '#/papers'")
    pg.wait_for_selector("#selall")
    pg.evaluate("location.hash = '#/'")
    pg.wait_for_selector(".panel-dashboard .dash-board[data-ready='1']")
    assert pg.get_attribute(home + " .dash-board", "data-kind") == "thesis"
    assert pg.evaluate("localStorage.length") == 0 and pg.evaluate("sessionStorage.length") == 0
    pg.reload()
    pg.wait_for_selector(".panel-dashboard .dash-board[data-ready='1']")
    assert pg.get_attribute(home + " .dash-board", "data-kind") == "research"  # memory only: a reload starts fresh
    assert pg.problems == []


def test_rest_of_the_panel_still_shows_no_words(browser, base):
    pg = open_page(browser, base)
    assert visible_text(pg, ".panel-home", skip=".dash-board, [data-data]") == ""
    assert "Reading target" in visible_text(pg, ".panel-dashboard .dash-board")  # words live inside the widgets
    assert not EMOJI.search(pg.inner_text("body"))
    assert pg.problems == []


def test_full_pages_route_and_menu_entry(browser, base):
    pg = open_page(browser, base)
    nav = pg.eval_on_selector_all(".panel-nav a", "as => as.map(a => [a.getAttribute('href'), a.getAttribute('aria-label')])")
    hrefs = dict(nav)
    assert "#/dashboard/research" in hrefs and "#/dashboard/thesis" in hrefs
    assert hrefs["#/dashboard/research"] == "Research dashboard" and hrefs["#/dashboard/thesis"] == "Thesis dashboard"
    for href in ("#/dashboard/research", "#/dashboard/thesis"):
        link = pg.locator(f".panel-nav a[href='{href}']")
        assert link.locator("svg").count() == 1 and link.inner_text().strip() == ""
    pg.click(".panel-nav a[href='#/dashboard/research']")
    pg.wait_for_selector(".dash-page .dash-board[data-kind='research'][data-ready='1']")
    assert pg.locator(".panel-home").count() == 0
    groups = pg.eval_on_selector_all(".dash-page .dash-group", "gs => gs.map(g => g.dataset.group)")
    assert groups == ["gauges", "readouts"]
    assert pg.locator(".dash-page .dash-group[data-group='gauges'] .dash-widget").count() == 3
    assert pg.locator(".dash-page .dash-group[data-group='readouts'] .dash-widget").count() == 4  # hidden one left out
    assert pg.locator(".dash-page " + W("answers")).count() == 0
    assert "Research" in pg.inner_text(".dash-page h2")
    # the full page has the icon menu too (home among it) and goes to the other dashboard
    pg.click(".dash-page .panel-nav a[href='#/dashboard/thesis']")
    pg.wait_for_selector(".dash-page .dash-board[data-kind='thesis'][data-ready='1']")
    assert pg.locator(".dash-page " + W("schedule_performance")).count() == 1
    assert pg.locator(".dash-page .panel-nav a[href='#/']").count() == 1
    # the home page's open-full-page symbol leads to the dashboard shown there
    pg.click(".dash-page .panel-nav a[href='#/']")
    pg.wait_for_selector(".panel-dashboard .dash-board[data-ready='1']")
    pg.click(".panel-dashboard .dash-open")
    pg.wait_for_selector(".dash-page .dash-board[data-kind='research'][data-ready='1']")
    # a direct visit works as well
    pg2 = open_page(browser, base, "#/dashboard/thesis")
    assert pg2.get_attribute(".dash-page .dash-board", "data-kind") == "thesis"
    assert pg.problems == [] and pg2.problems == []


# ---- gauges ----------------------------------------------------------------------------------------------

def test_gauges_show_value_unit_fraction_target_mark_and_words(browser, base):
    pg = open_page(browser, base, "#/dashboard/research", reduced_motion="reduce")
    g = W("reading_target")
    svg = g + " svg.dash-gauge"
    assert pg.get_attribute(svg, "role") == "img"
    assert pg.locator(svg + " .dash-arc-track").count() == 1 and pg.locator(svg + " .dash-arc-fill").count() == 1
    assert pg.locator(svg + " .dash-needle").count() == 1
    assert pg.text_content(svg + " .dash-num").replace(" ", "") == "25%"
    assert pg.text_content(svg + " .dash-unit") == "%"
    assert pg.text_content(svg + " .dash-frac") == "10 of 40"
    assert pg.locator(svg + " .dash-target").count() == 1  # target 80 is set
    ends = pg.eval_on_selector_all(svg + " .dash-end", "es => es.map(e => e.textContent)")
    assert ends == ["0", "100"]
    assert pg.text_content(g + " .dash-title") == "Reading target"
    # the unit is the accent colour, the number the ink colour (two colours only)
    colours = pg.evaluate("""(sel) => { const s = getComputedStyle(document.documentElement);
      const probe = (v) => { const p = document.createElement('i'); p.style.color = s.getPropertyValue(v); document.body.append(p);
        const c = getComputedStyle(p).color; p.remove(); return c; };
      return { unit: getComputedStyle(document.querySelector(sel + ' .dash-unit')).fill,
               num: getComputedStyle(document.querySelector(sel + ' .dash-num')).fill,
               accent: probe('--panel-accent'), ink: probe('--panel-ink') }; }""", svg)
    assert colours["unit"] == colours["accent"] and colours["num"] == colours["ink"]
    # the needle points at 25 % of the scale: the arc fill covers a quarter
    frac = pg.evaluate("""(sel) => { const f = document.querySelector(sel + ' .dash-arc-fill');
      const len = parseFloat(f.getAttribute('stroke-dasharray')); return 1 - parseFloat(f.getAttribute('stroke-dashoffset')) / len; }""", svg)
    assert abs(frac - 0.25) < 0.01
    # no target: no mark; no fraction: no small print, the text becomes the hint
    pace = W("reading_pace")
    assert pg.locator(pace + " .dash-target").count() == 0
    assert pg.text_content(pace + " .dash-num").replace(" ", "") == "2/wk"
    assert pg.text_content(pace + " .dash-frac") == "avg 1.25"
    assert pg.text_content(pace + " .dash-hint") == "papers per week"
    assert pg.text_content(g + " .dash-hint") == "papers read / target"
    ends = pg.eval_on_selector_all(pace + " .dash-end", "es => es.map(e => e.textContent)")
    assert ends == ["0", "5"]
    assert pg.problems == []


def test_null_value_gauge_renders_an_empty_arc_and_a_dash(browser, base):
    pg = open_page(browser, base, "#/dashboard/research", reduced_motion="reduce")
    svg = W("quotes_verified") + " svg.dash-gauge"
    assert pg.text_content(svg + " .dash-num").startswith("–")
    frac = pg.evaluate("""(sel) => { const f = document.querySelector(sel + ' .dash-arc-fill');
      return [f.getAttribute('stroke-dasharray'), f.getAttribute('stroke-dashoffset')]; }""", svg)
    assert float(frac[0]) == pytest.approx(float(frac[1]))  # nothing filled
    assert "NaN" not in pg.content() and "Infinity" not in pg.content()


# ---- readouts --------------------------------------------------------------------------------------------

def test_readout_shows_white_number_with_unit_beside_it(browser, base):
    for scheme in ("dark", "light"):
        pg = open_page(browser, base, "#/dashboard/research", color_scheme=scheme)
        r = W("papers_total")
        assert pg.text_content(r + " .dash-numeral") == "7"
        assert pg.text_content(r + " .dash-runit") == "papers"
        assert pg.text_content(r + " .dash-title") == "Papers"
        num, unit = pg.locator(r + " .dash-numeral").bounding_box(), pg.locator(r + " .dash-runit").bounding_box()
        title = pg.locator(r + " .dash-title").bounding_box()
        assert unit["x"] >= num["x"] + num["width"] - 1 and abs((unit["y"] + unit["height"]) - (num["y"] + num["height"])) < 12
        assert title["x"] < num["x"]  # title and hint on the left
        style = pg.evaluate("""(sel) => { const n = getComputedStyle(document.querySelector(sel + ' .dash-numeral'));
          const u = getComputedStyle(document.querySelector(sel + ' .dash-runit'));
          return { color: n.color, shadow: n.textShadow, filter: n.filter, nums: n.fontVariantNumeric,
                   size: parseFloat(n.fontSize), usize: parseFloat(u.fontSize) }; }""", r)
        expected = "rgb(243, 242, 238)" if scheme == "dark" else "rgb(11, 12, 14)"  # --panel-ink: white / black
        assert style["color"] == expected, (scheme, style)
        assert style["shadow"] == "none" and style["filter"] == "none"  # no glow
        assert "tabular-nums" in style["nums"] and style["size"] > 2 * style["usize"]
        # the solver name is data beside the count
        assert pg.text_content(W("top_solver") + " .dash-label") == "Gurobi"
        assert pg.text_content(W("top_solver") + " .dash-numeral") == "3"
        assert pg.problems == []


def test_no_leading_zeros(browser, base):
    pg = open_page(browser, base, "#/dashboard/research", reduced_motion="reduce")
    numerals = pg.eval_on_selector_all(".dash-numeral", "es => es.map(e => e.textContent)")
    nums = pg.eval_on_selector_all(".dash-num", "es => es.map(e => e.firstChild.textContent)")
    for n in [x for x in numerals if x[:1].isdigit() and "." not in x] + [x for x in nums if x[:1].isdigit()]:
        assert not re.match(r"0\d", n), n
    assert pg.text_content(W("papers_total") + " .dash-numeral") == "7"
    assert pg.text_content(W("reading_target") + " .dash-num").startswith("25")


def test_dates_have_no_unit(browser, base):
    pg = open_page(browser, base, "#/dashboard/research")
    r = W("last_extraction")
    assert pg.text_content(r + " .dash-numeral") == "07.11"
    assert pg.locator(r + " .dash-runit").count() == 0
    pg.evaluate("location.hash = '#/dashboard/thesis'")
    pg.wait_for_selector(".dash-board[data-kind='thesis'][data-ready='1']")
    assert pg.text_content(W("deadline") + " .dash-numeral") == "05.04.27"
    assert pg.locator(W("deadline") + " .dash-runit").count() == 0
    assert pg.text_content(W("days_left") + " .dash-runit") == "days"


# ---- missing inputs, zero, words for screen readers, language, motion, hostile text -------------------

def test_missing_input_widget_is_dimmed_with_its_reason(browser, base):
    pg = open_page(browser, base, "#/dashboard/thesis")
    for key, why in (("time_used", "Set up the plan"), ("tasks_open", "Set start and end date")):
        w = W(key)
        assert "dim" in pg.get_attribute(w, "class")
        assert pg.text_content(w + " .dash-hint") == why
        style = pg.evaluate("""(sel) => { const w = getComputedStyle(document.querySelector(sel));
          const h = getComputedStyle(document.querySelector(sel + ' .dash-hint'));
          return { opacity: parseFloat(w.opacity), italic: h.fontStyle, color: h.color }; }""", w)
        assert style["opacity"] < 1 and style["italic"] == "italic"
    # dimmed by opacity, never by another colour: the reason has the same grey as any other hint
    assert pg.evaluate("""() => getComputedStyle(document.querySelector("[data-key='time_used'] .dash-hint")).color ===
      getComputedStyle(document.querySelector("[data-key='days_left'] .dash-hint")).color""")
    assert pg.text_content(W("tasks_open") + " .dash-numeral") == "–"
    assert pg.locator(W("schedule_performance")).get_attribute("class").split().count("dim") == 0


def test_aria_labels_spell_out_the_numbers(browser, base):
    pg = open_page(browser, base, "#/dashboard/research", reduced_motion="reduce")
    assert pg.get_attribute(W("reading_target") + " svg.dash-gauge", "aria-label") == \
        "Reading target: 25 percent, 10 of 40, target 80 percent"
    assert pg.get_attribute(W("reading_pace") + " svg.dash-gauge", "aria-label") == "Reading pace: 2 per week, average 1.25"
    assert pg.get_attribute(W("quotes_verified") + " svg.dash-gauge", "aria-label") == "Quotes verified: no value yet"
    assert pg.get_attribute(W("papers_total"), "aria-label") == "Papers: 7 papers"
    assert pg.get_attribute(W("last_extraction"), "aria-label") == "Last extraction: 07.11"
    assert pg.get_attribute(W("top_solver"), "aria-label") == "Most used solver: Gurobi, 3 papers"
    assert pg.get_attribute(W("papers_total"), "role") == "img"
    pg.evaluate("location.hash = '#/dashboard/thesis'")
    pg.wait_for_selector(".dash-board[data-kind='thesis'][data-ready='1']")
    assert pg.get_attribute(W("time_used") + " svg.dash-gauge", "aria-label") == "Time used: Set up the plan"
    assert pg.get_attribute(W("schedule_performance") + " svg.dash-gauge", "aria-label") == \
        "Schedule performance: 104.5 percent, 30 of 28.7, target 100 percent"


def test_zero_and_empty_database_do_not_break(browser, base):
    pg = open_page(browser, base, "#/dashboard/research", fake=False, reduced_motion="reduce")
    assert pg.locator(".dash-widget").count() >= 5
    pg.evaluate("location.hash = '#/dashboard/thesis'")
    pg.wait_for_selector(".dash-board[data-kind='thesis'][data-ready='1']")
    pg.evaluate("location.hash = '#/'")
    pg.wait_for_selector(".panel-dashboard .dash-board[data-ready='1']")
    text = pg.inner_text("body")
    assert "NaN" not in text and "Infinity" not in text and "undefined" not in text and "null" not in text
    assert "NaN" not in pg.content() and "Infinity" not in pg.content()
    # zero and zero-of-zero fixtures render an honest 0
    zero = copy.deepcopy(RESEARCH)
    zero["widgets"] = [widget(1, "reading_target", "gauge", 0, n=0, of=0, unit="%", low=0, high=100, en="Reading target"),
                       widget(2, "odd", "gauge", 5, unit="%", low=10, high=10, en="Odd scale"),
                       widget(4, "papers_total", "digital", 0, unit="papers", en="Papers")]
    pg2 = open_page(browser, base, "#/dashboard/research", fake=False, reduced_motion="reduce")
    fake_api(pg2, research=zero)
    pg2.reload()
    pg2.wait_for_selector(".dash-board[data-ready='1']")
    assert pg2.text_content(W("reading_target") + " .dash-num").startswith("0")
    assert pg2.text_content(W("reading_target") + " .dash-frac") == "0 of 0"
    assert pg2.text_content(W("papers_total") + " .dash-numeral") == "0"
    assert "NaN" not in pg2.content() and "Infinity" not in pg2.content()
    assert pg.problems == [] and pg2.problems == []


def test_german_titles_follow_the_page_language(browser, base):
    pg = open_page(browser, base, "#/dashboard/research", reduced_motion="reduce")
    assert pg.text_content(W("reading_target") + " .dash-title") == "Reading target"
    pg.evaluate("document.documentElement.lang = 'de'")
    pg.wait_for_function("document.querySelector(\"[data-key='reading_target'] .dash-title\").textContent === 'Leseziel'")
    assert pg.text_content(W("top_solver") + " .dash-title") == "Meistgenutzter Solver"
    assert pg.get_attribute(W("reading_target") + " svg.dash-gauge", "aria-label") == \
        "Leseziel: 25 Prozent, 10 von 40, Ziel 80 Prozent"
    assert pg.text_content(W("reading_target") + " .dash-frac") == "10 von 40"
    assert pg.text_content(".dash-group[data-group='gauges'] h3") != "Gauges"
    assert pg.text_content(W("reading_target") + " .dash-hint") == "gelesene Paper / Ziel"
    assert pg.text_content(W("reading_pace") + " .dash-frac") == "Ø 1,25"
    assert pg.text_content(W("papers_total") + " .dash-runit") == "Paper"
    pg.evaluate("location.hash = '#/dashboard/thesis'")
    pg.wait_for_selector(".dash-board[data-kind='thesis'][data-ready='1']")
    assert pg.text_content(W("days_left") + " .dash-title") == "Tage übrig"
    assert pg.text_content(W("time_used") + " .dash-hint") == "Plan einrichten"
    assert pg.text_content(W("days_left") + " .dash-runit") == "Tage"


def test_reduced_motion_skips_the_animation(browser, base):
    pg = open_page(browser, base, "#/dashboard/research", reduced_motion="reduce")
    # the final number is there at once (no count-up) and nothing is animating
    assert pg.text_content(W("reading_target") + " .dash-num").startswith("25")
    assert pg.locator("[data-animating]").count() == 0
    # with motion allowed the gauges count up and then rest on the true value
    pg2 = open_page(browser, base, "#/dashboard/research", reduced_motion="no-preference")
    pg2.wait_for_function("!document.querySelector('[data-animating]')")
    assert pg2.text_content(W("reading_target") + " .dash-num").startswith("25")
    started = pg2.evaluate("""async () => { const m = await import('/static/js/components/panel/gauge.js');
      const w = { key: 'x', display: 'gauge', title_en: 'X', title_de: 'X', unit: '%', scale_min: 0, scale_max: 100, target: null,
                  hint: { en: '', de: '' }, value: { value: 50, n: null, of: null, text: null, missing: null, avg4: null } };
      const g = m.gauge(w, { from: 0 }); document.body.append(g.root);
      const first = g.root.querySelector('.dash-num').firstChild.textContent; const anim = g.root.querySelector('[data-animating]') !== null;
      g.root.remove(); g.stop(); return [first, anim]; }""")
    assert started[1] is True and started[0] != "50"


def test_hostile_manual_label_is_escaped(browser, base):
    pg = open_page(browser, base, "#/dashboard/research")
    m = W("manual:1")
    assert pg.text_content(m + " .dash-title") == HOSTILE
    assert pg.locator(".dash-board img").count() == 0
    assert pg.evaluate("window.__pwned") is None
    assert pg.get_attribute(m, "aria-label").startswith(HOSTILE)


def test_refresh_on_window_focus_and_after_a_job_finishes(browser, base):
    pg = open_page(browser, base)
    n = len(pg.dash_gets)
    assert n >= 1
    pg.evaluate("window.dispatchEvent(new Event('focus'))")
    pg.wait_for_timeout(300)
    assert len(pg.dash_gets) == n + 1
    pg.evaluate("import('/static/js/store.js').then(m => m.set({ jobsFinished: 1 }))")
    pg.wait_for_timeout(300)
    assert len(pg.dash_gets) == n + 2
    # a fresh answer re-renders the widgets
    changed = copy.deepcopy(RESEARCH)
    changed["widgets"][3]["value"]["value"] = 9
    pg.unroute(API)
    fake_api(pg, research=changed)
    pg.evaluate("window.dispatchEvent(new Event('focus'))")
    pg.wait_for_function("document.querySelector(\"[data-key='papers_total'] .dash-numeral\").textContent === '9'")
    # leaving the page stops listening
    pg.evaluate("location.hash = '#/papers'")
    pg.wait_for_selector("#selall")
    before = len(pg.dash_gets)
    pg.evaluate("window.dispatchEvent(new Event('focus'))")
    pg.wait_for_timeout(300)
    assert len(pg.dash_gets) == before
    assert pg.problems == []


def test_a_failed_load_says_why_in_plain_words(browser, base):
    ctx = browser.new_context(viewport={"width": 1200, "height": 1000})
    CONTEXTS.append(ctx)
    pg = ctx.new_page()
    pg.set_default_timeout(T)
    pg.route(API, lambda r: r.fulfill(status=500, body="boom"))
    pg.goto(base + "/#/dashboard/research")
    pg.wait_for_selector(".dash-board[data-ready='1']")
    assert pg.locator(".dash-board [role=alert]").count() == 1
    assert "Could not load the dashboard" in pg.inner_text(".dash-board [role=alert]")


def test_only_api_v1_calls_and_no_console_errors(browser, base):
    pg = open_page(browser, base)
    pg.click(".panel-dashboard [data-dash='thesis']")
    pg.click(".panel-dashboard .dash-open")
    pg.wait_for_selector(".dash-page .dash-board[data-kind='thesis'][data-ready='1']")
    own = [u for u in pg.urls if u.startswith(base)]
    paths = [u[len(base):] for u in own]
    assert all(p == "/" or p.startswith("/static/") or p.startswith("/api/v1/") for p in paths), paths
    assert not [u for u in pg.urls if not u.startswith(base) and not u.startswith("data:")]
    assert any(p.startswith("/api/v1/dashboards") for p in paths)
    assert pg.problems == []


# ---- static checks -----------------------------------------------------------------------------------------

def test_dashboard_files_use_no_inner_html_no_emoji_no_literal_colours():
    for f in DASH_FILES:
        text = f.read_text(encoding="utf-8")
        assert "innerHTML" not in text and "insertAdjacentHTML" not in text and "outerHTML" not in text, f.name
        assert not EMOJI.search(text), f.name
        assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", text), f.name
        assert "localStorage" not in text and "sessionStorage" not in text, f.name
    gauge = (STATIC / "js" / "components" / "panel" / "gauge.js").read_text(encoding="utf-8")
    assert "createElementNS" in gauge and "prefers-reduced-motion" in gauge


def test_dashboard_css_uses_only_panel_tokens_and_two_colours():
    css = re.sub(r"/\*.*?\*/", "", (STATIC / "css" / "panel.css").read_text(encoding="utf-8"), flags=re.S)
    rules = re.findall(r"([^{}]*\.dash-[^{}]*)\{([^}]*)\}", css)
    assert len(rules) >= 10
    for sel, body in rules:
        for v in re.findall(r"var\((--[\w-]+)", body):
            assert v.startswith("--panel-") or v in ("--border-width", "--focus-width", "--focus-offset", "--radius-pill") \
                or v.startswith("--space-") or v.startswith("--fs-") or v == "--line-height-tight", (sel, v)
        assert not re.search(r"--(ok|warn|lock|rec)-", body), sel
    readout = " ".join(b for s, b in rules if ".dash-numeral" in s)
    assert "var(--panel-ink)" in readout and "accent" not in readout and "glow" not in readout


# ---- review fixes: long data, odd targets, huge numbers, unknown codes, failed refresh ---------------------

LONG_SOLVER = "a Python interface for the SCIP Optimization Suite"
LONG_LABEL = "Supervisor meetings held with the chair and the second reader"[:60]


def long_fixture():
    d = copy.deepcopy(RESEARCH)
    for w in d["widgets"]:
        if w["key"] == "top_solver":
            w["value"]["text"] = LONG_SOLVER
        if w["key"] == "manual:1":
            w["label"] = w["title_en"] = w["title_de"] = LONG_LABEL
    d["widgets"].append(widget(9, "manual:2", "gauge", 3, n=3, of=8, unit="", label=LONG_LABEL, en=LONG_LABEL, de=LONG_LABEL))
    return d


def test_long_names_stay_inside_their_cards_at_every_width(browser, base):
    assert len(LONG_LABEL) == 60
    for width in (1200, 900, 390):
        for hash_ in ("#/", "#/dashboard/research"):
            ctx = browser.new_context(viewport={"width": width, "height": 900})
            CONTEXTS.append(ctx)
            pg = ctx.new_page()
            pg.set_default_timeout(T)
            fake_api(pg, research=long_fixture())
            pg.goto(base + "/" + hash_)
            pg.wait_for_selector(".dash-board[data-ready='1']")
            bad = pg.evaluate("""() => { const out = []; const inside = (a, b) => a.left >= b.left - 1 && a.right <= b.right + 1;
              const cab = document.querySelector('.panel-cab').getBoundingClientRect();
              for (const w of document.querySelectorAll('.dash-widget')) {
                const r = w.getBoundingClientRect();
                if (!inside(r, w.parentElement.getBoundingClientRect())) out.push('parent ' + w.dataset.key);
                if (!inside(r, cab)) out.push('cab ' + w.dataset.key);
                for (const c of w.querySelectorAll('*')) {
                  if (c.closest('svg') && c.tagName !== 'svg') continue;
                  if (!inside(c.getBoundingClientRect(), r)) out.push('child ' + w.dataset.key + ' ' + c.getAttribute('class'));
                }
              }
              if (document.documentElement.scrollWidth > document.documentElement.clientWidth) out.push('page scroll');
              return out; }""")
            assert bad == [], (width, hash_, bad)
            label = pg.locator(W("top_solver") + " .dash-label")
            box, title = label.bounding_box(), pg.locator(W("top_solver") + " .dash-title").bounding_box()
            lh = pg.evaluate("(s) => parseFloat(getComputedStyle(document.querySelector(s)).lineHeight) || 18",
                             W("top_solver") + " .dash-label")
            assert box["height"] <= 2 * lh + 4, (width, box)  # clamped to two lines
            assert title["width"] > 60, (width, title)  # the title does not collapse to one word per line
            num = pg.locator(W("top_solver") + " .dash-numeral").bounding_box()
            assert num["height"] < 50  # the numeral stays on one line
            assert pg.get_attribute(W("top_solver") + " .dash-label", "data-tip-en") == LONG_SOLVER
            assert LONG_SOLVER in pg.get_attribute(W("top_solver"), "aria-label")
            ctx.close()


def test_target_outside_the_scale_draws_no_mark(browser, base):
    d = copy.deepcopy(RESEARCH)
    d["widgets"] = [widget(1, "a", "gauge", 50, unit="%", target=120, low=0, high=100, en="Above"),
                    widget(2, "b", "gauge", 50, unit="%", target=-5, low=0, high=100, en="Below"),
                    widget(3, "c", "gauge", 50, unit="%", target=100, low=0, high=100, en="At the end")]
    ctx = browser.new_context()
    CONTEXTS.append(ctx)
    pg = ctx.new_page()
    fake_api(pg, research=d)
    pg.goto(base + "/#/dashboard/research")
    pg.wait_for_selector(".dash-board[data-ready='1']")
    assert pg.locator(W("a") + " .dash-target").count() == 0 and pg.locator(W("b") + " .dash-target").count() == 0
    assert pg.locator(W("c") + " .dash-target").count() == 1
    assert pg.get_attribute(W("a") + " svg", "aria-label").endswith("target 120 percent")


def test_huge_numbers_and_long_fractions_fit_inside_the_gauge(browser, base):
    d = copy.deepcopy(RESEARCH)
    d["widgets"] = [widget(1, "big", "gauge", 1e15, n=123456789012, of=987654321098, unit="/wk", low=0, high=100, en="Big"),
                    widget(2, "small", "gauge", 7, n=1, of=2, unit="%", low=0, high=100, en="Small")]
    ctx = browser.new_context(reduced_motion="reduce")
    CONTEXTS.append(ctx)
    pg = ctx.new_page()
    fake_api(pg, research=d)
    pg.goto(base + "/#/dashboard/research")
    pg.wait_for_selector(".dash-board[data-ready='1']")
    for key in ("big", "small"):
        boxes = pg.evaluate("""(sel) => ['.dash-num', '.dash-frac'].map(c => { const b = document.querySelector(sel + ' ' + c).getBBox();
          return [b.x, b.x + b.width]; })""", W(key))
        for x0, x1 in boxes:
            assert x0 >= 8 and x1 <= 112, (key, boxes)
    sizes = pg.evaluate("""() => ['big', 'small'].map(k => parseFloat(getComputedStyle(
      document.querySelector("[data-key='" + k + "'] .dash-num")).fontSize))""")
    assert sizes[0] < sizes[1]


def test_unknown_missing_code_shows_a_plain_word_not_the_code(browser, base):
    d = copy.deepcopy(RESEARCH)
    d["widgets"] = [widget(1, "x", "digital", None, missing="no_such_code", en="Odd")]
    ctx = browser.new_context()
    CONTEXTS.append(ctx)
    pg = ctx.new_page()
    fake_api(pg, research=d)
    pg.goto(base + "/#/dashboard/research")
    pg.wait_for_selector(".dash-board[data-ready='1']")
    assert pg.text_content(W("x") + " .dash-hint") == "Input missing"
    assert "no_such_code" not in pg.inner_text("body")
    pg.evaluate("document.documentElement.lang = 'de'")
    pg.wait_for_function("document.querySelector(\"[data-key='x'] .dash-hint\").textContent === 'Eingabe fehlt'")


def test_failed_refresh_keeps_the_numbers_and_says_so_then_retries_on_focus(browser, base):
    pg = open_page(browser, base, "#/dashboard/research")
    pg.unroute(API)
    pg.route(API, lambda r: r.fulfill(status=500, body="boom"))
    pg.evaluate("window.dispatchEvent(new Event('focus'))")
    pg.wait_for_selector(".dash-board .dash-note")
    assert pg.inner_text(".dash-board .dash-note").strip() == "Could not refresh"
    assert pg.text_content(W("papers_total") + " .dash-numeral") == "7"
    pg.unroute(API)
    fake_api(pg)
    pg.evaluate("window.dispatchEvent(new Event('focus'))")
    pg.wait_for_selector(".dash-board .dash-note", state="detached")
    assert pg.text_content(W("papers_total") + " .dash-numeral") == "7"
