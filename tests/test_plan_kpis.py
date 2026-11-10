"""Earned value and the other plan KPIs, exactly as spec section 15 (pure functions over a plan dict)."""
from datetime import date
from pathlib import Path

import pytest

from thesis_agent.api import plan_kpis as k
from thesis_agent.store import plan as store

START = "2026-10-05"  # Monday, W1


def _plan(tasks, milestones=(), weeks=21, nw=(12, 13)):
    full = []
    for i, t in enumerate(tasks):
        row = {"code": f"T{i}", "kind": "plan", "phase": "A", "start": None, "end": None, "progress": 0,
               "status": "todo", **t}
        row["status"] = row.get("status") or "todo"
        full.append(row)
    return {"settings": {"start": START, "weeks": weeks, "non_working_weeks": list(nw)},
            "phases": [], "tasks": full, "milestones": [{"code": f"M{i}", "done": False, **m}
                                                       for i, m in enumerate(milestones)]}


W1 = {"start": "2026-10-05", "end": "2026-10-09"}   # 5 working days
W2_3 = {"start": "2026-10-12", "end": "2026-10-23"}  # 10 working days


def test_weight_is_planned_working_days():
    p = _plan([W1, W2_3])
    assert [k.task_weight(t, p["settings"]) for t in p["tasks"]] == [5, 10]


def test_planned_progress_is_0_before_start_and_100_after_the_end():
    p = _plan([W1, W2_3])
    assert k.planned_progress(p, date(2026, 10, 4)) == 0
    assert k.planned_progress(p, date(2026, 10, 23)) == 100
    assert k.planned_progress(p, date(2027, 6, 1)) == 100
    assert k.planned_progress(_plan([]), date(2026, 11, 1)) is None  # no weight: no division by zero


def test_pv_mid_task_is_linear_in_working_days():
    p = _plan([W2_3])
    assert k.planned_progress(p, date(2026, 10, 12)) == 10.0   # day 1 of 10
    assert k.planned_progress(p, date(2026, 10, 14)) == 30.0   # day 3 of 10
    assert k.planned_progress(p, date(2026, 10, 17)) == 50.0   # Saturday: the weekend adds nothing
    assert k.planned_progress(p, date(2026, 10, 18)) == 50.0
    assert k.planned_progress(p, date(2026, 10, 19)) == 60.0
    two = _plan([W1, W2_3])
    assert k.planned_progress(two, date(2026, 10, 14)) == pytest.approx(round(100 * (5 + 3) / 15, 1))


def test_non_working_weeks_have_no_weight():
    xmas = _plan([{"start": "2026-12-21", "end": "2027-01-01"}])  # exactly W12-13
    assert k.task_weight(xmas["tasks"][0], xmas["settings"]) == 0
    assert k.planned_progress(xmas, date(2027, 2, 1)) is None
    d1 = _plan([{"start": "2026-12-14", "end": "2026-12-25"}])  # W11 + W12
    assert k.task_weight(d1["tasks"][0], d1["settings"]) == 5
    assert k.planned_progress(d1, date(2026, 12, 18)) == 100  # done planning before the holidays
    assert k.planned_progress(d1, date(2026, 12, 16)) == 60.0
    mixed = _plan([{"start": "2026-12-14", "end": "2026-12-25"}, {"start": "2026-12-21", "end": "2026-12-25"}])
    assert k.planned_progress(mixed, date(2026, 12, 18)) == 100


def test_ev_uses_progress_and_done_counts_100():
    p = _plan([{**W1, "progress": 40, "status": "doing"}, {**W2_3, "progress": 0}])
    assert k.earned_progress(p) == pytest.approx(round(100 * 5 * 0.4 / 15, 1))
    p = _plan([{**W1, "progress": 100, "status": "done"}, {**W2_3, "progress": 50, "status": "doing"}])
    assert k.earned_progress(p) == pytest.approx(round(100 * (5 + 5) / 15, 1))
    done_flag = _plan([{**W1, "progress": 80, "status": "done"}])  # a done task counts as 100 whatever its number
    assert k.earned_progress(done_flag) == 100
    assert k.earned_progress(_plan([])) is None


def test_spi_ahead_behind_on_plan_and_none_before_start():
    on = _plan([{**W2_3, "progress": 30, "status": "doing"}])
    assert k.schedule_performance(on, date(2026, 10, 14)) == 100.0
    ahead = _plan([{**W2_3, "progress": 60, "status": "doing"}])
    assert k.schedule_performance(ahead, date(2026, 10, 14)) == 200.0
    behind = _plan([{**W2_3, "progress": 15, "status": "doing"}])
    assert k.schedule_performance(behind, date(2026, 10, 14)) == 50.0
    assert k.schedule_performance(on, date(2026, 10, 4)) is None   # before the plan start: "–"
    assert k.schedule_performance(on, date(2026, 10, 9)) is None   # after the start, nothing planned yet: no /0
    assert k.schedule_performance(_plan([]), date(2026, 11, 1)) is None


def test_milestones_met_and_tasks_done():
    p = _plan([{**W1, "progress": 100, "status": "done"}, W2_3, {**W1, "progress": 50, "status": "doing"},
               {**W1, "progress": 100, "status": "done"}],
              milestones=[{"date": "2026-10-16", "done": True}, {"date": "2027-02-26"}, {"date": "2026-12-18"}])
    assert k.milestones_met(p) == (1, 3)
    assert k.tasks_done(p) == 50.0
    assert k.tasks_done(_plan([])) is None and k.milestones_met(_plan([])) == (0, 0)


def test_time_used_and_days_left_run_to_the_last_milestone():
    p = _plan([W1], milestones=[{"date": "2026-10-16"}, {"date": "2026-10-25"}])  # span 20 days
    assert k.plan_end(p) == date(2026, 10, 25)
    assert k.time_used(p, date(2026, 10, 1)) == 0 and k.time_used(p, date(2026, 10, 15)) == 50.0
    assert k.time_used(p, date(2027, 1, 1)) == 100
    assert k.days_left(p, date(2026, 10, 15)) == 10 and k.days_left(p, date(2027, 1, 1)) == 0
    no_ms = _plan([W1], weeks=2)
    assert k.plan_end(no_ms) == date(2026, 10, 16)  # Friday of the last week when there is no milestone


def test_free_tasks_do_not_count_in_earned_value():
    p = _plan([{**W2_3, "progress": 30, "status": "doing"},
               {"kind": "note", "phase": None, "start": "2026-10-05", "end": "2026-10-23", "progress": 100,
                "status": "done"},
               {"kind": "read_paper", "phase": None, "progress": 0}])
    assert k.planned_progress(p, date(2026, 10, 14)) == 30.0
    assert k.earned_progress(p) == 30.0 and k.schedule_performance(p, date(2026, 10, 14)) == 100.0
    assert k.tasks_done(p) == 0.0  # the done note does not count either


def test_plan_stats_on_the_real_seed(conn):
    store.ensure_seeded(conn, Path(__file__).parent.parent / "config" / "plan_seed.json", date(2026, 11, 9))
    p = store.get_plan(conn)
    s = k.plan_stats(p, date(2026, 10, 4))
    assert s["schedule_performance"] is None and s["planned_progress"] == 0 and s["progress"] == 0
    s = k.plan_stats(p, date(2027, 3, 1))
    assert s["planned_progress"] == 100 and s["time_used"] == 100 and s["days_left"] == 0
    assert s["schedule_performance"] == 0
    s = k.plan_stats(p, date(2026, 11, 9))
    assert set(s) == {"today", "start", "end", "planned_progress", "progress", "schedule_performance",
                      "milestones_met", "milestones_total", "tasks_done", "time_used", "days_left"}
    assert s["end"] == "2027-02-26" and s["milestones_total"] == 7 and s["days_left"] == 109
    assert 0 < s["planned_progress"] < 100 and s["schedule_performance"] == 0.0


def test_mockup_numbers_pv_ev_spi_at_2026_11_09(conn):
    """The owner-approved example of docs/design/plan-mockup.html (PROG) on the real seed."""
    store.ensure_seeded(conn, Path(__file__).parent.parent / "config" / "plan_seed.json", date(2026, 11, 9))
    for code, progress in {"A1": 100, "A2": 100, "A3": 100, "B1": 80, "B2": 50, "B3": 70, "B5": 40,
                           "C1": 20}.items():
        store.set_progress(conn, code, progress)
    s = k.plan_stats(store.get_plan(conn), date(2026, 11, 9))
    assert (s["planned_progress"], s["progress"], s["schedule_performance"]) == (31.9, 29.3, 91.8)


def test_spi_uses_the_unrounded_shares():
    # PV 1/3 and EV 1/6 of the weight: 33.3 and 16.7 rounded, but SPI is exactly 50 (not 16.7/33.3 = 50.15)
    p = _plan([{"start": "2026-10-05", "end": "2026-10-07", "progress": 50, "status": "doing"},
               {"start": "2026-10-12", "end": "2026-10-14"}, {"start": "2026-10-19", "end": "2026-10-21"}])
    assert k.planned_progress(p, date(2026, 10, 9)) == 33.3 and k.earned_progress(p) == 16.7
    assert k.schedule_performance(p, date(2026, 10, 9)) == 50.0
