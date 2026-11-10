"""The thesis plan store: seed, week helpers, validation, progress -> status, undo (spec section 15)."""
import json
import sqlite3
from datetime import date
from pathlib import Path

import pytest

from thesis_agent.store import plan
from thesis_agent.store.plan import PlanError

ROOT = Path(__file__).parent.parent
SEED = ROOT / "config" / "plan_seed.json"
TODAY = date(2026, 11, 9)


@pytest.fixture
def seeded(conn):
    plan.ensure_seeded(conn, SEED, TODAY)
    return conn


def test_seed_file_is_a_copy_of_the_design_seed():
    assert json.loads(SEED.read_text(encoding="utf-8")) == \
        json.loads((ROOT / "docs" / "design" / "plan-seed.json").read_text(encoding="utf-8"))


def test_seed_loads_once_with_6_phases_27_tasks_7_milestones(conn):
    assert plan.ensure_seeded(conn, SEED, TODAY) is True
    assert plan.ensure_seeded(conn, SEED, TODAY) is False  # idempotent: the second read seeds nothing
    p = plan.get_plan(conn)
    assert len(p["phases"]) == 6 and [ph["code"] for ph in p["phases"]] == list("ABCDEF")
    plan_tasks = [t for t in p["tasks"] if t["kind"] == "plan"]
    assert len(plan_tasks) == 27 and plan_tasks[0]["code"] == "A1" and plan_tasks[-1]["code"] == "F4"
    assert len(p["milestones"]) == 7
    s = p["settings"]
    assert s["start"] == "2026-10-05" and s["weeks"] == 21 and s["non_working_weeks"] == [12, 13]
    assert s["stand"] == "2026-10-07" and s["title_en"] == "Bachelor thesis schedule (draft)"
    assert s["title_de"] == "Zeitplan der Bachelorarbeit (Entwurf)"
    m7 = next(m for m in p["milestones"] if m["code"] == "M7")
    assert m7["date"] == "2027-02-26" and m7["done"] is False and m7["name_en"]
    a1 = plan_tasks[0]
    assert (a1["phase"], a1["start"], a1["end"], a1["progress"], a1["status"]) == ("A", "2026-10-05", "2026-10-16", 0, "todo")
    assert a1["name_de"] == "Thema abgrenzen, Forschungsfragen, Exposé" and a1["result_en"].startswith("Exposé")
    assert p["undo_count"] == 0  # seeding is not an undoable change
    assert conn.execute("SELECT COUNT(*) FROM plan_tasks").fetchone()[0] == 27


def test_deleting_everything_does_not_bring_the_seed_back(seeded):
    plan.add_task(seeded, {"code": "X1", "kind": "note", "name_en": "free"})
    for t in plan.get_plan(seeded)["tasks"]:
        plan.delete_task(seeded, t["code"])
    assert plan.ensure_seeded(seeded, SEED, TODAY) is False
    assert plan.get_plan(seeded)["tasks"] == []


def test_missing_seed_file_gives_an_empty_plan_starting_this_monday(conn, tmp_path):
    assert plan.ensure_seeded(conn, tmp_path / "nope.json", TODAY) is True
    p = plan.get_plan(conn)
    assert p["settings"]["start"] == "2026-11-09" and p["tasks"] == [] and p["phases"] == []


def test_dates_and_week_helpers_for_the_21_week_plan():
    start = date(2026, 10, 5)
    assert plan.week_of(start, date(2026, 10, 5)) == 1 and plan.week_of(start, date(2026, 10, 11)) == 1
    assert plan.week_of(start, date(2026, 10, 12)) == 2
    assert plan.week_monday(start, 12) == date(2026, 12, 21) and plan.week_monday(start, 21) == date(2027, 2, 22)
    assert plan.plan_last_day(start, 21) == date(2027, 2, 28)
    assert plan.week_of(start, date(2027, 2, 26)) == 21  # M7, the submission Friday, is in the last week
    assert plan.iso_week(date(2026, 10, 5)) == 41 and plan.iso_week(date(2027, 1, 4)) == 1
    nw = [12, 13]
    assert plan.working_days(date(2026, 10, 5), date(2026, 10, 16), start, nw) == 10  # A1: two weeks
    assert plan.working_days(date(2026, 10, 10), date(2026, 10, 11), start, nw) == 0  # a weekend
    assert plan.working_days(date(2026, 12, 14), date(2026, 12, 25), start, nw) == 5  # D1: W11 + Christmas W12
    assert plan.working_days(date(2026, 11, 30), date(2027, 1, 1), start, nw) == 15  # F1: W9-13, two weeks off
    assert plan.working_days(date(2026, 10, 16), date(2026, 10, 5), start, nw) == 0  # end before start
    assert plan.parse_date("2026-02-28") == date(2026, 2, 28)
    for bad in ("2026-02-30", "20261005", "05.10.2026", "", None, 5):
        with pytest.raises(PlanError):
            plan.parse_date(bad)


def test_validation_end_not_before_start_unique_codes_bad_progress(seeded):
    before = plan.get_plan(seeded)
    cases = [
        (plan.add_task, {"code": "A1", "kind": "plan", "phase": "A", "name_en": "dup", "start": "2026-10-05", "end": "2026-10-09"}, "already"),
        (plan.add_task, {"code": "Z1", "kind": "plan", "phase": "A", "name_en": "x", "start": "2026-10-09", "end": "2026-10-05"}, "before"),
        (plan.add_task, {"code": "Z1", "kind": "plan", "phase": "A", "name_en": "x", "start": "2026-10-05", "end": "2026-02-30"}, "date"),
        (plan.add_task, {"code": "TOOLONGCODE", "kind": "note", "name_en": "x"}, "code"),
        (plan.add_task, {"code": "", "kind": "note", "name_en": "x"}, "code"),
        (plan.add_task, {"code": "Z1", "kind": "note", "name_en": "x", "progress": 101}, "progress"),
        (plan.add_task, {"code": "Z1", "kind": "note", "name_en": "x", "progress": True}, "progress"),
        (plan.add_task, {"code": "Z1", "kind": "chore", "name_en": "x"}, "kind"),
        (plan.add_task, {"code": "Z1", "kind": "plan", "name_en": "x", "start": "2026-10-05", "end": "2026-10-09"}, "phase"),
        (plan.add_task, {"code": "Z1", "kind": "plan", "phase": "Q", "name_en": "x", "start": "2026-10-05", "end": "2026-10-09"}, "phase"),
        (plan.add_task, {"code": "Z1", "kind": "plan", "phase": "A", "name_en": "x"}, "start"),
        (plan.add_task, {"code": "Z1", "kind": "note"}, "name"),
        (plan.add_task, {"code": "Z1", "kind": "note", "name_en": "x" * 201}, "name"),
        (plan.add_task, {"code": "Z1", "kind": "note", "name_en": "x", "bogus": 1}, "bogus"),
        (plan.add_task, {"code": "Z1", "kind": "note", "name_en": "x", "status": "done"}, "status"),
        (plan.add_task, {"code": "Z1", "kind": "plan", "phase": "A", "name_en": "x", "start": "2026-09-28", "end": "2026-10-09"}, "plan start"),
        (plan.add_task, {"code": "Z1", "kind": "read_paper", "name_en": "x", "paper_id": 99}, "paper"),
        (plan.update_task, ("A1", {"end": "2026-10-01"}), "before"),
        (plan.update_task, ("A1", {"code": "A9"}), "code"),
        (plan.set_progress, ("A1", -1), "progress"),
        (plan.set_progress, ("A1", "50"), "progress"),
        (plan.add_phase, {"code": "A", "name_en": "dup"}, "already"),
        (plan.add_milestone, {"code": "M1", "date": "2026-10-16", "name_en": "dup"}, "already"),
        (plan.add_milestone, {"code": "M8", "date": "2026-13-01", "name_en": "x"}, "date"),
        (plan.set_plan_settings, {"start": "2026-10-06"}, "Monday"),
        (plan.set_plan_settings, {"weeks": 10}, "weeks"),
        (plan.set_plan_settings, {"non_working_weeks": [30]}, "week"),
        (plan.set_plan_settings, {"title_en": "x" * 201}, "title"),
        (plan.set_plan_settings, {"bogus": 1}, "bogus"),
        (plan.delete_phase, "A", "tasks"),
    ]
    for fn, arg, word in cases:
        with pytest.raises(PlanError, match=word):
            fn(seeded, *arg) if isinstance(arg, tuple) else fn(seeded, arg)
    assert plan.get_plan(seeded) == before  # nothing changed, nothing logged
    with pytest.raises(plan.PlanNotFound):
        plan.update_task(seeded, "NOPE", {"progress": 5})


def test_a_late_end_grows_the_plan_in_the_same_change(seeded):
    plan.add_task(seeded, {"code": "F5", "kind": "plan", "phase": "F", "name_en": "Defence",
                           "start": "2027-03-01", "end": "2027-03-12"})
    assert plan.get_plan(seeded)["settings"]["weeks"] == 23
    plan.undo(seeded)
    p = plan.get_plan(seeded)
    assert p["settings"]["weeks"] == 21 and "F5" not in [t["code"] for t in p["tasks"]]


def test_progress_sets_status_and_free_tasks_work_without_dates(seeded):
    for progress, status in [(0, "todo"), (1, "doing"), (99, "doing"), (100, "done"), (0, "todo")]:
        t = plan.set_progress(seeded, "A1", progress)
        assert (t["progress"], t["status"]) == (progress, status)
    assert plan.update_task(seeded, "A2", {"progress": 40})["status"] == "doing"
    t = plan.add_task(seeded, {"code": "R1", "kind": "read_paper", "name_en": "Read the MPC review"})
    assert t["start"] is None and t["end"] is None and t["phase"] is None and t["status"] == "todo"
    t = plan.add_task(seeded, {"code": "N1", "kind": "note", "name_de": "Betreuer anrufen", "start": "2026-11-10",
                               "notes": "<b>not markup</b>"})
    assert t["start"] == "2026-11-10" and t["end"] is None and t["notes"] == "<b>not markup</b>"
    assert plan.set_progress(seeded, "N1", 100)["status"] == "done"
    seeded.execute("INSERT INTO papers (id, sha256, path, filename) VALUES (7, 'h', '/p/a.pdf', 'a.pdf')")
    seeded.commit()
    assert plan.update_task(seeded, "R1", {"paper_id": 7})["paper_id"] == 7
    with pytest.raises(PlanError, match="paper"):
        plan.update_task(seeded, "N1", {"paper_id": 7})  # only a read-task links to a paper


def test_every_write_is_all_or_nothing(seeded):
    # Failure injection through SQLite itself: a temporary trigger makes the undo-log insert (the last step of
    # every change) fail, so the change must leave nothing behind.
    seeded.execute("CREATE TEMP TRIGGER fail_log BEFORE INSERT ON plan_changes "
                   "BEGIN SELECT RAISE(ABORT, 'disk full'); END")
    with pytest.raises(sqlite3.DatabaseError, match="disk full"):
        plan.set_progress(seeded, "A1", 50)
    with pytest.raises(sqlite3.DatabaseError, match="disk full"):
        plan.add_task(seeded, {"code": "F5", "kind": "plan", "phase": "F", "name_en": "Defence",
                               "start": "2027-03-01", "end": "2027-03-12"})  # would also grow the plan
    seeded.execute("DROP TRIGGER fail_log")
    p = plan.get_plan(seeded)
    assert next(t for t in p["tasks"] if t["code"] == "A1")["progress"] == 0 and p["undo_count"] == 0
    assert p["settings"]["weeks"] == 21 and "F5" not in [t["code"] for t in p["tasks"]]


def test_an_open_transaction_of_the_caller_is_refused_not_committed(seeded):
    seeded.execute("INSERT INTO papers (id, sha256, path, filename) VALUES (8, 'x', '/p/b.pdf', 'b.pdf')")
    with pytest.raises(RuntimeError, match="open transaction"):
        plan.set_progress(seeded, "A1", 10)
    seeded.rollback()
    assert seeded.execute("SELECT COUNT(*) FROM papers").fetchone()[0] == 0


def test_a_phase_with_tasks_can_be_edited_and_the_edit_undone(seeded):
    ph = plan.update_phase(seeded, "A", {"name_de": "Abgrenzung", "name_en": "Scoping"})
    assert (ph["name_de"], ph["name_en"]) == ("Abgrenzung", "Scoping")
    p = plan.get_plan(seeded)
    assert p["phases"][0]["name_en"] == "Scoping" and len([t for t in p["tasks"] if t["phase"] == "A"]) == 3
    plan.undo(seeded)
    assert plan.get_plan(seeded)["phases"][0] == {"code": "A", "name_de": "Abgrenzung und Ist-Analyse",
                                                  "name_en": "Scoping and as-is analysis", "position": 1}


def test_deleting_a_phase_with_tasks_is_refused_plainly_and_an_empty_one_comes_back_on_undo(seeded):
    with pytest.raises(PlanError, match="Phase A still has 3 tasks; move or delete them first."):
        plan.delete_phase(seeded, "A")
    plan.add_phase(seeded, {"code": "G", "name_de": "Verteidigung", "name_en": "Defence"})
    plan.delete_phase(seeded, "G")
    assert "G" not in [ph["code"] for ph in plan.get_plan(seeded)["phases"]]
    plan.undo(seeded)  # the delete
    assert plan.get_plan(seeded)["phases"][-1] == {"code": "G", "name_de": "Verteidigung", "name_en": "Defence",
                                                   "position": 7}
    plan.undo(seeded)  # the add
    assert [ph["code"] for ph in plan.get_plan(seeded)["phases"]] == list("ABCDEF")


def test_undo_restores_the_previous_state_up_to_20_changes(seeded):
    original = plan.get_plan(seeded)
    plan.update_task(seeded, "A1", {"name_en": "Renamed", "end": "2026-10-23"})
    plan.delete_task(seeded, "B1")
    plan.add_milestone(seeded, {"code": "M8", "date": "2027-02-26", "name_en": "Party"})
    plan.update_milestone(seeded, "M1", {"done": True})
    plan.set_plan_settings(seeded, {"stand": "2026-11-09", "non_working_weeks": [12]})
    plan.add_phase(seeded, {"code": "G", "name_en": "Extra"})
    assert plan.get_plan(seeded)["undo_count"] == 6
    for _ in range(6):
        plan.undo(seeded)
    assert plan.get_plan(seeded) == original
    with pytest.raises(plan.NothingToUndo):
        plan.undo(seeded)
    for i in range(25):
        plan.set_progress(seeded, "A1", i + 1)
    assert plan.get_plan(seeded)["undo_count"] == 20
    for _ in range(20):
        plan.undo(seeded)
    assert next(t for t in plan.get_plan(seeded)["tasks"] if t["code"] == "A1")["progress"] == 5  # oldest 5 dropped
    with pytest.raises(plan.NothingToUndo):
        plan.undo(seeded)
