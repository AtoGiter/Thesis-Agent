"""Browser tests (Playwright, headless) for the Fields page and the out-of-date chip. Always a temp copy of fields.yaml."""
import json
import re
import shutil
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

from tests.conftest import make_lang_pdf
from tests.fakes import FakeProvider
from tests.ui_server import serve
from thesis_agent.config import Settings
from thesis_agent.fields import load_all_fields, load_fields
from thesis_agent.stages.extract import extract_paper
from thesis_agent.stages.ingest import scan_folder
from thesis_agent.store.db import connect

SHIPPED = Path(__file__).resolve().parent.parent / "config" / "fields.yaml"
PAGE = "Method. We solve a linear program with the HiGHS solver over a rolling horizon of twenty-four hours."
QUOTE = "solve a linear program with the HiGHS solver"
REPLY = json.dumps({"fields": {"solver": {"value": "HiGHS", "evidence": [{"quote": QUOTE, "page": 1}]}},
                    "limitations": [], "sector": None})
T = 10_000


@pytest.fixture
def env(tmp_path):
    fields = tmp_path / "fields.yaml"
    shutil.copy(SHIPPED, fields)
    template = tmp_path / "system.md"
    template.write_text(Settings().template_path.read_text(encoding="utf-8"), encoding="utf-8")
    settings = Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c", fields_path=fields, template_path=template)
    make_lang_pdf(tmp_path / "p" / "a.pdf", [PAGE])
    conn = connect(settings.db_path)
    scan_folder(tmp_path / "p", conn)
    extract_paper(conn, 1, FakeProvider([REPLY]), settings, fields=load_fields(fields), template=template.read_text())
    conn.close()
    base, server, app = serve(settings, lambda m: FakeProvider([REPLY]))
    yield settings, base
    server.should_exit = True


@pytest.fixture
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


def open_fields(browser, base, errors=None):
    pg = browser.new_page()
    pg.set_default_timeout(T)
    if errors is not None:
        pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(base + "/#/fields")
    pg.wait_for_selector("#fe-list .field-row")
    return pg


def names(pg):
    return pg.locator("#fe-list .field-row").evaluate_all("els => els.map(e => e.dataset.name)")


def test_fields_view_lists_fields_in_order(env, browser):
    settings, base = env
    errors = []
    pg = open_fields(browser, base, errors)
    assert names(pg) == [f.name for f in load_all_fields(SHIPPED)]
    assert pg.locator("#fe-hash").inner_text() == pg.evaluate("fetch('/api/v1/fields').then(r => r.json()).then(j => j.prompt_hash)")
    assert pg.locator("#fe-path").inner_text() == str(settings.fields_path)
    assert "comments written into it by hand are lost" in pg.locator("main").inner_text()
    # every control has a real label
    for ctl in pg.locator("#fe-list input, #fe-list textarea").all()[:40]:
        assert pg.locator(f"label[for='{ctl.get_attribute('id')}']").count() == 1
    assert pg.locator(".app-header nav a[aria-current=page]").inner_text() == "Fields"
    assert errors == []


def test_existing_field_name_is_read_only(env, browser):
    _, base = env
    pg = open_fields(browser, base)
    first = pg.locator(".field-row").first
    assert first.locator("input[data-control=name]").get_attribute("readonly") is not None
    assert pg.locator("#fe-list button", has_text="Remove").count() == 0  # saved fields are disabled, not removed
    pg.click("#fe-add")
    new = pg.locator(".field-row").last
    assert new.locator("input[data-control=name]").get_attribute("readonly") is None
    assert new.get_by_role("button", name="Remove new field").count() == 1


def test_edit_question_in_ui_marks_papers_out_of_date(env, browser):
    _, base = env
    pg = open_fields(browser, base)
    old_hash = pg.locator("#fe-hash").inner_text()
    pg.locator(".field-row").first.locator("textarea").fill("What is genuinely new in this paper?")
    pg.click("#fe-save")
    pg.wait_for_selector("#fe-status:has-text('1 paper is now out of date')")
    assert "extract it again to update" in pg.locator("#fe-status").inner_text()
    assert pg.locator("#fe-hash").inner_text() != old_hash
    pg.click(".app-header nav a[data-route=papers]")
    pg.wait_for_selector("#rows tr")
    chip = pg.locator("#rows .chip.warn")
    chip.wait_for()
    assert chip.inner_text() == "out of date" and chip.get_attribute("title") == "Read with an older prompt version"


def test_reorder_with_up_down_buttons_and_keyboard(env, browser, tmp_path):
    settings, base = env
    pg = open_fields(browser, base)
    pg.get_by_role("button", name="Down contribution").click()
    assert names(pg)[:2] == ["methodology", "contribution"]
    pg.get_by_role("button", name="Up contribution").focus()
    pg.keyboard.press("Enter")
    assert names(pg)[:2] == ["contribution", "methodology"]
    pg.get_by_role("button", name="Down contribution").focus()
    pg.keyboard.press("Space")
    pg.click("#fe-save")
    pg.wait_for_selector("#fe-status:has-text('out of date')")  # the order is part of the prompt
    assert [f.name for f in load_all_fields(settings.fields_path)][:2] == ["methodology", "contribution"]
    assert pg.get_by_role("button", name="Up methodology").is_disabled()


def test_add_field_and_save(env, browser):
    settings, base = env
    pg = open_fields(browser, base)
    pg.click("#fe-add")
    assert pg.evaluate("document.activeElement.dataset.control") == "name"
    new = pg.locator(".field-row").last
    new.get_by_label("Name").fill("grid_losses")
    new.get_by_label("Label").fill("Grid losses")
    new.get_by_label("Group").fill("model details")
    new.get_by_label("Question").fill("How are grid losses modelled?")
    pg.click("#fe-save")
    pg.wait_for_selector("#fe-status:has-text('out of date')")
    last = load_all_fields(settings.fields_path)[-1]
    assert (last.name, last.label, last.group, last.question) == ("grid_losses", "Grid losses", "model details",
                                                                  "How are grid losses modelled?")
    assert pg.locator(".field-row").last.locator("input[data-control=name]").get_attribute("readonly") is not None
    assert pg.locator("#fe-list button", has_text="Remove").count() == 0


def test_duplicate_question_shows_plain_error_and_keeps_edits(env, browser):
    settings, base = env
    raw = settings.fields_path.read_bytes()
    pg = open_fields(browser, base)
    rows = pg.locator(".field-row")
    rows.nth(1).locator("textarea").fill(rows.nth(0).locator("textarea").input_value())
    pg.click("#fe-save")
    pg.wait_for_selector("#fe-error:has-text('ask the same question')")
    assert pg.get_attribute("#fe-error", "role") == "alert"
    assert rows.nth(1).locator("textarea").input_value() == rows.nth(0).locator("textarea").input_value()
    assert pg.locator("#fe-save").is_enabled()
    assert settings.fields_path.read_bytes() == raw


def test_unsaved_changes_dialog_on_navigation(env, browser):
    _, base = env
    pg = open_fields(browser, base)
    pg.locator(".field-row").first.locator("input[data-control=label]").fill("Changed label")
    pg.click(".app-header nav a[data-route=papers]")
    dlg = pg.locator("dialog")
    dlg.wait_for()
    assert "Leave without saving?" in dlg.inner_text()
    dlg.get_by_role("button", name="Stay").click()
    pg.wait_for_selector("dialog", state="detached")
    assert pg.url.endswith("#/fields")
    assert pg.locator(".field-row").first.locator("input[data-control=label]").input_value() == "Changed label"
    pg.click(".app-header nav a[data-route=papers]")
    pg.locator("dialog").get_by_role("button", name="Leave").click()
    pg.wait_for_selector("#rows")
    assert pg.url.endswith("#/papers")
    # no unsaved edits: leaving needs no dialog
    pg.click(".app-header nav a[data-route=fields]")
    pg.wait_for_selector("#fe-list .field-row")
    pg.click(".app-header nav a[data-route=jobs]")
    pg.wait_for_selector("#job-rows")
    assert pg.locator("dialog").count() == 0


def test_beforeunload_warns_only_with_unsaved_edits(env, browser):
    _, base = env
    pg = open_fields(browser, base)
    clean = pg.evaluate("(() => { const e = new Event('beforeunload', {cancelable: true}); window.dispatchEvent(e); return e.defaultPrevented; })()")
    assert clean is False
    pg.locator("textarea").first.fill("changed?")
    dirty = pg.evaluate("(() => { const e = new Event('beforeunload', {cancelable: true}); window.dispatchEvent(e); return e.defaultPrevented; })()")
    assert dirty is True


def test_save_is_disabled_while_saving(env, browser):
    _, base = env
    pg = open_fields(browser, base)
    pg.route("**/api/v1/fields", lambda route: (pg.wait_for_timeout(600), route.continue_())[1]
             if route.request.method == "PUT" else route.continue_())
    pg.locator("textarea").first.fill("A slower question?")
    pg.click("#fe-save")
    assert pg.locator("#fe-save").is_disabled()
    pg.wait_for_selector("#fe-save:enabled")
    assert "Saved" in pg.locator("#fe-status").inner_text() or "out of date" in pg.locator("#fe-status").inner_text()


def test_focus_stays_on_the_used_control(env, browser):
    _, base = env
    pg = open_fields(browser, base)
    pg.get_by_role("button", name="Down methodology").click()
    assert pg.evaluate("document.activeElement.getAttribute('aria-label')") == "Down methodology"
    pg.get_by_role("button", name="Up methodology").click()
    assert pg.evaluate("document.activeElement.getAttribute('aria-label')") == "Up methodology"
    pg.locator("textarea").first.fill("Another question?")
    pg.click("#fe-save")
    pg.wait_for_selector("#fe-status:has-text('out of date')")
    assert pg.evaluate("document.activeElement.id") == "fe-save"


def test_enabled_checkbox_roundtrip(env, browser):
    settings, base = env
    pg = open_fields(browser, base)
    box = pg.locator(".field-row").nth(2).locator("input[data-control=enabled]")
    assert box.is_checked()
    box.uncheck()
    pg.click("#fe-save")
    pg.wait_for_selector("#fe-status:has-text('out of date')")
    assert [f.enabled for f in load_all_fields(settings.fields_path)][2] is False
    pg.reload()
    pg.wait_for_selector("#fe-list .field-row")
    assert not pg.locator(".field-row").nth(2).locator("input[data-control=enabled]").is_checked()


def test_revert_reloads_from_the_server(env, browser):
    _, base = env
    pg = open_fields(browser, base)
    pg.locator(".field-row").first.locator("input[data-control=label]").fill("Changed")
    pg.click("#fe-revert")
    pg.locator("dialog").get_by_role("button", name="Discard").click()
    pg.wait_for_function("document.querySelector('.field-row input[data-control=label]').value === 'Contribution'")


def test_fields_page_uses_only_api_v1_calls_and_no_literals(env, browser):
    _, base = env
    pg = browser.new_page()
    urls = []
    pg.on("request", lambda r: urls.append(r.url))
    pg.goto(base + "/#/fields")
    pg.wait_for_selector("#fe-list .field-row")
    api = [u for u in urls if "/api/" in u]
    assert api and all("/api/v1/" in u for u in api)
    for f in (Path(__file__).resolve().parent.parent / "thesis_agent/static/js").rglob("*.js"):
        assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(", f.read_text(encoding="utf-8")), f.name


def test_save_with_every_field_disabled_shows_plain_error_and_keeps_edits(env, browser):
    settings, base = env
    raw = settings.fields_path.read_bytes()
    pg = open_fields(browser, base)
    boxes = pg.locator("input[data-control=enabled]")
    for i in range(boxes.count()):
        boxes.nth(i).uncheck()
    pg.click("#fe-save")
    pg.wait_for_selector("#fe-error:has-text('At least one field must be enabled.')")
    assert boxes.nth(0).is_checked() is False
    assert settings.fields_path.read_bytes() == raw


def test_page_note_says_order_changes_also_make_papers_out_of_date(env, browser):
    _, base = env
    pg = open_fields(browser, base)
    note = pg.locator("main > p.sub").first.inner_text()
    assert "question" in note and "on or off" in note and "order" in note and "out of date" in note


def _disable_all_by_hand(settings):
    rows = load_all_fields(settings.fields_path)
    text = "fields:\n" + "".join(
        f"  - name: {f.name}\n    label: {json.dumps(f.label)}\n    group: {json.dumps(f.group)}\n"
        f"    question: {json.dumps(f.question)}\n    enabled: false\n" for f in rows)
    settings.fields_path.write_text(text, encoding="utf-8")


def test_hand_edited_file_with_every_field_off_is_shown_with_a_warning_and_can_be_repaired(env, browser):
    settings, base = env
    _disable_all_by_hand(settings)
    pg = open_fields(browser, base)
    pg.wait_for_selector("#fe-error:has-text('so extraction will not start until you switch at least one on')")
    assert pg.locator("#fe-error").inner_text() == (
        f"No field is switched on in {settings.fields_path}, so extraction will not start until you switch "
        "at least one on (or fix the file by hand and press Revert).")
    assert pg.locator("#fe-error").get_attribute("role") == "alert"
    assert pg.locator("input[data-control=enabled]:checked").count() == 0
    pg.locator("input[data-control=enabled]").first.check()
    pg.click("#fe-save")
    pg.wait_for_selector("#fe-status:has-text('Saved.'), #fe-status:has-text('out of date')")
    assert pg.locator("#fe-error").inner_text() == ""
    assert len(load_fields(settings.fields_path)) == 1


def test_broken_file_shows_the_message_and_a_hint_to_fix_it_then_revert(env, browser):
    settings, base = env
    pg = open_fields(browser, base)
    good = settings.fields_path.read_text(encoding="utf-8")
    settings.fields_path.write_text("fields:\n  - name: Bad Name\n    label: x\n    group: g\n    question: q\n", encoding="utf-8")
    pg.click("#fe-revert")
    pg.wait_for_selector("#fe-error:has-text('Bad Name')")
    assert "Fix the file by hand, or press Revert after fixing it." in pg.locator("#fe-error").inner_text()
    settings.fields_path.write_text(good, encoding="utf-8")
    pg.click("#fe-revert")
    pg.wait_for_function("document.getElementById('fe-error').textContent === ''")
