"""Browser tests (Playwright, headless): approve, edit, note and own note on the results view."""
import httpx
import pytest

from tests.test_ui_results import T, browser, make_env, page_of  # noqa: F401 (fixtures)


def open_results(browser, env):
    pg = page_of(browser, env, "#/papers/1")
    pg.wait_for_selector(".field")
    return pg


def solver(pg):
    return pg.locator(".field", has_text="Solver").first


def unanswered(pg):
    return pg.locator(".field", has_text="Not stated in this paper.").first


def test_edit_save_shows_edited_chip_and_model_said_toggle(make_env, browser):
    env = make_env(extracted=1)
    pg = open_results(browser, env)
    card = solver(pg)
    card.get_by_role("button", name="Edit").click()
    area = card.get_by_label("Your edited answer")
    assert area.input_value() == "HiGHS0"
    area.fill("Gurobi")
    card.get_by_role("button", name="Save").click()
    pg.wait_for_selector(".field .chip.edited")
    card = solver(pg)
    assert card.locator(".fval").inner_text() == "Gurobi"
    assert card.locator(".chip.edited").inner_text() == "(edited by you)"
    assert not card.locator("details.model-said .chip, details.model-said p").count()
    card.locator("details.model-said summary").click()
    assert "model said: HiGHS0" in card.locator("details.model-said").inner_text()


def test_edit_cancel_with_escape_changes_nothing(make_env, browser):
    env = make_env(extracted=1)
    pg = open_results(browser, env)
    card = solver(pg)
    card.get_by_role("button", name="Edit").click()
    card.get_by_label("Your edited answer").fill("Never saved")
    pg.keyboard.press("Escape")
    assert card.locator("textarea").count() == 0
    assert card.locator(".fval").inner_text() == "HiGHS0" and card.locator(".chip.edited").count() == 0
    assert httpx.get(env.base + "/api/v1/papers/1/extraction").json()["fields"][0]["review"] == "none"
    assert card.get_by_role("button", name="Edit").evaluate("b => b === document.activeElement")


def test_approve_shows_approved_chip(make_env, browser):
    env = make_env(extracted=1)
    pg = open_results(browser, env)
    solver(pg).get_by_role("button", name="Approve").click()
    pg.wait_for_selector(".field .chip.approved")
    assert solver(pg).locator(".chip.approved").inner_text() == "approved"
    assert solver(pg).locator(".fval").inner_text() == "HiGHS0"


def test_add_note_shows_your_note(make_env, browser):
    env = make_env(extracted=1)
    pg = open_results(browser, env)
    card = solver(pg)
    card.get_by_role("button", name="Add note").click()
    card.get_by_label("Your note").fill("Check table 2")
    card.get_by_role("button", name="Save").click()
    pg.wait_for_selector(".review-note")
    assert solver(pg).locator(".review-note").inner_text() == "Your note: Check table 2"


def test_add_own_note_for_unanswered_field_shows_my_own_note_label(make_env, browser):
    env = make_env(extracted=1)
    pg = open_results(browser, env)
    card = unanswered(pg)
    card.get_by_role("button", name="Add my own note").click()
    card.get_by_label("Your own note").fill("The paper says so in section 4")
    card.get_by_role("button", name="Save").click()
    pg.wait_for_selector(".own-note")
    text = pg.locator(".own-note").first.inner_text()
    assert "The paper says so in section 4" in text and "(my own note)" in text
    assert pg.locator(".own-note").count() == 1
    assert "answers verified" in pg.locator(".results-head .meta").inner_text()


def test_review_text_is_escaped_html(make_env, browser):
    env = make_env(extracted=1)
    pg = open_results(browser, env)
    bad = "<img src=x onerror=window.__pwned=1>"
    card = solver(pg)
    card.get_by_role("button", name="Add note").click()
    card.get_by_label("Your note").fill(bad)
    card.get_by_role("button", name="Save").click()
    pg.wait_for_selector(".review-note")
    assert bad in solver(pg).locator(".review-note").inner_text()
    assert pg.locator(".review-note img").count() == 0
    assert pg.evaluate("window.__pwned") is None


def test_review_buttons_are_keyboard_reachable_and_labelled(make_env, browser):
    env = make_env(extracted=1)
    pg = open_results(browser, env)
    card = solver(pg)
    for name in ("Approve", "Edit", "Add note"):
        b = card.get_by_role("button", name=name)
        assert b.evaluate("e => e.tagName") == "BUTTON"
        assert name in b.get_attribute("aria-label")
    card.get_by_role("button", name="Approve").focus()
    pg.keyboard.press("Tab")
    assert card.get_by_role("button", name="Edit").evaluate("b => b === document.activeElement")
    pg.keyboard.press("Enter")
    assert card.get_by_label("Your edited answer").evaluate("t => t === document.activeElement")


def test_plain_error_shown_when_api_rejects(make_env, browser):
    env = make_env(extracted=1)
    pg = open_results(browser, env)
    card = solver(pg)
    card.get_by_role("button", name="Edit").click()
    card.get_by_label("Your edited answer").fill("   ")
    card.get_by_role("button", name="Save").click()
    alert = card.locator(".review-form [role=alert]")
    card.locator(".review-form [role=alert]:has-text('empty')").wait_for()
    assert "Write the edited answer first" in alert.inner_text()
    assert card.get_by_role("button", name="Save").is_enabled()


def test_old_run_keeps_edits_and_new_run_starts_without_them(make_env, browser):
    env = make_env(extracted=1)
    pg = open_results(browser, env)
    card = solver(pg)
    card.get_by_role("button", name="Edit").click()
    card.get_by_label("Your edited answer").fill("Gurobi")
    card.get_by_role("button", name="Save").click()
    pg.wait_for_selector(".field .chip.edited")
    from tests.fakes import FakeProvider
    from tests.test_ui_results import reply
    from thesis_agent.fields import load_fields
    from thesis_agent.stages.extract import extract_paper
    from thesis_agent.store.db import connect
    conn = connect(env.settings.db_path)
    extract_paper(conn, 1, FakeProvider([reply("HiGHSnew")]), env.settings, force=True,
                  fields=load_fields(env.settings.fields_path), template=env.settings.template_path.read_text())
    conn.close()
    new = httpx.get(env.base + "/api/v1/papers/1/extraction").json()
    f = next(x for x in new["fields"] if x["name"] == "solver")
    assert new["run_id"] == 2 and f["review"] == "none" and f["value"] == "HiGHSnew"
    old = httpx.get(env.base + "/api/v1/papers/1/extraction?run_id=1").json()
    g = next(x for x in old["fields"] if x["name"] == "solver")
    assert g["review"] == "edited" and g["value"] == "Gurobi" and g["model_value"] == "HiGHS0"


def test_review_ui_has_no_console_errors(make_env, browser):
    env = make_env(extracted=1)
    problems = []
    pg = browser.new_page()
    pg.set_default_timeout(T)
    pg.on("console", lambda m: problems.append(m.text) if m.type == "error" else None)
    pg.on("pageerror", lambda e: problems.append(str(e)))
    pg.goto(env.base + "/#/papers/1")
    pg.wait_for_selector(".field")
    solver(pg).get_by_role("button", name="Approve").click()
    pg.wait_for_selector(".chip.approved")
    assert problems == []
