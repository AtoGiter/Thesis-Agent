"""The task management page #/tasks and the home agenda (spec section 15; task PL2), Playwright headless.

Most tests run against the REAL API (a real app with a temporary database seeded from config/plan_seed.json,
tests/ui_server.py): every save makes a true round trip; `page.route(..., continue_)` only records the requests.
A few tests answer or hold requests on purpose (a failed save, a slow save). The server's "today" is
Settings.plan_today; the PAGE's today (this week, overdue) is the browser clock, fixed with Playwright's clock API."""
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
from thesis_agent.store.db import connect

T = 10_000
STATIC = Path(__file__).parent.parent / "thesis_agent" / "static"
PANEL = STATIC / "js" / "components" / "panel"
NEW_FILES = [STATIC / "js" / "views" / "tasks.js", PANEL / "task-row.js", PANEL / "progress-input.js",
             STATIC / "js" / "views" / "panel.js", PANEL / "words.js", PANEL / "nav.js"]
TODAY = date(2026, 11, 9)  # a Monday inside the seeded plan (week 9-15 Nov 2026)
CLOCK = datetime(2026, 11, 9, 12, 0)
PLAN_API = re.compile(r".*/api/v1/plan(/.*)?$")
LOAD_NOISE = "Failed to load resource"
PAGE = ".tasks-page[data-ready='1']"


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def _serve(tmp_path, papers=None):
    db = tmp_path / "t.db"
    if papers:
        conn = connect(db)
        for pid, name in papers.items():
            conn.execute("INSERT INTO papers (id, sha256, path, filename) VALUES (?,?,?,?)",
                         (pid, f"s{pid}", f"/p/{name}", name))
        conn.commit()
        conn.close()
    s = Settings(db_path=db, cache_dir=tmp_path / "c", plan_today=TODAY)
    url, server, _ = serve(s, voice_service=FakeVoice())
    return url, server


@pytest.fixture
def base(tmp_path):
    url, server = _serve(tmp_path)
    yield url
    server.should_exit = True


@pytest.fixture
def base_papers(tmp_path):
    url, server = _serve(tmp_path, papers={5: "kiln_study.pdf", 9: "battery_storage.pdf"})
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


def open_page(browser, base, hash_="#/tasks", clock=CLOCK, lang=None, before=None, wait=PAGE):
    ctx = browser.new_context(viewport={"width": 1300, "height": 1000}, reduced_motion="reduce")
    CONTEXTS.append(ctx)
    pg = ctx.new_page()
    pg.set_default_timeout(T)
    if clock:
        pg.clock.set_fixed_time(clock)
    pg.problems, pg.writes, pg.gets, pg.urls = [], [], [], []
    pg.on("console", lambda m: pg.problems.append(m.text) if m.type == "error" else None)
    pg.on("pageerror", lambda e: pg.problems.append(str(e)))
    pg.on("request", lambda r: pg.urls.append(r.url))

    def record(route):
        r = route.request
        path = r.url.split("/api/v1/")[1]
        if r.method == "GET":
            pg.gets.append(path)
        else:
            pg.writes.append((r.method, path, json.loads(r.post_data) if r.post_data else None))
        route.fallback()
    pg.route(PLAN_API, record)
    if before:
        before(pg)
    pg.goto(base + "/" + hash_)
    if wait:
        pg.wait_for_selector(wait)
    if lang:
        pg.evaluate(f"document.documentElement.lang = '{lang}'")
    return pg


def real_problems(pg):
    return [p for p in pg.problems if LOAD_NOISE not in p]


def api(base, method, path, body=None):
    r = httpx.request(method, base + "/api/v1/" + path, json=body)
    assert r.status_code == 200, r.text
    return r.json()


def task(base, code):
    return next(t for t in api(base, "GET", "plan")["tasks"] if t["code"] == code)


def ROW(code):
    return f"tr.tasks-row[data-code='{code}']"


def rows(pg):
    return pg.eval_on_selector_all("tr.tasks-row", "rs => rs.map(r => r.dataset.code)")


def kpi(pg, key):
    return pg.inner_text(f".tasks-kpi[data-kpi='{key}'] .tasks-kpi-num").strip()


def fmt(v):
    """Python twin of the page's number format (en): no trailing .0, '–' for None."""
    if v is None:
        return "–"
    return str(int(v)) if float(v).is_integer() else str(v)


def wait_for(pg, fn, what="condition"):
    for _ in range(200):
        if fn():
            return
        pg.wait_for_timeout(25)
    raise AssertionError("timed out waiting for " + what)


def writes_to(pg, part):
    return [w for w in pg.writes if part in w[1]]


def expected_focus(tasks, today):
    """The rule the page uses (this week = Monday-Sunday of `today`): open tasks that are overdue, overlap the
    week, or are free tasks without any date. Plan order."""
    mon = today - timedelta(days=today.weekday())
    sun = mon + timedelta(days=6)
    out = []
    for t in tasks:
        if t["status"] == "done":
            continue
        first, last = t["start"] or t["end"], t["end"] or ("9999-12-31" if t["start"] else None)
        overdue = bool(t["end"]) and t["end"] < today.isoformat()
        week = bool(first) and first <= sun.isoformat() and last >= mon.isoformat()
        if overdue or week or not first:
            out.append(t["code"])
    return out


def commit(pg, sel, text):
    pg.fill(sel, text)
    pg.press(sel, "Enter")


def focus_fid(pg):
    return pg.evaluate("document.activeElement === document.body ? 'BODY' : (document.activeElement.dataset.fid || document.activeElement.className)")


# ---- the list -----------------------------------------------------------------------------------------------

def test_tasks_page_lists_plan_and_free_tasks(browser, base):
    api(base, "POST", "plan/tasks", {"code": "T1", "kind": "note", "name_en": "Ask the plant about meter data"})
    pg = open_page(browser, base)
    codes = rows(pg)
    assert len(codes) == 28 and codes[:3] == ["A1", "A2", "A3"] and codes[-1] == "T1"
    heads = pg.eval_on_selector_all(".tasks-table thead th", "ths => ths.map(t => t.textContent.trim())")
    assert heads[:8] == ["No.", "Task", "Phase", "Start", "End", "Status", "Progress", "Notes"]
    a1 = ROW("A1")
    assert pg.inner_text(a1 + " .tasks-code").strip() == "A1"
    assert pg.inner_text(a1 + " .tasks-name").startswith("Define the topic")
    assert pg.inner_text(a1 + " .tasks-plate").strip() == "A"
    assert pg.inner_text(a1 + " .tasks-start").strip() == "05.10.2026" and pg.inner_text(a1 + " .tasks-end").strip() == "16.10.2026"
    assert pg.inner_text(a1 + " .tasks-status").strip() == "not started"
    assert pg.input_value(a1 + " input.tasks-num") == "0" and pg.input_value(a1 + " input.tasks-range") == "0"
    t1 = ROW("T1")
    assert pg.get_attribute(t1, "data-kind") == "note" and pg.locator(t1 + " .tasks-plate").count() == 0
    assert pg.get_attribute(t1 + " .tasks-kind", "aria-label") == "Note"
    assert pg.inner_text(t1 + " .tasks-start").strip() == "–"
    # KPI cards from GET /plan/stats
    stats = api(base, "GET", "plan/stats")
    assert kpi(pg, "schedule_performance") == fmt(stats["schedule_performance"])
    assert kpi(pg, "progress") == fmt(stats["progress"]) and kpi(pg, "planned_progress") == fmt(stats["planned_progress"])
    assert kpi(pg, "milestones") == "0 / 7"
    assert kpi(pg, "tasks_done") == fmt(stats["tasks_done"]) and kpi(pg, "time_used") == fmt(stats["time_used"])
    labels = pg.eval_on_selector_all(".tasks-kpi .tasks-kpi-label", "ls => ls.map(l => l.textContent.trim())")
    assert labels == ["Schedule performance", "Progress (actual)", "Progress (planned)", "Milestones met", "Tasks done", "Time used"]
    assert real_problems(pg) == []


def test_route_and_menu_entry(browser, base):
    pg = open_page(browser, base, "#/", wait=".panel-home[data-ready='1']")
    link = pg.locator(".panel-nav a[href='#/tasks']")
    assert link.count() == 1 and link.locator("svg").count() == 1 and link.inner_text().strip() == ""
    assert link.get_attribute("aria-label") == "Tasks page"
    link.focus()
    pg.wait_for_selector(".panel-tip.show")
    assert pg.inner_text(".panel-tip") == "Tasks page"
    link.click()
    pg.wait_for_selector(PAGE)
    assert pg.locator(".tasks-page .panel-nav a[href='#/']").count() == 1  # back home
    assert real_problems(pg) == []


def test_filters_phase_status_this_week_overdue_kind(browser, base):
    api(base, "POST", "plan/tasks/A1/progress", {"progress": 100})
    api(base, "POST", "plan/tasks", {"code": "T1", "kind": "note", "name_en": "Undated note"})
    api(base, "POST", "plan/tasks", {"code": "T2", "kind": "search_topic", "name_en": "Search MPC", "start": "2026-11-10", "end": "2026-11-11"})
    pg = open_page(browser, base)
    pg.select_option("select.tasks-f-phase", "B")
    assert rows(pg) == ["B1", "B2", "B3", "B4", "B5"]
    pg.select_option("select.tasks-f-phase", "")
    pg.select_option("select.tasks-f-status", "done")
    assert rows(pg) == ["A1"]
    pg.select_option("select.tasks-f-status", "todo")
    assert "A1" not in rows(pg) and "B1" in rows(pg)
    pg.select_option("select.tasks-f-status", "")
    pg.click("button.tasks-f-week")
    assert pg.get_attribute("button.tasks-f-week", "aria-pressed") == "true"
    assert rows(pg) == ["B1", "B2", "B3", "B5", "C1", "T2"]
    pg.click("button.tasks-f-week")
    pg.click("button.tasks-f-overdue")
    assert rows(pg) == ["A2", "A3"]  # A1 is done: never overdue
    pg.click("button.tasks-f-overdue")
    pg.select_option("select.tasks-f-kind", "note")
    assert rows(pg) == ["T1"]
    pg.select_option("select.tasks-f-kind", "plan")
    assert len(rows(pg)) == 27
    pg.select_option("select.tasks-f-phase", "C")
    pg.click("button.tasks-f-week")  # filters combine
    assert rows(pg) == ["C1"]
    pg.select_option("select.tasks-f-phase", "F")
    assert rows(pg) == [] and pg.is_visible(".tasks-empty")
    assert real_problems(pg) == []


# ---- saving -------------------------------------------------------------------------------------------------

def test_progress_entry_saves_and_updates_status_and_the_kpi(browser, base):
    pg = open_page(browser, base)
    before = kpi(pg, "progress")
    commit(pg, ROW("B1") + " input.tasks-num", "50")
    pg.wait_for_function("document.querySelector(\"tr[data-code='B1'] .tasks-status\").dataset.status === 'doing'")
    assert pg.inner_text(ROW("B1") + " .tasks-status").strip() == "in progress"
    assert pg.input_value(ROW("B1") + " input.tasks-range") == "50"
    assert task(base, "B1")["progress"] == 50
    stats = api(base, "GET", "plan/stats")
    wait_for(pg, lambda: kpi(pg, "progress") == fmt(stats["progress"]), "the progress KPI")
    assert kpi(pg, "progress") != before and kpi(pg, "schedule_performance") == fmt(stats["schedule_performance"])
    # the slider: arrow keys change the draft only, Enter saves once
    rng = ROW("C1") + " input.tasks-range"
    pg.focus(rng)
    for _ in range(3):
        pg.keyboard.press("ArrowRight")
    assert pg.input_value(ROW("C1") + " input.tasks-num") == "3" and writes_to(pg, "C1") == []
    pg.keyboard.press("Enter")
    wait_for(pg, lambda: task(base, "C1")["progress"] == 3, "C1 saved")
    assert writes_to(pg, "C1") == [("POST", "plan/tasks/C1/progress", {"progress": 3})]
    # out of range: refused before any request, rolled back, said plainly
    commit(pg, ROW("C1") + " input.tasks-num", "150")
    pg.wait_for_selector(".tasks-msg [role=alert], .tasks-msg[role=alert]")
    assert "whole number from 0 to 100" in pg.inner_text(".tasks-msg")
    assert pg.input_value(ROW("C1") + " input.tasks-num") == "3" and len(writes_to(pg, "C1")) == 1
    assert real_problems(pg) == []


def test_progress_edit_sends_one_request_and_refreshes_the_kpis(browser, base):
    pg = open_page(browser, base)
    stats_gets = lambda: len([g for g in pg.gets if g.startswith("plan/stats")])
    n = stats_gets()
    assert kpi(pg, "progress") == "0"
    commit(pg, ROW("A1") + " input.tasks-num", "40")
    wait_for(pg, lambda: kpi(pg, "progress") != "0", "the KPI refresh")
    pg.wait_for_timeout(300)
    assert pg.writes == [("POST", "plan/tasks/A1/progress", {"progress": 40})]
    assert stats_gets() > n
    assert kpi(pg, "progress") == fmt(api(base, "GET", "plan/stats")["progress"])
    # the same value again (Enter, blur) sends nothing
    pg.press(ROW("A1") + " input.tasks-num", "Enter")
    pg.focus(ROW("A1") + " input.tasks-range")
    pg.wait_for_timeout(200)
    assert len(pg.writes) == 1
    assert real_problems(pg) == []


def test_mark_done_sets_100(browser, base):
    pg = open_page(browser, base)
    pg.click(ROW("A2") + " button[data-act='done']")
    pg.wait_for_function("document.querySelector(\"tr[data-code='A2'] .tasks-status\").dataset.status === 'done'")
    assert pg.writes == [("POST", "plan/tasks/A2/progress", {"progress": 100})]
    assert task(base, "A2")["progress"] == 100 and task(base, "A2")["status"] == "done"
    assert pg.input_value(ROW("A2") + " input.tasks-num") == "100"
    assert pg.inner_text(ROW("A2") + " .tasks-status").strip() == "done"
    assert pg.locator(ROW("A2") + " .task-overdue").count() == 0  # done: no longer overdue
    assert pg.is_disabled(ROW("A2") + " button[data-act='done']")
    wait_for(pg, lambda: kpi(pg, "tasks_done") == fmt(api(base, "GET", "plan/stats")["tasks_done"]), "tasks done KPI")
    assert focus_fid(pg) != "BODY"
    assert real_problems(pg) == []


def test_notes_save_on_enter_with_one_put(browser, base):
    pg = open_page(browser, base)
    commit(pg, ROW("B2") + " input.tasks-notes", "  read Camacho ch. 2  ")
    wait_for(pg, lambda: task(base, "B2")["notes"] == "read Camacho ch. 2", "notes saved")
    assert pg.writes == [("PUT", "plan/tasks/B2", {"notes": "read Camacho ch. 2"})]
    pg.focus(ROW("B3") + " input.tasks-num")  # blur with the same text: nothing more
    pg.wait_for_timeout(200)
    assert len(pg.writes) == 1
    pg.fill(ROW("B2") + " input.tasks-notes", "second")
    pg.focus(ROW("B3") + " input.tasks-num")  # blur saves too
    wait_for(pg, lambda: task(base, "B2")["notes"] == "second", "notes saved on blur")
    assert len(pg.writes) == 2
    assert real_problems(pg) == []


def test_unconfirmed_typing_is_never_saved_after_a_refresh(browser, base):
    pg = open_page(browser, base)
    num, notes = ROW("A2") + " input.tasks-num", ROW("B1") + " input.tasks-notes"

    def refresh(progress):
        # the server changes elsewhere, then the page refreshes (window focus): the table is redrawn
        api(base, "POST", "plan/tasks/C2/progress", {"progress": progress})
        pg.evaluate("window.dispatchEvent(new Event('focus'))")
        pg.wait_for_function(f"document.querySelector(\"tr[data-code='C2'] input.tasks-num\").value === '{progress}'")

    pg.click(notes)
    pg.keyboard.type("half")  # typed, not confirmed (no Enter, the field keeps the focus)
    refresh(10)
    assert pg.input_value(notes) == "half" and focus_fid(pg) == "B1:notes"
    assert pg.evaluate("document.activeElement.selectionStart") == 4
    pg.keyboard.type(" done")  # typing goes on where it was
    assert pg.input_value(notes) == "half done"
    pg.keyboard.press("Escape")
    assert pg.writes == []
    pg.reload()
    pg.wait_for_selector(PAGE)
    pg.fill(num, "55")  # focused, typed, not confirmed
    refresh(20)
    assert pg.input_value(num) == "55" and focus_fid(pg) == "A2:num"
    assert pg.input_value(ROW("A2") + " input.tasks-range") == "55"  # the pair stays in step
    assert pg.writes == []
    pg.reload()
    pg.wait_for_selector(PAGE)
    pg.wait_for_timeout(300)
    assert pg.writes == []
    assert task(base, "A2")["progress"] == 0 and task(base, "B1")["notes"] == ""
    assert pg.input_value(num) == "0" and pg.input_value(notes) == ""
    assert real_problems(pg) == []


def test_slow_response_does_not_overwrite_a_newer_edit(browser, base):
    held, release = [], {"on": False}

    def hold(pg):
        def slow(route):
            if route.request.method == "POST" and not release["on"]:
                held.append(route)
            else:
                route.fallback()
        pg.route(re.compile(r".*/api/v1/plan/tasks/A1/progress$"), slow)
    pg = open_page(browser, base, before=hold)
    num = ROW("A1") + " input.tasks-num"
    commit(pg, num, "30")
    wait_for(pg, lambda: len(held) == 1, "the first save")
    commit(pg, num, "60")
    pg.wait_for_timeout(200)
    assert len(held) == 1  # one save at a time, in order
    assert pg.input_value(num) == "60"
    release["on"] = True
    held.pop().fallback()
    wait_for(pg, lambda: len(writes_to(pg, "A1")) == 2, "the second save")
    assert pg.input_value(num) == "60"  # the first answer (30) did not overwrite the newer edit
    wait_for(pg, lambda: task(base, "A1")["progress"] == 60, "stored 60")
    pg.wait_for_function("document.querySelector(\"tr[data-code='A1'] input.tasks-num\").value === '60'")
    assert [w[2] for w in writes_to(pg, "A1")] == [{"progress": 30}, {"progress": 60}]
    assert real_problems(pg) == []


def test_failed_save_rolls_back_plainly(browser, base):
    def fail(pg):
        pg.route(re.compile(r".*/api/v1/plan/tasks/B1/progress$"), lambda r: r.fulfill(
            status=500, content_type="application/json", body=json.dumps({"detail": "boom"})))
        pg.route(re.compile(r".*/api/v1/plan/tasks/B2$"), lambda r: r.fulfill(
            status=422, content_type="application/json", body=json.dumps({"detail": "The notes has at most 2000 characters."})))
    pg = open_page(browser, base, before=fail)
    commit(pg, ROW("B1") + " input.tasks-num", "70")
    pg.wait_for_selector(".tasks-msg [role=alert]")
    assert pg.inner_text(".tasks-msg").strip() == "Not saved: Something went wrong. Please try again."
    assert pg.input_value(ROW("B1") + " input.tasks-num") == "0" and pg.input_value(ROW("B1") + " input.tasks-range") == "0"
    assert pg.get_attribute(ROW("B1") + " .tasks-status", "data-status") == "todo"
    commit(pg, ROW("B2") + " input.tasks-notes", "x")
    pg.wait_for_function("document.querySelector('.tasks-msg').textContent.includes('2000')")
    assert pg.inner_text(".tasks-msg").strip() == "Not saved: The notes has at most 2000 characters."
    assert pg.input_value(ROW("B2") + " input.tasks-notes") == ""
    assert task(base, "B1")["progress"] == 0
    # the message is a reason: a cross symbol and a dashed outline, never a colour
    assert pg.locator(".tasks-msg svg").count() == 1
    assert pg.evaluate("getComputedStyle(document.querySelector('.tasks-msg [role=alert]')).borderTopStyle") == "dashed"
    assert real_problems(pg) == []


def test_undo_button_restores_the_previous_progress(browser, base):
    pg = open_page(browser, base)
    undo = "button.tasks-undo"
    assert pg.is_disabled(undo) and pg.inner_text(undo).strip() == "Undo last change"
    commit(pg, ROW("A1") + " input.tasks-num", "40")
    wait_for(pg, lambda: task(base, "A1")["progress"] == 40, "saved")
    pg.wait_for_selector(undo + ":not([disabled])")
    pg.click(undo)
    pg.wait_for_function("document.querySelector(\"tr[data-code='A1'] input.tasks-num\").value === '0'")
    assert task(base, "A1")["progress"] == 0
    assert ("POST", "plan/undo", None) in pg.writes
    wait_for(pg, lambda: kpi(pg, "progress") == "0", "KPIs after undo")
    pg.wait_for_selector(undo + "[disabled]")
    assert focus_fid(pg) != "BODY"  # the undo button is disabled now: the focus moved to the page heading
    assert real_problems(pg) == []


def test_plan_tasks_cannot_be_deleted_free_tasks_can(browser, base):
    api(base, "POST", "plan/tasks", {"code": "T1", "kind": "note", "name_en": "First note"})
    api(base, "POST", "plan/tasks", {"code": "T2", "kind": "note", "name_en": "Second note"})
    pg = open_page(browser, base)
    assert pg.locator("tr.tasks-row[data-kind='plan'] button[data-act='delete']").count() == 0
    assert pg.locator("tr.tasks-row:not([data-kind='plan']) button[data-act='delete']").count() == 2
    pg.click(ROW("T1") + " button[data-act='delete']")
    assert pg.evaluate("document.activeElement.classList.contains('dash-confirm-no')")  # Cancel first
    pg.keyboard.press("Escape")
    assert focus_fid(pg) == "T1:delete" and pg.writes == []
    pg.click(ROW("T1") + " button[data-act='delete']")
    pg.click(ROW("T1") + " .dash-confirm-yes")
    pg.wait_for_selector(ROW("T1"), state="detached")
    assert pg.writes == [("DELETE", "plan/tasks/T1", None)]
    assert "T1" not in [t["code"] for t in api(base, "GET", "plan")["tasks"]]
    assert focus_fid(pg) not in ("BODY", None, "")
    assert real_problems(pg) == []


def test_add_and_delete_free_task_and_link_a_paper(browser, base_papers):
    pg = open_page(browser, base_papers)
    pg.select_option(".tasks-add select[name=kind]", "search_topic")
    assert pg.is_disabled(".tasks-add select[name=paper]")  # a paper link only for "read a paper"
    pg.fill(".tasks-add input[name=title]", "Search rolling horizon MPC")
    pg.fill(".tasks-add input[name=start]", "2026-11-10")
    pg.fill(".tasks-add input[name=end]", "2026-11-12")
    pg.click(".tasks-add button[type=submit]")
    pg.wait_for_selector("tr.tasks-row[data-kind='search_topic']")
    added = [t for t in api(base_papers, "GET", "plan")["tasks"] if t["kind"] == "search_topic"]
    assert len(added) == 1 and added[0]["name_en"] == "Search rolling horizon MPC"
    assert (added[0]["start"], added[0]["end"], added[0]["paper_id"]) == ("2026-11-10", "2026-11-12", None)
    assert pg.input_value(".tasks-add input[name=title]") == "" and focus_fid(pg) == "add:title"
    # a title is needed (or a paper)
    pg.click(".tasks-add button[type=submit]")
    assert "Type a title" in pg.inner_text(".tasks-add .tasks-form-msg")
    code = added[0]["code"]
    pg.click(ROW(code) + " button[data-act='delete']")
    pg.click(ROW(code) + " .dash-confirm-yes")
    pg.wait_for_selector(ROW(code), state="detached")
    assert not [t for t in api(base_papers, "GET", "plan")["tasks"] if t["kind"] == "search_topic"]
    assert real_problems(pg) == []


def test_free_task_links_a_paper_by_number(browser, base_papers):
    pg = open_page(browser, base_papers)
    pg.select_option(".tasks-add select[name=kind]", "read_paper")
    options = pg.eval_on_selector_all(".tasks-add select[name=paper] option", "os => os.map(o => [o.value, o.textContent])")
    assert options == [["", "no paper"], ["5", "5 · kiln_study.pdf"], ["9", "9 · battery_storage.pdf"]]
    pg.select_option(".tasks-add select[name=paper]", "5")
    pg.click(".tasks-add button[type=submit]")  # no title: the file name becomes the title
    pg.wait_for_selector("tr.tasks-row[data-kind='read_paper']")
    t = next(t for t in api(base_papers, "GET", "plan")["tasks"] if t["kind"] == "read_paper")
    assert t["paper_id"] == 5 and t["name_en"] == "kiln_study.pdf"
    link = f"{ROW(t['code'])} a.tasks-paper"
    assert pg.get_attribute(link, "href") == "#/papers/5" and pg.inner_text(link).strip() == "Paper 5"
    assert real_problems(pg) == []


# ---- overdue, this week, the home agenda ----------------------------------------------------------------------

def test_overdue_marker_is_a_shape_not_a_colour(browser, base):
    pg = open_page(browser, base)
    marker = ROW("A2") + " .task-overdue"
    assert pg.locator(marker).count() == 1 and pg.locator(ROW("B1") + " .task-overdue").count() == 0
    assert pg.get_attribute(marker, "aria-label") == "Overdue" and pg.get_attribute(marker, "role") == "img"
    st = pg.evaluate("""([m, a, b]) => { const s = (q) => getComputedStyle(document.querySelector(q));
      const root = getComputedStyle(document.documentElement);
      return { border: s(m).borderTopStyle, borderColour: s(m).borderTopColor, bg: s(m).backgroundColor,
               turn: s(m).transform, rowA: [s(a).color, s(a).backgroundColor], rowB: [s(b).color, s(b).backgroundColor],
               ink: root.getPropertyValue('--panel-ink').trim(), accent: root.getPropertyValue('--panel-accent').trim() }; }""",
                     [marker, ROW("A2"), ROW("B1")])
    assert st["border"] == "solid" and st["bg"] == "rgba(0, 0, 0, 0)" and st["turn"] != "none"  # an outlined diamond
    assert st["rowA"] == st["rowB"]  # the overdue row has the same colours as any other row
    probe = pg.evaluate("""(c) => { const d = document.createElement('i'); d.style.color = c; document.body.append(d);
      const v = getComputedStyle(d).color; d.remove(); return v; }""", st["ink"])
    assert st["borderColour"] == probe  # ink, not the accent
    assert real_problems(pg) == []


def test_this_week_strip_uses_the_page_clock(browser, base):
    api(base, "POST", "plan/tasks", {"code": "T1", "kind": "note", "name_en": "Undated note"})
    plan = api(base, "GET", "plan")["tasks"]
    for clock in (CLOCK, datetime(2026, 12, 1, 12, 0)):
        pg = open_page(browser, base, clock=clock)
        shown = pg.eval_on_selector_all(".tasks-focus li[data-code]", "ls => ls.map(l => l.dataset.code)")
        assert shown == expected_focus(plan, clock.date()), clock
        overdue = pg.eval_on_selector_all(".tasks-focus li[data-code]:has(.task-overdue)", "ls => ls.map(l => l.dataset.code)")
        assert overdue == [c for c in shown if (next(t for t in plan if t["code"] == c)["end"] or "9") < clock.date().isoformat()]
        assert real_problems(pg) == []
    assert expected_focus(plan, CLOCK.date()) == ["A1", "A2", "A3", "B1", "B2", "B3", "B5", "C1", "T1"]


def test_focus_strip_item_takes_the_keyboard_to_its_row(browser, base):
    pg = open_page(browser, base)
    pg.select_option("select.tasks-f-phase", "F")
    pg.click(".tasks-focus li[data-code='B2'] button")
    assert focus_fid(pg) == "B2:num"  # the filter was cleared so the row is there
    assert pg.input_value("select.tasks-f-phase") == ""
    assert real_problems(pg) == []


def test_home_agenda_shows_the_same_open_tasks(browser, base):
    api(base, "POST", "plan/tasks", {"code": "T1", "kind": "read_paper", "name_en": "Read the kiln paper"})
    api(base, "POST", "plan/tasks/B3/progress", {"progress": 100})  # done: not on the agenda
    pg = open_page(browser, base, "#/tasks")
    strip = pg.eval_on_selector_all(".tasks-focus li[data-code]", "ls => ls.map(l => l.dataset.code)")
    pg.evaluate("location.hash = '#/'")
    pg.wait_for_selector(".panel-agenda .agenda-row")
    agenda = pg.eval_on_selector_all(".panel-agenda .agenda-row", "rs => rs.map(r => r.dataset.code)")
    assert agenda == strip == ["A1", "A2", "A3", "B1", "B2", "B5", "C1", "T1"]
    assert all(h == "#/tasks" for h in pg.eval_on_selector_all(".panel-agenda .agenda-row", "rs => rs.map(r => r.getAttribute('href'))"))
    assert pg.locator(".panel-agenda .agenda-row[data-code='A2'] .task-overdue").count() == 1
    assert pg.locator(".panel-agenda .agenda-row[data-code='B1'] .task-overdue").count() == 0
    # symbol rows: a kind symbol, the code and the title as data; the name for screen readers
    t1 = ".panel-agenda .agenda-row[data-code='T1']"
    assert pg.locator(t1 + " svg").count() >= 1 and pg.inner_text(t1 + " [data-data].agenda-title") == "Read the kiln paper"
    assert "Read the kiln paper" in pg.get_attribute(t1, "aria-label")
    assert visible_text(pg, ".panel-home", skip=".dash-board, [data-data]") == ""
    # a change on the tasks page shows on the home agenda
    pg.click(".panel-agenda .agenda-row[data-code='A1']")
    pg.wait_for_selector(PAGE)
    pg.click(ROW("A1") + " button[data-act='done']")
    pg.wait_for_function("document.querySelector(\"tr[data-code='A1'] .tasks-status\").dataset.status === 'done'")
    pg.evaluate("location.hash = '#/'")
    pg.wait_for_selector(".panel-agenda .agenda-row[data-code='A2']")
    assert pg.locator(".panel-agenda .agenda-row[data-code='A1']").count() == 0
    assert real_problems(pg) == []


def test_rest_of_the_panel_still_shows_no_words(browser, base):
    api(base, "POST", "plan/tasks", {"code": "T1", "kind": "note", "name_en": "A note of mine"})
    pg = open_page(browser, base, "#/", wait=".panel-home[data-ready='1']")
    pg.wait_for_selector(".panel-agenda .agenda-row")
    assert visible_text(pg, ".panel-home", skip=".dash-board, [data-data]") == ""
    assert "A note of mine" in visible_text(pg, ".panel-agenda")
    assert pg.get_attribute(".panel-agenda", "aria-label")
    assert not EMOJI.search(pg.inner_text("body"))
    assert real_problems(pg) == []


# ---- text, language, focus, hygiene ---------------------------------------------------------------------------

def test_hostile_text_is_escaped(browser, base):
    api(base, "POST", "plan/tasks", {"code": "T1", "kind": "note", "name_en": HOSTILE, "notes": HOSTILE})
    pg = open_page(browser, base)
    assert pg.inner_text(ROW("T1") + " .tasks-name").strip() == HOSTILE
    assert pg.input_value(ROW("T1") + " input.tasks-notes") == HOSTILE
    assert HOSTILE in pg.inner_text(".tasks-focus")
    pg.click(ROW("T1") + " button[data-act='delete']")
    assert HOSTILE in pg.inner_text(ROW("T1") + " .dash-confirm-q")
    pg.keyboard.press("Escape")
    pg.evaluate("location.hash = '#/'")
    pg.wait_for_selector(".panel-agenda .agenda-row[data-code='T1']")
    assert pg.inner_text(".panel-agenda .agenda-row[data-code='T1'] .agenda-title") == HOSTILE
    assert pg.evaluate("window.__pwned") is None and pg.locator("img[src='x']").count() == 0
    assert real_problems(pg) == []


def test_german_page_words(browser, base):
    pg = open_page(browser, base, lang="de")
    pg.wait_for_function("document.querySelector('.tasks-title').textContent === 'Aufgaben'")
    heads = pg.eval_on_selector_all(".tasks-table thead th", "ths => ths.map(t => t.textContent.trim())")
    assert heads[:8] == ["Nr.", "Aufgabe", "Phase", "Beginn", "Ende", "Status", "Fortschritt", "Notizen"]
    labels = pg.eval_on_selector_all(".tasks-kpi .tasks-kpi-label", "ls => ls.map(l => l.textContent.trim())")
    assert labels == ["Planerfüllung", "Fortschritt (Ist)", "Fortschritt (Plan)", "Meilensteine erreicht",
                      "Aufgaben erledigt", "Zeit verbraucht"]
    assert pg.inner_text(ROW("A1") + " .tasks-name").startswith("Thema abgrenzen")
    assert pg.inner_text(ROW("A1") + " .tasks-status").strip() == "nicht begonnen"
    assert pg.inner_text("button.tasks-f-week").strip() == "Diese Woche" and pg.inner_text("button.tasks-f-overdue").strip() == "Überfällig"
    assert pg.inner_text("button.tasks-undo").strip() == "Letzte Änderung rückgängig"
    assert pg.get_attribute(ROW("A2") + " .task-overdue", "aria-label") == "Überfällig"
    assert pg.get_attribute(ROW("A1") + " input.tasks-num", "aria-label") == "Fortschritt von A1"
    kinds = pg.eval_on_selector_all(".tasks-add select[name=kind] option", "os => os.map(o => o.textContent)")
    assert kinds == ["Paper lesen", "Thema suchen", "Notiz"]
    # a decimal comma in German
    for p in (37, 41, 43, 47):
        api(base, "POST", "plan/tasks/B1/progress", {"progress": p})
        if "." in fmt(api(base, "GET", "plan/stats")["progress"]):
            break
    pg.evaluate("window.dispatchEvent(new Event('focus'))")
    want = fmt(api(base, "GET", "plan/stats")["progress"]).replace(".", ",")
    assert "," in want
    wait_for(pg, lambda: kpi(pg, "progress") == want, "German number")
    pg.evaluate("document.documentElement.lang = 'en'")
    pg.wait_for_function("document.querySelector('.tasks-title').textContent === 'Tasks'")
    assert real_problems(pg) == []


def test_focus_never_falls_to_body(browser, base):
    api(base, "POST", "plan/tasks", {"code": "T1", "kind": "note", "name_en": "Note one"})
    api(base, "POST", "plan/tasks", {"code": "T2", "kind": "note", "name_en": "Note two"})
    pg = open_page(browser, base)
    commit(pg, ROW("A1") + " input.tasks-num", "20")  # after a save the same field keeps the focus
    wait_for(pg, lambda: task(base, "A1")["progress"] == 20, "saved")
    pg.wait_for_timeout(200)
    assert focus_fid(pg) == "A1:num"
    commit(pg, ROW("A3") + " input.tasks-notes", "n")
    wait_for(pg, lambda: task(base, "A3")["notes"] == "n", "notes saved")
    pg.wait_for_timeout(200)
    assert focus_fid(pg) == "A3:notes"
    pg.focus(ROW("A2") + " button[data-act='done']")
    pg.keyboard.press("Enter")  # done: the button becomes disabled; the focus moves to the row's number field
    pg.wait_for_function("document.querySelector(\"tr[data-code='A2'] .tasks-status\").dataset.status === 'done'")
    pg.wait_for_timeout(100)
    assert focus_fid(pg) == "A2:num"
    pg.focus(ROW("T1") + " button[data-act='delete']")
    pg.keyboard.press("Enter")
    pg.keyboard.press("Shift+Tab")  # Cancel is focused first; Yes sits just before it
    assert pg.evaluate("document.activeElement.classList.contains('dash-confirm-yes')")
    pg.keyboard.press("Enter")
    pg.wait_for_selector(ROW("T1"), state="detached")
    pg.wait_for_timeout(100)
    assert focus_fid(pg) == "T2:num"  # the next row
    pg.focus("button.tasks-undo")
    pg.keyboard.press("Enter")  # undo the delete: T1 comes back
    pg.wait_for_selector(ROW("T1"))
    pg.wait_for_timeout(100)
    assert focus_fid(pg) != "BODY"
    assert real_problems(pg) == []


def test_only_api_v1_calls_and_no_console_errors(browser, base):
    pg = open_page(browser, base)
    commit(pg, ROW("A1") + " input.tasks-num", "10")
    wait_for(pg, lambda: task(base, "A1")["progress"] == 10, "saved")
    pg.evaluate("location.hash = '#/'")
    pg.wait_for_selector(".panel-agenda .agenda-row")
    own = [u[len(base):] for u in pg.urls if u.startswith(base)]
    assert all(p == "/" or p.startswith("/static/") or p.startswith("/api/v1/") for p in own), own
    assert not [u for u in pg.urls if not u.startswith(base) and not u.startswith("data:")]
    assert pg.problems == []


def test_no_console_errors(browser, base_papers):
    pg = open_page(browser, base_papers)
    pg.select_option(".tasks-add select[name=kind]", "read_paper")
    pg.select_option(".tasks-add select[name=paper]", "9")
    pg.fill(".tasks-add input[name=title]", "Read the battery paper")
    pg.click(".tasks-add button[type=submit]")
    pg.wait_for_selector("tr.tasks-row[data-kind='read_paper']")
    pg.click("button.tasks-f-overdue")
    pg.evaluate("document.documentElement.lang = 'de'")
    pg.wait_for_function("document.querySelector('.tasks-title').textContent === 'Aufgaben'")
    pg.click(".tasks-page .panel-theme")
    assert pg.problems == []


def test_two_colour_token_and_markup_scans():
    for f in NEW_FILES:
        text = f.read_text(encoding="utf-8")
        code = re.sub(r"^\s*//.*$|\s//\s.*$", "", text, flags=re.M)  # comments may name what is not used
        for bad in ("innerHTML", "insertAdjacentHTML", "outerHTML", "localStorage", "sessionStorage", "eval("):
            assert bad not in code, (f.name, bad)
        assert "innerHTML" not in text, f.name
        assert not EMOJI.search(text), f.name
        assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", text), f.name
    css = re.sub(r"/\*.*?\*/", "", (STATIC / "css" / "panel.css").read_text(encoding="utf-8"), flags=re.S)
    rules = re.findall(r"([^{}]*\.(?:tasks|agenda|task)-[^{}]*)\{([^}]*)\}", css)
    assert len(rules) >= 15
    for sel, body in rules:
        for v in re.findall(r"var\((--[\w-]+)", body):
            assert v.startswith("--panel-") or v in ("--border-width", "--focus-width", "--focus-offset", "--radius-pill") \
                or v.startswith("--space-") or v.startswith("--fs-") or v == "--line-height-tight", (sel, v)
        assert not re.search(r"--(ok|warn|lock|rec)-", body), sel
        assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(|\d+(px|rem|em)\b", body), sel
    # the accent only for progress and focus; the overdue marker is drawn in ink
    accent = [s.strip() for s, b in rules if "--panel-accent" in b]
    assert accent and all(re.search(r"focus|range|progress|bar|done|kpi-unit", s) for s in accent), accent
    overdue = " ".join(b for s, b in rules if ".task-overdue" in s)
    assert "accent" not in overdue and "solid" in overdue
    focus = " ".join(s for s, _ in rules if ":focus-visible" in s)
    for cls in (".tasks-page", ".agenda-row"):
        assert cls in focus, cls


def test_no_page_scroll_on_a_phone_and_both_themes_render(browser, base):
    for width in (390, 1300):
        ctx = browser.new_context(viewport={"width": width, "height": 900})
        CONTEXTS.append(ctx)
        pg = ctx.new_page()
        pg.set_default_timeout(T)
        pg.clock.set_fixed_time(CLOCK)
        pg.goto(base + "/#/tasks")
        pg.wait_for_selector(PAGE)
        assert pg.evaluate("document.scrollingElement.scrollWidth <= document.scrollingElement.clientWidth"), width
        pg.goto(base + "/#/")
        pg.wait_for_selector(".panel-agenda .agenda-row")
        assert pg.evaluate("document.scrollingElement.scrollWidth <= document.scrollingElement.clientWidth"), width


# ---- review fixes: spin steps, a refresh during a save, a taken code, both names, agenda language ----------------

def test_number_spin_steps_do_not_save(browser, base):
    pg = open_page(browser, base)
    num = ROW("B2") + " input.tasks-num"
    pg.focus(num)
    for _ in range(3):
        pg.keyboard.press("ArrowUp")
    pg.wait_for_timeout(200)
    assert pg.input_value(num) == "3" and pg.input_value(ROW("B2") + " input.tasks-range") == "3"
    assert pg.writes == []  # a spin step is a draft, not a confirmation
    pg.keyboard.press("Enter")
    wait_for(pg, lambda: task(base, "B2")["progress"] == 3, "saved")
    pg.wait_for_timeout(200)
    assert pg.writes == [("POST", "plan/tasks/B2/progress", {"progress": 3})]
    assert api(base, "GET", "plan")["undo_count"] == 1
    pg.focus(ROW("B2") + " input.tasks-range")  # leaving with the same value: nothing more
    pg.wait_for_timeout(150)
    assert len(pg.writes) == 1
    assert real_problems(pg) == []


def test_a_refresh_during_a_save_never_shows_older_data(browser, base):
    held, release = [], {"on": False}

    def hold(pg):
        def slow(route):
            if not release["on"]:
                held.append(route)
            else:
                route.fallback()
        pg.route(re.compile(r".*/api/v1/plan/tasks/E4/progress$"), slow)
    pg = open_page(browser, base, before=hold)
    num = ROW("E4") + " input.tasks-num"
    commit(pg, num, "33")
    wait_for(pg, lambda: len(held) == 1, "the held save")
    gets = len([g for g in pg.gets if g == "plan"])
    pg.evaluate("window.dispatchEvent(new Event('focus'))")  # a refresh while the save runs
    pg.wait_for_timeout(200)
    assert len([g for g in pg.gets if g == "plan"]) == gets  # deferred: no load while a save is running
    release["on"] = True
    held.pop().fallback()
    wait_for(pg, lambda: task(base, "E4")["progress"] == 33, "stored")
    wait_for(pg, lambda: len([g for g in pg.gets if g == "plan"]) == gets + 1, "the deferred refresh")
    pg.wait_for_timeout(200)
    assert pg.input_value(num) == "33"
    assert real_problems(pg) == []


def test_a_load_that_answers_after_a_save_with_old_data_is_dropped(browser, base):
    old = api(base, "GET", "plan")  # E4 at 0
    held = []

    def hold(pg):
        def gate(route):
            if route.request.method == "GET" and pg.held_gets:
                held.append(route)
            else:
                route.fallback()
        pg.held_gets = False
        pg.route(re.compile(r".*/api/v1/plan$"), gate)
    pg = open_page(browser, base, before=hold)
    pg.held_gets = True
    pg.evaluate("window.dispatchEvent(new Event('focus'))")  # a load starts and hangs
    wait_for(pg, lambda: len(held) == 1, "the held load")
    pg.held_gets = False
    commit(pg, ROW("E4") + " input.tasks-num", "33")
    wait_for(pg, lambda: task(base, "E4")["progress"] == 33, "stored")
    pg.wait_for_function("document.querySelector(\"tr[data-code='E4'] .tasks-status\").dataset.status === 'doing'")
    held.pop().fulfill(status=200, content_type="application/json", body=json.dumps(old))  # older than the save
    pg.wait_for_timeout(300)
    assert pg.input_value(ROW("E4") + " input.tasks-num") == "33"
    assert real_problems(pg) == []


def test_a_taken_code_is_retried_once_with_a_fresh_code_and_both_names_are_stored(browser, base):
    pg = open_page(browser, base)
    api(base, "POST", "plan/tasks", {"code": "T1", "kind": "note", "name_en": "From another window"})  # page does not know
    pg.select_option(".tasks-add select[name=kind]", "note")
    pg.fill(".tasks-add input[name=title]", "Ask the supervisor")
    pg.click(".tasks-add button[type=submit]")
    pg.wait_for_selector(ROW("T2"))
    posts = [w[2]["code"] for w in pg.writes if w[:2] == ("POST", "plan/tasks")]
    assert posts == ["T1", "T2"]
    t2 = task(base, "T2")
    assert t2["name_en"] == t2["name_de"] == "Ask the supervisor"
    assert pg.inner_text(".tasks-add .tasks-form-msg") == "Added."
    assert pg.locator(ROW("T1")).count() == 1  # the fresh plan shows the other window's task too
    pg.evaluate("document.documentElement.lang = 'de'")
    pg.wait_for_function("document.querySelector('.tasks-title').textContent === 'Aufgaben'")
    assert pg.inner_text(ROW("T2") + " .tasks-name") == "Ask the supervisor"
    assert real_problems(pg) == []


def test_home_agenda_follows_the_page_language(browser, base):
    pg = open_page(browser, base, "#/", wait=".panel-home[data-ready='1']")
    row = ".panel-agenda .agenda-row[data-code='A2']"
    pg.wait_for_selector(row)
    assert "Work package" in pg.get_attribute(row, "aria-label") and "Overdue" in pg.get_attribute(row, "aria-label")
    pg.evaluate("document.documentElement.lang = 'de'")
    pg.wait_for_function(f"document.querySelector(\"{row}\").getAttribute('aria-label').includes('Überfällig')")
    label = pg.get_attribute(row, "aria-label")
    assert "Arbeitspaket" in label and "As-is" not in label  # the German task name too
    assert pg.get_attribute(".panel-agenda .agenda-open", "aria-label") == "Aufgabenseite öffnen"
    assert real_problems(pg) == []


def test_agenda_load_error_speaks_the_page_language(browser, base):
    def fail(pg):
        pg.route(re.compile(r".*/api/v1/plan$"), lambda r: r.fulfill(
            status=500, content_type="application/json", body=json.dumps({"detail": "boom"})))
    pg = open_page(browser, base, "#/", before=fail, wait=".panel-home[data-ready='1']")
    pg.wait_for_function("document.querySelector('.panel-message').textContent.includes('tasks')")
    assert pg.inner_text(".panel-message").strip() == "Could not load the tasks: Something went wrong. Please try again."
    pg.evaluate("document.documentElement.lang = 'de'")
    pg.wait_for_function("document.querySelector('.panel-message').textContent.includes('Aufgaben')")
    assert pg.inner_text(".panel-message").strip() == \
        "Die Aufgaben konnten nicht geladen werden: Etwas ist schiefgegangen. Bitte erneut versuchen."
    assert real_problems(pg) == []
