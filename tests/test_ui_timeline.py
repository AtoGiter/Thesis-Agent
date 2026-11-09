"""The timeline page #/timeline (spec section 15; task PL3), Playwright headless.

Most tests answer GET /api/v1/plan from a route fixture built from config/plan_seed.json (the owner's real plan:
21 weeks from Monday 05.10.2026, six phases, 27 work packages, seven milestones, Christmas weeks 12-13). A few
run against the REAL API (a temporary database seeded from the same file). "Today" is the browser clock, fixed
with Playwright's clock API. The date helpers in components/panel/plan-calc.js are checked against the Python
helpers of the plan store (store/plan.py), so the page and the server count weeks the same way."""
import copy
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import sync_playwright

from tests.test_ui_dashboards import HOSTILE, visible_text
from tests.test_ui_icons import EMOJI
from tests.test_ui_voice import FakeVoice
from tests.ui_server import serve
from thesis_agent.config import Settings
from thesis_agent.store.plan import iso_week, parse_date, week_monday, week_of

T = 10_000
ROOT = Path(__file__).parent.parent
STATIC = ROOT / "thesis_agent" / "static"
PANEL = STATIC / "js" / "components" / "panel"
NEW_FILES = [STATIC / "js" / "views" / "timeline.js", PANEL / "gantt.js", PANEL / "gantt-tip.js",
             PANEL / "plan-tables.js", PANEL / "plan-calc.js"]
SEED = json.loads((ROOT / "config" / "plan_seed.json").read_text(encoding="utf-8"))
CLOCK = datetime(2026, 11, 9, 12, 0)  # Monday of W6
PAGE = ".tl-page[data-ready='1']"
PLAN_RE = re.compile(r".*/api/v1/plan$")
CALC = "/static/js/components/panel/plan-calc.js"
PROGRESS = {"A1": 100, "A2": 100, "A3": 100, "B1": 80, "B2": 50, "B3": 70, "B5": 40, "C1": 20}
PATTERNS = ["solid", "hatch", "dots", "cross", "double", "wide"]
DASH = "–"
LOAD_NOISE = "Failed to load resource"


def api_plan(seed=SEED, progress=None, done=("M1",), free=True):
    """The seed in the shape of GET /api/v1/plan (PlanOut), with some progress and one reached milestone."""
    progress = PROGRESS if progress is None else progress
    st = {"start": seed["start"], "weeks": seed["weeks"], "non_working_weeks": list(seed["non_working_weeks"]),
          "stand": seed.get("stand"), "title_de": seed["title"]["de"], "title_en": seed["title"]["en"],
          "subtitle_de": seed["subtitle"]["de"], "subtitle_en": seed["subtitle"]["en"]}
    phases = [{"code": p["code"], "name_de": p["name"]["de"], "name_en": p["name"]["en"], "position": i + 1}
              for i, p in enumerate(seed["phases"])]
    tasks = []
    for i, t in enumerate(seed["tasks"]):
        p = progress.get(t["code"], 0)
        tasks.append({"code": t["code"], "kind": "plan", "phase": t["phase"], "name_de": t["name"]["de"],
                      "name_en": t["name"]["en"], "result_de": t["result"]["de"], "result_en": t["result"]["en"],
                      "start": t["start"], "end": t["end"], "progress": p,
                      "status": "done" if p >= 100 else "doing" if p else "todo", "notes": "", "paper_id": None,
                      "position": i + 1, "updated_at": "2026-11-09T10:00:00"})
    if free:
        tasks.append({"code": "T1", "kind": "note", "phase": None, "name_de": "Notiz frei", "name_en": "Free note",
                      "result_de": "", "result_en": "", "start": None, "end": None, "progress": 0, "status": "todo",
                      "notes": "", "paper_id": None, "position": 99, "updated_at": "2026-11-09T10:00:00"})
    ms = [{"code": m["code"], "date": m["date"], "name_de": m["name"]["de"], "name_en": m["name"]["en"],
           "result_de": m["result"]["de"], "result_en": m["result"]["en"], "done": m["code"] in done}
          for m in seed["milestones"]]
    return {"settings": st, "phases": phases, "tasks": tasks, "milestones": ms, "undo_count": 0}


def small_plan():
    """Another plan: 9 weeks from Monday 01.03.2027, week 4 off, SEVEN phases (the 7th cycles the patterns)."""
    phases = [{"code": c, "name_de": "Phase " + c, "name_en": "Stage " + c, "position": i + 1}
              for i, c in enumerate("PQRSTUV")]
    days = [("2027-03-01", "2027-03-05"), ("2027-03-01", "2027-03-19"), ("2027-03-08", "2027-03-12"),
            ("2027-03-29", "2027-04-09"), ("2027-04-05", "2027-04-16"), ("2027-04-12", "2027-04-23"),
            ("2027-04-26", "2027-04-30")]
    tasks = []
    for i, (c, (s, e)) in enumerate(zip("PQRSTUV", days)):
        tasks.append({"code": c + "1", "kind": "plan", "phase": c, "name_de": "Paket " + c, "name_en": "Package " + c,
                      "result_de": "Ergebnis " + c, "result_en": "Result " + c, "start": s, "end": e,
                      "progress": 10 * i, "status": "doing" if i else "todo", "notes": "", "paper_id": None,
                      "position": i + 1, "updated_at": "2027-03-01T10:00:00"})
    ms = [{"code": "X1", "date": "2027-03-12", "name_de": "Erster", "name_en": "First", "result_de": "R1",
           "result_en": "R1", "done": False},
          {"code": "X2", "date": "2027-04-30", "name_de": "Ende", "name_en": "End", "result_de": "R2",
           "result_en": "R2", "done": True}]
    st = {"start": "2027-03-01", "weeks": 9, "non_working_weeks": [4], "stand": None, "title_de": "Kleiner Plan",
          "title_en": "Small plan", "subtitle_de": "Probe", "subtitle_en": "Trial"}
    return {"settings": st, "phases": phases, "tasks": tasks, "milestones": ms, "undo_count": 0}


# ---- fixtures ------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture(scope="module")
def base(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("timeline")
    url, server, _ = serve(Settings(db_path=tmp / "t.db", cache_dir=tmp / "c", plan_today=date(2026, 11, 9)),
                           voice_service=FakeVoice())
    yield url
    server.should_exit = True


@pytest.fixture
def real(tmp_path):
    url, server, _ = serve(Settings(db_path=tmp_path / "r.db", cache_dir=tmp_path / "c", plan_today=date(2026, 11, 9)),
                           voice_service=FakeVoice())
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


def open_page(browser, base, plan=None, clock=CLOCK, width=1400, height=1000, lang=None, theme=None, scheme="dark"):
    """The timeline page; `plan`: the fixture GET /api/v1/plan answers with (None: the real API)."""
    ctx = browser.new_context(viewport={"width": width, "height": height}, reduced_motion="reduce",
                              color_scheme=scheme)
    CONTEXTS.append(ctx)
    pg = ctx.new_page()
    pg.set_default_timeout(T)
    if clock:
        pg.clock.set_fixed_time(clock)
    pg.problems, pg.urls, pg.plan_gets = [], [], []
    pg.on("console", lambda m: pg.problems.append(m.text) if m.type == "error" else None)
    pg.on("pageerror", lambda e: pg.problems.append(str(e)))
    pg.on("request", lambda r: pg.urls.append(r.url))
    box = {"plan": plan}
    pg.box = box

    def answer(route):
        pg.plan_gets.append(route.request.url)
        if box["plan"] is None:
            route.fallback()
        else:
            route.fulfill(status=200, content_type="application/json", body=json.dumps(box["plan"]))
    pg.route(PLAN_RE, answer)
    if lang:
        pg.add_init_script(f"document.documentElement.lang = '{lang}'")
    pg.goto(base + "/#/timeline")
    if theme:
        pg.evaluate(f"document.documentElement.dataset.theme = '{theme}'")
    pg.wait_for_selector(PAGE)
    return pg


def real_problems(pg):
    return [p for p in pg.problems if LOAD_NOISE not in p]


def switch(pg, lang):
    pg.click(f".tl-lang-btn[data-lang='{lang}']")
    pg.wait_for_selector(f".tl-cab[lang='{lang}']")


def texts(pg, sel):
    return pg.eval_on_selector_all(sel, "es => es.map(e => e.textContent.trim())")


def box_of(pg, sel):
    return pg.locator(sel).first.bounding_box()


def week_boxes(pg):
    return pg.eval_on_selector_all(".tl-row-week .tl-week", """es => es.map(e => {
      const r = e.getBoundingClientRect(); return [Number(e.dataset.week), r.left, r.right]; })""")


def ddmm(d):
    return d.strftime("%d.%m.")


def weeks_of(plan, s, e):
    start = parse_date(plan["settings"]["start"])
    return week_of(start, parse_date(s)), week_of(start, parse_date(e))


def wrange(a, b):
    return f"W{a}" if a == b else f"W{a}{DASH}{b}"


def plan_tasks(plan):
    order = {p["code"]: i for i, p in enumerate(plan["phases"])}
    out = [t for t in plan["tasks"] if t["kind"] == "plan"]
    return sorted(out, key=lambda t: (order[t["phase"]], t["position"]))


# ---- the shared date helpers (plan-calc.js) agree with the Python plan store -------------------------------------

def test_plan_calc_helpers_match_the_python_plan_store(browser, base):
    pg = open_page(browser, base, api_plan())
    start = date(2026, 10, 5)
    days = [start + timedelta(days=n) for n in range(0, 200, 3)] + [date(2027, 1, 1), date(2026, 12, 28), date(2027, 1, 4)]
    got = pg.evaluate("""async ([calc, start, days]) => { const m = await import(calc);
      return days.map(d => [m.weekOf(start, d), m.isoWeek(d), m.ddmm(d), m.ddmmyyyy(d)]); }""",
                      [CALC, start.isoformat(), [d.isoformat() for d in days]])
    for d, (w, kw, short, long_) in zip(days, got):
        assert w == week_of(start, d), d
        assert kw == iso_week(d), d
        assert short == d.strftime("%d.%m.") and long_ == d.strftime("%d.%m.%Y")
    mondays = pg.evaluate("async ([calc]) => { const m = await import(calc); return [1, 2, 12, 21].map(k => m.weekMonday('2026-10-05', k)); }", [CALC])
    assert mondays == [week_monday(start, k).isoformat() for k in (1, 2, 12, 21)]
    ranges = pg.evaluate("""async ([calc]) => { const m = await import(calc);
      return [m.weekRange(1, 2), m.weekRange(19, 19), m.weekRange(3, 5, 'X')]; }""", [CALC])
    assert ranges == [f"W1{DASH}2", "W19", f"X3{DASH}5"]
    # today as a share of the plan span; null outside it (before the start, after the last Sunday)
    fr = pg.evaluate("""async ([calc]) => { const m = await import(calc);
      return ['2026-10-04', '2026-10-05', '2026-11-09', '2027-02-28', '2027-03-01'].map(d => m.todayShare('2026-10-05', 21, d)); }""", [CALC])
    assert fr[0] is None and fr[1] == 0 and abs(fr[2] - 35 / 147) < 1e-9 and abs(fr[3] - 146 / 147) < 1e-9 and fr[4] is None
    # the month row: weeks grouped by the month of their Monday
    months = pg.evaluate("async ([calc]) => { const m = await import(calc); return m.monthSpans('2026-10-05', 21); }", [CALC])
    assert [(x["year"], x["month"], x["from"], x["to"]) for x in months] == [
        (2026, 10, 1, 4), (2026, 11, 5, 9), (2026, 12, 10, 13), (2027, 1, 14, 17), (2027, 2, 18, 21)]
    pats = pg.evaluate("async ([calc]) => { const m = await import(calc); return [0, 1, 2, 3, 4, 5, 6, 7].map(m.patternOf); }", [CALC])
    assert pats == PATTERNS + PATTERNS[:2]
    assert real_problems(pg) == []


# ---- the Gantt ---------------------------------------------------------------------------------------------------

def test_gantt_has_21_week_columns_month_labels_and_week_headers(browser, base):
    plan = api_plan()
    pg = open_page(browser, base, plan)
    weeks = pg.locator(".tl-row-week .tl-week")
    assert weeks.count() == 21
    start = date(2026, 10, 5)
    for k in (1, 2, 12, 21):
        cell = f".tl-row-week .tl-week[data-week='{k}']"
        mon = week_monday(start, k)
        assert pg.inner_text(cell + " .tl-wn").strip() == f"W{k}"
        assert pg.inner_text(cell + " .tl-wd").strip() == mon.strftime("%d.%m")  # "05.10", no trailing dot
        assert pg.inner_text(cell + " .tl-kw").strip() == f"CW{iso_week(mon)}"
    assert texts(pg, ".tl-row-month .tl-month") == ["Oct 2026", "Nov 2026", "Dec 2026", "Jan 2027", "Feb 2027"]
    spans = pg.eval_on_selector_all(".tl-row-month .tl-month", "es => es.map(e => [Number(e.dataset.from), Number(e.dataset.to)])")
    assert spans == [[1, 4], [5, 9], [10, 13], [14, 17], [18, 21]]
    # the columns are equal and in order; the month label sits over its weeks
    boxes = week_boxes(pg)
    widths = [r - left for _, left, r in boxes]
    assert max(widths) - min(widths) < 1.5 and all(boxes[i][1] < boxes[i + 1][1] for i in range(20))
    nov = box_of(pg, ".tl-month[data-from='5']")
    assert abs(nov["x"] - boxes[4][1]) < 2 and abs(nov["x"] + nov["width"] - boxes[8][2]) < 2
    # the non-working band covers weeks 12 and 13 exactly
    bands = pg.eval_on_selector_all(".tl-band", "es => es.map(e => { const r = e.getBoundingClientRect(); return [Number(e.dataset.week), r.left, r.right, r.height]; })")
    assert [b[0] for b in bands] == [12, 13]
    for wk, left, right, height in bands:
        assert abs(left - boxes[wk - 1][1]) < 1.5 and abs(right - boxes[wk - 1][2]) < 1.5 and height > 400
    # header: eyebrow with subtitle and stand date, the plan title
    assert pg.text_content(".tl-eyebrow").strip() == SEED["subtitle"]["en"] + " · As of 07.10.2026"
    assert pg.inner_text(".tl-title").strip() == SEED["title"]["en"]
    assert pg.locator(".tl-legend .tl-key").count() >= 5
    assert real_problems(pg) == []


def test_bars_span_the_task_weeks_and_show_progress_fill(browser, base):
    plan = api_plan()
    pg = open_page(browser, base, plan)
    expected = plan_tasks(plan)
    assert pg.eval_on_selector_all(".tl-bar", "bs => bs.map(b => b.dataset.code)") == [t["code"] for t in expected]
    assert pg.locator(".tl-bar[data-code='T1']").count() == 0  # free tasks are not on the plan's chart
    boxes = {w: (left, right) for w, left, right in week_boxes(pg)}
    for t in expected:
        a, b = weeks_of(plan, t["start"], t["end"])
        bar = pg.locator(f".tl-bar[data-code='{t['code']}']")
        assert (int(bar.get_attribute("data-from")), int(bar.get_attribute("data-to"))) == (a, b)
        r = bar.bounding_box()
        assert boxes[a][0] - 0.5 <= r["x"] <= boxes[a][0] + 5, t["code"]
        assert boxes[b][1] - 5 <= r["x"] + r["width"] <= boxes[b][1] + 0.5, t["code"]
        fill = pg.locator(f".tl-bar[data-code='{t['code']}'] .tl-fill").bounding_box()
        assert abs(fill["width"] - r["width"] * t["progress"] / 100) < 1.5, t["code"]
    # the fill is the accent; the phase rows carry the letter plate and a thin phase bar over all its tasks
    acc = pg.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--panel-accent').trim()")
    fill_bg = pg.eval_on_selector(".tl-bar[data-code='A1'] .tl-fill", "e => getComputedStyle(e).backgroundColor")
    assert fill_bg == _rgb(acc)
    assert texts(pg, ".tl-row-phase .tl-plate") == ["A", "B", "C", "D", "E", "F"]
    f_bar = pg.locator(".tl-row-phase[data-phase='F'] .tl-pbar")
    assert (int(f_bar.get_attribute("data-from")), int(f_bar.get_attribute("data-to"))) == (9, 21)
    assert real_problems(pg) == []


def _rgb(hexv):
    h = hexv.lstrip("#")
    return "rgb(%d, %d, %d)" % tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


COLOURS_JS = """(root) => { const out = new Set();
  for (const e of [root, ...root.querySelectorAll('*')]) {
    const s = getComputedStyle(e);
    for (const p of ['color', 'background-color', 'border-top-color', 'border-left-color', 'background-image',
                     'outline-color', 'box-shadow', 'fill', 'stroke']) {
      for (const m of String(s.getPropertyValue(p)).matchAll(/rgba?\\(([^)]*)\\)/g)) out.add(m[1]);
    }
  }
  return [...out]; }"""


def _only_two_families(colours, accent):
    acc = tuple(int(accent.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    bad = []
    for c in colours:
        parts = [float(x) for x in re.split(r"[ ,/]+", c.strip()) if x]
        rgb, alpha = parts[:3], parts[3] if len(parts) > 3 else 1
        if alpha == 0:
            continue
        if max(rgb) - min(rgb) <= 12:
            continue  # graphite / white / grey
        if all(abs(x - y) <= 2 for x, y in zip(rgb, acc)):
            continue  # the one accent
        bad.append(c)
    return bad


def test_phase_patterns_differ_and_no_extra_colours(browser, base):
    for theme in ("dark", "light"):
        pg = open_page(browser, base, api_plan(), theme=theme, scheme=theme)
        pats = pg.eval_on_selector_all(".tl-row-phase", """rs => rs.map(r => {
          const code = r.dataset.phase; const bar = document.querySelector(`.tl-bar[data-phase='${code}']`);
          return [code, bar.dataset.pattern, getComputedStyle(bar.querySelector('.tl-pat')).backgroundImage]; })""")
        assert [p[1] for p in pats] == PATTERNS
        images = [p[2] for p in pats]
        assert len(set(images)) == 6, images  # six different fills: solid, hatch, dots, cross-hatch, double, wide
        assert images[0] == "none" and all("gradient" in i for i in images[1:])
        # every bar of a phase has the phase's pattern
        same = pg.evaluate("""() => [...document.querySelectorAll('.tl-bar')].every(b =>
          b.dataset.pattern === document.querySelector(`.tl-bar[data-phase='${b.dataset.phase}']`).dataset.pattern)""")
        assert same
        acc = pg.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--panel-accent').trim()")
        colours = pg.eval_on_selector(".tl-page", COLOURS_JS)
        assert _only_two_families(colours, acc) == [], (theme, colours)
        # the reached milestone and the today marker are the accent; an open milestone is ink (white in dark)
        done_c = pg.eval_on_selector(".tl-ms[data-code='M1'] .tl-ms-mark", "e => getComputedStyle(e).backgroundColor")
        open_c = pg.eval_on_selector(".tl-ms[data-code='M2'] .tl-ms-mark", "e => getComputedStyle(e).backgroundColor")
        ink = pg.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--panel-ink').trim()")
        assert done_c == _rgb(acc) and open_c == _rgb(ink)
        today_c = pg.eval_on_selector(".tl-today", "e => getComputedStyle(e).borderLeftColor")
        assert today_c == _rgb(acc)
        assert pg.eval_on_selector(".tl-today", "e => getComputedStyle(e).borderLeftStyle") == "dashed"
        assert real_problems(pg) == []
        pg.screenshot(path=str(_artifact(f"timeline-{theme}.png")), full_page=True)


def _artifact(name):
    d = ROOT / "tests" / "artifacts"
    d.mkdir(exist_ok=True)
    return d / name


def test_milestone_diamonds_in_the_right_weeks(browser, base):
    plan = api_plan()
    pg = open_page(browser, base, plan)
    boxes = {w: (left, right) for w, left, right in week_boxes(pg)}
    start = date(2026, 10, 5)
    assert pg.eval_on_selector_all(".tl-ms", "ms => ms.map(m => m.dataset.code)") == [m["code"] for m in plan["milestones"]]
    for m in plan["milestones"]:
        wk = week_of(start, parse_date(m["date"]))
        cell = pg.locator(f".tl-ms-cell:has(.tl-ms[data-code='{m['code']}'])")
        assert int(cell.get_attribute("data-week")) == wk
        r = pg.locator(f".tl-ms[data-code='{m['code']}'] .tl-ms-mark").bounding_box()
        mid = r["x"] + r["width"] / 2
        assert boxes[wk][0] < mid < boxes[wk][1], m["code"]
        assert pg.inner_text(f".tl-ms[data-code='{m['code']}'] .tl-ms-code").strip() == m["code"]
        assert pg.get_attribute(f".tl-ms[data-code='{m['code']}']", "data-done") == ("1" if m["done"] else "0")
    # two milestones in the same week share the cell side by side
    plan2 = api_plan()
    plan2["milestones"][1]["date"] = "2026-10-14"  # M2 into W2 next to M1
    pg2 = open_page(browser, base, plan2)
    cell = pg2.locator(".tl-ms-cell[data-week='2'] .tl-ms")
    assert cell.count() == 2
    a, b = cell.nth(0).bounding_box(), cell.nth(1).bounding_box()
    assert a["x"] + a["width"] <= b["x"] + 0.5
    assert real_problems(pg) == [] and real_problems(pg2) == []


def _today_left(pg):
    return pg.evaluate("""() => { const t = document.querySelector('.tl-today'); const w = document.querySelector('.tl-row-week .tl-track');
      return [t.getBoundingClientRect().left, w.getBoundingClientRect().left, w.getBoundingClientRect().width, t.hidden,
              getComputedStyle(t).display]; }""")


def test_today_marker_position_for_a_given_date_and_hidden_outside_the_plan(browser, base):
    pg = open_page(browser, base, api_plan(), clock=CLOCK)
    left, track, width, hidden, _ = _today_left(pg)
    assert not hidden
    assert abs(left - (track + width * 35 / 147)) < 1.5
    assert pg.inner_text(".tl-today-label").strip() == "Today 09.11."
    assert pg.get_attribute(".tl-today", "data-day") == "2026-11-09"
    # the line runs from the milestone row down over the work packages
    t = box_of(pg, ".tl-today")
    ms = box_of(pg, ".tl-row-ms")
    last = pg.locator(".tl-row-task").last.bounding_box()
    assert abs(t["y"] - ms["y"]) < 2 and t["y"] + t["height"] >= last["y"] + last["height"] - 2
    # the last Sunday of the plan: still shown, at the right end
    pg2 = open_page(browser, base, api_plan(), clock=datetime(2027, 2, 28, 9, 0))
    left, track, width, hidden, _ = _today_left(pg2)
    assert not hidden and abs(left - (track + width * 146 / 147)) < 1.5
    # before the start and after the end: hidden
    for when in (datetime(2026, 10, 4, 23, 0), datetime(2027, 3, 1, 8, 0), datetime(2025, 1, 1, 8, 0)):
        pg3 = open_page(browser, base, api_plan(), clock=when)
        assert _today_left(pg3)[3] is True and not pg3.is_visible(".tl-today"), when
        assert real_problems(pg3) == []
    # German label
    switch(pg, "de")
    assert pg.inner_text(".tl-today-label").strip() == "Heute 09.11."
    assert real_problems(pg) == [] and real_problems(pg2) == []


def _overlap(a, b):
    return a["x"] < b["x"] + b["width"] and b["x"] < a["x"] + a["width"] and \
        a["y"] < b["y"] + b["height"] and b["y"] < a["y"] + a["height"]


def test_today_label_does_not_hide_a_milestone_diamond(browser, base):
    # PL3 review: on Monday 12.10.2026 (W2) the label sat on M1 (Friday of W2)
    pg = open_page(browser, base, api_plan(), clock=datetime(2026, 10, 12, 9, 0))
    label = box_of(pg, ".tl-today-label")
    week_row = box_of(pg, ".tl-row-week")
    ms_row = box_of(pg, ".tl-row-ms")
    for code in ("M1",):
        mark = box_of(pg, f".tl-ms[data-code='{code}'] .tl-ms-mark")
        code_box = box_of(pg, f".tl-ms[data-code='{code}'] .tl-ms-code")
        assert not _overlap(label, mark) and not _overlap(label, code_box), (label, mark)
    # the label sits in the week header row, above the dashed line (which starts at the milestone row)
    assert label["y"] >= week_row["y"] - 0.5 and label["y"] + label["height"] <= ms_row["y"] + 0.5
    # and it covers none of the week row's texts
    for sel in (".tl-wn", ".tl-wd", ".tl-kw"):
        for k in (1, 2, 3):
            assert not _overlap(label, box_of(pg, f".tl-week[data-week='{k}'] {sel}")), (sel, k)
    line = box_of(pg, ".tl-today")
    assert abs(label["x"] - line["x"]) < 12
    # M1 is still clickable where it is drawn
    m = box_of(pg, ".tl-ms[data-code='M1'] .tl-ms-mark")
    hit = pg.evaluate(f"document.elementFromPoint({m['x'] + m['width'] / 2}, {m['y'] + m['height'] / 2}).closest('.tl-ms')?.dataset.code")
    assert hit == "M1"
    assert real_problems(pg) == []


def test_out_of_plan_dates_are_clamped_in_bars_and_milestones_and_said_plainly_in_tooltips(browser, base):
    plan = api_plan()
    a1 = next(t for t in plan["tasks"] if t["code"] == "A1")
    a1["start"] = "2026-09-21"  # two weeks before the plan start
    f4 = next(t for t in plan["tasks"] if t["code"] == "F4")
    f4["end"] = "2027-03-12"  # two weeks after the last plan week
    m7 = next(m for m in plan["milestones"] if m["code"] == "M7")
    m7["date"] = "2027-03-12"
    pg = open_page(browser, base, plan)
    assert pg.get_attribute(".tl-bar[data-code='A1']", "data-from") == "1"
    assert pg.get_attribute(".tl-bar[data-code='F4']", "data-to") == "21"
    assert pg.get_attribute(".tl-ms-cell:has(.tl-ms[data-code='M7'])", "data-week") == "21"
    pg.locator(".tl-bar[data-code='A1']").click()
    tip = _tip(pg)
    assert tip["period"] == "21.09. to 16.10. · outside the plan · 100%", tip
    pg.locator(".tl-ms[data-code='M7']").click()
    tip = _tip(pg)
    assert tip["period"] == "Fri, 12.03.2027 · outside the plan", tip
    assert "W23" not in pg.get_attribute(".tl-ms[data-code='M7']", "aria-label")
    # the tables say the same (no clamped or impossible week numbers)
    assert "outside the plan" in pg.inner_text(".tl-t-ms tr[data-code='M7']")
    assert "outside the plan" in pg.inner_text(".tl-t-wp tr[data-code='A1']")
    switch(pg, "de")
    pg.locator(".tl-bar[data-code='F4']").click()
    assert "außerhalb des Plans" in _tip(pg)["period"]
    assert real_problems(pg) == []


def test_milestone_period_says_end_of_week_only_on_a_friday(browser, base):
    plan = api_plan()
    m2 = next(m for m in plan["milestones"] if m["code"] == "M2")
    m2["date"] = "2026-11-25"  # a Wednesday in W8
    pg = open_page(browser, base, plan)
    assert pg.get_attribute(".tl-ms[data-code='M2']", "aria-label").startswith("M2 · Method chosen. Wed, 25.11.2026 (W8). ")
    assert pg.get_attribute(".tl-ms[data-code='M1']", "aria-label").startswith("M1 · ") and \
        "Fri, 16.10.2026 (end of W2)" in pg.get_attribute(".tl-ms[data-code='M1']", "aria-label")
    switch(pg, "de")
    assert "Mi., 25.11.2026 (W8)" in pg.get_attribute(".tl-ms[data-code='M2']", "aria-label")
    assert real_problems(pg) == []


def _tip(pg):
    return pg.evaluate("""() => { const t = document.querySelector('.tl-tip');
      if (!t || t.hidden) return null;
      const q = (s) => { const e = t.querySelector(s); return e ? e.textContent : null; };
      const r = t.getBoundingClientRect();
      return { title: q('.tl-tip-title'), period: q('.tl-tip-period'), result: q('.tl-tip-result'), x: r.left, y: r.top }; }""")


def test_tooltip_on_hover_focus_and_click_shows_title_period_and_result(browser, base):
    pg = open_page(browser, base, api_plan())
    switch(pg, "de")
    a1 = ".tl-bar[data-code='A1']"
    b = box_of(pg, a1)
    # hover: shown at once and follows the pointer
    pg.mouse.move(b["x"] + 5, b["y"] + 4)
    tip = _tip(pg)
    assert tip["title"] == "A1 · Thema abgrenzen, Forschungsfragen, Exposé"
    assert tip["period"] == f"W1{DASH}2 · 05.10. bis 16.10. · 100 %"
    assert tip["result"] == "Exposé (2 bis 3 Seiten): Problemstellung, Forschungsfragen, Abgrenzung"
    label = pg.get_attribute(a1, "aria-label")
    assert label == f"{tip['title']}. {tip['period']}. {tip['result']}"
    x0 = tip["x"]
    pg.mouse.move(b["x"] + b["width"] - 4, b["y"] + 6)
    assert _tip(pg)["x"] > x0 + 20  # it follows the pointer
    pg.mouse.move(5, 5)
    assert _tip(pg) is None  # leaving hides it
    # keyboard focus: shown for the focused bar
    pg.focus(".tl-bar[data-code='B2']")
    pg.keyboard.press("Tab")  # B3 (the next bar) by keyboard, so :focus-visible
    tip = _tip(pg)
    assert tip and tip["title"].startswith("B3 · ") and tip["period"].startswith(f"W4{DASH}6 · 26.10. bis 13.11.")
    pg.keyboard.press("Escape")
    assert _tip(pg) is None
    # click: shown under the bar; a click elsewhere hides it
    pg.locator(".tl-bar[data-code='C1']").click()
    tip = _tip(pg)
    assert tip and tip["title"].startswith("C1 · ")
    pg.mouse.move(5, 5)
    assert _tip(pg) is not None  # a clicked tip stays until a click elsewhere
    pg.mouse.click(5, 300)
    assert _tip(pg) is None
    # milestone: period with the Friday and the week, reached ones say so
    pg.locator(".tl-ms[data-code='M1']").click()
    tip = _tip(pg)
    assert tip["title"] == "M1 · Exposé abgestimmt"
    assert tip["period"] == "Fr., 16.10.2026 (Ende W2) · erreicht"
    assert pg.get_attribute(".tl-ms[data-code='M1']", "aria-label") == f"{tip['title']}. {tip['period']}. {tip['result']}"
    m2 = pg.get_attribute(".tl-ms[data-code='M2']", "aria-label")
    assert m2.startswith("M2 · Methode gewählt. Fr., 27.11.2026 (Ende W8). ")
    # English
    switch(pg, "en")
    pg.locator(".tl-bar[data-code='A1']").click()
    tip = _tip(pg)
    assert tip["title"] == "A1 · Define the topic, research questions, exposé"
    assert tip["period"] == f"W1{DASH}2 · 05.10. to 16.10. · 100%"
    assert pg.get_attribute(".tl-ms[data-code='M7']", "aria-label").startswith("M7 · Submission. Fri, 26.02.2027 (end of W21). ")
    # the tooltip stays inside the viewport near the right edge
    last = pg.locator(".tl-bar[data-code='F4']")
    last.scroll_into_view_if_needed()
    last.click()
    t = pg.locator(".tl-tip").bounding_box()
    assert t["x"] >= 0 and t["x"] + t["width"] <= 1400
    assert real_problems(pg) == []


def test_language_switch_changes_all_plan_texts_de_en(browser, base):
    plan = api_plan()
    pg = open_page(browser, base, plan)
    assert pg.get_attribute(".tl-lang-btn[data-lang='en']", "aria-pressed") == "true"
    tasks = plan_tasks(plan)

    def check(lang):
        assert pg.inner_text(".tl-title").strip() == plan["settings"]["title_" + lang]
        assert pg.text_content(".tl-eyebrow").startswith(plan["settings"]["subtitle_" + lang])
        assert texts(pg, ".tl-row-task .tl-tname") == [t["name_" + lang] for t in tasks]
        assert texts(pg, ".tl-row-phase .tl-pname") == [p["name_" + lang] for p in plan["phases"]]
        labels = pg.eval_on_selector_all(".tl-bar", "bs => bs.map(b => b.getAttribute('aria-label'))")
        for t, label in zip(tasks, labels):
            assert label.startswith(t["code"] + " · " + t["name_" + lang] + ". ") and label.endswith(t["result_" + lang])
        ms_labels = pg.eval_on_selector_all(".tl-ms", "bs => bs.map(b => b.getAttribute('aria-label'))")
        for m, label in zip(plan["milestones"], ms_labels):
            assert label.startswith(m["code"] + " · " + m["name_" + lang] + ". ")
        wp = texts(pg, ".tl-t-wp tbody td.tl-t-result")
        assert wp == [t["result_" + lang] for t in tasks]
        assert pg.get_attribute(".tl-cab", "lang") == lang

    check("en")
    assert texts(pg, ".tl-t-ms thead th") == ["No.", "Date", "Week", "What must exist"]
    assert texts(pg, ".tl-t-ph thead th") == ["Phase", "Weeks", "Period", "Duration"]
    assert texts(pg, ".tl-t-wp thead th") == ["No.", "Work package", "Period", "Result"]
    assert texts(pg, ".tl-h") == ["Gantt chart", "Milestones", "Phases at a glance", "Work packages and results"]
    switch(pg, "de")
    assert pg.get_attribute(".tl-lang-btn[data-lang='de']", "aria-pressed") == "true"
    assert pg.get_attribute(".tl-lang-btn[data-lang='en']", "aria-pressed") == "false"
    check("de")
    assert texts(pg, ".tl-t-ms thead th") == ["Nr.", "Termin", "Woche", "Was vorliegen muss"]
    assert texts(pg, ".tl-t-ph thead th") == ["Phase", "Wochen", "Zeitraum", "Dauer"]
    assert texts(pg, ".tl-t-wp thead th") == ["Nr.", "Arbeitspaket", "Zeitraum", "Ergebnis"]
    assert texts(pg, ".tl-h") == ["Gantt-Diagramm", "Meilensteine", "Phasen im Überblick", "Arbeitspakete und Ergebnisse"]
    assert texts(pg, ".tl-row-month .tl-month") == ["Okt 2026", "Nov 2026", "Dez 2026", "Jan 2027", "Feb 2027"]
    assert pg.inner_text(".tl-week[data-week='1'] .tl-kw").strip() == "KW41"
    assert pg.text_content(".tl-eyebrow").strip().endswith("· Stand 07.10.2026")
    legend = pg.inner_text(".tl-legend")
    for word in ("Meilenstein", "Nicht-Arbeitswochen", "Heute", "Fortschritt"):
        assert word in legend
    # the interface language stays as it was; the plan language is remembered while the app runs (memory only)
    assert pg.evaluate("document.documentElement.lang") == "en"
    pg.evaluate("location.hash = '#/fields'")
    pg.wait_for_selector(".tl-page", state="detached")
    pg.evaluate("location.hash = '#/timeline'")
    pg.wait_for_selector(PAGE)
    assert pg.get_attribute(".tl-cab", "lang") == "de"
    assert pg.evaluate("Object.keys(localStorage).filter(k => /plan|timeline/i.test(k)).length") == 0
    # the switch is reachable by keyboard
    pg.focus(".tl-lang-btn[data-lang='de']")
    pg.keyboard.press("Tab")
    assert pg.evaluate("document.activeElement.dataset.lang") == "en"
    pg.keyboard.press("Enter")
    pg.wait_for_selector(".tl-cab[lang='en']")
    assert real_problems(pg) == []


def test_tables_match_the_plan_data(browser, base):
    plan = api_plan()
    pg = open_page(browser, base, plan)
    switch(pg, "de")
    start = date(2026, 10, 5)
    rows = pg.eval_on_selector_all(".tl-t-ms tbody tr", "rs => rs.map(r => [...r.children].map(c => c.textContent.trim()))")
    assert len(rows) == 7
    for m, row in zip(plan["milestones"], rows):
        d = parse_date(m["date"])
        assert row[0] == m["code"]
        assert row[1] == "Fr., " + d.strftime("%d.%m.%Y")
        assert row[2] == f"W{week_of(start, d)}"
        assert row[3] == f"{m['name_de']}. {m['result_de']}."
    assert rows[0] == ["M1", "Fr., 16.10.2026", "W2", "Exposé abgestimmt. Exposé und Forschungsfragen sind mit der Betreuung und dem Unternehmen abgestimmt."]
    ph = pg.eval_on_selector_all(".tl-t-ph tbody tr", "rs => rs.map(r => [...r.children].map(c => c.textContent.trim()))")
    assert ph == [
        ["A · Abgrenzung und Ist-Analyse", f"W1{DASH}5", "05.10. bis 06.11.", "5 Wochen"],
        ["B · Literatur und Theorie", f"W2{DASH}8", "12.10. bis 27.11.", "7 Wochen"],
        ["C · Systemmodell und Problemformulierung", f"W6{DASH}11", "09.11. bis 18.12.", "6 Wochen"],
        ["D · Algorithmus und Simulation", f"W11{DASH}18", "14.12. bis 05.02.", "8 Wochen"],
        ["E · Systemarchitektur", f"W14{DASH}19", "04.01. bis 12.02.", "6 Wochen"],
        ["F · Schreiben und Abgabe", f"W9{DASH}21", "30.11. bis 26.02.", "13 Wochen"]]
    groups = texts(pg, ".tl-t-wp tbody tr.tl-t-group th")
    assert groups == [f"{p['code']} · {p['name_de']}" for p in plan["phases"]]
    assert pg.get_attribute(".tl-t-wp tbody tr.tl-t-group th", "colspan") == "4"
    wp = pg.eval_on_selector_all(".tl-t-wp tbody tr:not(.tl-t-group)", """rs => rs.map(r => [r.children[0].textContent.trim(),
      r.children[1].textContent.trim(), r.querySelector('.tl-t-weeks').textContent.trim(), r.querySelector('.tl-t-dates').textContent.trim(),
      r.children[3].textContent.trim()])""")
    tasks = plan_tasks(plan)
    assert len(wp) == 27
    for t, row in zip(tasks, wp):
        a, b = weeks_of(plan, t["start"], t["end"])
        assert row == [t["code"], t["name_de"], wrange(a, b),
                       ddmm(parse_date(t["start"])) + " bis " + ddmm(parse_date(t["end"])), t["result_de"]]
    assert wp[0][:4] == ["A1", "Thema abgrenzen, Forschungsfragen, Exposé", f"W1{DASH}2", "05.10. bis 16.10."]
    assert next(r for r in wp if r[0] == "E4")[2] == "W19"
    switch(pg, "en")
    ph_en = pg.eval_on_selector_all(".tl-t-ph tbody tr", "rs => rs.map(r => [...r.children].map(c => c.textContent.trim()))")
    assert ph_en[0] == ["A · Scoping and as-is analysis", f"W1{DASH}5", "05.10. to 06.11.", "5 weeks"]
    assert pg.eval_on_selector(".tl-t-ms tbody tr td:nth-child(2)", "e => e.textContent.trim()") == "Fri, 16.10.2026"
    assert real_problems(pg) == []


def test_geometry_follows_a_plan_with_other_weeks(browser, base):
    plan = small_plan()
    pg = open_page(browser, base, plan, clock=datetime(2027, 3, 17, 10, 0))  # Wednesday of W3
    assert pg.locator(".tl-row-week .tl-week").count() == 9
    assert texts(pg, ".tl-row-month .tl-month") == ["Mar 2027", "Apr 2027"]
    spans = pg.eval_on_selector_all(".tl-row-month .tl-month", "es => es.map(e => [Number(e.dataset.from), Number(e.dataset.to)])")
    assert spans == [[1, 5], [6, 9]]
    boxes = {w: (left, right) for w, left, right in week_boxes(pg)}
    bands = pg.eval_on_selector_all(".tl-band", "es => es.map(e => { const r = e.getBoundingClientRect(); return [Number(e.dataset.week), r.left, r.right]; })")
    assert len(bands) == 1 and bands[0][0] == 4
    assert abs(bands[0][1] - boxes[4][0]) < 1.5 and abs(bands[0][2] - boxes[4][1]) < 1.5
    for t in plan["tasks"]:
        a, b = weeks_of(plan, t["start"], t["end"])
        r = pg.locator(f".tl-bar[data-code='{t['code']}']").bounding_box()
        assert boxes[a][0] - 0.5 <= r["x"] <= boxes[a][0] + 5 and boxes[b][1] - 5 <= r["x"] + r["width"] <= boxes[b][1] + 0.5
    # seven phases: the 7th cycles back to the first pattern
    pats = pg.eval_on_selector_all(".tl-bar", "bs => bs.map(b => b.dataset.pattern)")
    assert pats == PATTERNS + PATTERNS[:1]
    left, track, width, hidden, _ = _today_left(pg)
    assert not hidden and abs(left - (track + width * 16 / 63)) < 1.5
    x2 = pg.locator(".tl-ms-cell:has(.tl-ms[data-code='X2'])")
    assert int(x2.get_attribute("data-week")) == 9 and pg.get_attribute(".tl-ms[data-code='X2']", "data-done") == "1"
    # no stand date: the eyebrow is only the subtitle
    assert pg.text_content(".tl-eyebrow").strip() == "Trial"
    assert pg.locator(".tl-t-wp tbody tr:not(.tl-t-group)").count() == 7
    assert real_problems(pg) == []


def test_keyboard_reaches_every_bar_and_milestone(browser, base):
    plan = api_plan()
    pg = open_page(browser, base, plan)
    pg.focus(".tl-lang-btn[data-lang='en']")
    seen = []
    for _ in range(80):
        pg.keyboard.press("Tab")
        code = pg.evaluate("document.activeElement.dataset.code || null")
        cls = pg.evaluate("document.activeElement.className")
        if code:
            seen.append(code)
        if "tl-bar" in str(cls) and code == "F4":
            break
    want = [m["code"] for m in plan["milestones"]] + [t["code"] for t in plan_tasks(plan)]
    assert seen == want
    # every focus target has a visible accent focus ring
    pg.focus(".tl-bar[data-code='A1']")
    pg.keyboard.press("Tab")
    outline = pg.evaluate("[getComputedStyle(document.activeElement).outlineStyle, getComputedStyle(document.activeElement).outlineColor]")
    acc = pg.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--panel-accent').trim()")
    assert outline[0] == "solid" and outline[1] == _rgb(acc)
    # a focused bar out of view in the scroll box is scrolled into view
    pg2 = open_page(browser, base, plan, width=600)
    pg2.focus(".tl-bar[data-code='F3']")
    pg2.keyboard.press("Tab")
    assert pg2.evaluate("document.activeElement.dataset.code") == "F4"
    r = pg2.locator(".tl-bar[data-code='F4']").bounding_box()
    sc = pg2.locator(".tl-scroll").bounding_box()
    assert sc["x"] <= r["x"] and r["x"] + r["width"] <= sc["x"] + sc["width"] + 1
    assert real_problems(pg) == [] and real_problems(pg2) == []


def test_hostile_text_is_escaped(browser, base):
    plan = api_plan()
    plan["settings"]["title_en"] = HOSTILE
    plan["settings"]["subtitle_en"] = HOSTILE
    plan["phases"][0]["name_en"] = HOSTILE
    plan["tasks"][0]["name_en"] = HOSTILE
    plan["tasks"][0]["result_en"] = HOSTILE
    plan["milestones"][0]["name_en"] = HOSTILE
    plan["milestones"][0]["result_en"] = HOSTILE
    pg = open_page(browser, base, plan)
    assert pg.inner_text(".tl-title").strip() == HOSTILE
    assert texts(pg, ".tl-row-task .tl-tname")[0] == HOSTILE
    assert pg.locator(".tl-page img").count() == 0
    pg.locator(".tl-bar[data-code='A1']").click()
    assert _tip(pg)["title"] == "A1 · " + HOSTILE and _tip(pg)["result"] == HOSTILE
    pg.locator(".tl-ms[data-code='M1']").click()
    assert _tip(pg)["result"] == HOSTILE
    assert pg.locator(".tl-tip img").count() == 0
    assert HOSTILE in pg.inner_text(".tl-t-wp") and HOSTILE in pg.inner_text(".tl-t-ms")
    assert pg.evaluate("window.__pwned") is None
    assert real_problems(pg) == []


# ---- page behaviour -------------------------------------------------------------------------------------------

def test_menu_entry_symbol_and_tooltip_word(browser, base):
    pg = open_page(browser, base, api_plan())
    link = pg.locator(".tl-page .panel-nav a[href='#/timeline']")
    assert link.count() == 1 and link.locator("svg").count() == 1 and link.inner_text().strip() == ""
    assert link.get_attribute("aria-label") == "Timeline page"
    assert pg.locator(".tl-page .panel-nav a[href='#/']").count() == 1  # back home
    pg.evaluate("location.hash = '#/'")
    pg.wait_for_selector(".panel-home")
    home_link = pg.locator(".panel-home .panel-nav a[href='#/timeline']")
    assert home_link.count() == 1 and home_link.inner_text().strip() == ""
    home_link.click()
    pg.wait_for_selector(PAGE)
    assert pg.evaluate("document.body.classList.contains('on-panel')")
    assert real_problems(pg) == []


def test_only_api_v1_calls_no_console_errors_and_no_inner_html(browser, base):
    pg = open_page(browser, base, api_plan())
    switch(pg, "de")
    pg.locator(".tl-bar[data-code='A1']").click()
    origin = base
    for u in pg.urls:
        assert u.startswith(origin), u
        path = u[len(origin):]
        assert path.startswith("/static/") or path.startswith("/api/v1/") or path in ("/", "/#/timeline"), u
    assert pg.plan_gets  # the plan came from GET /api/v1/plan
    assert real_problems(pg) == []
    assert not EMOJI.search(pg.inner_text("body"))
    for f in NEW_FILES:
        t = f.read_text(encoding="utf-8")
        assert "innerHTML" not in t and "insertAdjacentHTML" not in t and "outerHTML" not in t, f.name
        assert not EMOJI.search(t), f.name
        assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", t), f.name


def test_narrow_screen_scrolls_inside_the_chart_box_with_a_sticky_name_column(browser, base):
    pg = open_page(browser, base, api_plan(), width=390, height=800)
    page_w = pg.evaluate("[document.scrollingElement.scrollWidth, document.scrollingElement.clientWidth]")
    assert page_w[0] <= page_w[1], page_w  # no page-wide horizontal scroll
    sw = pg.evaluate("(() => { const s = document.querySelector('.tl-scroll'); return [s.scrollWidth, s.clientWidth]; })()")
    assert sw[0] > sw[1] + 100
    name0 = box_of(pg, ".tl-row-task[data-code='A1'] .tl-name")
    pg.evaluate("document.querySelector('.tl-scroll').scrollLeft = 400")
    name1 = box_of(pg, ".tl-row-task[data-code='A1'] .tl-name")
    assert abs(name1["x"] - name0["x"]) < 1  # the name column stays
    bar = box_of(pg, ".tl-bar[data-code='D1']")
    assert bar["x"] < 1000  # the chart moved
    # the tables scroll in their own boxes too
    assert pg.evaluate("[document.scrollingElement.scrollWidth, document.scrollingElement.clientWidth]")[0] <= 390
    pg.screenshot(path=str(_artifact("timeline-narrow.png")), full_page=True)
    assert real_problems(pg) == []


def test_print_layout_hides_the_tools_and_unrolls_the_chart(browser, base):
    pg = open_page(browser, base, api_plan())
    pg.emulate_media(media="print")
    assert not pg.is_visible(".tl-page .panel-tools") and not pg.is_visible(".tl-lang")
    assert pg.eval_on_selector(".tl-scroll", "e => getComputedStyle(e).overflowX") == "visible"
    assert pg.is_visible(".tl-t-wp") and pg.is_visible(".tl-chart")
    assert real_problems(pg) == []


def test_load_failure_says_why_in_a_plain_sentence(browser, base):
    ctx = browser.new_context(viewport={"width": 1200, "height": 900})
    CONTEXTS.append(ctx)
    pg = ctx.new_page()
    pg.set_default_timeout(T)
    pg.route(PLAN_RE, lambda r: r.fulfill(status=500, content_type="application/json", body=json.dumps({"detail": "Database locked."})))
    pg.goto(base + "/#/timeline")
    pg.wait_for_selector(PAGE)
    line = pg.locator(".tl-msg [role='alert']")
    assert line.count() == 1 and "Could not load the plan" in line.inner_text()
    assert pg.locator(".tl-bar").count() == 0


# ---- against the real API ------------------------------------------------------------------------------------

def test_real_api_seeded_plan_renders_and_refreshes_on_window_focus(browser, real):
    pg = open_page(browser, real, plan=None)
    assert pg.locator(".tl-bar").count() == 27 and pg.locator(".tl-ms").count() == 7
    assert pg.inner_text(".tl-title").strip() == SEED["title"]["en"]
    a1 = pg.locator(".tl-bar[data-code='A1'] .tl-fill").bounding_box()
    assert a1["width"] < 1
    r = httpx.post(real + "/api/v1/plan/tasks/A1/progress", json={"progress": 50})
    assert r.status_code == 200
    r = httpx.put(real + "/api/v1/plan/milestones/M1", json={"done": True})
    assert r.status_code == 200
    pg.evaluate("window.dispatchEvent(new Event('focus'))")
    pg.wait_for_function("document.querySelector(\".tl-ms[data-code='M1']\").dataset.done === '1'")
    bar = pg.locator(".tl-bar[data-code='A1']").bounding_box()
    fill = pg.locator(".tl-bar[data-code='A1'] .tl-fill").bounding_box()
    assert abs(fill["width"] - bar["width"] / 2) < 1.5
    # a focused bar keeps the focus over a refresh
    pg.focus(".tl-bar[data-code='B2']")
    pg.evaluate("window.dispatchEvent(new Event('focus'))")
    pg.wait_for_timeout(300)
    assert pg.evaluate("document.activeElement.dataset.code") == "B2"
    assert real_problems(pg) == []


def test_real_api_leaving_the_page_stops_refreshing_and_removes_the_tooltip(browser, real):
    pg = open_page(browser, real, plan=None)
    pg.locator(".tl-bar[data-code='A1']").click()
    assert pg.locator(".tl-tip").count() == 1
    for _ in range(3):  # in and out: still one tooltip element, one refresh per focus
        pg.evaluate("location.hash = '#/fields'")
        pg.wait_for_selector(".tl-page", state="detached")
        assert pg.locator(".tl-tip").count() == 0
        pg.evaluate("location.hash = '#/timeline'")
        pg.wait_for_selector(PAGE)
    before = len(pg.plan_gets)
    pg.evaluate("window.dispatchEvent(new Event('focus'))")
    pg.wait_for_timeout(400)
    assert len(pg.plan_gets) == before + 1
    pg.evaluate("location.hash = '#/fields'")
    pg.wait_for_selector(".tl-page", state="detached")
    before = len(pg.plan_gets)
    pg.evaluate("window.dispatchEvent(new Event('focus'))")
    pg.wait_for_timeout(400)
    assert len(pg.plan_gets) == before
    assert pg.locator(".tl-tip").count() == 0
    assert real_problems(pg) == []


def test_real_api_light_and_dark_screenshots(browser, real):
    for theme in ("light", "dark"):
        pg = open_page(browser, real, plan=None, theme=theme, scheme=theme)
        bg = pg.evaluate("getComputedStyle(document.querySelector('.tl-cab')).backgroundColor")
        surface = pg.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--panel-surface').trim()")
        assert bg == _rgb(surface)
        pg.screenshot(path=str(_artifact(f"timeline-real-{theme}.png")), full_page=True)
        assert real_problems(pg) == []
