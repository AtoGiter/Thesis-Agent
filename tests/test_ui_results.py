"""Browser tests (Playwright, headless): results view, run picker, job bar, jobs view, model control."""
import json
import time

import httpx
import pytest
from playwright.sync_api import sync_playwright

from tests.conftest import make_lang_pdf, make_scanned_pdf
from tests.fakes import FakeProvider
from tests.ui_server import GatedProvider, serve
from thesis_agent.config import Settings
from thesis_agent.fields import load_fields
from thesis_agent.stages.extract import extract_paper
from thesis_agent.stages.ingest import scan_folder
from thesis_agent.store.db import connect

PAGE = "Method. We solve a linear program with the HiGHS solver over a rolling horizon of twenty-four hours."
QUOTE = "solve a linear program with the HiGHS solver"
T = 10_000  # ms; every wait is bounded


def reply(value="HiGHS", sector=None):
    return json.dumps({"fields": {"solver": {"value": value, "evidence": [{"quote": QUOTE, "page": 1}]}},
                       "limitations": [], "sector": sector})


class Env:
    def __init__(self, tmp_path, papers=1, extracted=0, scanned=False):
        template = tmp_path / "system.md"  # a private copy, so a test may edit the prompt
        template.write_text(Settings().template_path.read_text(encoding="utf-8"), encoding="utf-8")
        self.settings = Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c", template_path=template)
        for i in range(papers):
            make_lang_pdf(tmp_path / "p" / f"{'abc'[i]}.pdf", [PAGE + " " + "xyz"[i] * 3])
        if scanned:
            make_scanned_pdf(tmp_path / "p" / "s.pdf")
        conn = connect(self.settings.db_path)
        scan_folder(tmp_path / "p", conn)
        for n in range(extracted):
            extract_paper(conn, 1, FakeProvider([reply(f"HiGHS{n}", "same sector")]), self.settings, force=True,
                          fields=load_fields(self.settings.fields_path),
                          template=self.settings.template_path.read_text())
        conn.close()
        self.provider = GatedProvider([reply()])
        self.base, self.server, self.app = serve(self.settings, lambda model: self.provider)

    def stop(self):
        self.provider.gate.set()
        self.server.should_exit = True


@pytest.fixture
def make_env(tmp_path):
    envs = []

    def make(**kw):
        env = Env(tmp_path, **kw)
        envs.append(env)
        return env
    yield make
    for e in envs:
        e.stop()


@pytest.fixture
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def page_of(browser, env, path="#/papers", **kw):
    pg = browser.new_page(**kw)
    pg.set_default_timeout(T)
    pg.goto(env.base + "/" + path)
    return pg


def row(pg, name):
    return pg.locator("#rows tr", has_text=name)


# ---- starting extraction and the job bar ----

def test_extract_button_runs_job_and_shows_progress_then_results(make_env, browser):
    env = make_env()
    pg = page_of(browser, env)
    pg.wait_for_selector("#rows input[type=checkbox]")
    pg.fill("#model", "fake-model")
    row(pg, "a.pdf").get_by_role("button", name="Extract", exact=False).first.click()
    pg.wait_for_selector("#job-bar:has-text('Paper 1 of 1')")  # the model call is blocked: job is running
    assert pg.locator("#job-bar button", has_text="Cancel").is_visible()
    assert pg.get_attribute("#job-bar", "aria-live") == "polite"
    env.provider.gate.set()
    pg.wait_for_selector("#job-bar:has-text('Done: 1 extracted, 0 failed')")
    assert "see Jobs" in pg.locator("#job-bar").inner_text()
    pg.wait_for_selector("#rows button:has-text('View results')")  # the papers list refreshed by itself
    pg.click("text=View results")
    pg.wait_for_selector(".field")
    solver = pg.locator(".field", has_text="Solver").first
    assert "HiGHS" in solver.locator(".fval").inner_text()
    assert env.provider.calls


def test_extract_without_model_shows_plain_error(make_env, browser):
    env = make_env()
    pg = page_of(browser, env)
    pg.wait_for_selector("#rows input[type=checkbox]")
    row(pg, "a.pdf").get_by_role("button", name="Extract", exact=False).first.click()
    pg.wait_for_selector("#msg.error:has-text('Choose a model')")


def test_extract_selected_button_posts_selected_ids(make_env, browser):
    env = make_env(papers=3)
    pg = page_of(browser, env)
    pg.wait_for_selector("#rows input[type=checkbox]")
    pg.fill("#model", "fake-model")
    pg.locator("#rows input[type=checkbox]").nth(0).check()
    pg.locator("#rows input[type=checkbox]").nth(2).check()
    with pg.expect_request(lambda r: r.method == "POST" and r.url.endswith("/api/v1/jobs")) as info:
        pg.click("#bulk-extract")
    body = info.value.post_data_json
    assert body == {"type": "extract", "paper_ids": [1, 3], "model": "fake-model", "force": False}


def test_extract_disabled_for_scanned_papers(make_env, browser):
    env = make_env(scanned=True)
    pg = page_of(browser, env)
    pg.wait_for_selector("#rows input[type=checkbox]")
    assert row(pg, "s.pdf").locator("button", has_text="Extract").first.is_disabled()
    assert row(pg, "a.pdf").locator("button", has_text="Extract").first.is_enabled()


def test_cancel_button_stops_job(make_env, browser):
    env = make_env()
    pg = page_of(browser, env)
    pg.wait_for_selector("#rows input[type=checkbox]")
    pg.fill("#model", "fake-model")
    row(pg, "a.pdf").get_by_role("button", name="Extract", exact=False).first.click()
    pg.wait_for_selector("#job-bar:has-text('Paper 1 of 1')")
    with pg.expect_response(lambda r: r.url.endswith("/api/v1/jobs/1/cancel")) as resp:
        pg.click("#job-bar button:has-text('Cancel')")
    assert resp.value.status == 200  # the server has the cancel request before the model call is released
    env.provider.gate.set()
    pg.wait_for_selector("#job-bar:has-text('Cancelled.')")
    assert pg.locator("#job-bar button").count() == 0
    jobs = httpx.get(env.base + "/api/v1/jobs").json()
    assert jobs[0]["status"] == "cancelled"


def test_job_bar_attaches_to_running_job_on_load(make_env, browser):
    env = make_env()
    env.app.state.jobs.enqueue("extract", {"paper_ids": [1], "model": "fake-model", "force": False})
    assert env.provider.started.wait(10)
    pg = page_of(browser, env, "#/jobs")
    pg.wait_for_selector("#job-bar:has-text('Paper 1 of 1')")
    env.provider.gate.set()
    pg.wait_for_selector("#job-bar:has-text('Done:')")
    pg.wait_for_selector("#job-rows tr:has-text('done')")  # the jobs view refreshed when the bar finished


def test_polling_stops_after_job_finishes(make_env, browser):
    env = make_env()
    pg = browser.new_page()
    pg.set_default_timeout(T)
    hits = []
    pg.on("request", lambda r: hits.append(r.url) if r.url.split("?")[0].endswith("/api/v1/jobs/1") else None)
    pg.goto(env.base + "/#/papers")
    pg.wait_for_selector("#rows input[type=checkbox]")
    pg.fill("#model", "fake-model")
    row(pg, "a.pdf").get_by_role("button", name="Extract", exact=False).first.click()
    pg.wait_for_selector("#job-bar:has-text('Paper 1 of 1')")
    env.provider.gate.set()
    pg.wait_for_selector("#job-bar:has-text('Done:')")
    seen = len(hits)
    assert seen >= 2
    pg.wait_for_timeout(4500)  # more than two poll intervals
    assert len(hits) == seen


def test_job_bar_polls_one_request_at_a_time(make_env, browser):
    env = make_env()
    pg = browser.new_page()
    pg.set_default_timeout(T)
    open_now, worst = [0], [0]

    def start(r):
        if r.url.split("?")[0].endswith("/api/v1/jobs/1"):
            open_now[0] += 1
            worst[0] = max(worst[0], open_now[0])

    def end(r):
        if r.url.split("?")[0].endswith("/api/v1/jobs/1"):
            open_now[0] -= 1
    pg.on("request", start)
    pg.on("requestfinished", end)
    pg.on("requestfailed", end)
    pg.goto(env.base + "/#/papers")
    pg.wait_for_selector("#rows input[type=checkbox]")
    pg.fill("#model", "fake-model")
    row(pg, "a.pdf").get_by_role("button", name="Extract", exact=False).first.click()
    pg.wait_for_selector("#job-bar:has-text('Paper 1 of 1')")
    pg.wait_for_timeout(2500)
    env.provider.gate.set()
    pg.wait_for_selector("#job-bar:has-text('Done:')")
    assert worst[0] == 1


# ---- results view ----

def test_run_picker_switches_between_two_runs(make_env, browser):
    env = make_env(extracted=2)
    pg = page_of(browser, env, "#/papers/1")
    pg.wait_for_selector("#run-picker")
    options = pg.locator("#run-picker option")
    assert options.count() == 2
    assert "current" in options.nth(0).inner_text() and "current" not in options.nth(1).inner_text()
    assert options.nth(0).inner_text().startswith("Run 2 · fake-model")
    solver = pg.locator(".field", has_text="Solver").first
    assert "HiGHS1" in solver.locator(".fval").inner_text()
    pg.select_option("#run-picker", index=1)
    pg.wait_for_function("[...document.querySelectorAll('.field .fval')].some(e => e.textContent === 'HiGHS0')")
    assert "HiGHS0" in pg.locator(".field", has_text="Solver").first.locator(".fval").inner_text()
    assert pg.locator("#run-picker").input_value() == "1"
    assert "Read by fake-model · prompt" in pg.locator(".results-head .meta").inner_text()


def test_out_of_date_notice_after_fields_change(make_env, browser):
    env = make_env(extracted=1)
    pg = page_of(browser, env, "#/papers/1")
    pg.wait_for_selector(".field")
    assert pg.locator(".notice").count() == 0
    env.app.state.template += "\nAlso mention the year."
    pg.reload()
    pg.wait_for_selector(".notice")
    assert pg.locator(".notice").inner_text() == "Read with an older prompt version — extract again to update."
    assert pg.get_attribute(".notice", "role") == "status"


def test_evidence_stays_hidden_until_arrow_click(make_env, browser):
    env = make_env(extracted=1)
    pg = page_of(browser, env, "#/papers/1")
    pg.wait_for_selector(".field")
    solver = pg.locator(".field", has_text="Solver").first
    assert "HiGHS" in solver.inner_text()
    quote = solver.locator("blockquote.quote")
    assert not quote.is_visible()
    solver.locator("details.evidence summary").click()
    assert quote.is_visible()
    assert "solve a linear program with the HiGHS solver" in quote.inner_text()
    assert "Page 1" in quote.inner_text()
    assert "Based on 1 passage" in solver.locator("summary").inner_text()
    assert "Not stated in this paper." in pg.locator(".field", has_text="Economics").first.inner_text()


def test_unread_paper_shows_extract_prompt(make_env, browser):
    env = make_env()
    pg = page_of(browser, env, "#/papers/1")
    pg.wait_for_selector("text=This paper has not been read yet.")
    assert pg.locator("button", has_text="Extract this paper").is_visible()
    assert pg.locator(".field").count() == 0
    pg.fill("#model", "fake-model")
    pg.click("text=Extract this paper")
    pg.wait_for_selector("#job-bar:has-text('Paper 1 of 1')")
    env.provider.gate.set()
    pg.wait_for_selector("#results .field")  # the view reloaded itself when the job finished
    assert "HiGHS" in pg.locator(".field", has_text="Solver").first.inner_text()


def test_results_view_escapes_html_in_quotes(make_env, browser):
    env = make_env(extracted=1)
    conn = connect(env.settings.db_path)
    conn.execute("UPDATE evidence SET quote = ?", ("<img src=x onerror=alert(1)>",))
    conn.commit()
    conn.close()
    pg = page_of(browser, env, "#/papers/1")
    pg.wait_for_selector(".field")
    pg.locator("details.evidence summary").first.click()
    assert "<img src=x onerror=alert(1)>" in pg.locator("blockquote.quote").first.inner_text()
    assert pg.locator("#results img").count() == 0


def test_results_for_unknown_paper_shows_plain_message(make_env, browser):
    env = make_env()
    pg = page_of(browser, env, "#/papers/99")
    pg.wait_for_selector("#msg.error:has-text('Paper 99 not found')")


# ---- jobs view ----

def test_jobs_view_lists_jobs_with_errors(make_env, browser):
    env = make_env()
    env.provider.gate.set()
    env.app.state.jobs.enqueue("extract", {"paper_ids": [1, 999], "model": "fake-model", "force": False})
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and httpx.get(env.base + "/api/v1/jobs").json()[0]["status"] != "done":
        time.sleep(0.05)
    pg = page_of(browser, env, "#/jobs")
    pg.wait_for_selector("#job-rows tr:has-text('#1')")
    tr = pg.locator("#job-rows tr").first
    assert "done" in tr.inner_text()
    assert not pg.locator("li", has_text="Paper 999").is_visible()
    tr.locator("details.job-results summary").click()
    assert "Paper 999 not found" in tr.locator("li.failed").inner_text()
    assert "a.pdf: done" in tr.inner_text()


# ---- model control ----

def test_model_datalist_lists_installed_models_and_shows_ollama_error(make_env, browser):
    env = make_env()
    tags = {"models": [{"name": "qwen3:8b", "size": 1}, {"name": "llama3:latest", "size": 2}]}
    env.app.state.http_transport = httpx.MockTransport(lambda r: httpx.Response(200, json=tags))
    pg = page_of(browser, env)
    pg.wait_for_selector("#rows input[type=checkbox]")
    pg.wait_for_function("document.querySelectorAll('#model-list option').length === 2")
    values = pg.eval_on_selector_all("#model-list option", "els => els.map(e => e.value)")
    assert values == ["qwen3:8b", "llama3:latest"]
    assert pg.inner_text("#model-hint") == ""
    assert pg.get_attribute("#model", "list") == "model-list"

    def down(request):
        raise httpx.ConnectError("refused")
    env.app.state.http_transport = httpx.MockTransport(down)
    pg.reload()
    pg.wait_for_function("document.getElementById('model-hint').textContent !== ''")
    assert pg.inner_text("#model-hint") == "Ollama is not running. Start the Ollama app, then reload."
    assert pg.locator("#model-list option").count() == 0


def test_model_choice_is_remembered_and_works_with_storage_blocked(make_env, browser):
    env = make_env()
    env.app.state.http_transport = httpx.MockTransport(lambda r: httpx.Response(200, json={"models": []}))
    pg = page_of(browser, env)
    pg.wait_for_selector("#model")
    pg.fill("#model", "my-model:1b")
    pg.press("#model", "Tab")
    pg.reload()
    pg.wait_for_selector("#model")
    assert pg.input_value("#model") == "my-model:1b"

    ctx = browser.new_context()
    ctx.add_init_script("Object.defineProperty(window, 'localStorage', {get() { throw new Error('blocked'); }});")
    blocked = ctx.new_page()
    blocked.set_default_timeout(T)
    errors = []
    blocked.on("pageerror", lambda e: errors.append(str(e)))
    blocked.goto(env.base + "/#/papers")
    blocked.wait_for_selector("#rows input[type=checkbox]")
    # no localStorage here: the box shows the model stored as the panel's `model` setting by the first page
    blocked.wait_for_function("document.getElementById('model').value === 'my-model:1b'")
    blocked.fill("#model", "other-model")
    with blocked.expect_request(lambda r: r.method == "POST" and r.url.endswith("/api/v1/jobs")) as info:
        row(blocked, "a.pdf").get_by_role("button", name="Extract", exact=False).first.click()
    assert info.value.post_data_json["model"] == "other-model"
    blocked.wait_for_selector("#job-bar:has-text('Paper 1 of 1')")
    assert not errors, errors
    ctx.close()


# ---- fix round 1 ----

def test_results_header_shows_the_complete_text(make_env, browser):
    import re
    env = make_env(extracted=1)
    run = httpx.get(env.base + "/api/v1/papers/1/extraction").json()
    assert run["sector"] == "same sector"
    n, m = run["stats"]["verified"], run["stats"]["rejected"]
    pg = page_of(browser, env, "#/papers/1")
    pg.wait_for_selector(".results-head .meta")
    text = pg.inner_text(".results-head .meta")
    expected = re.compile("^" + re.escape(f"Read by fake-model · prompt {run['prompt_hash']} · ") + r"\d{4}-\d{2}-\d{2}"
                          + re.escape(f" · {n} answers verified, {m} rejected · sector: same sector") + "$")
    assert expected.match(text), text
    assert pg.inner_text(".results-head h2") == "a.pdf"


def test_extract_again_button_updates_an_out_of_date_paper(make_env, browser):
    env = make_env(extracted=1)
    changed = env.settings.template_path.read_text(encoding="utf-8") + "\nAlso mention the year."
    env.settings.template_path.write_text(changed, encoding="utf-8")
    env.app.state.template = changed
    pg = page_of(browser, env, "#/papers/1")
    pg.wait_for_selector(".notice")
    btn = pg.locator("#extract-again")
    assert btn.inner_text() == "Extract again" and "primary" in btn.get_attribute("class")
    pg.fill("#model", "fake-model")
    with pg.expect_request(lambda r: r.method == "POST" and r.url.endswith("/api/v1/jobs")) as info:
        btn.click()
    assert info.value.post_data_json == {"type": "extract", "paper_ids": [1], "model": "fake-model", "force": False}
    pg.wait_for_selector("#job-bar:has-text('Paper 1 of 1')")
    env.provider.gate.set()
    pg.wait_for_selector("#job-bar:has-text('Done:')")
    pg.wait_for_function("document.querySelector('.notice') === null")
    assert pg.locator(".run-picker option").count() == 2


def test_extract_again_is_plain_when_up_to_date(make_env, browser):
    env = make_env(extracted=1)
    pg = page_of(browser, env, "#/papers/1")
    pg.wait_for_selector("#extract-again")
    assert "primary" not in (pg.get_attribute("#extract-again", "class") or "")
    assert pg.locator(".notice").count() == 0


def test_cancelling_text_stays_until_the_job_ends(make_env, browser):
    env = make_env()
    pg = page_of(browser, env)
    pg.wait_for_selector("#rows input[type=checkbox]")
    # Count the job polls whose answer the page has fully processed, so the test waits for state, not for time.
    pg.evaluate("""() => { window.__polls = 0; const f = window.fetch;
      window.fetch = (u, o) => {
        const p = f(u, o);
        if (!/\\/api\\/v1\\/jobs\\/1(\\?|$)/.test(String(u)) || (o && o.method && o.method !== 'GET')) return p;
        return p.then((r) => { const j = r.json.bind(r); r.json = () => j().then((d) => { window.__polls++; return d; }); return r; });
      }; }""")
    pg.fill("#model", "fake-model")
    row(pg, "a.pdf").get_by_role("button", name="Extract", exact=False).first.click()
    pg.wait_for_selector("#job-bar:has-text('Paper 1 of 1')")
    assert env.provider.started.wait(10)  # the model call is blocked now, so the job cannot end before the gate opens
    pg.click("#job-bar button:has-text('Cancel')")
    want = "Cancelling… (it stops after the current step)"
    pg.wait_for_function("(w) => document.querySelector('#job-bar .job-text')?.textContent === w "
                         "&& document.querySelector('#job-bar button')?.disabled === true", arg=want)
    seen = pg.evaluate("window.__polls")
    pg.wait_for_function("(n) => window.__polls > n", arg=seen)  # a later poll answered while the model is still blocked
    pg.evaluate("new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))")  # let the page draw it
    assert pg.inner_text("#job-bar .job-text") == want
    assert pg.locator("#job-bar button").is_disabled()
    env.provider.gate.set()
    pg.wait_for_selector("#job-bar:has-text('Cancelled.')")


def test_status_chip_is_one_line_and_mark_as_buttons_sit_side_by_side(make_env, browser):
    env = make_env(papers=2)
    pg = page_of(browser, env, viewport={"width": 1100, "height": 800})
    pg.wait_for_selector("#rows input[type=checkbox]")
    pg.evaluate("document.fonts.ready")
    chip_h = pg.evaluate("""() => { const c = document.querySelector('#rows .chip');
        return [c.getBoundingClientRect().height, parseFloat(getComputedStyle(c).lineHeight) || parseFloat(getComputedStyle(c).fontSize) * 1.5]; }""")
    assert chip_h[0] < 1.6 * chip_h[1] + 8  # one line plus its padding, never two lines
    assert pg.evaluate("getComputedStyle(document.querySelector('#rows .chip')).whiteSpace") == "nowrap"
    tops = pg.evaluate("""() => [...document.querySelectorAll('#rows tr:first-child .actions button')]
        .filter(b => b.textContent === 'Confidential' || b.textContent === 'OK to send').map(b => b.getBoundingClientRect().top)""")
    assert len(tops) == 2 and abs(tops[0] - tops[1]) <= 2, tops


def test_layout_works_at_phone_width(make_env, browser):
    env = make_env(papers=2)
    pg = page_of(browser, env, viewport={"width": 420, "height": 800})
    pg.wait_for_selector("#rows input[type=checkbox]")
    assert pg.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")


def test_page_load_has_no_console_errors_or_failed_requests(make_env, browser):
    env = make_env(extracted=1)
    pg = browser.new_page()
    pg.set_default_timeout(T)
    problems = []
    pg.on("console", lambda m: problems.append("console: " + m.text) if m.type == "error" else None)
    pg.on("pageerror", lambda e: problems.append("pageerror: " + str(e)))
    pg.on("requestfailed", lambda r: problems.append("failed: " + r.url))
    pg.on("response", lambda r: problems.append(f"{r.status}: {r.url}") if r.status >= 400 else None)
    for hash_, sel in (("#/papers", "#rows input[type=checkbox]"), ("#/jobs", "#job-rows"),
                       ("#/fields", "#fe-list .field-row"), ("#/papers/1", "#results .field")):
        pg.goto(env.base + "/" + hash_)
        pg.reload()
        pg.wait_for_selector(sel)
        pg.wait_for_load_state("networkidle")
    assert not problems, problems


def test_papers_table_shows_the_paper_number_as_the_first_column(make_env, browser):
    env = make_env(papers=2)
    pg = page_of(browser, env)
    pg.wait_for_selector("#rows tr")
    heads = pg.locator("thead th")
    assert heads.nth(0).locator("input[type=checkbox]").count() == 1  # the select-all box stays first, the number is the first visible text column
    assert heads.nth(1).get_attribute("aria-label") == "Paper number"
    assert heads.nth(2).text_content() == "Paper"
    first = pg.locator("#rows tr").nth(0).locator("td")
    assert first.nth(1).inner_text().strip().isdigit()
    assert first.nth(2).inner_text() == "a.pdf"
    assert pg.locator("#rows tr").nth(0).locator("input[type=checkbox]").get_attribute("aria-label") == "Select a.pdf"


def test_papers_numbers_are_listed_in_ascending_order(make_env, browser):
    env = make_env(papers=3)
    api_ids = sorted(p["id"] for p in httpx.get(env.base + "/api/v1/papers").json())
    pg = browser.new_page()
    pg.set_default_timeout(T)

    def reversed_papers(route):  # the API order is by filename; make it differ from the id order
        data = route.fetch().json()
        route.fulfill(status=200, content_type="application/json", body=json.dumps(data[::-1]))
    pg.route("**/api/v1/papers", reversed_papers)
    pg.goto(env.base + "/#/papers")
    pg.wait_for_selector("#rows tr")
    shown = [int(t) for t in pg.locator("#rows tr td.num").all_inner_texts()]
    assert shown == api_ids == sorted(shown) and len(shown) == 3
    # shift+click selects the visible range, in number order
    pg.locator("#rows input[type=checkbox]").nth(0).click()
    pg.locator("#rows input[type=checkbox]").nth(2).click(modifiers=["Shift"])
    assert pg.locator("#rows input:checked").count() == 3


def test_results_heading_shows_the_paper_number(make_env, browser):
    env = make_env(extracted=1)
    pg = page_of(browser, env, "#/papers/1")
    pg.wait_for_selector(".results-head h2")
    plate = pg.locator(".results-head .paper-no")
    assert plate.inner_text() == "1" and plate.get_attribute("aria-label") == "Paper 1"
    assert pg.inner_text(".results-head h2") == "a.pdf"
