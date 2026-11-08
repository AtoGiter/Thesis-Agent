"""Browser tests (Playwright, headless) for cleanup sweep B: error sentences, router guard, field editor merge,
job bar polling limits, results request counter and run picker, dialog backdrop."""
import json
import re
import time

import pytest

from tests.test_ui_fields import env, open_fields  # noqa: F401 (fixtures)
from tests.test_ui_results import T, browser, make_env, page_of  # noqa: F401 (fixtures)
from thesis_agent.store.db import connect
from thesis_agent.store.runs import create_run, finish_run

JOB = {"id": 7, "type": "extract", "status": "running", "error": None,
       "progress": {"paper": 1, "papers": 1, "chunks": 0, "current": "a.pdf", "results": []}}


def fulfil_json(route, body, status=200):
    route.fulfill(status=status, content_type="application/json", body=json.dumps(body))


# ---- 1. api.js: readable 422 sentences ----

@pytest.mark.parametrize("detail,expected", [
    ([{"loc": ["body", "fields", 0, "name"], "msg": "Field required"}], "name: Field required"),
    ([{"loc": ["body", "label"], "msg": "Input should be 'a' or 'b'"}, {"loc": ["body", "ids"], "msg": "too short"}],
     "label: Input should be 'a' or 'b'; ids: too short"),
    ("Plain sentence.", "Plain sentence."),
    ([{"nothing": 1}], "Request failed"),
    ([], "Request failed"),
    (None, "Request failed"),
    ({"x": 1}, "Request failed"),
    ([{"msg": "No location"}], "No location"),
])
def test_format_detail_turns_validation_lists_into_one_sentence(make_env, browser, detail, expected):
    pg = page_of(browser, make_env())
    pg.wait_for_selector("#rows")
    got = pg.evaluate("""async (d) => { const m = await import('/static/js/api.js'); return m.formatDetail(d); }""", detail)
    assert got == expected


def test_fields_page_shows_a_list_shaped_422_as_a_sentence(env, browser):
    _, base = env
    pg = open_fields(browser, base)
    pg.route(re.compile(r".*/api/v1/fields$"), lambda r: fulfil_json(
        r, {"detail": [{"loc": ["body", "fields", 0, "question"], "msg": "String should have at least 1 character"}]}, 422)
        if r.request.method == "PUT" else r.continue_())
    pg.click("#fe-save")
    pg.wait_for_selector("#fe-error:has-text('question')")
    assert pg.locator("#fe-error").inner_text() == "question: String should have at least 1 character"


def test_review_bar_shows_a_list_shaped_422_as_a_sentence(make_env, browser):
    env = make_env(extracted=1)
    pg = page_of(browser, env, "#/papers/1")
    pg.wait_for_selector(".field")
    pg.route(re.compile(r".*/api/v1/claims/\d+/review$"), lambda r: fulfil_json(
        r, {"detail": [{"loc": ["body", "action"], "msg": "Input should be 'approve'"}]}, 422))
    pg.locator(".field", has_text="Solver").first.get_by_role("button", name="Approve").click()
    pg.wait_for_selector(".review-error:has-text('action')")
    assert pg.locator(".review-error", has_text="action").first.inner_text() == "action: Input should be 'approve'"


# ---- 2. router guard ----

def test_cancelling_leave_adds_no_history_entry_and_a_second_hashchange_opens_no_second_dialog(env, browser):
    _, base = env
    pg = open_fields(browser, base)
    pg.locator(".field-row").first.locator("input[data-control=label]").fill("Changed label")
    before = pg.evaluate("history.length")
    pg.click(".app-header nav a[data-route=papers]")
    pg.locator("dialog").wait_for()
    pg.evaluate("location.hash = '#/jobs'")  # a second navigation while the owner is still deciding
    pg.evaluate("location.hash = '#/papers'")
    pg.evaluate("new Promise((r) => setTimeout(r, 0))")
    assert pg.locator("dialog").count() == 1
    pg.locator("dialog").get_by_role("button", name="Stay").click()
    pg.wait_for_selector("dialog", state="detached")
    assert pg.url.endswith("#/fields")
    assert pg.evaluate("history.length") == before
    assert pg.locator(".field-row").first.locator("input[data-control=label]").input_value() == "Changed label"
    # leaving still works after cancelling
    pg.click(".app-header nav a[data-route=papers]")
    pg.locator("dialog").get_by_role("button", name="Leave").click()
    pg.wait_for_selector("#rows")
    assert pg.url.endswith("#/papers")


# ---- 3. field editor ----

def test_new_row_title_and_mover_labels_follow_the_typed_name(env, browser):
    _, base = env
    pg = open_fields(browser, base)
    pg.click("#fe-add")
    row = pg.locator(".field-row").last
    assert row.locator(".fe-title").text_content() == "New field"
    row.locator("input[data-control=name]").fill("my_field")
    assert row.locator(".fe-title").text_content() == "my_field"
    assert row.locator("button[data-control=up]").get_attribute("aria-label") == "Up my_field"
    assert row.locator("button[data-control=down]").get_attribute("aria-label") == "Down my_field"
    assert row.locator("button[data-control=remove]").get_attribute("aria-label") == "Remove my_field"
    row.locator("input[data-control=label]").fill("My label")
    assert row.locator(".fe-title").text_content() == "My label"


def test_edits_typed_while_saving_are_kept_and_stay_unsaved(env, browser):
    settings, base = env
    pg = open_fields(browser, base)
    held = []
    pg.route(re.compile(r".*/api/v1/fields$"), lambda r: held.append(r) if r.request.method == "PUT" else r.continue_())
    first = pg.locator(".field-row").first
    second = pg.locator(".field-row").nth(1)
    first.locator("textarea").fill("Saved question one?")
    pg.click("#fe-save")
    until(pg, lambda: held, "the held request")
    second.locator("input[data-control=label]").fill("Typed while saving")
    pg.click("#fe-add")
    held[0].continue_()
    pg.wait_for_function("document.querySelector('#fe-status').textContent.includes('Saved') "
                         "|| document.querySelector('#fe-status').textContent.includes('out of date')")
    assert pg.locator(".field-row").first.locator("textarea").input_value() == "Saved question one?"
    assert pg.locator(".field-row").nth(1).locator("input[data-control=label]").input_value() == "Typed while saving"
    assert pg.locator(".field-row").last.locator("input[data-control=name]").get_attribute("readonly") is None  # the added row stays new
    # still dirty: leaving asks
    pg.click(".app-header nav a[data-route=papers]")
    assert "Leave without saving?" in pg.locator("dialog").inner_text()


# ---- 4. job bar ----

def job_page(browser, env, job_handler):
    """A page whose job list shows one running job (id 7) and whose GET /jobs/7 is job_handler; fake timers."""
    pg = browser.new_page()
    pg.set_default_timeout(T)
    pg.clock.install()
    counts = {"poll": 0}

    def on_job(route):
        counts["poll"] += 1
        job_handler(route, counts["poll"])

    pg.route(re.compile(r".*/api/v1/jobs\?limit=1$"), lambda r: fulfil_json(r, [JOB]))
    pg.route(re.compile(r".*/api/v1/jobs/7$"), on_job)
    pg.goto(env.base + "/#/papers")
    return pg, counts


def until(pg, cond, what):
    """Wait (bounded) for a Python-side condition: the requests the test counts arrive on this thread."""
    deadline = time.monotonic() + 8
    while not cond():
        assert time.monotonic() < deadline, "timed out waiting for " + what
        pg.evaluate("new Promise((r) => setTimeout(r, 0))")


def next_poll(pg, counts, ms=2000):
    n = counts["poll"]
    pg.clock.run_for(ms)
    until(pg, lambda: counts["poll"] > n, "the next poll")


def settle(pg):
    pg.evaluate("fetch('/health').then((r) => r.text())")  # a round trip: earlier responses were handled before it
    pg.evaluate("new Promise((r) => setTimeout(r, 0))")


def test_five_failed_polls_stop_polling_with_a_plain_message(make_env, browser):
    env = make_env()
    pg, counts = job_page(browser, env, lambda r, n: r.fulfill(status=500, body="boom"))
    until(pg, lambda: counts["poll"] >= 1, "the first poll")
    for _ in range(4):
        next_poll(pg, counts)
    pg.wait_for_selector("#job-bar:has-text('Lost contact with the server.')")
    assert counts["poll"] == 5
    pg.clock.run_for(60_000)
    settle(pg)
    assert counts["poll"] == 5


def test_a_success_between_failures_resets_the_count(make_env, browser):
    env = make_env()

    def handler(route, n):
        if n == 3:
            fulfil_json(route, JOB)
        else:
            route.fulfill(status=500, body="boom")

    pg, counts = job_page(browser, env, handler)
    until(pg, lambda: counts["poll"] >= 1, "the first poll")
    for _ in range(6):
        next_poll(pg, counts)
    settle(pg)
    assert counts["poll"] == 7  # 2 failures, 1 success, then still polling after 6 more
    assert pg.locator("#job-bar:has-text('Lost contact')").count() == 0


def test_404_for_the_job_stops_polling_at_once(make_env, browser):
    env = make_env()
    pg, counts = job_page(browser, env, lambda r, n: fulfil_json(r, {"detail": "Job 7 not found."}, 404))
    pg.wait_for_selector("#job-bar:has-text('This job no longer exists.')")
    pg.clock.run_for(60_000)
    settle(pg)
    assert counts["poll"] == 1


def test_live_region_is_not_rewritten_while_the_text_is_unchanged(make_env, browser):
    env = make_env()
    pg, counts = job_page(browser, env, lambda r, n: fulfil_json(r, JOB))
    pg.wait_for_selector("#job-bar:has-text('Paper 1 of 1')")
    pg.evaluate("""() => { window.__mut = 0;
        new MutationObserver((l) => { window.__mut += l.length; })
            .observe(document.getElementById('job-bar'), {subtree: true, childList: true, characterData: true}); }""")
    for _ in range(3):
        next_poll(pg, counts)
    settle(pg)
    assert pg.evaluate("window.__mut") == 0


def test_polling_reattaches_after_a_bfcache_restore(make_env, browser):
    env = make_env()
    pg, counts = job_page(browser, env, lambda r, n: fulfil_json(r, JOB))
    pg.wait_for_selector("#job-bar:has-text('Paper 1 of 1')")
    pg.evaluate("window.dispatchEvent(new PageTransitionEvent('pagehide', {persisted: true}))")
    n = counts["poll"]
    pg.clock.run_for(10_000)
    settle(pg)
    assert counts["poll"] == n  # paused while away
    pg.evaluate("window.dispatchEvent(new PageTransitionEvent('pageshow', {persisted: true}))")
    until(pg, lambda: counts["poll"] > n, "polling after the restore")
    # a pageshow that is not a bfcache restore changes nothing
    m = counts["poll"]
    pg.evaluate("window.dispatchEvent(new PageTransitionEvent('pageshow', {persisted: false}))")
    settle(pg)
    assert counts["poll"] == m


def test_unmount_removes_the_job_bar_listeners(make_env, browser):
    env = make_env()
    pg = browser.new_page()
    pg.add_init_script("""(() => { window.__ls = {};
        for (const [t, name] of [[window, 'w'], [document, 'd']]) {
            const add = t.addEventListener.bind(t), rem = t.removeEventListener.bind(t);
            t.addEventListener = (type, fn, o) => { const k = name + type; window.__ls[k] = (window.__ls[k] || 0) + 1; add(type, fn, o); };
            t.removeEventListener = (type, fn, o) => { const k = name + type; window.__ls[k] = (window.__ls[k] || 0) - 1; rem(type, fn, o); };
        } })()""")
    pg.goto(env.base + "/#/papers")
    pg.wait_for_selector("#rows")
    keys = ["wpageshow", "wpagehide", "dvisibilitychange"]
    base = pg.evaluate("(k) => k.map((x) => window.__ls[x] || 0)", keys)
    assert base[0] >= 1 and base[1] >= 1
    after = pg.evaluate("""async (k) => {
        const m = await import('/static/js/components/job-bar.js');
        const un = m.mountJobBar(document.createElement('div'));
        const mounted = k.map((x) => window.__ls[x] || 0);
        un();
        return [mounted, k.map((x) => window.__ls[x] || 0)]; }""", keys)
    assert after[0] == [b + 1 for b in base]
    assert after[1] == base


# ---- 5. results: request counter and run picker ----

def _failed_run(env):
    conn = connect(env.settings.db_path)
    try:
        rid = create_run(conn, 1, "fake", "m-failed", "h")
        finish_run(conn, rid, "failed", None, "boom")
    finally:
        conn.close()
    return rid


def test_run_picker_lists_runs_with_results_and_groups_the_rest_disabled(make_env, browser):
    env = make_env(extracted=2)
    _failed_run(env)
    pg = page_of(browser, env, "#/papers/1")
    pg.wait_for_selector("#run-picker")
    plain = pg.locator("#run-picker > option")
    assert plain.count() == 2
    assert all("done" in t for t in plain.all_inner_texts())
    group = pg.locator("#run-picker > optgroup")
    assert group.count() == 1
    assert group.get_attribute("label") == "No results (failed, interrupted or skipped)"
    assert group.get_attribute("disabled") is not None
    assert group.locator("option").count() == 1 and "failed" in group.locator("option").inner_text()


def test_a_stale_response_never_overwrites_a_newer_one(make_env, browser):
    env = make_env(extracted=2)
    pg = page_of(browser, env, "#/papers/1")
    pg.wait_for_selector(".field")
    held = []
    pg.route(re.compile(r".*/api/v1/papers/1/extraction\?run_id=1$"), lambda r: held.append(r))
    pg.select_option("#run-picker", "1")  # request A, held
    until(pg, lambda: held, "the held request")
    pg.select_option("#run-picker", "2")  # request B: answered at once
    pg.wait_for_function("[...document.querySelectorAll('.field')].some((f) => /Solver/.test(f.textContent) && f.querySelector('.fval').textContent === 'HiGHS1')")
    with pg.expect_response(re.compile(r".*extraction\?run_id=1$")):
        held[0].continue_()
    settle(pg)
    settle(pg)
    assert pg.locator(".field", has_text="Solver").first.locator(".fval").inner_text() == "HiGHS1"
    assert pg.locator("#run-picker").input_value() == "2"


def test_a_job_finished_refresh_overlapping_a_run_pick_cannot_be_overwritten_by_the_older_pick(make_env, browser):
    env = make_env(extracted=2)
    pg = page_of(browser, env, "#/papers/1")
    pg.wait_for_selector(".field")
    held = []
    pg.route(re.compile(r".*/api/v1/papers/1/extraction\?run_id=1$"), lambda r: held.append(r))
    pg.select_option("#run-picker", "1")
    until(pg, lambda: held, "the held request")
    with pg.expect_response(re.compile(r".*/api/v1/papers/1/extraction$")):  # the refresh: newest run
        pg.evaluate("import('/static/js/store.js').then((m) => m.set({jobsFinished: 1}))")
    settle(pg)
    with pg.expect_response(re.compile(r".*extraction\?run_id=1$")):
        held[0].continue_()
    settle(pg)
    settle(pg)
    assert pg.locator(".field", has_text="Solver").first.locator(".fval").inner_text() == "HiGHS1"


# ---- 6. dialog backdrop ----

def test_click_in_the_dialog_padding_does_not_dismiss_but_outside_does(make_env, browser):
    env = make_env()
    pg = page_of(browser, env)
    pg.wait_for_selector("#rows")
    pg.evaluate("""async () => {
        const m = await import('/static/js/components/dialog.js');
        window.__result = undefined;
        m.openDialog({title: 'Sure?', body: 'Really?'}).then((r) => { window.__result = r; });
    }""")
    pg.wait_for_selector("dialog[open]")
    box = pg.evaluate("(() => { const r = document.querySelector('dialog').getBoundingClientRect(); "
                      "return {l: r.left, t: r.top, w: r.width, h: r.height}; })()")
    pg.mouse.click(box["l"] + 3, box["t"] + 3)  # inside the box, in its padding
    pg.mouse.click(box["l"] + box["w"] - 3, box["t"] + box["h"] - 3)
    settle(pg)
    assert pg.locator("dialog[open]").count() == 1 and pg.evaluate("window.__result") is None
    pg.mouse.click(box["l"] - 5, box["t"] - 5)  # outside
    pg.wait_for_function("window.__result !== undefined")
    assert pg.evaluate("window.__result") is False


# ---- 8. own note leaves stats.verified alone ----

def test_adding_an_own_note_leaves_the_verified_count_unchanged(make_env, browser):
    env = make_env(extracted=1)
    pg = page_of(browser, env, "#/papers/1")
    pg.wait_for_selector(".field")
    before = pg.locator(".results-head .meta").inner_text()
    assert "1 answers verified" in before
    card = pg.locator(".field", has_text="Not stated in this paper.").first
    card.get_by_role("button", name="Add my own note").click()
    card.get_by_label("Your own note").fill("Section 4 says so")
    card.get_by_role("button", name="Save").click()
    pg.wait_for_selector(".own-note")
    assert pg.locator(".results-head .meta").inner_text() == before


# ---- 2b. router guard without the Navigation API (fallback path) ----

def fallback_fields_page(browser, base):
    pg = browser.new_page()
    pg.set_default_timeout(T)
    pg.add_init_script("delete window.navigation")
    pg.goto(base + "/#/papers")
    pg.wait_for_selector("#rows")
    assert pg.evaluate("window.navigation") is None
    pg.click(".app-header nav a[data-route=fields]")
    pg.wait_for_selector("#fe-list .field-row")
    pg.locator(".field-row").first.locator("input[data-control=label]").fill("Changed label")
    return pg


def dialog_open(pg):
    pg.wait_for_selector("dialog[open]")


def test_fallback_second_hashchange_while_dialog_open_keeps_exactly_one_dialog(env, browser):
    _, base = env
    pg = fallback_fields_page(browser, base)
    pg.click(".app-header nav a[data-route=papers]")
    dialog_open(pg)
    pg.evaluate("location.hash = '#/jobs'")
    pg.wait_for_function("location.hash === '#/jobs'")
    pg.evaluate("location.hash = '#/papers'")
    pg.wait_for_function("location.hash === '#/papers'")
    assert pg.locator("dialog").count() == 1
    pg.locator("dialog").get_by_role("button", name="Stay").click()
    pg.wait_for_selector("dialog", state="detached")
    pg.wait_for_function("location.hash === '#/fields'")
    assert pg.locator("#fe-list .field-row").count() > 0


def test_fallback_leave_navigates_and_keeps_the_edits_discarded(env, browser):
    _, base = env
    pg = fallback_fields_page(browser, base)
    pg.click(".app-header nav a[data-route=papers]")
    pg.locator("dialog").get_by_role("button", name="Leave").click()
    pg.wait_for_selector("#rows")
    pg.wait_for_selector("dialog", state="detached")
    assert pg.evaluate("location.hash") == "#/papers"
    pg.click(".app-header nav a[data-route=fields]")  # the edit was discarded: no prompt on the way out
    pg.wait_for_selector("#fe-list .field-row")
    assert pg.locator(".field-row").first.locator("input[data-control=label]").input_value() != "Changed label"
    pg.click(".app-header nav a[data-route=jobs]")
    pg.wait_for_selector("#job-rows")
    assert pg.locator("dialog").count() == 0


def test_fallback_cancel_returns_to_the_original_url_and_back_goes_to_the_previous_entry_without_duplicates(env, browser):
    _, base = env
    pg = fallback_fields_page(browser, base)
    pg.click(".app-header nav a[data-route=papers]")
    dialog_open(pg)
    pg.locator("dialog").get_by_role("button", name="Stay").click()
    pg.wait_for_selector("dialog", state="detached")
    pg.wait_for_function("location.hash === '#/fields'")
    assert pg.locator(".field-row").first.locator("input[data-control=label]").input_value() == "Changed label"
    pg.evaluate("history.back()")
    pg.wait_for_function("location.hash === '#/papers'")  # entry A, not a duplicate of the fields entry
    # the edit is still unsaved, so leaving by Back asks again (once); no stale dialog from the cancelled leave
    dialog_open(pg)
    assert pg.locator("dialog").count() == 1
    pg.locator("dialog").get_by_role("button", name="Leave").click()
    pg.wait_for_selector("#rows")
    pg.wait_for_selector("dialog", state="detached")
    assert pg.evaluate("location.hash") == "#/papers"


def test_fallback_does_not_block_later_navigation(env, browser):
    _, base = env
    pg = fallback_fields_page(browser, base)
    pg.click(".app-header nav a[data-route=papers]")
    dialog_open(pg)
    pg.locator("dialog").get_by_role("button", name="Stay").click()
    pg.wait_for_function("location.hash === '#/fields'")
    pg.click(".app-header nav a[data-route=jobs]")  # still dirty: asks again
    dialog_open(pg)
    assert pg.locator("dialog").count() == 1
    pg.locator("dialog").get_by_role("button", name="Leave").click()
    pg.wait_for_selector("#job-rows")
    assert pg.evaluate("location.hash") == "#/jobs"


# ---- 2c. fallback: Back / Forward traversals and the per-entry index ----

COUNT_DIALOGS = """() => { window.__dialogs = 0;
    new MutationObserver((l) => l.forEach((r) => r.addedNodes.forEach((n) => { if (n.nodeName === 'DIALOG') window.__dialogs++; })))
        .observe(document.body, {childList: true}); }"""


def question(pg):
    return pg.locator(".field-row").first.locator("textarea")


def fallback_dirty_question(browser, base):
    """A (#/papers) -> B (#/fields) with an unsaved edit in the first question, no Navigation API."""
    pg = browser.new_page()
    pg.set_default_timeout(T)
    pg.add_init_script("delete window.navigation")
    pg.goto(base + "/#/papers")
    pg.wait_for_selector("#rows")
    assert pg.evaluate("window.navigation") is None
    pg.click(".app-header nav a[data-route=fields]")
    pg.wait_for_selector("#fe-list .field-row")
    question(pg).fill("Typed, not saved?")
    return pg


def test_fallback_back_traversal_stay_keeps_fields_page_and_unsaved_edit(env, browser):
    _, base = env
    pg = fallback_dirty_question(browser, base)
    pg.evaluate(COUNT_DIALOGS)
    pg.evaluate("history.back()")
    dialog_open(pg)
    pg.locator("dialog").get_by_role("button", name="Stay").click()
    pg.wait_for_selector("dialog", state="detached")
    pg.wait_for_function("location.hash === '#/fields'")
    assert question(pg).input_value() == "Typed, not saved?"
    assert pg.evaluate("window.__dialogs") == 1
    pg.evaluate("history.back()")  # a second Back asks again
    dialog_open(pg)
    assert pg.evaluate("window.__dialogs") == 2 and pg.locator("dialog").count() == 1
    pg.locator("dialog").get_by_role("button", name="Stay").click()
    pg.wait_for_function("location.hash === '#/fields'")
    assert question(pg).input_value() == "Typed, not saved?"


def test_fallback_back_traversal_leave_goes_to_previous_route(env, browser):
    _, base = env
    pg = fallback_dirty_question(browser, base)
    pg.evaluate("history.back()")
    dialog_open(pg)
    pg.locator("dialog").get_by_role("button", name="Leave").click()
    pg.wait_for_selector("#rows")
    pg.wait_for_selector("dialog", state="detached")
    assert pg.evaluate("location.hash") == "#/papers"


def test_fallback_forward_traversal_stay(env, browser):
    _, base = env
    pg = fallback_dirty_question(browser, base)
    pg.evaluate("history.back()")
    dialog_open(pg)
    pg.locator("dialog").get_by_role("button", name="Leave").click()
    pg.wait_for_selector("#rows")
    pg.evaluate("history.forward()")  # the edit was discarded: no prompt
    pg.wait_for_selector("#fe-list .field-row")
    assert pg.locator("dialog").count() == 0 and pg.evaluate("location.hash") == "#/fields"
    question(pg).fill("Dirty again")
    pg.evaluate("history.back()")
    dialog_open(pg)
    pg.locator("dialog").get_by_role("button", name="Stay").click()
    pg.wait_for_function("location.hash === '#/fields'")
    assert question(pg).input_value() == "Dirty again"
    pg.evaluate("history.back()")  # bookkeeping is still consistent: asks again, Leave goes to A
    dialog_open(pg)
    pg.locator("dialog").get_by_role("button", name="Leave").click()
    pg.wait_for_selector("#rows")
    assert pg.evaluate("location.hash") == "#/papers"


def test_fallback_history_index_assigned_on_first_load_and_on_push(env, browser):
    _, base = env
    pg = browser.new_page()
    pg.set_default_timeout(T)
    pg.add_init_script("delete window.navigation")
    pg.goto(base + "/#/papers")
    pg.wait_for_selector("#rows")
    assert pg.evaluate("window.navigation") is None
    assert pg.evaluate("history.state && history.state.i") == 0
    pg.click(".app-header nav a[data-route=fields]")
    pg.wait_for_selector("#fe-list .field-row")
    assert pg.evaluate("history.state.i") == 1
    pg.click(".app-header nav a[data-route=jobs]")
    pg.wait_for_selector("#job-rows")
    assert pg.evaluate("history.state.i") == 2


def test_fallback_reload_resumes_from_the_index_in_history_state(env, browser):
    _, base = env
    pg = fallback_dirty_question(browser, base)
    pg.evaluate("history.state.i")  # 1
    pg.reload()
    pg.wait_for_selector("#fe-list .field-row")
    assert pg.evaluate("window.navigation") is None and pg.evaluate("history.state.i") == 1
    question(pg).fill("Typed after reload")
    pg.evaluate("history.back()")
    dialog_open(pg)
    pg.locator("dialog").get_by_role("button", name="Stay").click()
    pg.wait_for_function("location.hash === '#/fields'")
    assert question(pg).input_value() == "Typed after reload"
    pg.click(".app-header nav a[data-route=jobs]")
    dialog_open(pg)
    pg.locator("dialog").get_by_role("button", name="Leave").click()
    pg.wait_for_selector("#job-rows")
    assert pg.evaluate("history.state.i") == 2


# ---- 2d. final review: back to the original hash under an open dialog; a restore that fires no hashchange ----

@pytest.mark.parametrize("with_navigation_api", [True, False], ids=["navigation-api", "fallback"])
def test_back_then_forward_to_the_original_hash_keeps_the_edit_and_one_dialog(env, browser, with_navigation_api):
    _, base = env
    pg = open_fields(browser, base) if with_navigation_api else fallback_fields_page(browser, base)
    if with_navigation_api:
        pg.goto(base + "/#/papers")
        pg.wait_for_selector("#rows")
        pg.click(".app-header nav a[data-route=fields]")
        pg.wait_for_selector("#fe-list .field-row")
        pg.locator(".field-row").first.locator("input[data-control=label]").fill("Changed label")
    pg.evaluate(COUNT_DIALOGS)
    pg.click(".app-header nav a[data-route=jobs]")
    dialog_open(pg)
    if with_navigation_api:  # the click was cancelled: Back leaves the page, Forward returns to the original hash
        pg.evaluate("history.back()")
        pg.wait_for_function("location.hash === '#/papers'")
        pg.evaluate("history.forward()")
    else:  # the new entry exists already: Back is the original hash
        pg.evaluate("history.back()")
    pg.wait_for_function("location.hash === '#/fields'")
    pg.evaluate("new Promise((r) => setTimeout(r, 100))")
    assert pg.locator("dialog").count() == 1
    assert pg.evaluate("window.__dialogs") == 1
    assert pg.locator(".field-row").first.locator("input[data-control=label]").input_value() == "Changed label"
    pg.locator("dialog").get_by_role("button", name="Stay").click()
    pg.wait_for_selector("dialog", state="detached")
    assert pg.locator(".field-row").first.locator("input[data-control=label]").input_value() == "Changed label"


def test_fallback_restore_that_fires_no_hashchange_does_not_swallow_the_next_navigation(env, browser):
    _, base = env
    pg = fallback_fields_page(browser, base)
    pg.evaluate("history.go = () => {}")  # the browser ignores go(): no hashchange will ever arrive
    pg.click(".app-header nav a[data-route=papers]")
    dialog_open(pg)
    pg.locator("dialog").get_by_role("button", name="Stay").click()
    pg.wait_for_selector("dialog", state="detached")
    pg.wait_for_timeout(800)
    pg.evaluate("location.hash = '#/jobs'")  # a real navigation, still dirty: must ask
    dialog_open(pg)
    assert pg.locator("dialog").count() == 1
