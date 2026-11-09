"""Edit mode of the timeline page #/timeline (spec section 15 'Edit mode'; task PL4), Playwright headless.

Most tests run against the REAL plan API on a temporary database seeded from config/plan_seed.json (21 weeks from
Monday 05.10.2026); the ones about failures and slow answers answer from a route fixture whose requests the test
holds and releases itself. "Today" is the browser clock (Monday 09.11.2026)."""
import copy
import json
import re

import httpx

from tests.test_ui_dashboards import HOSTILE, visible_text
from tests.test_ui_icons import EMOJI
from tests.test_ui_timeline import (PAGE, STATIC, PANEL, T, _close_contexts, api_plan, base,  # noqa: F401
                                    box_of, browser, open_page, real, real_problems, switch, texts, week_boxes)

NEW_FILES = [PANEL / "gantt-edit.js", PANEL / "plan-editor.js", STATIC / "js" / "views" / "timeline.js"]
TASK_PUT = re.compile(r".*/api/v1/plan/tasks/[^/]+$")
KEY_WAIT_MS = 450  # timeline.js: quiet time after the last arrow key before the save


# ---- helpers -----------------------------------------------------------------------------------------------------

def record(pg):
    """Every write the page sends: [(method, path, body)]."""
    pg.writes = []

    def on(req):
        if req.method in ("PUT", "POST", "DELETE") and "/api/v1/" in req.url:
            body = req.post_data
            pg.writes.append((req.method, req.url.split("/api/v1", 1)[1], json.loads(body) if body else None))
    pg.on("request", on)
    return pg


def edit_page(browser, url, plan=None, **kw):
    pg = record(open_page(browser, url, plan, **kw))
    pg.click(".tl-edit-toggle")
    pg.wait_for_selector(".tl-cab.tl-editing .tl-handle")
    return pg


def stored(url):
    return httpx.get(url + "/api/v1/plan").json()


def task(plan, code):
    return next(t for t in plan["tasks"] if t["code"] == code)


def milestone(plan, code):
    return next(m for m in plan["milestones"] if m["code"] == code)


def col_width(pg):
    boxes = week_boxes(pg)
    return boxes[1][1] - boxes[0][1]


def bar_sel(code):
    return f".tl-bar[data-code='{code}']"


def press_drag(pg, sel, cols, part="middle", release=True):
    pg.locator(sel).first.scroll_into_view_if_needed()
    b = box_of(pg, sel)
    x = {"middle": b["x"] + b["width"] / 2, "start": b["x"] + 2, "end": b["x"] + b["width"] - 2}[part]
    y = b["y"] + b["height"] / 2
    pg.mouse.move(x, y)
    pg.mouse.down()
    pg.mouse.move(x + cols * col_width(pg), y, steps=8)
    if release:
        pg.mouse.up()


def weeks_of_bar(pg, code):
    return [int(pg.get_attribute(bar_sel(code), "data-from")), int(pg.get_attribute(bar_sel(code), "data-to"))]


def wait_writes(pg, n, timeout=T):
    for _ in range(timeout // 50):
        if len(pg.writes) >= n:
            return
        pg.wait_for_timeout(50)
    raise AssertionError(f"expected {n} writes, got {pg.writes}")


def idle(pg, ms=KEY_WAIT_MS + 400):
    pg.wait_for_timeout(ms)


def active(pg):
    return pg.evaluate("""() => { const a = document.activeElement;
      return { body: a === document.body || a === null, tag: a.tagName, code: a.dataset ? a.dataset.code || null : null,
               key: a.dataset ? a.dataset.key || null : null, cls: String(a.className) }; }""")


def field(pg, key):
    """A field of the open editor (its own fields come before any add form)."""
    return pg.locator(f".tl-dialog[open] [data-key='{key}']").first


def field_msg(pg, key):
    return pg.locator(f".tl-dialog[open] .tl-field:has([data-key='{key}']) .tl-field-msg").first


def open_editor(pg, sel):
    pg.click(sel)
    pg.wait_for_selector(".tl-dialog[open]")


def close_editor(pg):
    pg.click(".tl-dialog[open] .tl-dialog-close")
    pg.wait_for_selector(".tl-dialog[open]", state="detached")


# ---- drag, keyboard, Escape --------------------------------------------------------------------------------------

def test_drag_moves_and_resizes_a_bar_and_saves_the_new_dates(browser, real):
    pg = edit_page(browser, real)
    # the handles sit on both ends of every bar, in the accent
    acc = pg.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--panel-accent').trim()")
    handle_bg = pg.eval_on_selector(bar_sel("A3") + " .tl-handle-end", "e => getComputedStyle(e).backgroundColor")
    rgb = tuple(int(acc.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    assert handle_bg == "rgb(%d, %d, %d)" % rgb
    assert pg.locator(".tl-bar .tl-handle-start").count() == 27 and pg.locator(".tl-bar .tl-handle-end").count() == 27
    # move: A3 (12.10.-06.11., W2-5) two weeks later; the length in days is kept; a live readout while dragging
    assert weeks_of_bar(pg, "A3") == [2, 5]
    press_drag(pg, bar_sel("A3"), 2, release=False)
    assert weeks_of_bar(pg, "A3") == [4, 7]
    assert pg.is_visible(".tl-readout")
    assert pg.inner_text(".tl-readout").strip() == "A3: W4–7 · 26.10. to 20.11."
    assert pg.writes == []  # nothing is saved while dragging
    with pg.expect_response(lambda r: r.request.method == "PUT"):
        pg.mouse.up()
    assert not pg.is_visible(".tl-readout")
    assert pg.writes == [("PUT", "/plan/tasks/A3", {"start": "2026-10-26", "end": "2026-11-20"})]
    pg.wait_for_function("document.querySelector(\".tl-bar[data-code='A3']\").dataset.from === '4'")
    s = task(stored(real), "A3")
    assert (s["start"], s["end"]) == ("2026-10-26", "2026-11-20")
    assert pg.locator(".tl-dialog[open]").count() == 0  # the click after a drag opens no editor
    # resize the end one week later: the end snaps to the Friday of the target week
    with pg.expect_response(lambda r: r.request.method == "PUT"):
        press_drag(pg, bar_sel("A3"), 1, part="end")
    assert pg.writes[-1] == ("PUT", "/plan/tasks/A3", {"start": "2026-10-26", "end": "2026-11-27"})
    # resize the start two weeks earlier: the start snaps to the Monday of the target week
    with pg.expect_response(lambda r: r.request.method == "PUT"):
        press_drag(pg, bar_sel("A3"), -2, part="start")
    assert pg.writes[-1] == ("PUT", "/plan/tasks/A3", {"start": "2026-10-12", "end": "2026-11-27"})
    pg.wait_for_function("document.querySelector(\".tl-bar[data-code='A3']\").dataset.from === '2'")
    assert weeks_of_bar(pg, "A3") == [2, 8]
    # a bar is never dragged out of the plan: F4 (W21) stays in W21
    b = box_of(pg, bar_sel("F4"))
    press_drag(pg, bar_sel("F4"), 3, release=False)
    assert weeks_of_bar(pg, "F4") == [21, 21]
    pg.mouse.up()
    idle(pg, 300)
    assert len(pg.writes) == 3 and b
    # the end handle cannot pass the start
    with pg.expect_response(lambda r: r.request.method == "PUT"):
        press_drag(pg, bar_sel("B4"), -4, part="end")  # B4 16.11.-27.11. (W7-8)
    assert pg.writes[-1] == ("PUT", "/plan/tasks/B4", {"start": "2026-11-16", "end": "2026-11-20"})
    assert len(pg.writes) == 4
    assert real_problems(pg) == []


def test_keyboard_move_and_resize(browser, real):
    pg = edit_page(browser, real)
    pg.focus(bar_sel("A1"))
    # the bar says how the keys work in edit mode
    hint = pg.evaluate("document.getElementById(document.activeElement.getAttribute('aria-describedby')).textContent")
    assert "arrow keys move it by one week" in hint
    steps = [("ArrowRight", ("2026-10-12", "2026-10-23")), ("Shift+ArrowRight", ("2026-10-12", "2026-10-30")),
             ("Shift+ArrowLeft", ("2026-10-12", "2026-10-23")), ("ArrowLeft", ("2026-10-05", "2026-10-16"))]
    for i, (key, (s, e)) in enumerate(steps, start=1):
        pg.keyboard.press(key)
        wait_writes(pg, i)
        assert pg.writes[-1] == ("PUT", "/plan/tasks/A1", {"start": s, "end": e}), key
        idle(pg, 200)
        assert active(pg)["code"] == "A1"  # the focus stays on the bar over the redraw
        got = task(stored(real), "A1")
        assert (got["start"], got["end"]) == (s, e)
    assert "A1: W1–2 · 05.10. to 16.10." in pg.inner_text(".tl-edit-status")
    # nothing leaves the plan and no end goes before the start: Left at W1 does nothing, the second Shift+Left
    # (02.10., before the start) does nothing; the keys in between are one save
    pg.keyboard.press("ArrowLeft")
    pg.keyboard.press("Shift+ArrowLeft")
    pg.keyboard.press("Shift+ArrowLeft")
    idle(pg)
    assert pg.writes[4:] == [("PUT", "/plan/tasks/A1", {"start": "2026-10-05", "end": "2026-10-09"})]
    # a milestone moves by a week with the keyboard as well
    pg.focus(".tl-ms[data-code='M2']")
    pg.keyboard.press("ArrowRight")
    wait_writes(pg, 6)
    assert pg.writes[-1] == ("PUT", "/plan/milestones/M2", {"date": "2026-12-04"})
    assert active(pg)["code"] == "M2"
    # outside edit mode the arrow keys change nothing
    pg.click(".tl-edit-toggle")
    pg.focus(bar_sel("A2"))
    pg.keyboard.press("ArrowRight")
    idle(pg)
    assert len(pg.writes) == 6
    assert real_problems(pg) == []


def test_rapid_key_repeats_are_coalesced_and_the_last_value_wins(browser, real):
    pg = edit_page(browser, real)
    pg.focus(bar_sel("B2"))  # 19.10.-20.11.
    for _ in range(4):
        pg.keyboard.press("ArrowRight")
    assert weeks_of_bar(pg, "B2") == [7, 11]  # shown at once
    idle(pg)
    assert pg.writes == [("PUT", "/plan/tasks/B2", {"start": "2026-11-16", "end": "2026-12-18"})]
    for _ in range(3):
        pg.keyboard.press("Shift+ArrowLeft")
    pg.keyboard.press("Shift+ArrowRight")
    idle(pg)
    assert pg.writes[1:] == [("PUT", "/plan/tasks/B2", {"start": "2026-11-16", "end": "2026-12-04"})]
    # back to where it was: a run of keys that ends on the stored value sends nothing at all
    pg.keyboard.press("ArrowRight")
    pg.keyboard.press("ArrowLeft")
    idle(pg)
    assert len(pg.writes) == 2
    t = task(stored(real), "B2")
    assert (t["start"], t["end"]) == ("2026-11-16", "2026-12-04")
    assert real_problems(pg) == []


def test_escape_cancels_a_drag(browser, real):
    pg = edit_page(browser, real)
    before = weeks_of_bar(pg, "B1")
    press_drag(pg, bar_sel("B1"), 3, release=False)
    assert weeks_of_bar(pg, "B1") == [before[0] + 3, before[1] + 3]
    assert pg.is_visible(".tl-readout")
    pg.keyboard.press("Escape")
    assert weeks_of_bar(pg, "B1") == before
    assert not pg.is_visible(".tl-readout")
    pg.mouse.up()
    idle(pg)
    assert pg.writes == [] and pg.locator(".tl-dialog[open]").count() == 0
    b = task(stored(real), "B1")
    assert (b["start"], b["end"]) == ("2026-10-12", "2026-11-13")
    # the same for a resize and for a milestone
    press_drag(pg, bar_sel("B1"), 2, part="end", release=False)
    assert weeks_of_bar(pg, "B1") == [before[0], before[1] + 2]
    pg.keyboard.press("Escape")
    pg.mouse.up()
    assert weeks_of_bar(pg, "B1") == before
    m = box_of(pg, ".tl-ms[data-code='M3'] .tl-ms-mark")
    press_drag(pg, ".tl-ms[data-code='M3']", 2, release=False)
    assert "M3: " in pg.inner_text(".tl-readout")
    pg.keyboard.press("Escape")
    pg.mouse.up()
    m2 = box_of(pg, ".tl-ms[data-code='M3'] .tl-ms-mark")
    assert abs(m2["x"] - m["x"]) < 1
    idle(pg)
    assert pg.writes == []
    assert real_problems(pg) == []


def test_milestone_drag_and_reached_toggle(browser, real):
    pg = edit_page(browser, real)
    toggle = ".tl-ms-done[data-code='M2']"
    assert pg.get_attribute(toggle, "aria-pressed") == "false"
    assert pg.get_attribute(toggle, "aria-label") == "M2 reached"
    with pg.expect_response(lambda r: r.request.method == "PUT"):
        pg.click(toggle)
    assert pg.writes == [("PUT", "/plan/milestones/M2", {"done": True})]
    pg.wait_for_function("document.querySelector(\".tl-ms[data-code='M2']\").dataset.done === '1'")
    assert pg.get_attribute(toggle, "aria-pressed") == "true"
    assert active(pg)["cls"].startswith("tl-ms-done")  # the focus stays on the toggle over the redraw
    assert milestone(stored(real), "M2")["done"] is True
    # drag M2 (27.11., W8) one week later: the date moves by seven days
    with pg.expect_response(lambda r: r.request.method == "PUT"):
        press_drag(pg, ".tl-ms[data-code='M2']", 1)
    assert pg.writes[-1] == ("PUT", "/plan/milestones/M2", {"date": "2026-12-04"})
    pg.wait_for_selector(".tl-ms-cell[data-week='9'] .tl-ms[data-code='M2']")
    assert pg.locator(".tl-dialog[open]").count() == 0
    # click (or Enter) opens its editor; "Reached" is there too
    open_editor(pg, ".tl-ms[data-code='M2']")
    assert field(pg, "done").is_checked() and field(pg, "date").input_value() == "2026-12-04"
    with pg.expect_response(lambda r: r.request.method == "PUT"):
        field(pg, "done").uncheck()
    assert pg.writes[-1] == ("PUT", "/plan/milestones/M2", {"done": False})
    pg.keyboard.press("Escape")
    assert active(pg)["code"] == "M2"
    assert real_problems(pg) == []


# ---- the side editor ----------------------------------------------------------------------------------------------

def test_side_editor_edits_names_results_in_both_languages(browser, real):
    pg = edit_page(browser, real)
    open_editor(pg, bar_sel("B1"))
    assert pg.inner_text(".tl-dialog[open] .tl-dialog-title").startswith("B1 · Literature review")
    assert active(pg)["key"] == "name_de"
    # every field: label, value; names and results in both languages, phase, dates, progress, notes
    labels = texts(pg, ".tl-dialog[open] .tl-field-label")
    assert labels == ["Name (German)", "Name (English)", "Result (German)", "Result (English)", "Phase",
                      "Progress (0 to 100 %)", "Start", "End", "Notes"]
    assert field(pg, "start").input_value() == "2026-10-12" and field(pg, "end").input_value() == "2026-11-13"
    # Enter saves one field with ONE request of only that key
    field(pg, "name_en").fill("Literature review, new")
    with pg.expect_response(lambda r: r.request.method == "PUT"):
        field(pg, "name_en").press("Enter")
    assert pg.writes == [("PUT", "/plan/tasks/B1", {"name_en": "Literature review, new"})]
    # leaving a field saves it too
    field(pg, "name_de").fill("Literaturrecherche, neu")
    with pg.expect_response(lambda r: r.request.method == "PUT"):
        field(pg, "name_de").press("Tab")
    assert pg.writes[-1] == ("PUT", "/plan/tasks/B1", {"name_de": "Literaturrecherche, neu"})
    field(pg, "result_de").fill("Tabelle")
    with pg.expect_response(lambda r: r.request.method == "PUT"):
        field(pg, "result_de").press("Enter")
    field(pg, "result_en").fill("  Table  ")
    with pg.expect_response(lambda r: r.request.method == "PUT"):
        field(pg, "result_en").press("Tab")
    assert field(pg, "result_en").input_value() == "Table"  # the stored (trimmed) value
    field(pg, "progress").fill("40")
    with pg.expect_response(lambda r: r.request.method == "PUT"):
        field(pg, "progress").press("Enter")
    with pg.expect_response(lambda r: r.request.method == "PUT"):
        field(pg, "phase").select_option("C")
    field(pg, "notes").fill(HOSTILE)
    with pg.expect_response(lambda r: r.request.method == "PUT"):
        field(pg, "notes").press("Tab")
    # unchanged fields send nothing on leaving
    field(pg, "name_en").focus()
    pg.keyboard.press("Tab")
    idle(pg, 300)
    assert [w[2] for w in pg.writes] == [{"name_en": "Literature review, new"}, {"name_de": "Literaturrecherche, neu"},
                                          {"result_de": "Tabelle"}, {"result_en": "  Table  "}, {"progress": 40},
                                          {"phase": "C"}, {"notes": HOSTILE}]
    b1 = task(stored(real), "B1")
    assert (b1["name_en"], b1["name_de"], b1["result_de"], b1["result_en"], b1["progress"], b1["phase"], b1["notes"]) == \
        ("Literature review, new", "Literaturrecherche, neu", "Tabelle", "Table", 40, "C", HOSTILE)
    close_editor(pg)
    assert active(pg)["code"] == "B1"  # back on the bar
    # the chart shows the new texts in both plan languages; the bar moved to phase C
    assert pg.locator(".tl-row-task[data-code='B1'][data-phase='C']").count() == 1
    assert "Literature review, new" in pg.inner_text(".tl-row-task[data-code='B1']")
    switch(pg, "de")
    assert "Literaturrecherche, neu" in pg.inner_text(".tl-row-task[data-code='B1']")
    # the editor follows the plan language; hostile names stay text
    open_editor(pg, bar_sel("B2"))
    assert texts(pg, ".tl-dialog[open] .tl-field-label")[0] == "Name (Deutsch)"
    field(pg, "name_de").fill(HOSTILE)
    with pg.expect_response(lambda r: r.request.method == "PUT"):
        field(pg, "name_de").press("Enter")
    pg.keyboard.press("Escape")
    assert pg.inner_text(".tl-row-task[data-code='B2'] .tl-tname").strip() == HOSTILE
    open_editor(pg, bar_sel("B2"))
    assert pg.inner_text(".tl-dialog[open] .tl-dialog-title").strip() == "B2 · " + HOSTILE
    assert pg.locator(".tl-page img, .tl-dialog img").count() == 0 and pg.evaluate("window.__pwned") is None
    pg.keyboard.press("Escape")
    assert real_problems(pg) == []


def test_unconfirmed_typing_is_never_saved_by_a_refresh_or_by_leaving(browser, real):
    pg = edit_page(browser, real)
    open_editor(pg, bar_sel("A2"))
    field(pg, "name_en").fill("Half typed")
    gets = len(pg.plan_gets)
    pg.evaluate("window.dispatchEvent(new Event('focus'))")  # the page loads the plan again
    for _ in range(40):
        if len(pg.plan_gets) > gets:
            break
        pg.wait_for_timeout(50)
    idle(pg, 300)
    assert len(pg.plan_gets) > gets
    assert field(pg, "name_en").input_value() == "Half typed"  # the draft survives the redraw
    assert active(pg)["key"] == "name_en"
    assert pg.writes == []
    # Escape drops the typing and closes: nothing is saved by the blur of the closing dialog
    pg.keyboard.press("Escape")
    idle(pg, 300)
    assert pg.writes == [] and active(pg)["code"] == "A2"
    # typing and leaving the page: nothing is saved either
    open_editor(pg, bar_sel("A2"))
    field(pg, "name_en").fill("Typed, then left")
    pg.evaluate("location.hash = '#/fields'")
    pg.wait_for_selector(".tl-page", state="detached")
    idle(pg, 300)
    assert pg.writes == []
    assert task(stored(real), "A2")["name_en"] == "As-is analysis of the existing EMS and the peak-load capping"
    assert pg.locator(".tl-readout, .tl-tip, .tl-dialog").count() == 0  # nothing left behind
    assert real_problems(pg) == []


def test_add_delete_reorder_task_phase_milestone(browser, real):
    pg = edit_page(browser, real)
    # add a phase
    pg.click(".tl-add-phase")
    pg.wait_for_selector(".tl-dialog[open]")
    assert active(pg)["key"] == "code"
    field(pg, "code").fill("G")
    field(pg, "name_de").fill("Puffer")
    field(pg, "name_en").fill("Buffer")
    with pg.expect_response(lambda r: r.request.method == "POST"):
        pg.click(".tl-dialog[open] .tl-add-go")
    pg.wait_for_selector(".tl-dialog[open]", state="detached")
    assert pg.writes == [("POST", "/plan/phases", {"code": "G", "name_de": "Puffer", "name_en": "Buffer"})]
    assert pg.locator(".tl-row-phase[data-phase='G']").count() == 1
    assert active(pg)["cls"].startswith("panel-btn tl-phase-edit")  # the focus goes to the new phase
    # rename it, then add two work packages to it
    pg.keyboard.press("Enter")
    pg.wait_for_selector(".tl-dialog[open]")
    assert pg.inner_text(".tl-dialog[open] .tl-dialog-title").strip() == "Edit phase G"
    field(pg, "name_en").fill("Buffer weeks")
    with pg.expect_response(lambda r: r.request.method == "PUT"):
        field(pg, "name_en").press("Enter")
    assert pg.writes[-1] == ("PUT", "/plan/phases/G", {"name_en": "Buffer weeks"})
    form = ".tl-dialog[open] .tl-add"
    for code, s, e in (("G1", "2027-02-01", "2027-02-05"), ("G2", "2027-02-08", "2027-02-12")):
        pg.fill(form + " [data-key='code']", code)
        pg.fill(form + " [data-key='name_de']", "Paket " + code)
        pg.fill(form + " [data-key='name_en']", "Package " + code)
        pg.fill(form + " [data-key='start']", s)
        pg.fill(form + " [data-key='end']", e)
        with pg.expect_response(lambda r: r.request.method == "POST"):
            pg.click(form + " .tl-add-go")
        assert pg.writes[-1] == ("POST", "/plan/tasks", {"code": code, "kind": "plan", "phase": "G", "name_de": "Paket " + code,
                                                         "name_en": "Package " + code, "start": s, "end": e})
        pg.wait_for_function("c => document.querySelector(`.tl-dialog-status`).textContent.includes(c)", arg=code)
        assert active(pg)["key"] == "code"
    # deleting a phase with tasks is refused with the server's plain message
    pg.click(".tl-dialog[open] .tl-delete")
    with pg.expect_response(lambda r: r.request.method == "DELETE"):
        pg.click(".tl-dialog[open] .dash-confirm-yes")
    assert "Phase G still has 2 tasks; move or delete them first." in pg.inner_text(".tl-dialog[open] .tl-dialog-status")
    assert not active(pg)["body"]
    close_editor(pg)
    assert texts(pg, ".tl-row-task[data-phase='G'] .tl-tid") == ["G1", "G2"]
    # reorder: G2 earlier
    open_editor(pg, bar_sel("G2"))
    assert pg.is_disabled(".tl-dialog[open] .tl-later") and not pg.is_disabled(".tl-dialog[open] .tl-earlier")
    n = len(pg.writes)
    pg.click(".tl-dialog[open] .tl-earlier")
    pg.wait_for_function("() => document.querySelector('.tl-dialog[open] .tl-earlier').disabled")
    assert [w[:2] for w in pg.writes[n:]] == [("PUT", "/plan/tasks/G2"), ("PUT", "/plan/tasks/G1")]
    assert all(set(w[2]) == {"position"} for w in pg.writes[n:])
    assert active(pg)["cls"].startswith("dash-btn tl-later")  # the focus moves to the button still usable
    close_editor(pg)
    assert texts(pg, ".tl-row-task[data-phase='G'] .tl-tid") == ["G2", "G1"]
    # delete G2 (with a confirmation step): the focus goes to the next bar of the phase
    open_editor(pg, bar_sel("G2"))
    pg.click(".tl-dialog[open] .tl-delete")
    assert pg.inner_text(".tl-dialog[open] .dash-confirm-q").strip() == "Delete G2? Undo brings it back."
    assert active(pg)["cls"].startswith("dash-btn dash-confirm-no")  # Cancel first: a stray Enter cannot delete
    with pg.expect_response(lambda r: r.request.method == "DELETE"):
        pg.click(".tl-dialog[open] .dash-confirm-yes")
    pg.wait_for_selector(".tl-dialog[open]", state="detached")
    assert pg.locator(bar_sel("G2")).count() == 0 and active(pg)["code"] == "G1"
    # delete G1: the focus goes to the phase's edit button; then the empty phase can go
    open_editor(pg, bar_sel("G1"))
    pg.click(".tl-dialog[open] .tl-delete")
    with pg.expect_response(lambda r: r.request.method == "DELETE"):
        pg.click(".tl-dialog[open] .dash-confirm-yes")
    pg.wait_for_selector(".tl-dialog[open]", state="detached")
    assert active(pg)["cls"].startswith("panel-btn tl-phase-edit")
    pg.keyboard.press("Enter")
    pg.wait_for_selector(".tl-dialog[open]")
    pg.click(".tl-dialog[open] .tl-delete")
    with pg.expect_response(lambda r: r.request.method == "DELETE"):
        pg.click(".tl-dialog[open] .dash-confirm-yes")
    pg.wait_for_selector(".tl-dialog[open]", state="detached")
    assert pg.locator(".tl-row-phase[data-phase='G']").count() == 0 and not active(pg)["body"]
    # reorder phases: F earlier than E
    open_editor(pg, ".tl-phase-edit[data-phase='F']")
    with pg.expect_response(lambda r: "/plan/phases/E" in r.url):
        pg.click(".tl-dialog[open] .tl-earlier")
    close_editor(pg)
    assert pg.eval_on_selector_all(".tl-row-phase", "rs => rs.map(r => r.dataset.phase)") == ["A", "B", "C", "D", "F", "E"]
    # add and delete a milestone
    pg.click(".tl-add-ms")
    pg.wait_for_selector(".tl-dialog[open]")
    field(pg, "code").fill("M8")
    field(pg, "date").fill("2027-01-15")
    field(pg, "name_en").fill("Draft ready")
    with pg.expect_response(lambda r: r.request.method == "POST"):
        pg.click(".tl-dialog[open] .tl-add-go")
    pg.wait_for_selector(".tl-dialog[open]", state="detached")
    assert pg.writes[-1] == ("POST", "/plan/milestones", {"code": "M8", "date": "2027-01-15", "name_de": "", "name_en": "Draft ready"})
    assert pg.locator(".tl-ms-cell[data-week='15'] .tl-ms[data-code='M8']").count() == 1 and active(pg)["code"] == "M8"
    pg.keyboard.press("Enter")
    pg.wait_for_selector(".tl-dialog[open]")
    pg.click(".tl-dialog[open] .tl-delete")
    with pg.expect_response(lambda r: r.request.method == "DELETE"):
        pg.click(".tl-dialog[open] .dash-confirm-yes")
    pg.wait_for_selector(".tl-dialog[open]", state="detached")
    assert pg.locator(".tl-ms[data-code='M8']").count() == 0 and not active(pg)["body"]
    plan = stored(real)
    assert "G" not in [p["code"] for p in plan["phases"]] and "M8" not in [m["code"] for m in plan["milestones"]]
    assert real_problems(pg) == []


def test_changing_plan_start_and_weeks_rebuilds_the_geometry(browser, real):
    pg = edit_page(browser, real)
    pg.click(".tl-settings")
    pg.wait_for_selector(".tl-dialog[open]")
    assert field(pg, "start").input_value() == "2026-10-05" and field(pg, "weeks").input_value() == "21"
    assert field(pg, "non_working_weeks").input_value() == "12, 13"
    field(pg, "weeks").fill("25")
    with pg.expect_response(lambda r: r.request.method == "PUT"):
        field(pg, "weeks").press("Enter")
    assert pg.writes[-1] == ("PUT", "/plan/settings", {"weeks": 25})
    assert pg.locator(".tl-row-week .tl-week").count() == 25
    field(pg, "non_working_weeks").fill("12; 13 22")
    with pg.expect_response(lambda r: r.request.method == "PUT"):
        field(pg, "non_working_weeks").press("Enter")
    assert pg.writes[-1] == ("PUT", "/plan/settings", {"non_working_weeks": [12, 13, 22]})
    assert field(pg, "non_working_weeks").input_value() == "12, 13, 22"
    assert pg.eval_on_selector_all(".tl-band", "bs => bs.map(b => Number(b.dataset.week))") == [12, 13, 22]
    # a list that is not week numbers is refused before sending
    field(pg, "non_working_weeks").fill("twelve")
    field(pg, "non_working_weeks").press("Enter")
    assert "Write week numbers separated by commas" in field_msg(pg, "non_working_weeks").inner_text()
    assert field(pg, "non_working_weeks").input_value() == "12, 13, 22"
    # the start: a Tuesday is refused plainly, the old value comes back
    n = len(pg.writes)
    field(pg, "start").fill("2026-09-29")
    with pg.expect_response(lambda r: r.request.method == "PUT"):
        field(pg, "start").press("Enter")
    assert len(pg.writes) == n + 1
    assert field_msg(pg, "start").inner_text().strip() == "The plan start must be a Monday (29.09.2026 is not)."
    assert field_msg(pg, "start").get_attribute("role") == "alert"
    assert field(pg, "start").input_value() == "2026-10-05"
    # a Monday one week earlier: every column moves; the bars keep their dates (one week later in the plan)
    field(pg, "start").fill("2026-09-28")
    with pg.expect_response(lambda r: r.request.method == "PUT"):
        field(pg, "start").press("Enter")
    assert field_msg(pg, "start").inner_text().strip() == ""
    assert pg.inner_text(".tl-week[data-week='1'] .tl-wd").strip() == "28.09"
    assert weeks_of_bar(pg, "A1") == [2, 3]
    assert texts(pg, ".tl-row-month .tl-month")[0] == "Sep 2026"
    # the stand date and the titles in both languages
    field(pg, "stand").fill("2026-11-09")
    with pg.expect_response(lambda r: r.request.method == "PUT"):
        field(pg, "stand").press("Enter")
    field(pg, "title_en").fill("My plan")
    with pg.expect_response(lambda r: r.request.method == "PUT"):
        field(pg, "title_en").press("Enter")
    field(pg, "subtitle_de").fill("Untertitel")
    with pg.expect_response(lambda r: r.request.method == "PUT"):
        field(pg, "subtitle_de").press("Tab")
    close_editor(pg)
    assert active(pg)["cls"].startswith("dash-btn tl-settings")
    assert pg.inner_text(".tl-title").strip() == "My plan"
    assert pg.text_content(".tl-eyebrow").strip().endswith("As of 09.11.2026")
    switch(pg, "de")
    assert pg.text_content(".tl-eyebrow").strip() == "Untertitel · Stand 09.11.2026"
    st = stored(real)["settings"]
    assert (st["start"], st["weeks"], st["non_working_weeks"], st["stand"], st["title_en"], st["subtitle_de"]) == \
        ("2026-09-28", 25, [12, 13, 22], "2026-11-09", "My plan", "Untertitel")
    assert real_problems(pg) == []


def test_undo_restores_the_last_changes(browser, real):
    pg = edit_page(browser, real)
    # nothing to undo yet: said plainly (a 409 from the server)
    with pg.expect_response(lambda r: "/plan/undo" in r.url):
        pg.click(".tl-undo")
    assert pg.inner_text(".tl-edit-status").strip() == "Nothing to undo."
    assert pg.locator(".tl-edit-msg [role='alert']").count() == 0
    assert active(pg)["cls"].startswith("dash-btn tl-undo")
    # two changes, then undo twice
    pg.focus(bar_sel("A1"))
    pg.keyboard.press("ArrowRight")
    wait_writes(pg, 2)
    with pg.expect_response(lambda r: r.request.method == "PUT"):
        pg.click(".tl-ms-done[data-code='M1']")
    pg.wait_for_function("document.querySelector(\".tl-ms[data-code='M1']\").dataset.done === '1'")
    with pg.expect_response(lambda r: "/plan/undo" in r.url):
        pg.click(".tl-undo")
    pg.wait_for_function("document.querySelector(\".tl-ms[data-code='M1']\").dataset.done === '0'")
    assert pg.inner_text(".tl-edit-status").strip() == "The last change was undone."
    assert weeks_of_bar(pg, "A1") == [2, 3]
    with pg.expect_response(lambda r: "/plan/undo" in r.url):
        pg.click(".tl-undo")
    pg.wait_for_function("document.querySelector(\".tl-bar[data-code='A1']\").dataset.from === '1'")
    a1 = task(stored(real), "A1")
    assert (a1["start"], a1["end"]) == ("2026-10-05", "2026-10-16")
    assert active(pg)["cls"].startswith("dash-btn tl-undo")
    # an arrow key just pressed (its save still waiting) is saved before the undo, then undone
    pg.focus(bar_sel("A2"))
    pg.keyboard.press("ArrowRight")
    pg.click(".tl-undo")
    pg.wait_for_function("document.querySelector(\".tl-bar[data-code='A2']\").dataset.from === '1'")
    idle(pg)
    assert [w[1] for w in pg.writes[-2:]] == ["/plan/tasks/A2", "/plan/undo"]
    a2 = task(stored(real), "A2")
    assert a2["start"] == "2026-10-05"
    # turning edit mode off hides the tools; the focus stays on the pencil
    pg.click(".tl-edit-toggle")
    assert not pg.is_visible(".tl-undo") and pg.get_attribute(".tl-edit-toggle", "aria-pressed") == "false"
    assert pg.locator(".tl-handle").count() == 0 and active(pg)["cls"].startswith("dash-btn tl-edit-toggle")
    assert real_problems(pg) == []


def test_validation_messages_end_before_start_duplicate_code(browser, real):
    pg = edit_page(browser, real)
    open_editor(pg, bar_sel("A2"))
    field(pg, "end").fill("2026-10-01")
    with pg.expect_response(lambda r: r.request.method == "PUT"):
        field(pg, "end").press("Enter")
    assert pg.writes == [("PUT", "/plan/tasks/A2", {"end": "2026-10-01"})]
    assert field_msg(pg, "end").inner_text().strip() == "The end (01.10.2026) is before the start (05.10.2026)."
    assert field(pg, "end").input_value() == "2026-10-23"  # the old value is back
    assert active(pg)["key"] == "end"
    # the next good save clears the message
    field(pg, "end").fill("2026-10-30")
    with pg.expect_response(lambda r: r.request.method == "PUT"):
        field(pg, "end").press("Enter")
    assert field_msg(pg, "end").inner_text().strip() == ""
    # a progress over 100
    field(pg, "progress").fill("140")
    with pg.expect_response(lambda r: r.request.method == "PUT"):
        field(pg, "progress").press("Enter")
    assert field_msg(pg, "progress").inner_text().strip() == "The progress must be a whole number from 0 to 100."
    assert field(pg, "progress").input_value() == "0"
    # an empty name in both languages
    field(pg, "name_de").fill("")
    with pg.expect_response(lambda r: r.request.method == "PUT"):
        field(pg, "name_de").press("Enter")
    field(pg, "name_en").fill("")
    with pg.expect_response(lambda r: r.request.method == "PUT"):
        field(pg, "name_en").press("Enter")
    assert field_msg(pg, "name_en").inner_text().strip() == "A task needs a name (German or English)."
    close_editor(pg)
    # a duplicate code in the add form of a phase
    open_editor(pg, ".tl-phase-edit[data-phase='A']")
    form = ".tl-dialog[open] .tl-add"
    pg.fill(form + " [data-key='code']", "A1")
    pg.fill(form + " [data-key='name_en']", "Again")
    pg.fill(form + " [data-key='start']", "2026-10-05")
    pg.fill(form + " [data-key='end']", "2026-10-09")
    with pg.expect_response(lambda r: r.request.method == "POST"):
        pg.click(form + " .tl-add-go")
    msg = pg.locator(form + " .tl-add-msg")
    assert msg.inner_text().strip() == 'Not saved: A task with code "A1" already exists.' and msg.get_attribute("role") == "alert"
    assert pg.input_value(form + " [data-key='name_en']") == "Again"  # the form keeps what was typed
    assert active(pg)["key"] == "code"
    # a code with a space
    pg.fill(form + " [data-key='code']", "A 9")
    with pg.expect_response(lambda r: r.request.method == "POST"):
        pg.click(form + " .tl-add-go")
    assert "A task code is 1 to 8 letters" in msg.inner_text()
    close_editor(pg)
    assert len([t for t in stored(real)["tasks"] if t["code"] == "A1"]) == 1
    assert real_problems(pg) == []


# ---- failures and slow answers (route fixture) --------------------------------------------------------------------

def _apply(plan, code, body):
    """The fixture's own PUT /plan/tasks/{code}: the plan with the body applied."""
    p = copy.deepcopy(plan)
    task(p, code).update(body)
    return p


def test_failed_save_rolls_back_plainly(browser, base):
    plan = api_plan(free=False)
    pg = open_page(browser, base, plan)
    record(pg)
    answers = {"status": 422, "detail": "Database locked."}

    def on_put(route):
        if route.request.method != "PUT":
            route.fallback()
            return
        route.fulfill(status=answers["status"], content_type="application/json", body=json.dumps({"detail": answers["detail"]}))
    pg.route(TASK_PUT, on_put)
    pg.click(".tl-edit-toggle")
    pg.wait_for_selector(".tl-handle")
    # a drag that is refused: the bar goes back, one plain sentence says why
    with pg.expect_response(lambda r: r.request.method == "PUT"):
        press_drag(pg, bar_sel("A3"), 2)
    pg.wait_for_function("document.querySelector(\".tl-bar[data-code='A3']\").dataset.from === '2'")
    line = pg.locator(".tl-edit-msg [role='alert']")
    assert line.inner_text().strip() == "Not saved: Database locked."
    # a keyboard move with a server fault (5xx): a generic plain sentence, never a stack trace
    answers.update(status=500, detail="Traceback (most recent call last): ...")
    pg.focus(bar_sel("A1"))
    with pg.expect_response(lambda r: r.request.method == "PUT"):
        pg.keyboard.press("ArrowRight")
    pg.wait_for_function("document.querySelector(\".tl-bar[data-code='A1']\").dataset.from === '1'")
    assert line.inner_text().strip() == "Not saved: Something went wrong. Please try again."
    assert "Traceback" not in pg.inner_text("body")
    assert active(pg)["code"] == "A1"
    # the side editor: the old value is back, the message stands beside the field
    answers.update(status=422, detail="The end (01.10.2026) is before the start (05.10.2026).")
    pg.keyboard.press("Enter")
    pg.wait_for_selector(".tl-dialog[open]")
    field(pg, "name_en").fill("Never stored")
    with pg.expect_response(lambda r: r.request.method == "PUT"):
        field(pg, "name_en").press("Enter")
    assert field(pg, "name_en").input_value() == "Define the topic, research questions, exposé"
    assert field_msg(pg, "name_en").inner_text().strip() == "The end (01.10.2026) is before the start (05.10.2026)."
    pg.keyboard.press("Escape")
    # no answer at all
    pg.unroute(TASK_PUT)
    pg.route(TASK_PUT, lambda r: r.abort() if r.request.method == "PUT" else r.fallback())
    pg.focus(bar_sel("A2"))
    pg.keyboard.press("ArrowRight")
    pg.wait_for_function("document.querySelector('.tl-edit-msg [role=alert]').textContent.includes('Could not reach the server')")
    pg.wait_for_function("document.querySelector(\".tl-bar[data-code='A2']\").dataset.from === '1'")
    assert [p for p in real_problems(pg)] == []


def test_slow_response_does_not_overwrite_a_newer_edit(browser, base):
    plan = api_plan(free=False)
    pg = open_page(browser, base, plan)
    record(pg)
    held = []

    def on_put(route):
        if route.request.method != "PUT":
            route.fallback()
            return
        held.append(route)  # answered later by the test
    pg.route(TASK_PUT, on_put)
    pg.click(".tl-edit-toggle")
    pg.wait_for_selector(".tl-handle")
    pg.focus(bar_sel("A1"))
    pg.keyboard.press("ArrowRight")  # W2-3
    for _ in range(60):
        if held:
            break
        pg.wait_for_timeout(50)
    assert len(held) == 1 and json.loads(held[0].request.post_data) == {"start": "2026-10-12", "end": "2026-10-23"}
    pg.keyboard.press("ArrowRight")  # W3-4, while the first answer has not come
    assert weeks_of_bar(pg, "A1") == [3, 4]
    # a refresh while saving does not run (its answer could be older than the save's)
    gets = len(pg.plan_gets)
    pg.evaluate("window.dispatchEvent(new Event('focus'))")
    idle(pg)
    assert len(held) == 1 and len(pg.plan_gets) == gets  # one request at a time; the load waits
    # the slow first answer arrives: the newer edit stays on screen
    first = _apply(plan, "A1", {"start": "2026-10-12", "end": "2026-10-23"})
    held[0].fulfill(status=200, content_type="application/json", body=json.dumps(first))
    for _ in range(60):
        if len(held) == 2:
            break
        pg.wait_for_timeout(50)
    assert weeks_of_bar(pg, "A1") == [3, 4]
    assert json.loads(held[1].request.post_data) == {"start": "2026-10-19", "end": "2026-10-30"}
    second = _apply(plan, "A1", {"start": "2026-10-19", "end": "2026-10-30"})
    pg.box["plan"] = second
    held[1].fulfill(status=200, content_type="application/json", body=json.dumps(second))
    idle(pg)
    assert weeks_of_bar(pg, "A1") == [3, 4]
    assert len(pg.plan_gets) == gets + 1  # the deferred load ran once after the saves
    assert len(held) == 2
    assert real_problems(pg) == []


# ---- the rest ---------------------------------------------------------------------------------------------------

def test_kpis_update_after_editing(browser, real):
    pg = open_page(browser, real, plan=None)
    gauge = ".dash-widget[data-key='schedule_performance'] svg.dash-gauge"
    pg.evaluate("location.hash = '#/dashboard/thesis'")
    pg.wait_for_selector(".dash-board[data-kind='thesis'][data-ready='1']")
    before = pg.get_attribute(gauge, "aria-label")
    assert before.startswith("Schedule performance: 0 percent")
    pg.evaluate("location.hash = '#/timeline'")
    pg.wait_for_selector(PAGE)
    record(pg)
    pg.click(".tl-edit-toggle")
    open_editor(pg, bar_sel("A1"))
    field(pg, "progress").fill("100")
    with pg.expect_response(lambda r: r.request.method == "PUT"):
        field(pg, "progress").press("Enter")
    close_editor(pg)
    pg.evaluate("location.hash = '#/dashboard/thesis'")
    pg.wait_for_selector(".dash-board[data-kind='thesis'][data-ready='1']")
    after = pg.get_attribute(gauge, "aria-label")
    assert after != before and not after.startswith("Schedule performance: 0 percent"), after
    stats = httpx.get(real + "/api/v1/plan/stats").json()
    assert stats["schedule_performance"] > 0
    assert real_problems(pg) == []


def test_focus_never_falls_to_body(browser, real):
    pg = edit_page(browser, real)
    checks = []
    open_editor(pg, bar_sel("C1"))
    field(pg, "name_en").fill("C one")
    with pg.expect_response(lambda r: r.request.method == "PUT"):
        field(pg, "name_en").press("Enter")
    checks.append(active(pg))  # after a save: still in the field
    pg.keyboard.press("Escape")
    checks.append(active(pg))  # after Escape: the bar
    pg.keyboard.press("Enter")
    pg.wait_for_selector(".tl-dialog[open]")
    pg.click(".tl-dialog[open] .tl-delete")
    pg.keyboard.press("Escape")  # leaves the confirmation step only
    checks.append(active(pg))
    assert pg.locator(".tl-dialog[open]").count() == 1
    close_editor(pg)
    checks.append(active(pg))
    with pg.expect_response(lambda r: "/plan/undo" in r.url):
        pg.click(".tl-undo")
    checks.append(active(pg))
    pg.focus(bar_sel("C1"))
    pg.keyboard.press("ArrowRight")
    idle(pg)
    checks.append(active(pg))
    assert all(not c["body"] for c in checks), checks
    assert checks[0]["key"] == "name_en" and checks[1]["code"] == "C1" and checks[2]["cls"].startswith("dash-btn tl-delete")
    assert real_problems(pg) == []


def test_accessible_names_in_both_languages_and_no_words_elsewhere(browser, real):
    pg = edit_page(browser, real)
    assert pg.get_attribute(".tl-edit-toggle", "aria-label") == "Edit the plan"
    assert pg.get_attribute(".tl-edit-toggle", "aria-pressed") == "true"
    assert pg.get_attribute(".tl-undo", "aria-label") == "Undo the last change"
    assert pg.get_attribute(".tl-phase-edit[data-phase='A']", "aria-label") == "Edit phase A"
    assert pg.get_attribute(".tl-ms-done[data-code='M1']", "aria-label") == "M1 reached"
    open_editor(pg, bar_sel("A1"))
    assert pg.get_attribute(".tl-dialog[open] .tl-dialog-close", "aria-label") == "Close"
    labelled = pg.evaluate("""() => [...document.querySelectorAll('.tl-dialog[open] input, .tl-dialog[open] select, .tl-dialog[open] textarea')]
      .every(i => i.labels && i.labels.length === 1 && i.labels[0].textContent.trim().length > 0)""")
    assert labelled
    pg.keyboard.press("Escape")
    switch(pg, "de")
    assert pg.get_attribute(".tl-edit-toggle", "aria-label") == "Plan bearbeiten"
    assert pg.inner_text(".tl-edit-toggle").strip() == "Bearbeiten"
    assert pg.get_attribute(".tl-undo", "aria-label") == "Letzte Änderung rückgängig machen"
    assert pg.get_attribute(".tl-phase-edit[data-phase='A']", "aria-label") == "Phase A bearbeiten"
    assert pg.get_attribute(".tl-ms-done[data-code='M1']", "aria-label") == "M1 erreicht"
    hint = pg.evaluate("document.getElementById(document.querySelector('.tl-bar').getAttribute('aria-describedby')).textContent")
    assert hint.startswith("Bearbeitungsmodus")
    # the rest of the panel still shows no words
    pg.evaluate("location.hash = '#/'")
    pg.wait_for_selector(".panel-home")
    assert visible_text(pg, ".panel-home", skip=".dash-board, [data-data]") == ""
    assert real_problems(pg) == []


def test_only_api_v1_calls_no_console_errors_no_inner_html_and_two_colours(browser, real):
    pg = edit_page(browser, real)
    pg.focus(bar_sel("A1"))
    pg.keyboard.press("ArrowRight")
    idle(pg)
    open_editor(pg, bar_sel("A1"))
    pg.keyboard.press("Escape")
    for u in pg.urls:
        assert u.startswith(real), u
        path = u[len(real):]
        assert path.startswith("/static/") or path.startswith("/api/v1/") or path in ("/", "/#/timeline"), u
    assert real_problems(pg) == [] and not EMOJI.search(pg.inner_text("body"))
    for f in NEW_FILES:
        t = f.read_text(encoding="utf-8")
        code = re.sub(r"^\s*//.*$|\s//\s.*$", "", t, flags=re.M)
        for bad in ("innerHTML", "insertAdjacentHTML", "outerHTML", "localStorage", "sessionStorage", "eval("):
            assert bad not in code, (f.name, bad)
        assert not EMOJI.search(t), f.name
        assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", t), f.name
    css = re.sub(r"/\*.*?\*/", "", (STATIC / "css" / "panel.css").read_text(encoding="utf-8"), flags=re.S)
    rules = re.findall(r"([^{}]*\.tl-(?:edit|handle|ms-done|ms-wrap|phase-edit|readout|dialog|field|check|add|dragging|editing)[^{}]*)\{([^}]*)\}", css)
    assert len(rules) >= 15
    for sel, body in rules:
        for v in re.findall(r"var\((--[\w-]+)", body):
            assert v.startswith("--panel-") or v.startswith("--space-") or v in (
                "--border-width", "--focus-width", "--focus-offset", "--checkbox-size", "--msg-min-height",
                "--line-height-tight"), (sel, v)
        assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(|\d+(px|rem|em)\b", body), sel
    # the handles and the readout use the accent (no new colour)
    handles = " ".join(b for s, b in rules if ".tl-handle" in s and "background" in b)
    assert "var(--panel-accent)" in handles
