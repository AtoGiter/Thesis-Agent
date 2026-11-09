"""The KPI catalog (spec sections 9, 10, 11, 13 and 15): one test per built-in KPI on a small fixture database."""
from datetime import date
from pathlib import Path

import pytest

from thesis_agent.api import kpis, plan_kpis
from thesis_agent.api.kpis import CATALOG, KpiValue, make_state
from thesis_agent.core.schema import Claim, Evidence, ExtractionRecord
from thesis_agent.store import plan as plan_store
from thesis_agent.store.reviews import add_own_note, add_review, claim_ids
from thesis_agent.store.runs import create_run, finish_run, save_record

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "config" / "plan_seed.json"
FIELDS = ['contribution', 'methodology', 'main_results', 'outlook_and_future_work', 'formulation', 'objective',
          'solver', 'horizon_and_timestep', 'forecasting', 'system_assets', 'setting_and_sector',
          'process_constraints', 'fuels_and_emissions', 'metrics_and_definitions', 'economics',
          'validation_and_baseline']
TODAY = date(2026, 11, 9)
PAGES = {1: 10, 2: 120, 3: 90, 4: 20, 5: 200}


def claim(value, quotes=("q",), verified=True):
    ev = [Evidence(quote=q, page=1) for q in quotes]
    return Claim(value=value, quote=ev[0].quote, page=1, verified=verified, evidence=ev)


def run(conn, paper_id, fields=None, limitations=(), status="done", finished="2026-11-08T10:00:00+00:00"):
    rid = create_run(conn, paper_id, "ollama", "m", "h")
    record = ExtractionRecord.empty(FIELDS)
    record.fields.update(fields or {})
    record.limitations = list(limitations)
    save_record(conn, rid, record)
    finish_run(conn, rid, status, record if status == "done" else None, None if status == "done" else "boom")
    conn.execute("UPDATE runs SET finished_at = ? WHERE id = ?", (finished, rid))
    conn.commit()
    return rid


@pytest.fixture
def db(conn):
    """5 papers; read: 1 and 2 (current done runs); 3 failed (90 pages), 4 and 5 (200 pages) never run.
    Current-run claims (own notes excluded): 6, of which 5 with a value, 4 verified, 2 reviewed; 5 quotes."""
    for i, pages in PAGES.items():
        conn.execute("INSERT INTO papers (id, sha256, path, filename, pages) VALUES (?,?,?,?,?)",
                     (i, f"s{i}", f"/p/{i}.pdf", f"{i}.pdf", pages))
    conn.commit()
    run(conn, 1, {"solver": claim("OLDSOLVER")}, finished="2026-10-20T09:00:00+00:00")  # older run: never used
    r1 = run(conn, 1, {"solver": claim("Gurobi"), "objective": claim("Minimise cost"),
                       "methodology": claim("MPC", verified=False)},
             limitations=[claim("ignores losses")], finished="2026-11-08T10:00:00+00:00")
    r2 = run(conn, 2, {"solver": claim("HiGHS, gurobi", quotes=("a", "b")), "economics": claim("prices"),
                       "contribution": claim("   ", verified=False)}, finished="2026-11-05T10:00:00+00:00")
    run(conn, 3, status="failed", finished="2026-11-08T11:00:00+00:00")
    add_review(conn, claim_ids(conn, r1)[0]["solver"], "approve")
    add_review(conn, claim_ids(conn, r1)[0]["objective"], "note", note="check")  # a note is not a review
    add_review(conn, claim_ids(conn, r2)[0]["economics"], "edit", edited_value="energy prices")
    note = add_own_note(conn, r2, "objective", "MYNOTE peak load")
    add_review(conn, note, "edit", edited_value="MYNOTE peak")  # own notes never count
    return conn


def val(conn, key, today=TODAY, fields=FIELDS, widget=None) -> KpiValue:
    return CATALOG[key].compute(conn, make_state(conn, fields, today), widget or {})


def seeded(conn, today=TODAY):
    plan_store.ensure_seeded(conn, SEED, today)
    return conn


# ---- research -------------------------------------------------------------------------------------------

def test_reading_target_uses_target_papers_and_falls_back_to_all_papers(db):
    v = val(db, "reading_target")
    assert (v.value, v.n, v.of, v.missing) == (40.0, 2, 5, None)
    db.execute("INSERT INTO panel_settings (key, value, updated_at) VALUES ('target_papers', '4', 'x')")
    db.commit()
    v = val(db, "reading_target")
    assert (v.value, v.n, v.of) == (50.0, 2, 4)


def test_fields_answered_denominator_is_enabled_fields_times_read_papers(db):
    v = val(db, "fields_answered")
    assert (v.n, v.of, v.value) == (5, 16 * 2, round(100 * 5 / 32, 1))
    v = val(db, "fields_answered", fields=["solver", "objective"])  # only enabled fields count
    assert (v.n, v.of, v.value) == (3, 4, 75.0)


def test_quotes_verified_excludes_own_notes(db):
    v = val(db, "quotes_verified")
    assert (v.n, v.of, v.value) == (4, 6, 66.7)


def test_reviewed_counts_approve_and_edit(db):
    v = val(db, "reviewed")
    assert (v.n, v.of, v.value) == (2, 6, 33.3)


def test_reading_pace_counts_first_finished_runs_in_the_last_7_days(db):
    v = val(db, "reading_pace")  # paper 2 first finished on 05.11; paper 1 first finished on 20.10
    assert (v.value, v.n, v.avg4, v.text) == (1, 1, 0.5, None)
    assert CATALOG["reading_pace"].default_max == 5 and CATALOG["reading_pace"].default_unit == "/wk"
    assert val(db, "reading_pace", today=date(2026, 11, 11)).value == 1  # 05.11 is inside the 7 days (today too)
    assert val(db, "reading_pace", today=date(2026, 11, 12)).value == 0  # 7 days ago: outside
    v = val(db, "reading_pace", today=date(2026, 11, 17))  # 20.10 is 28 days ago: outside the 4 weeks
    assert (v.value, v.avg4) == (0, 0.25)


def test_research_readouts(db):
    assert val(db, "papers_total").value == 5
    assert val(db, "papers_unread").value == 3
    assert val(db, "long_books_unread").value == 2  # papers 3 and 5; paper 2 is long but read
    assert val(db, "answers").value == 5
    assert val(db, "quotes").value == 5  # verbatim quotes of the verified current-run answers
    last = val(db, "last_extraction")
    assert (last.value, last.text) == (None, "08.11")


def test_top_solver_uses_the_thinking_tally_normaliser(db):
    v = val(db, "top_solver")
    assert (v.text, v.value, v.n, v.of) == ("Gurobi", 2, 2, 2)  # "Gurobi" and "gurobi" are one name
    r2 = db.execute("SELECT MAX(id) FROM runs WHERE paper_id = 2").fetchone()[0]
    add_review(db, claim_ids(db, r2)[0]["solver"], "edit", edited_value="HiGHS 1.7 (open source)")
    v = val(db, "top_solver")  # the owner's edit wins; version and brackets dropped by tally_pieces
    assert (v.text, v.value) == ("Gurobi", 1)  # tie Gurobi/HiGHS: alphabetical, as in the thinking tally


# ---- thesis (from the plan) -----------------------------------------------------------------------------

def test_time_used_from_start_and_deadline_and_missing_input_message(db):
    v = val(db, "time_used")  # no plan and no project data dates yet
    assert v.value is None and v.missing == "no_dates"
    seeded(db)
    v = val(db, "time_used")  # 05.10.2026 .. 26.02.2027 (M7): 35 of 144 days
    assert (v.value, v.n, v.of, v.missing) == (24.3, 35, 144, None)
    assert val(db, "time_used", today=date(2026, 9, 1)).value == 0.0
    assert val(db, "time_used", today=date(2027, 6, 1)).value == 100.0


def test_schedule_performance_ahead_and_behind_and_zero_time(db):
    seeded(db)
    behind = val(db, "schedule_performance")  # nothing done yet
    assert behind.value == 0.0 and behind.n == 0.0 and behind.of > 0
    for code in ("A1", "A2", "A3", "B1", "B2", "B3", "B4", "B5", "C1"):
        plan_store.set_progress(db, code, 100)
    ahead = val(db, "schedule_performance")
    plan = plan_store.get_plan(db)
    assert ahead.value == plan_kpis.schedule_performance(plan, TODAY) and ahead.value > 100
    assert (ahead.n, ahead.of) == (plan_kpis.earned_progress(plan), plan_kpis.planned_progress(plan, TODAY))
    before = val(db, "schedule_performance", today=date(2026, 10, 1))  # no time used yet: no ratio
    assert before.value is None and before.text == "–" and before.missing is None
    assert CATALOG["schedule_performance"].default_max == 150


def test_progress_planned_milestones_and_tasks_from_the_plan(db):
    seeded(db)
    plan_store.set_progress(db, "A1", 100)
    plan_store.set_progress(db, "A2", 50)
    plan_store.update_milestone(db, "M1", {"done": True})
    plan_store.add_task(db, {"code": "R1", "kind": "read_paper", "name_en": "Read paper 3"})
    plan = plan_store.get_plan(db)
    assert val(db, "progress").value == plan_kpis.earned_progress(plan)
    assert val(db, "planned_progress").value == plan_kpis.planned_progress(plan, TODAY)
    m = val(db, "milestones_met")
    assert (m.n, m.of, m.value) == (1, 7, 14.3)
    t = val(db, "tasks_done")  # plan tasks only
    assert (t.n, t.of, t.value) == (1, 27, 3.7)
    assert val(db, "tasks_open").value == 27  # 26 plan tasks + 1 free task not done


def test_days_left_and_deadline_readouts(db):
    for key in ("days_left", "deadline", "start"):
        assert val(db, key).missing == "no_dates"  # no plan and no project data dates
    seeded(db)
    assert val(db, "days_left").value == 109
    assert (val(db, "deadline").text, val(db, "deadline").value) == ("26.02.27", None)
    assert val(db, "start").text == "05.10.26"
    assert val(db, "days_left", today=date(2027, 3, 1)).value == 0


def test_tasks_done_is_zero_of_zero_without_plan_tasks(conn):
    plan_store.ensure_seeded(conn, Path("/nonexistent/seed.json"), TODAY)  # an empty plan
    t = val(conn, "tasks_done")
    assert (t.value, t.n, t.of, t.missing) == (0.0, 0, 0, None)


# ---- catalog-wide rules ---------------------------------------------------------------------------------

def test_readout_units_and_display_defaults():
    units = {k: d.default_unit for k, d in CATALOG.items() if d.default_display == "digital"}
    assert units == {"papers_total": "papers", "papers_unread": "papers", "answers": "answers", "quotes": "quotes",
                     "last_extraction": None, "top_solver": "papers", "long_books_unread": "papers",
                     "tasks_open": "tasks", "supervisor_meetings": "meetings", "days_left": "days", "deadline": None, "start": None}
    gauges = {k: d.default_unit for k, d in CATALOG.items() if d.default_display == "gauge"}
    assert gauges == {"reading_target": "%", "fields_answered": "%", "quotes_verified": "%", "reviewed": "%",
                      "reading_pace": "/wk", "time_used": "%", "schedule_performance": "%", "progress": "%",
                      "planned_progress": "%", "milestones_met": "%", "tasks_done": "%"}
    assert all(d.title_en and d.title_de and d.dashboard_kind in ("research", "thesis") for d in CATALOG.values())


def test_every_kpi_has_a_one_line_hint_in_both_languages():
    for key, d in CATALOG.items():
        assert d.hint_en and d.hint_de and "\n" not in d.hint_en + d.hint_de and len(d.hint_en) <= 60, key
    assert CATALOG["reading_target"].hint_en == "papers read / target"
    assert CATALOG["fields_answered"].hint_en == "completeness of extraction"
    assert CATALOG["quotes_verified"].hint_en == "answers backed by a quote"
    assert CATALOG["reviewed"].hint_en == "approved or edited answers"
    assert CATALOG["reading_pace"].hint_en == "papers per week"
    assert CATALOG["papers_total"].hint_en == "in your library"
    assert CATALOG["days_left"].hint_en == "until the deadline"
    assert CATALOG["tasks_open"].hint_en == "in the agenda"


def test_unit_rule_word_units_are_bilingual_symbols_and_owner_text_stay_plain():
    """One rule: a unit that is a word (papers, answers, quotes, days, tasks, meetings) is {en, de}; anything else
    (a symbol such as % or /wk, or the owner's own text) is the plain string; no unit is null."""
    assert kpis.unit_out("papers") == {"en": "papers", "de": "Papers"}
    assert kpis.unit_out("days") == {"en": "days", "de": "Tage"}
    assert kpis.unit_out("meetings") == {"en": "meetings", "de": "Termine"}
    assert set(kpis.UNIT_WORDS) == {"papers", "answers", "quotes", "days", "tasks", "meetings"}
    assert kpis.unit_out("%") == "%" and kpis.unit_out("/wk") == "/wk"
    assert kpis.unit_out("chapters") == "chapters"  # the owner's own unit: data, shown as typed
    assert kpis.unit_out(None) is None


def test_missing_is_a_stable_code_never_a_sentence(conn):
    assert kpis.MISSING_CODES == ("no_plan", "no_value", "no_dates", "no_target", "unknown")
    state = make_state(conn, FIELDS, TODAY)
    for d in CATALOG.values():
        assert d.compute(conn, state, {}).missing in (None,) + kpis.MISSING_CODES


@pytest.fixture
def berlin(monkeypatch):
    import time
    monkeypatch.setenv("TZ", "Europe/Berlin")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def test_run_dates_are_local_dates_near_midnight(db, berlin):
    db.execute("UPDATE runs SET finished_at = '2026-11-08T23:30:00+00:00' WHERE id = "
               "(SELECT MAX(id) FROM runs WHERE paper_id = 1)")  # 00:30 on 09.11 in Berlin
    db.execute("UPDATE runs SET finished_at = '2026-11-02T23:30:00+00:00' WHERE id = "
               "(SELECT MAX(id) FROM runs WHERE paper_id = 2)")  # 00:30 on 03.11 in Berlin: 6 days ago
    db.commit()
    assert val(db, "last_extraction").text == "09.11"
    assert val(db, "reading_pace").value == 1  # by the UTC date (02.11) it would be 7 days ago: outside


def test_counts_are_whole_numbers_without_leading_zeros(db):
    seeded(db)
    for key in ("papers_total", "papers_unread", "answers", "quotes", "long_books_unread", "tasks_open",
                "days_left"):
        v = val(db, key).value
        assert isinstance(v, int) and not isinstance(v, bool), key
        assert str(v) == str(int(v)) and (str(v) == "0" or not str(v).startswith("0"))


def test_empty_database_gives_zeros_not_errors(conn):
    state = make_state(conn, FIELDS, TODAY)
    for key, d in CATALOG.items():
        v = d.compute(conn, state, {})
        assert isinstance(v, KpiValue), key
    for key in ("reading_target", "fields_answered", "quotes_verified", "reviewed"):
        v = CATALOG[key].compute(conn, state, {})
        assert (v.value, v.n, v.of, v.missing) == (0.0, 0, 0, None), key
    for key in ("reading_pace", "papers_total", "papers_unread", "answers", "quotes", "long_books_unread"):
        assert CATALOG[key].compute(conn, state, {}).value == 0, key
    solver = CATALOG["top_solver"].compute(conn, state, {})
    assert (solver.value, solver.text) == (0, None)
    assert CATALOG["last_extraction"].compute(conn, state, {}).text is None
    assert make_state(conn, [], TODAY) and CATALOG["fields_answered"].compute(
        conn, make_state(conn, [], TODAY), {}).value == 0.0  # no enabled field: still no division by zero


def test_catalog_never_writes(db):
    seeded(db)
    db.commit()
    before = db.total_changes
    db.execute("PRAGMA query_only = ON")  # any write in a compute would raise
    try:
        state = make_state(db, FIELDS, TODAY)
        for d in CATALOG.values():
            d.compute(db, state, {})
        kpis.compute_widget(db, state, {"key": "manual:9", "manual_value": 3, "target": 6})
    finally:
        db.execute("PRAGMA query_only = OFF")
    assert db.total_changes == before


def test_manual_widget_value(conn):
    state = make_state(conn, FIELDS, TODAY)
    v = kpis.compute_widget(conn, state, {"key": "manual:4", "manual_value": 2, "target": 6})
    assert (v.value, v.n, v.of, v.missing) == (2, 2, 6, None)
    v = kpis.compute_widget(conn, state, {"key": "manual:4", "manual_value": None, "target": None})
    assert v.value is None and v.missing == "no_value"
    assert kpis.compute_widget(conn, state, {"key": "gone_kpi"}).missing == "unknown"


# ---- project data (spec section 12) -----------------------------------------------------------------------

def project(conn, **values):
    from thesis_agent.store import panel
    panel.set_project_data(conn, values)


def test_kpis_use_project_data_time_used_days_left_reading_target(db):
    """Without a plan the Project data dates feed the date KPIs; the target feeds the reading target."""
    project(db, start="01.11.2026", end="01.03.2027", target_papers=10)  # 120 days; today 09.11 is day 8
    t = val(db, "time_used")
    assert (t.value, t.n, t.of, t.missing) == (6.7, 8, 120, None)
    assert val(db, "days_left").value == 112
    assert (val(db, "deadline").text, val(db, "start").text) == ("01.03.27", "01.11.26")
    r = val(db, "reading_target")
    assert (r.value, r.n, r.of) == (20.0, 2, 10)
    assert val(db, "time_used", today=date(2026, 10, 1)).value == 0.0
    assert val(db, "time_used", today=date(2028, 1, 1)).value == 100.0
    assert val(db, "days_left", today=date(2028, 1, 1)).value == 0
    # project data wins over the old panel setting; the old setting is only a fallback
    db.execute("INSERT INTO panel_settings (key, value, updated_at) VALUES ('target_papers', '4', 'x')")
    db.commit()
    assert val(db, "reading_target").of == 10
    project(db, target_papers="")
    assert val(db, "reading_target").of == 4  # fallback to the old setting
    project(db, target_papers=0)
    assert val(db, "reading_target").of == 4  # zero is no target


def test_plan_is_the_source_of_truth_while_it_exists(db):
    """Project data start/end are used ONLY when no plan exists."""
    project(db, start="01.11.2026", end="01.03.2027")
    assert val(db, "days_left").value == 112
    seeded(db)
    assert val(db, "days_left").value == 109  # the plan's 26.02.2027, not the project data end
    assert val(db, "deadline").text == "26.02.27" and val(db, "start").text == "05.10.26"
    t = val(db, "time_used")
    assert (t.n, t.of) == (35, 144)


def test_missing_data_makes_the_kpi_say_what_to_set(db):
    for key in ("time_used", "days_left", "deadline", "start"):
        assert val(db, key).missing == "no_dates" and val(db, key).value is None
    project(db, start="01.11.2026")  # only the start: the end-based KPIs still miss dates
    assert val(db, "start").text == "01.11.26"
    assert val(db, "time_used").missing == "no_dates" and val(db, "days_left").missing == "no_dates"
    assert val(db, "deadline").missing == "no_dates"
    # the reading target falls back to all papers, except when the widget insists on a target
    assert val(db, "reading_target").of == 5
    v = val(db, "reading_target", widget={"config": {"require_target": True}})
    assert v.missing == "no_target" and v.value is None
    project(db, target_papers=8)
    assert val(db, "reading_target", widget={"config": {"require_target": True}}).of == 8
    assert val(db, "reading_target", widget={"config": {"require_target": False}}).missing is None


def test_manual_widget_target_from_project_data_only_without_own_target(db):
    project(db, chapters_planned=6, word_target=12000)
    w = {"key": "manual:chapters", "manual_value": 2, "target": None, "config": {"target_from": "chapters_planned"}}
    v = kpis.compute_widget(db, make_state(db, FIELDS, TODAY), w)
    assert (v.value, v.n, v.of) == (2, 2, 6)
    own = {**w, "target": 4}
    assert kpis.compute_widget(db, make_state(db, FIELDS, TODAY), own).of == 4  # the widget's own target wins
    w2 = {"key": "manual:words", "manual_value": 8000, "target": None, "config": {"target_from": "word_target"}}
    assert kpis.compute_widget(db, make_state(db, FIELDS, TODAY), w2).of == 12000
    for cfg in ({}, {"target_from": "title"}, {"target_from": "nope"}, {"target_from": "end"}, {"target_from": 5}):
        none = {**w, "config": cfg}  # text/date/unknown/malformed: no target taken
        assert kpis.compute_widget(db, make_state(db, FIELDS, TODAY), none).of is None
    project(db, chapters_planned="")
    assert kpis.compute_widget(db, make_state(db, FIELDS, TODAY), w).of is None
    project(db, word_target=0)
    assert kpis.compute_widget(db, make_state(db, FIELDS, TODAY), w2).of is None  # no target when zero
    from thesis_agent.store import panel
    custom = panel.add_project_field(db, "Figures planned", "number")
    panel.set_project_data(db, {custom["key"]: 30})
    w3 = {"key": "manual:figs", "manual_value": 3, "target": None, "config": {"target_from": custom["key"]}}
    assert kpis.compute_widget(db, make_state(db, FIELDS, TODAY), w3).of == 30  # custom number fields too


def test_supervisor_meetings_is_the_planned_meetings_as_a_whole_number(conn):
    from thesis_agent.store import panel
    d = CATALOG["supervisor_meetings"]
    assert (d.title_en, d.title_de, d.hint_en, d.hint_de) == (
        "Supervisor meetings", "Betreuungstermine", "planned", "geplant")
    assert (d.dashboard_kind, d.default_display, d.default_unit) == ("thesis", "digital", "meetings")
    assert kpis.unit_out(d.default_unit) == {"en": "meetings", "de": "Termine"}
    v = val(conn, "supervisor_meetings")
    assert (v.value, v.missing) == (None, "no_value")  # nothing typed yet
    panel.set_project_data(conn, {"meetings_planned": 8})
    v = val(conn, "supervisor_meetings")
    assert v.value == 8 and isinstance(v.value, int) and v.missing is None
    panel.set_project_data(conn, {"meetings_planned": 2.5})
    assert val(conn, "supervisor_meetings").value == 3  # whole number
    panel.set_project_data(conn, {"meetings_planned": 0})
    v = val(conn, "supervisor_meetings")
    assert (v.value, v.missing) == (0, None)
