"""Dashboard edit mode, manual KPIs and the Project data card (spec sections 11 and 12; task D3), Playwright headless.

Most tests run against the REAL API (a real app with a temporary database, tests/ui_server.py), so every save and
every validation message makes a true round trip; `page.route(..., continue_)` only records the request bodies.
A few tests answer with fixtures (route-fixture approach of tests/test_ui_dashboards.py) to inject failures, a
plan/no-plan answer or hostile data."""
import json
import re
from datetime import date
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import sync_playwright

from tests.test_ui_dashboards import HOSTILE, visible_text
from tests.test_ui_icons import EMOJI
from tests.test_ui_voice import FakeVoice
from tests.ui_server import serve
from thesis_agent.config import Settings

T = 10_000
STATIC = Path(__file__).parent.parent / "thesis_agent" / "static"
PANEL = STATIC / "js" / "components" / "panel"
NEW_FILES = [PANEL / f for f in ("edit-bar.js", "widget-editor.js", "catalog-dialog.js", "project-data.js")] + [
    STATIC / "js" / "views" / "dashboard.js", PANEL / "widget.js", PANEL / "words.js"]
TODAY = date(2026, 11, 9)
DASH_API = re.compile(r".*/api/v1/dashboards.*")
PD_API = re.compile(r".*/api/v1/project-data.*")
LOAD_NOISE = "Failed to load resource"  # Chrome logs every 4xx/5xx answer; a refused save is expected in some tests


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def _serve(tmp_path, **settings):
    s = Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c", plan_today=TODAY, **settings)
    url, server, _ = serve(s, voice_service=FakeVoice())
    return url, server


@pytest.fixture
def base(tmp_path):
    url, server = _serve(tmp_path)
    yield url
    server.should_exit = True


@pytest.fixture
def base_noplan(tmp_path):
    seed = tmp_path / "unreadable-seed.json"  # a missing seed starts an empty plan; an unreadable one gives none
    seed.write_text("not json", encoding="utf-8")
    url, server = _serve(tmp_path, plan_seed_path=seed)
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


def open_page(browser, base, hash_="#/dashboard/research", lang=None, **ctx_kwargs):
    ctx = browser.new_context(viewport={"width": 1200, "height": 1000}, reduced_motion="reduce", **ctx_kwargs)
    CONTEXTS.append(ctx)
    pg = ctx.new_page()
    pg.set_default_timeout(T)
    pg.problems, pg.writes, pg.dash_gets = [], [], []
    pg.on("console", lambda m: pg.problems.append(m.text) if m.type == "error" else None)
    pg.on("pageerror", lambda e: pg.problems.append(str(e)))

    def record(route):
        r = route.request
        if r.method == "GET":
            if "/api/v1/dashboards" in r.url:
                pg.dash_gets.append(r.url)
        else:
            pg.writes.append((r.method, r.url.split("/api/v1/")[1], json.loads(r.post_data) if r.post_data else None))
        route.continue_()
    pg.route(DASH_API, record)
    pg.route(PD_API, record)
    pg.goto(base + "/" + hash_)
    pg.wait_for_selector(".dash-board[data-ready='1']")
    if lang:
        pg.evaluate(f"document.documentElement.lang = '{lang}'")
    return pg


def real_problems(pg):
    return [p for p in pg.problems if LOAD_NOISE not in p]


def W(key):
    return f".dash-widget[data-key='{key}']"


def CELL(key):
    return f".dash-cell[data-key='{key}']"


def edit_on(pg, scope=""):
    pg.click((scope + " " if scope else "") + ".dash-edit-toggle")
    pg.wait_for_selector(".dash-board.editing")


def keys(pg, group=None):
    sel = ".dash-board .dash-cell" if group is None else f".dash-board .dash-group[data-group='{group}'] .dash-cell"
    return pg.eval_on_selector_all(sel, "cs => cs.map(c => c.dataset.key)")


def api(base, method, path, body=None):
    r = httpx.request(method, base + "/api/v1/" + path, json=body)
    assert r.status_code == 200, r.text
    return r.json()


def add_manual(base, kind="thesis", **manual):
    body = {"label": "Chapters written", "unit": "chapters", "value": 2, "target": 6, **manual}
    d = api(base, "POST", f"dashboards/{kind}/widgets", {"manual": body})
    return d["widgets"][-1]


def commit(pg, sel, text):
    pg.fill(sel, text)
    pg.press(sel, "Enter")


def wait_writes(pg, n):
    pg.wait_for_function("1", timeout=T)  # one tick
    for _ in range(100):
        if len(pg.writes) >= n:
            return
        pg.wait_for_timeout(50)
    raise AssertionError(f"expected {n} writes, got {pg.writes}")


# ---- edit mode ------------------------------------------------------------------------------------------

def test_pencil_toggles_edit_mode_and_shows_controls(browser, base):
    pg = open_page(browser, base)
    pencil = ".dash-edit-toggle"
    assert pg.get_attribute(pencil, "aria-pressed") == "false"
    assert pg.locator(pencil + " svg").count() == 1 and pg.inner_text(pencil).strip() == ""
    assert pg.get_attribute(pencil, "aria-label") == "Edit dashboard"
    assert pg.locator(".dash-ctl").count() == 0 and pg.locator(".dash-edit-strip:visible").count() == 0
    pg.click(pencil)
    pg.wait_for_selector(".dash-board.editing")
    assert pg.get_attribute(pencil, "aria-pressed") == "true"
    cells = pg.locator(".dash-board .dash-cell").count()
    assert cells >= 10 and pg.locator(".dash-board .dash-cell .dash-ctl").count() == cells
    first = CELL("reading_target") + " .dash-ctl"
    for act in ("earlier", "later", "hide", "reset", "gauge", "digital"):
        assert pg.locator(f"{first} [data-act='{act}']").count() == 1, act
    for field in ("label", "unit", "target", "scale_min", "scale_max"):
        assert pg.locator(f"{first} [data-field='{field}']").count() == 1, field
    assert pg.locator(".dash-edit-strip .dash-add").is_visible() and pg.locator(".dash-edit-strip .dash-reset").is_visible()
    pg.click(pencil)
    pg.wait_for_selector(".dash-board:not(.editing)")
    assert pg.locator(".dash-ctl").count() == 0 and pg.get_attribute(pencil, "aria-pressed") == "false"
    assert pg.writes == [] and real_problems(pg) == []


def test_edit_mode_available_on_home_and_both_full_pages(browser, base):
    pg = open_page(browser, base, "#/")
    home = ".panel-dashboard"
    assert pg.locator(home + " .dash-bar .dash-edit-toggle").count() == 1
    edit_on(pg, home + " .dash-bar")
    assert pg.locator(home + " .dash-ctl").count() > 0
    pg.click(home + " [data-dash='thesis']")  # edit mode stays on when switching dashboards
    pg.wait_for_selector(home + " .dash-board[data-kind='thesis'] " + CELL("time_used") + " .dash-ctl")
    # the rest of the home panel still shows no words, even in edit mode
    assert visible_text(pg, ".panel-home", skip=".dash-board, [data-data]") == ""
    for kind in ("research", "thesis"):
        pg.evaluate(f"location.hash = '#/dashboard/{kind}'")
        pg.wait_for_selector(f".dash-page .dash-board[data-kind='{kind}'][data-ready='1']")
        assert pg.locator(".dash-page .dash-edit-toggle").count() == 1
        edit_on(pg, ".dash-page")
        assert pg.locator(".dash-page .dash-ctl").count() > 0
    assert real_problems(pg) == []


def test_move_buttons_and_keyboard_reorder_and_persist(browser, base):
    pg = open_page(browser, base)
    edit_on(pg)
    before = keys(pg, "gauges")
    assert before[:2] == ["reading_target", "fields_answered"]
    later = CELL("reading_target") + " [data-act='later']"
    pg.focus(later)
    pg.keyboard.press("Enter")
    pg.wait_for_function("document.querySelector('.dash-group[data-group=gauges] .dash-cell').dataset.key === 'fields_answered'")
    # focus stays on the same control of the moved widget, so the key can be pressed again
    assert pg.evaluate("document.activeElement.dataset.act") == "later"
    assert pg.evaluate("document.activeElement.closest('.dash-cell').dataset.key") == "reading_target"
    pg.keyboard.press("Space")
    pg.wait_for_function("[...document.querySelectorAll('.dash-group[data-group=gauges] .dash-cell')].map(c => c.dataset.key).indexOf('reading_target') === 2")
    assert [w for w in pg.writes if w[0] == "POST"] == [("POST", f"dashboards/research/widgets/{_id(base, 'research', 'reading_target')}/move", {"delta": 1})] * 2
    pg.click(CELL("reading_target") + " [data-act='earlier']")
    pg.wait_for_function("[...document.querySelectorAll('.dash-group[data-group=gauges] .dash-cell')].map(c => c.dataset.key).indexOf('reading_target') === 1")
    pg.reload()
    pg.wait_for_selector(".dash-board[data-ready='1']")
    assert keys(pg, "gauges")[:3] == ["fields_answered", "reading_target", "quotes_verified"]
    assert real_problems(pg) == []


def _id(base, kind, key):
    return next(w["id"] for w in api(base, "GET", f"dashboards/{kind}")["widgets"] if w["key"] == key)


def test_pointer_drag_reorders(browser, base):
    pg = open_page(browser, base)
    edit_on(pg)
    pg.drag_and_drop(W("reviewed"), W("reading_target"))
    pg.wait_for_function("document.querySelector('.dash-group[data-group=gauges] .dash-cell').dataset.key === 'reviewed'")
    assert keys(pg, "gauges")[:4] == ["reviewed", "reading_target", "fields_answered", "quotes_verified"]
    order = [w["key"] for w in api(base, "GET", "dashboards/research")["widgets"]]
    assert order[:4] == ["reviewed", "reading_target", "fields_answered", "quotes_verified"]
    assert real_problems(pg) == []


def test_hide_and_add_back_from_catalog(browser, base):
    pg = open_page(browser, base)
    edit_on(pg)
    pg.click(CELL("reviewed") + " [data-act='hide']")
    pg.wait_for_selector(CELL("reviewed"), state="detached")
    assert ("PUT", f"dashboards/research/widgets/{_id(base, 'research', 'reviewed')}", {"visible": False}) in pg.writes
    pg.click(".dash-edit-strip .dash-add")
    dlg = "dialog.dash-dialog[open]"
    pg.wait_for_selector(dlg)
    row = f"{dlg} .dash-cat-row[data-key='reviewed']"
    assert "Reviewed by you" in pg.inner_text(row) and "approved or edited answers" in pg.inner_text(row)
    pg.click(row + " .dash-cat-add")
    pg.wait_for_selector(dlg, state="detached")
    pg.wait_for_selector(CELL("reviewed"))
    assert keys(pg, "gauges")[-1] == "reviewed"
    assert ("POST", "dashboards/research/widgets", {"key": "reviewed"}) in pg.writes
    assert real_problems(pg) == []


def test_catalog_dialog_lists_only_hidden_builtins(browser, base):
    pg = open_page(browser, base)
    edit_on(pg)
    pg.click(CELL("quotes") + " [data-act='hide']")
    pg.wait_for_selector(CELL("quotes"), state="detached")
    pg.click(".dash-edit-strip .dash-add")
    listed = pg.eval_on_selector_all("dialog[open] .dash-cat-row", "rs => rs.map(r => r.dataset.key)")
    server = api(base, "GET", "dashboards/research")
    shown = {w["key"] for w in server["widgets"] if w["visible"]}
    assert set(listed) == {c["key"] for c in server["catalog"]} and not set(listed) & shown
    assert listed[0] == "quotes"  # this dashboard's KPIs first, then the other dashboard's
    assert "time_used" in listed and pg.locator("dialog[open] .dash-cat-other").count() == 1
    assert pg.locator("dialog[open] form.dash-manual-form").count() == 1
    pg.keyboard.press("Escape")
    pg.wait_for_selector("dialog.dash-dialog", state="detached")
    assert real_problems(pg) == []


def test_rename_target_and_scale_save_only_changed_keys(browser, base):
    pg = open_page(browser, base)
    edit_on(pg)
    wid = _id(base, "research", "reading_target")
    ctl = CELL("reading_target") + " .dash-ctl"
    commit(pg, ctl + " [data-field='label']", "My reading goal")
    pg.wait_for_function("document.querySelector(\"[data-key='reading_target'] .dash-title\").textContent === 'My reading goal'")
    commit(pg, ctl + " [data-field='target']", "50")
    wait_writes(pg, 2)
    commit(pg, ctl + " [data-field='scale_max']", "120")
    wait_writes(pg, 3)
    commit(pg, ctl + " [data-field='unit']", "pc")
    wait_writes(pg, 4)
    pg.click(ctl + " [data-act='digital']")
    pg.wait_for_selector(".dash-group[data-group='readouts'] " + CELL("reading_target"))
    path = f"dashboards/research/widgets/{wid}"
    assert pg.writes == [("PUT", path, {"label": "My reading goal"}), ("PUT", path, {"target": 50}),
                         ("PUT", path, {"scale_max": 120}), ("PUT", path, {"unit": "pc"}),
                         ("PUT", path, {"display": "digital"})]
    # blur without a change sends nothing; the same value again sends nothing
    pg.focus(ctl + " [data-field='target']")
    pg.keyboard.press("Tab")
    commit(pg, ctl + " [data-field='target']", "50")
    pg.wait_for_timeout(200)
    assert len(pg.writes) == 5
    w = next(x for x in api(base, "GET", "dashboards/research")["widgets"] if x["id"] == wid)
    assert (w["label"], w["target"], w["scale_max"], w["unit"], w["display"]) == ("My reading goal", 50, 120, "pc", "digital")
    # reset widget: the server restores the catalog defaults (one request)
    pg.click(CELL("reading_target") + " [data-act='reset']")
    pg.wait_for_selector(".dash-group[data-group='gauges'] " + CELL("reading_target"))
    assert pg.writes[-1] == ("POST", path + "/reset", None)
    assert pg.text_content(W("reading_target") + " .dash-title") == "Reading target"
    w = next(x for x in api(base, "GET", "dashboards/research")["widgets"] if x["id"] == wid)
    assert {k: w[k] for k in ("label", "display", "target", "scale_min", "scale_max", "unit")} == w["defaults"]
    assert real_problems(pg) == []


def test_manual_kpi_create_update_and_delete(browser, base):
    pg = open_page(browser, base, "#/dashboard/thesis")
    edit_on(pg)
    pg.click(".dash-edit-strip .dash-add")
    form = "dialog[open] form.dash-manual-form"
    pg.fill(form + " [name='label']", "Chapters written")
    pg.fill(form + " [name='unit']", "chapters")
    pg.fill(form + " [name='value']", "2")
    pg.fill(form + " [name='target']", "6")
    pg.click(form + " .dash-manual-add")
    pg.wait_for_selector("dialog.dash-dialog", state="detached")
    assert pg.writes[-1] == ("POST", "dashboards/thesis/widgets",
                             {"manual": {"label": "Chapters written", "unit": "chapters", "value": 2, "target": 6}})
    key = keys(pg, "gauges")[-1]
    assert key.startswith("manual:")
    assert "2 of 6" in pg.get_attribute(W(key) + " svg.dash-gauge", "aria-label")
    commit(pg, CELL(key) + " .dash-manual [data-field='manual_value']", "3")
    pg.wait_for_function(f"document.querySelector(\"[data-key='{key}'] svg.dash-gauge\").getAttribute('aria-label').includes('3 of 6')")
    commit(pg, CELL(key) + " .dash-manual [data-field='manual_note']", "intro and method")
    pg.wait_for_function(f"document.querySelector(\"[data-key='{key}'] .dash-hint\").textContent === 'intro and method'")
    wid = int(key.split(":")[1])
    assert pg.writes[-2:] == [("PUT", f"dashboards/thesis/widgets/{wid}", {"manual_value": 3}),
                              ("PUT", f"dashboards/thesis/widgets/{wid}", {"manual_note": "intro and method"})]
    # delete: a confirmation step first
    pg.click(CELL(key) + " [data-act='delete']")
    assert pg.locator(CELL(key)).count() == 1 and pg.writes[-1][0] == "PUT"
    assert "cannot be undone" in pg.inner_text(CELL(key) + " .dash-confirm")
    pg.click(CELL(key) + " .dash-confirm-yes")
    pg.wait_for_selector(CELL(key), state="detached")
    assert pg.writes[-1] == ("DELETE", f"dashboards/thesis/widgets/{wid}", None)
    assert real_problems(pg) == []


def test_manual_value_inline_edit_works_outside_edit_mode(browser, base):
    w = add_manual(base)
    pg = open_page(browser, base, "#/dashboard/thesis")
    key = w["key"]
    assert pg.locator(".dash-board.editing").count() == 0
    field = CELL(key) + " .dash-manual [data-field='manual_value']"
    assert pg.input_value(field) == "2"
    assert pg.get_attribute(field, "aria-label") == "Value of Chapters written"
    commit(pg, field, "4,5")
    pg.wait_for_function(f"document.querySelector(\"[data-key='{key}'] svg.dash-gauge\").getAttribute('aria-label').includes('4.5 of 6')")
    assert pg.writes == [("PUT", f"dashboards/thesis/widgets/{w['id']}", {"manual_value": 4.5})]
    # the home area offers it too
    pg.evaluate("location.hash = '#/'")
    pg.wait_for_selector(".panel-dashboard .dash-board[data-ready='1']")
    pg.click(".panel-dashboard [data-dash='thesis']")
    assert pg.input_value(".panel-dashboard " + CELL(key) + " [data-field='manual_value']") == "4.5"
    assert real_problems(pg) == []


# ---- dates: plan vs project data --------------------------------------------------------------------------

def test_time_used_widget_says_dates_come_from_the_plan(browser, base):
    pg = open_page(browser, base, "#/dashboard/thesis")
    edit_on(pg)
    ctl = CELL("time_used") + " .dash-ctl"
    pg.wait_for_function(f"document.querySelector(\"{ctl} .dash-ctl-source\")?.textContent === 'The dates come from the plan.'")
    assert pg.locator(f"{ctl} input[type='date'], {ctl} [data-field='start'], {ctl} [data-field='end']").count() == 0
    for key in ("days_left", "deadline", "start"):
        assert pg.text_content(CELL(key) + " .dash-ctl-source") == "The dates come from the plan."
    assert pg.text_content(CELL("schedule_performance") + " .dash-ctl-source") == "This value comes from the plan."
    # the Project data card says the plan's dates win while the plan exists
    assert "plan's dates" in pg.inner_text(".dash-project .dash-pd-plan")
    assert real_problems(pg) == []


def test_date_settings_for_time_used_drive_the_gauge(browser, base_noplan):
    pg = open_page(browser, base_noplan, "#/dashboard/thesis")
    pg.wait_for_selector(".dash-project .dash-pd-field[data-key='start']")
    assert pg.text_content(W("time_used") + " .dash-hint") == "Set start and end date"
    edit_on(pg)
    pg.wait_for_function("document.querySelector(\"[data-key='time_used'] .dash-ctl-source\")?.textContent.includes('Project data')")
    assert pg.locator(".dash-project .dash-pd-plan").count() == 0
    n = len(pg.dash_gets)
    commit(pg, ".dash-pd-field[data-key='start'] input", "01.10.2026")
    commit(pg, ".dash-pd-field[data-key='end'] input", "2026-12-01")
    # 39 of 61 days used on 09.11.2026
    pg.wait_for_function("document.querySelector(\"[data-key='time_used'] svg.dash-gauge\").getAttribute('aria-label').includes('63.9 percent')")
    assert len(pg.dash_gets) >= n + 2  # each save re-fetches the dashboards
    assert pg.input_value(".dash-pd-field[data-key='end'] input") == "01.12.2026"  # shown as DD.MM.YYYY
    assert pg.writes == [("PUT", "project-data", {"start": "01.10.2026"}), ("PUT", "project-data", {"end": "2026-12-01"})]
    assert real_problems(pg) == []


# ---- project data card ------------------------------------------------------------------------------------

def test_project_data_card_saves_only_the_changed_key_and_restores_on_error(browser, base):
    pg = open_page(browser, base, "#/dashboard/thesis")
    card = ".dash-project"
    pg.wait_for_selector(card + " .dash-pd-field[data-key='format_notes']")
    names = pg.eval_on_selector_all(card + " .dash-pd-field", "fs => fs.map(f => f.dataset.key)")
    assert names == ["title", "start", "end", "target_papers", "chapters_planned", "word_target", "supervisor",
                     "meetings_planned", "format_notes"]
    assert "never sent to a model" in pg.inner_text(card + " .dash-pd-hint")
    assert pg.get_attribute(card + " .dash-pd-field[data-key='start'] input", "placeholder") == "DD.MM.YYYY"
    commit(pg, card + " .dash-pd-field[data-key='title'] input", "LP-based MPC")
    commit(pg, card + " .dash-pd-field[data-key='start'] input", "05.10.2026")
    commit(pg, card + " .dash-pd-field[data-key='end'] input", "26.02.2027")
    pg.wait_for_function("document.querySelector(\".dash-pd-field[data-key='end'] .dash-pd-msg\").textContent === 'Saved.'")
    assert pg.writes == [("PUT", "project-data", {"title": "LP-based MPC"}), ("PUT", "project-data", {"start": "05.10.2026"}),
                         ("PUT", "project-data", {"end": "26.02.2027"})]
    # an end before the start: the server's plain message beside the field, the old value restored
    commit(pg, card + " .dash-pd-field[data-key='end'] input", "01.09.2026")
    msg = card + " .dash-pd-field[data-key='end'] .dash-pd-msg"
    pg.wait_for_function(f"document.querySelector(\"{msg}\").textContent === 'The end date must be after the start date.'")
    assert pg.input_value(card + " .dash-pd-field[data-key='end'] input") == "26.02.2027"
    commit(pg, card + " .dash-pd-field[data-key='word_target'] input", "-5")
    wmsg = card + " .dash-pd-field[data-key='word_target'] .dash-pd-msg"
    pg.wait_for_function(f"document.querySelector(\"{wmsg}\").textContent.includes('a number of 0 or more')")
    assert pg.input_value(card + " .dash-pd-field[data-key='word_target'] input") == ""
    values = {f["key"]: f["value"] for f in api(base, "GET", "project-data")["fields"]}
    assert (values["end"], values["word_target"], values["title"]) == ("2027-02-26", None, "LP-based MPC")
    # a failed save (server down) rolls back with a plain message too
    pg.route(PD_API, lambda r: r.abort())
    commit(pg, card + " .dash-pd-field[data-key='supervisor'] input", "Prof. X")
    smsg = card + " .dash-pd-field[data-key='supervisor'] .dash-pd-msg"
    pg.wait_for_function(f"document.querySelector(\"{smsg}\").textContent.includes('Could not reach the server')")
    assert pg.input_value(card + " .dash-pd-field[data-key='supervisor'] input") == ""
    assert real_problems(pg) == []


def test_custom_field_add_and_delete(browser, base):
    pg = open_page(browser, base, "#/dashboard/thesis")
    card = ".dash-project"
    pg.wait_for_selector(card + " .dash-pd-field[data-key='title']")
    assert pg.locator(card + " .dash-pd-delete").count() == 0  # built-in fields cannot be deleted
    pg.fill(card + " .dash-pd-new-label", "Defence date")
    pg.select_option(card + " .dash-pd-new-type", "date")
    pg.click(card + " .dash-pd-add")
    field = card + " .dash-pd-field[data-key='custom_defence_date']"
    pg.wait_for_selector(field)
    assert pg.text_content(field + " .dash-pd-label") == "Defence date"
    assert pg.input_value(card + " .dash-pd-new-label") == ""
    commit(pg, field + " input", "01.03.2027")
    pg.wait_for_function(f"document.querySelector(\"{field} .dash-pd-msg\").textContent === 'Saved.'")
    # a duplicate name: the server's plain message
    pg.fill(card + " .dash-pd-new-label", "supervisor")
    pg.click(card + " .dash-pd-add")
    pg.wait_for_function("document.querySelector('.dash-pd-new-msg').textContent.includes('already exists')")
    pg.click(field + " .dash-pd-delete")
    assert pg.locator(field).count() == 1
    pg.click(field + " .dash-confirm-yes")
    pg.wait_for_selector(field, state="detached")
    assert pg.writes == [("POST", "project-data/fields", {"label": "Defence date", "type": "date"}),
                         ("PUT", "project-data", {"custom_defence_date": "01.03.2027"}),
                         ("POST", "project-data/fields", {"label": "supervisor", "type": "date"}),
                         ("DELETE", "project-data/fields/custom_defence_date", None)]
    assert real_problems(pg) == []


def test_project_data_card_on_the_home_area(browser, base):
    pg = open_page(browser, base, "#/")
    pg.click(".panel-dashboard [data-dash='thesis']")
    card = ".panel-dashboard .dash-project"
    pg.wait_for_selector(card)
    assert pg.locator(".panel-dashboard [data-dash='research']").count() == 1
    if pg.get_attribute(card, "open") is None:
        pg.click(card + " summary")
    commit(pg, card + " .dash-pd-field[data-key='target_papers'] input", "40")
    pg.wait_for_function("document.querySelector(\".panel-dashboard .dash-pd-field[data-key='target_papers'] .dash-pd-msg\").textContent === 'Saved.'")
    pg.click(".panel-dashboard [data-dash='research']")
    assert pg.locator(card).count() == 0  # the card belongs to the Thesis dashboard
    pg.wait_for_function("document.querySelector(\".panel-dashboard [data-key='reading_target'] svg.dash-gauge\").getAttribute('aria-label').includes('0 of 40')")
    assert real_problems(pg) == []


# ---- reset, failures, validation ----------------------------------------------------------------------------

def test_reset_dashboard_confirmation_keeps_manual_widgets(browser, base):
    w = add_manual(base, label="Words written", unit="words", value=8000, target=12000)
    api(base, "PUT", f"dashboards/thesis/widgets/{_id(base, 'thesis', 'progress')}", {"visible": False})
    pg = open_page(browser, base, "#/dashboard/thesis")
    edit_on(pg)
    assert pg.locator(CELL("progress")).count() == 0
    pg.click(".dash-edit-strip .dash-reset")
    confirm = ".dash-edit-strip .dash-confirm"
    pg.wait_for_selector(confirm)
    assert "manual widgets stay" in pg.inner_text(confirm)
    assert pg.evaluate("document.activeElement.classList.contains('dash-confirm-no')")
    pg.keyboard.press("Escape")  # Escape cancels; nothing was sent
    pg.wait_for_selector(confirm, state="detached")
    assert pg.evaluate("document.activeElement.classList.contains('dash-reset')")
    pg.click(".dash-edit-strip .dash-reset")
    pg.click(".dash-edit-strip .dash-confirm-no")
    pg.wait_for_selector(confirm, state="detached")
    assert pg.writes == []
    pg.click(".dash-edit-strip .dash-reset")
    pg.click(".dash-edit-strip .dash-confirm-yes")
    pg.wait_for_selector(CELL("progress"))
    assert pg.writes == [("POST", "dashboards/thesis/reset", None)]
    assert pg.locator(CELL(w["key"])).count() == 1
    assert real_problems(pg) == []


def test_failed_save_rolls_back_with_a_plain_message(browser, base):
    pg = open_page(browser, base)
    edit_on(pg)
    ctl = CELL("reading_target") + " .dash-ctl"
    pg.route(re.compile(r".*/api/v1/dashboards/research/widgets/\d+$"), lambda r: r.fulfill(status=500, body="boom"))
    commit(pg, ctl + " [data-field='label']", "Broken")
    msg = CELL("reading_target") + " .dash-msg"
    pg.wait_for_selector(msg)
    assert pg.text_content(msg).strip() == "Something went wrong. Please try again."
    assert pg.get_attribute(msg, "role") == "alert"
    assert pg.input_value(ctl + " [data-field='label']") == ""
    assert pg.text_content(W("reading_target") + " .dash-title") == "Reading target"
    pg.unroute(re.compile(r".*/api/v1/dashboards/research/widgets/\d+$"))
    pg.route(re.compile(r".*/api/v1/dashboards/research/widgets/\d+/move$"), lambda r: r.abort())
    pg.click(CELL("reading_target") + " [data-act='later']")
    pg.wait_for_function("document.querySelector(\"[data-key='reading_target'] .dash-msg, .dash-cell[data-key='reading_target'] .dash-msg\")?.textContent.includes('Could not reach the server')")
    assert keys(pg, "gauges")[0] == "reading_target"
    # the next good save clears the message
    commit(pg, ctl + " [data-field='label']", "Fine")
    pg.wait_for_function("document.querySelector(\"[data-key='reading_target'] .dash-title\").textContent === 'Fine'")
    assert pg.locator(CELL("reading_target") + " .dash-msg").count() == 0
    assert real_problems(pg) == []


def test_validation_messages_are_shown_plainly(browser, base):
    pg = open_page(browser, base)
    edit_on(pg)
    ctl = CELL("reading_target") + " .dash-ctl"
    commit(pg, ctl + " [data-field='scale_min']", "200")
    msg = CELL("reading_target") + " .dash-msg"
    pg.wait_for_selector(msg)
    assert pg.text_content(msg).strip() == "The scale minimum must be smaller than the scale maximum."
    assert pg.input_value(ctl + " [data-field='scale_min']") == "0"
    commit(pg, ctl + " [data-field='label']", "x" * 41)
    pg.wait_for_function(f"document.querySelector(\"{msg}\").textContent.includes('1 to 40 characters')")
    # a word in a number field is refused before any request
    n = len(pg.writes)
    commit(pg, ctl + " [data-field='target']", "lots")
    pg.wait_for_function(f"document.querySelector(\"{msg}\").textContent === 'Type a number, or leave it empty.'")
    assert len(pg.writes) == n and pg.input_value(ctl + " [data-field='target']") == ""
    # the manual form keeps its values and shows the message in the dialog
    pg.click(".dash-edit-strip .dash-add")
    form = "dialog[open] form.dash-manual-form"
    pg.fill(form + " [name='label']", "Meetings")
    pg.fill(form + " [name='target']", "-1")
    pg.click(form + " .dash-manual-add")
    pg.wait_for_function("document.querySelector('dialog[open] .dash-form-msg').textContent.includes('above 0')")
    assert pg.input_value(form + " [name='label']") == "Meetings"
    pg.fill(form + " [name='label']", "")
    pg.fill(form + " [name='target']", "")
    pg.click(form + " .dash-manual-add")
    pg.wait_for_function("document.querySelector('dialog[open] .dash-form-msg').textContent === 'Type a name.'")
    assert real_problems(pg) == []


def test_dialog_focus_and_escape(browser, base):
    pg = open_page(browser, base)
    edit_on(pg)
    pg.focus(".dash-edit-strip .dash-add")
    pg.keyboard.press("Enter")
    pg.wait_for_selector("dialog.dash-dialog[open]")
    assert pg.evaluate("!!document.activeElement.closest('dialog.dash-dialog')")
    for _ in range(40):  # Tab never leaves the open dialog
        pg.keyboard.press("Tab")
        assert pg.evaluate("!!document.activeElement.closest('dialog.dash-dialog')")
    for _ in range(5):
        pg.keyboard.press("Shift+Tab")
        assert pg.evaluate("!!document.activeElement.closest('dialog.dash-dialog')")
    pg.keyboard.press("Escape")
    pg.wait_for_selector("dialog.dash-dialog", state="detached")
    assert pg.evaluate("document.activeElement.classList.contains('dash-add')")
    # the close button works as well, and focus comes back again
    pg.keyboard.press("Enter")
    pg.click("dialog[open] .dash-dialog-close")
    pg.wait_for_selector("dialog.dash-dialog", state="detached")
    assert pg.evaluate("document.activeElement.classList.contains('dash-add')")
    # visible focus rings on the new controls
    pg.focus(CELL("reading_target") + " [data-act='later']")
    pg.keyboard.press("Shift+Tab")
    pg.keyboard.press("Tab")
    ring = pg.evaluate("getComputedStyle(document.activeElement).outlineStyle")
    assert ring == "solid"
    assert real_problems(pg) == []


def test_hostile_text_is_escaped(browser, base):
    w = add_manual(base, label=HOSTILE[:40], unit="<b>u</b>", value=1, target=None)
    api(base, "PUT", f"dashboards/thesis/widgets/{w['id']}", {"manual_note": HOSTILE})
    api(base, "POST", "project-data/fields", {"label": HOSTILE[:40], "type": "text"})
    pg = open_page(browser, base, "#/dashboard/thesis")
    pg.wait_for_selector(".dash-project .dash-pd-field:nth-child(10)")
    edit_on(pg)
    assert pg.text_content(W(w["key"]) + " .dash-title") == HOSTILE[:40]
    assert pg.text_content(W(w["key"]) + " .dash-hint") == HOSTILE
    assert HOSTILE[:40] in pg.inner_text(".dash-project")
    assert pg.input_value(CELL(w["key"]) + " [data-field='label']") == HOSTILE[:40]
    pg.click(".dash-edit-strip .dash-add")
    assert pg.locator("img").count() == 0 and pg.locator(".dash-board b, dialog b").count() == 0
    assert pg.evaluate("window.__pwned") is None
    assert real_problems(pg) == []


# ---- words, names, scans ----------------------------------------------------------------------------------

NAMELESS = """(scope) => [...document.querySelectorAll(scope)].flatMap(root =>
  [...root.querySelectorAll('button, input, select, textarea, summary, a[href]')]).filter(e => {
    const lab = e.getAttribute('aria-label') || (e.labels && [...e.labels].map(l => l.textContent).join(' ')) ||
      (e.tagName === 'BUTTON' || e.tagName === 'SUMMARY' ? e.textContent : '');
    return !lab || !lab.trim(); }).map(e => e.outerHTML.slice(0, 120))"""
NAMES = """(scope) => [...document.querySelectorAll(scope)].flatMap(root =>
  [...root.querySelectorAll('button, input, select, summary')]).map(e => e.getAttribute('aria-label') ||
    (e.labels && [...e.labels].map(l => l.textContent).join(' ')) || e.textContent.trim())"""


def test_all_new_controls_have_accessible_names_in_both_languages(browser, base):
    add_manual(base)
    api(base, "POST", "project-data/fields", {"label": "Defence date", "type": "date"})
    for lang in ("en", "de"):
        pg = open_page(browser, base, "#/dashboard/thesis", lang=lang)
        pg.wait_for_selector(".dash-project .dash-pd-delete")
        edit_on(pg)
        pg.click(".dash-edit-strip .dash-reset")  # the confirmation step's buttons are named too
        assert pg.evaluate(NAMELESS, ".dash-page") == []
        names = " | ".join(pg.evaluate(NAMES, ".dash-page"))
        pg.keyboard.press("Escape")
        pg.click(".dash-edit-strip .dash-add")
        pg.wait_for_selector("dialog.dash-dialog[open]")
        assert pg.evaluate(NAMELESS, "dialog.dash-dialog") == []
        names += " | " + " | ".join(pg.evaluate(NAMES, "dialog.dash-dialog"))
        if lang == "en":
            for w in ("Edit dashboard", "Move Time used earlier", "Move Time used later", "Hide Time used",
                      "Reset Time used to its defaults", "Show Time used as a gauge", "Label of Time used",
                      "Target of Time used", "Value of Chapters written", "Note of Chapters written",
                      "Delete Chapters written", "Add widget", "Reset dashboard", "Yes, reset", "Delete field Defence date",
                      "New field name", "Add field", "Add Reading target", "Add manual KPI", "Close"):
                assert w in names, w
        else:
            for w in ("Übersicht bearbeiten", "Zeit verbraucht nach vorn", "Zeit verbraucht ausblenden",
                      "Bezeichnung von Zeit verbraucht", "Wert von Chapters written", "Kennzahl hinzufügen",
                      "Übersicht zurücksetzen", "Ja, zurücksetzen", "Feld Defence date löschen", "Name des neuen Feldes",
                      "Leseziel hinzufügen", "Eigene Kennzahl hinzufügen", "Schließen", "Startdatum"):
                assert w in names, w
            for w in ("Move ", "Hide ", "Add field", "Reset dashboard"):
                assert w not in names, w
            assert "Projektdaten" in pg.inner_text(".dash-project summary")
        assert real_problems(pg) == []


def test_no_console_errors(browser, base):
    pg = open_page(browser, base, "#/")
    edit_on(pg, ".panel-dashboard .dash-bar")
    pg.click(".panel-dashboard [data-dash='thesis']")
    pg.wait_for_selector(".panel-dashboard .dash-project")
    pg.click(".panel-dashboard .dash-edit-strip .dash-add")
    pg.keyboard.press("Escape")
    pg.click(".panel-dashboard .dash-edit-toggle")
    pg.evaluate("location.hash = '#/dashboard/thesis'")
    pg.wait_for_selector(".dash-page .dash-board[data-ready='1']")
    edit_on(pg, ".dash-page")
    pg.click(".dash-page " + CELL("deadline") + " [data-act='later']")
    pg.wait_for_function("document.querySelector('.dash-page .dash-group[data-group=readouts] .dash-cell:nth-child(2)').dataset.key === 'deadline'")
    pg.evaluate("document.documentElement.lang = 'de'")
    pg.wait_for_function("document.querySelector('.dash-edit-toggle').getAttribute('aria-label') === 'Übersicht bearbeiten'")
    assert pg.problems == []


def test_two_colour_and_token_scans_stay_green():
    for f in NEW_FILES:
        text = f.read_text(encoding="utf-8")
        for bad in ("innerHTML", "insertAdjacentHTML", "outerHTML", "localStorage", "sessionStorage", "eval("):
            assert bad not in text, (f.name, bad)
        assert not EMOJI.search(text), f.name
        assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", text), f.name
    css = re.sub(r"/\*.*?\*/", "", (STATIC / "css" / "panel.css").read_text(encoding="utf-8"), flags=re.S)
    rules = re.findall(r"([^{}]*\.dash-[^{}]*)\{([^}]*)\}", css)
    edit_rules = [s for s, _ in rules if re.search(r"\.dash-(ctl|edit|cell|dialog|cat|manual|project|pd|confirm|msg)", s)]
    assert len(edit_rules) >= 10
    for sel, body in rules:
        for v in re.findall(r"var\((--[\w-]+)", body):
            assert v.startswith("--panel-") or v in ("--border-width", "--focus-width", "--focus-offset", "--radius-pill") \
                or v.startswith("--space-") or v.startswith("--fs-") or v == "--line-height-tight", (sel, v)
        assert not re.search(r"--(ok|warn|lock|rec)-", body), sel
    focus = " ".join(s for s, _ in rules if ":focus-visible" in s)
    for cls in (".dash-ctl", ".dash-edit-strip", ".dash-dialog", ".dash-project", ".dash-manual"):
        assert cls in focus, cls


# ---- review fixes: drafts, slow saves, focus, messages beside their field, confirmation across redraws -------

def refresh_with_new_data(pg, base, how="focus"):
    """Change another widget on the server, then let the page refresh: the board is redrawn."""
    wid = _id(base, "research", "answers")
    api(base, "PUT", f"dashboards/research/widgets/{wid}", {"label": "Answers " + str(len(pg.dash_gets))})
    n = len(pg.dash_gets)
    if how == "focus":
        pg.evaluate("window.dispatchEvent(new Event('focus'))")
    else:
        pg.evaluate("import('/static/js/store.js').then(m => m.set({ jobsFinished: Date.now() }))")
    for _ in range(100):
        if len(pg.dash_gets) > n:
            break
        pg.wait_for_timeout(30)
    pg.wait_for_function("[...document.querySelectorAll(\"[data-key='answers'] .dash-title\")].some(t => t.textContent.startsWith('Answers '))")


def test_a_redraw_keeps_drafts_and_never_saves_them(browser, base):
    pg = open_page(browser, base)
    edit_on(pg)
    label = CELL("reading_target") + " [data-field='label']"
    pg.click(label)
    pg.keyboard.type("My lab")
    refresh_with_new_data(pg, base, "focus")
    assert pg.input_value(label) == "My lab"
    assert pg.evaluate("document.activeElement.dataset.field") == "label"
    assert pg.evaluate("document.activeElement.selectionStart") == 6
    pg.keyboard.type("el")  # typing goes on where it was
    refresh_with_new_data(pg, base, "job")
    assert pg.input_value(label) == "My label"
    smin = CELL("reading_target") + " [data-field='scale_min']"
    pg.fill(smin, "-")
    refresh_with_new_data(pg, base, "focus")
    assert pg.input_value(smin) == "-"
    assert pg.input_value(label) == "My label"  # a draft that lost the focus is kept too
    assert pg.writes == []  # nothing typed was saved by a redraw
    assert real_problems(pg) == []


def test_typing_during_a_slow_save_is_kept(browser, base):
    pg = open_page(browser, base)
    edit_on(pg)
    held = []
    pg.route(re.compile(r".*/api/v1/dashboards/research/widgets/\d+$"), lambda r: held.append(r))
    commit(pg, CELL("reading_target") + " [data-field='label']", "Slow")
    for _ in range(100):
        if held:
            break
        pg.wait_for_timeout(30)
    target = CELL("reading_target") + " [data-field='target']"
    pg.click(target)
    pg.keyboard.type("7")
    held.pop().fallback()  # on to the recording route
    pg.wait_for_function("document.querySelector(\"[data-key='reading_target'] .dash-title\").textContent === 'Slow'")
    assert pg.input_value(target) == "7" and pg.evaluate("document.activeElement.dataset.field") == "target"
    pg.unroute(re.compile(r".*/api/v1/dashboards/research/widgets/\d+$"))
    pg.keyboard.press("Enter")
    wait_writes(pg, 2)
    assert [w[2] for w in pg.writes] == [{"label": "Slow"}, {"target": 7}]
    assert real_problems(pg) == []


def test_project_field_second_edit_during_a_slow_save_is_not_lost(browser, base):
    pg = open_page(browser, base, "#/dashboard/thesis")
    title = ".dash-pd-field[data-key='title'] input"
    pg.wait_for_selector(title)
    held = []
    pg.route(PD_API, lambda r: held.append(r) if r.request.method == "PUT" else r.continue_())
    commit(pg, title, "First")
    for _ in range(100):
        if held:
            break
        pg.wait_for_timeout(30)
    commit(pg, title, "Second")
    pg.wait_for_timeout(100)
    assert len(held) == 1  # one at a time
    held.pop().continue_()
    for _ in range(100):  # the queued edit follows, with the latest text
        if held:
            break
        pg.wait_for_timeout(30)
    assert pg.input_value(title) == "Second"  # the first answer did not overwrite the newer text
    held.pop().continue_()
    pg.wait_for_function("document.querySelector(\".dash-pd-field[data-key='title'] .dash-pd-msg\").textContent === 'Saved.'")
    assert pg.input_value(title) == "Second"
    assert {f["key"]: f["value"] for f in api(base, "GET", "project-data")["fields"]}["title"] == "Second"
    assert real_problems(pg) == []


def test_focus_after_hide_reset_and_delete_is_never_lost(browser, base):
    w = add_manual(base)
    pg = open_page(browser, base, "#/dashboard/thesis")
    edit_on(pg)
    first = keys(pg, "gauges")[:2]
    pg.focus(CELL(first[0]) + " [data-act='hide']")
    pg.keyboard.press("Enter")
    pg.wait_for_selector(CELL(first[0]), state="detached")
    assert pg.evaluate("document.activeElement.dataset.act") == "earlier"
    assert pg.evaluate("document.activeElement.closest('.dash-cell').dataset.key") == first[1]
    pg.focus(CELL(w["key"]) + " [data-act='delete']")
    pg.keyboard.press("Enter")
    pg.focus(CELL(w["key"]) + " .dash-confirm-yes")
    pg.keyboard.press("Enter")
    pg.wait_for_selector(CELL(w["key"]), state="detached")
    assert pg.evaluate("document.activeElement !== document.body")
    assert pg.evaluate("document.activeElement.dataset.act") == "earlier"
    pg.click(".dash-edit-strip .dash-reset")
    pg.focus(".dash-edit-strip .dash-confirm-yes")
    pg.keyboard.press("Enter")
    pg.wait_for_selector(CELL(first[0]))
    assert pg.evaluate("document.activeElement.classList.contains('dash-reset')")
    assert real_problems(pg) == []


def test_messages_sit_beside_their_field_and_are_announced_once(browser, base):
    pg = open_page(browser, base)
    edit_on(pg)
    smin = CELL("reading_target") + " [data-field='scale_min']"
    commit(pg, smin, "200")
    msg = CELL("reading_target") + " .dash-msg"
    pg.wait_for_selector(msg)
    assert pg.evaluate(f"document.querySelector(\"{msg}\").closest('label') === document.querySelector(\"{smin}\").closest('label')")
    assert pg.get_attribute(smin, "aria-describedby") == pg.get_attribute(msg, "id")
    assert pg.get_attribute(msg, "role") == "alert"
    pg.wait_for_timeout(1200)  # a redraw right after it appeared keeps the alert; later ones do not repeat it
    commit(pg, CELL("reviewed") + " [data-field='label']", "Checked")  # an unrelated save redraws the board
    pg.wait_for_function("document.querySelector(\"[data-key='reviewed'] .dash-title\").textContent === 'Checked'")
    assert pg.locator(msg).count() == 1 and pg.get_attribute(msg, "role") is None
    assert real_problems(pg) == []


def test_a_redraw_keeps_an_open_delete_confirmation(browser, base):
    w = add_manual(base, kind="research")
    pg = open_page(browser, base)
    edit_on(pg)
    pg.click(CELL(w["key"]) + " [data-act='delete']")
    pg.wait_for_selector(CELL(w["key"]) + " .dash-confirm")
    assert pg.evaluate("document.activeElement.classList.contains('dash-confirm-no')")
    refresh_with_new_data(pg, base, "focus")
    assert pg.locator(CELL(w["key"]) + " .dash-confirm").count() == 1
    assert pg.evaluate("document.activeElement.classList.contains('dash-confirm-no')")
    pg.keyboard.press("Escape")
    pg.wait_for_selector(CELL(w["key"]) + " .dash-confirm", state="detached")
    refresh_with_new_data(pg, base, "focus")
    assert pg.locator(CELL(w["key"]) + " .dash-confirm").count() == 0
    assert pg.writes == []
    assert real_problems(pg) == []


def test_supervisor_meetings_readout_says_where_its_number_comes_from(browser, base):
    pg = open_page(browser, base, "#/dashboard/thesis")
    edit_on(pg)
    assert "supervisor meetings planned" in pg.text_content(CELL("supervisor_meetings") + " .dash-ctl-source")
    assert pg.locator(CELL("supervisor_meetings") + " [data-field='start']").count() == 0
