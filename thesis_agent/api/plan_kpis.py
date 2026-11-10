"""Earned value and the other schedule KPIs of the thesis plan (spec section 15). Pure functions over the dict
`store.plan.get_plan` returns and a `today` date (the route passes Settings.plan_today, else the real date).

Only plan tasks (kind 'plan') count; free tasks never do. Weight of a plan task = its planned working days
(Mon-Fri, not in a non-working week). PV(today) = sum(weight x elapsed working-day share, 0..1) / sum(weights),
the day `today` included; EV = sum(weight x progress/100) / sum(weights), a done task counting 100. Schedule
performance = EV / PV x 100 (100 on plan, above ahead), None before the plan start or while nothing is planned
yet. Every share is None when its denominator is 0, never a division by zero. Percentages have one decimal.

The plan end (for time used and days left) is the last milestone's date, else the Friday of the last plan week;
time used = days since the plan start / days from the start to that end, clamped to 0..100."""
from datetime import date, timedelta

from thesis_agent.store.plan import parse_date, plan_last_day, working_days


def _pct(part: float, whole: float) -> float | None:
    return round(100 * part / whole, 1) if whole else None


def _plan_tasks(plan: dict) -> list[dict]:
    return [t for t in plan["tasks"] if t["kind"] == "plan" and t["start"] and t["end"]]


def _start(plan: dict) -> date:
    return parse_date(plan["settings"]["start"])


def task_weight(task: dict, settings: dict) -> int:
    return working_days(parse_date(task["start"]), parse_date(task["end"]), parse_date(settings["start"]),
                        settings["non_working_weeks"])


def _weighted(plan: dict) -> list[tuple[dict, int]]:
    return [(t, task_weight(t, plan["settings"])) for t in _plan_tasks(plan)]


def _planned_share(plan: dict, today: date) -> tuple[float, int]:
    """(planned weight elapsed, total weight), unrounded."""
    s = plan["settings"]
    start, nw = parse_date(s["start"]), s["non_working_weeks"]
    total = planned = 0
    for t, w in _weighted(plan):
        total += w
        first, last = parse_date(t["start"]), parse_date(t["end"])
        if today >= first:
            planned += min(working_days(first, min(today, last), start, nw), w)
    return planned, total


def planned_progress(plan: dict, today: date) -> float | None:
    """PV %: 0 before the plan start, 100 after the last task end; None when no task has any weight."""
    return _pct(*_planned_share(plan, today))


def _progress(task: dict) -> int:
    return 100 if task["status"] == "done" else task["progress"]


def _earned_share(plan: dict) -> tuple[float, int]:
    """(earned weight, total weight), unrounded."""
    pairs = _weighted(plan)
    return sum(w * _progress(t) / 100 for t, w in pairs), sum(w for _, w in pairs)


def earned_progress(plan: dict) -> float | None:
    """EV %: weighted actual progress; None when no task has any weight."""
    return _pct(*_earned_share(plan))


def schedule_performance(plan: dict, today: date) -> float | None:
    if today < _start(plan):
        return None
    planned, total = _planned_share(plan, today)
    earned, _ = _earned_share(plan)
    if not total or not planned:
        return None
    return round(100 * earned / planned, 1)  # from the unrounded shares (same total weight); rounded for display


def milestones_met(plan: dict) -> tuple[int, int]:
    return sum(1 for m in plan["milestones"] if m["done"]), len(plan["milestones"])


def tasks_done_counts(plan: dict) -> tuple[int, int]:
    """(plan tasks done, plan tasks); free tasks never count."""
    tasks = [t for t in plan["tasks"] if t["kind"] == "plan"]
    return sum(1 for t in tasks if t["status"] == "done"), len(tasks)


def tasks_done(plan: dict) -> float | None:
    return _pct(*tasks_done_counts(plan))


def plan_end(plan: dict) -> date:
    if plan["milestones"]:
        return max(parse_date(m["date"]) for m in plan["milestones"])
    return plan_last_day(_start(plan), plan["settings"]["weeks"]) - timedelta(days=2)


def time_used(plan: dict, today: date) -> float:
    start, end = _start(plan), plan_end(plan)
    span = (end - start).days
    if span <= 0:
        return 0.0 if today < start else 100.0
    return max(0.0, min(100.0, round(100 * (today - start).days / span, 1)))


def days_left(plan: dict, today: date) -> int:
    return max(0, (plan_end(plan) - today).days)


def plan_stats(plan: dict, today: date) -> dict:
    """All numbers of GET /api/v1/plan/stats."""
    met, total = milestones_met(plan)
    return {
        "today": today.isoformat(), "start": _start(plan).isoformat(), "end": plan_end(plan).isoformat(),
        "planned_progress": planned_progress(plan, today), "progress": earned_progress(plan),
        "schedule_performance": schedule_performance(plan, today),
        "milestones_met": met, "milestones_total": total, "tasks_done": tasks_done(plan),
        "time_used": time_used(plan, today), "days_left": days_left(plan, today),
    }
