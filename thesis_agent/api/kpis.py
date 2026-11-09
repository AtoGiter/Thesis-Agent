"""The KPI catalog (spec sections 9, 10, 11, 13 and 15): the ONLY place that knows how each dashboard KPI is
computed. A new KPI is one CATALOG entry plus one test. Every compute is read-only (the catalog never writes).

Research KPIs read the CURRENT finished run of each paper (its latest 'done' run): "read" papers have one.
Current-run claims are that run's field answers; limitations and the owner's own notes are not claims here
(own notes are excluded from every denominator). Thesis KPIs come from the thesis plan through api/plan_kpis.py
(plan start; plan end = the last milestone's date); without a plan they say "set up the plan". Inputs only the
owner knows that are missing give `missing` (a plain "set it" message), never an invented value. Every share is
0 when its denominator is 0: no division by zero anywhere. Percentages have one decimal; counts are whole numbers.

Units (spec section 13): gauges "%" (reading pace "/wk"); readouts papers, answers, quotes, days, tasks; dates
(deadline, start, last extraction) have no unit. Dates are written DD.MM.YY (last extraction DD.MM).

The "most used solver" uses the thinking layer's tally (assistant/thinking.tally_values) on the owner-reviewed
values (assistant/values.run_values), so the dashboard and the assistant count names the same way."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Callable

from thesis_agent.api import plan_kpis
from thesis_agent.assistant.thinking import tally_values
from thesis_agent.assistant.values import run_values
from thesis_agent.store.panel import target_papers
from thesis_agent.store.plan import get_plan, parse_date

LONG_BOOK_PAGES = 80
PACE_DAYS = 7
PACE_WEEKS = 4
NO_PLAN = "set up the plan"
SOLVER_FIELD = "solver"


@dataclass(frozen=True)
class KpiValue:
    value: int | float | None  # the number shown (None: nothing to show, see text or missing)
    n: int | float | None = None  # the fraction in small print: n of `of`
    of: int | float | None = None
    text: str | None = None  # a date, a name or a short hint
    missing: str | None = None  # the input the owner must give first, e.g. "set up the plan"


@dataclass
class KpiState:
    """What a compute needs besides the database: the enabled field names, "today" and the plan (None: none
    yet). `cache` holds the research facts, computed once per request."""
    fields: tuple[str, ...]
    today: date
    plan: dict | None
    cache: dict = field(default_factory=dict)


@dataclass(frozen=True)
class KpiDef:
    key: str
    title_en: str
    title_de: str
    dashboard_kind: str  # "research" or "thesis"
    default_display: str  # "gauge" or "digital"
    default_unit: str | None
    default_min: float | None
    default_max: float | None
    compute: Callable[[sqlite3.Connection, KpiState, dict], KpiValue]
    default_target: float | None = None


def make_state(conn: sqlite3.Connection, fields, today: date) -> KpiState:
    """`fields`: the enabled fields (FieldSpec objects or names)."""
    names = tuple(getattr(f, "name", f) for f in fields)
    plan = None
    if conn.execute("SELECT 1 FROM plan_settings WHERE key = 'start'").fetchone():
        plan = get_plan(conn)
        if not plan["settings"].get("start"):
            plan = None
    return KpiState(names, today, plan)


def _pct(n, of) -> float:
    return round(100 * n / of, 1) if of else 0.0


def _day(stamp: str | None) -> date | None:
    if not stamp:
        return None
    try:
        return datetime.fromisoformat(stamp).date()
    except ValueError:
        return None


# ---- research facts ------------------------------------------------------------------------------------------

def _research(conn: sqlite3.Connection, state: KpiState) -> dict:
    if "research" in state.cache:
        return state.cache["research"]
    current = dict(conn.execute(
        "SELECT r.paper_id, MAX(r.id) FROM runs r JOIN papers p ON p.id = r.paper_id WHERE r.status = 'done' "
        "GROUP BY r.paper_id").fetchall())
    run_ids = list(current.values())
    marks = ",".join("?" * len(run_ids))
    claims = conn.execute(
        f"SELECT c.id, c.field, c.value, c.verified, "
        f"EXISTS (SELECT 1 FROM reviews v WHERE v.claim_id = c.id AND v.action IN ('approve', 'edit')), "
        f"(SELECT COUNT(*) FROM evidence e WHERE e.claim_id = c.id) "
        f"FROM claims c WHERE c.run_id IN ({marks}) AND c.supporting_note IS NULL AND c.field != 'limitation'",
        run_ids).fetchall() if run_ids else []
    enabled = set(state.fields)
    first_done = [_day(r[0]) for r in conn.execute(
        "SELECT MIN(r.finished_at) FROM runs r JOIN papers p ON p.id = r.paper_id "
        "WHERE r.status = 'done' AND r.finished_at IS NOT NULL GROUP BY r.paper_id")]
    ago = [(state.today - d).days for d in first_done if d is not None]
    total = conn.execute("SELECT COUNT(*) FROM papers").fetchone()[0]
    facts = {
        "total": total,
        "read": len(current),
        "run_ids": run_ids,
        "claims": len(claims),
        "answers": sum(1 for c in claims if c[2].strip()),
        "answered_enabled": sum(1 for c in claims if c[2].strip() and c[1] in enabled),
        "verified": sum(1 for c in claims if c[3]),
        "reviewed": sum(1 for c in claims if c[4]),
        "quotes": sum(c[5] for c in claims if c[3]),
        "pace_week": sum(1 for d in ago if 0 <= d < PACE_DAYS),
        "pace_month": sum(1 for d in ago if 0 <= d < PACE_DAYS * PACE_WEEKS),
        "last": conn.execute("SELECT MAX(finished_at) FROM runs WHERE status = 'done'").fetchone()[0],
        "long_unread": conn.execute(
            "SELECT COUNT(*) FROM papers p WHERE p.pages > ? AND NOT EXISTS "
            "(SELECT 1 FROM runs r WHERE r.paper_id = p.id AND r.status = 'done')", (LONG_BOOK_PAGES,)).fetchone()[0],
    }
    state.cache["research"] = facts
    return facts


def _reading_target(conn, state, widget) -> KpiValue:
    f = _research(conn, state)
    of = target_papers(conn) or f["total"]  # no target set: all papers
    return KpiValue(_pct(f["read"], of), f["read"], of)


def _fields_answered(conn, state, widget) -> KpiValue:
    f = _research(conn, state)
    of = len(state.fields) * f["read"]
    return KpiValue(_pct(f["answered_enabled"], of), f["answered_enabled"], of)


def _quotes_verified(conn, state, widget) -> KpiValue:
    f = _research(conn, state)
    return KpiValue(_pct(f["verified"], f["claims"]), f["verified"], f["claims"])


def _reviewed(conn, state, widget) -> KpiValue:
    f = _research(conn, state)
    return KpiValue(_pct(f["reviewed"], f["claims"]), f["reviewed"], f["claims"])


def _reading_pace(conn, state, widget) -> KpiValue:
    f = _research(conn, state)
    avg = round(f["pace_month"] / PACE_WEEKS, 2)
    return KpiValue(f["pace_week"], f["pace_week"], None, f"{PACE_WEEKS}-week avg {avg:g}")


def _count(name: str):
    def compute(conn, state, widget) -> KpiValue:
        return KpiValue(_research(conn, state)[name])
    return compute


def _papers_unread(conn, state, widget) -> KpiValue:
    f = _research(conn, state)
    return KpiValue(f["total"] - f["read"])


def _last_extraction(conn, state, widget) -> KpiValue:
    day = _day(_research(conn, state)["last"])
    return KpiValue(None, text=day.strftime("%d.%m") if day else None)


def _top_solver(conn, state, widget) -> KpiValue:
    f = _research(conn, state)
    values = []
    for rid in f["run_ids"]:
        v = run_values(conn, rid).fields.get(SOLVER_FIELD)
        values.append(v.text if v else None)
    counted = tally_values(values)
    if not counted:
        return KpiValue(0, 0, f["read"])
    name, n = counted[0]
    return KpiValue(n, n, f["read"], name)


# ---- thesis (from the plan) ----------------------------------------------------------------------------------

def _plan_kpi(fn):
    """A plan KPI: "set up the plan" when there is none."""
    def compute(conn, state, widget) -> KpiValue:
        if state.plan is None:
            return KpiValue(None, missing=NO_PLAN)
        return fn(state.plan, state.today)
    return compute


def _time_used(plan, today) -> KpiValue:
    start, end = parse_date(plan["settings"]["start"]), plan_kpis.plan_end(plan)
    span = max(0, (end - start).days)
    return KpiValue(plan_kpis.time_used(plan, today), max(0, min(span, (today - start).days)), span)


def _schedule_performance(plan, today) -> KpiValue:
    spi = plan_kpis.schedule_performance(plan, today)
    ev, pv = plan_kpis.earned_progress(plan), plan_kpis.planned_progress(plan, today)
    return KpiValue(spi, ev, pv, "–" if spi is None else None)


def _progress(plan, today) -> KpiValue:
    return KpiValue(plan_kpis.earned_progress(plan) or 0.0)


def _planned_progress(plan, today) -> KpiValue:
    return KpiValue(plan_kpis.planned_progress(plan, today) or 0.0)


def _milestones_met(plan, today) -> KpiValue:
    met, total = plan_kpis.milestones_met(plan)
    return KpiValue(_pct(met, total), met, total)


def _tasks_done(plan, today) -> KpiValue:
    tasks = [t for t in plan["tasks"] if t["kind"] == "plan"]  # plan tasks only, as spec section 15
    done = sum(1 for t in tasks if t["status"] == "done")
    return KpiValue(_pct(done, len(tasks)), done, len(tasks))


def _tasks_open(plan, today) -> KpiValue:
    return KpiValue(sum(1 for t in plan["tasks"] if t["status"] != "done"))  # plan and free tasks


def _days_left(plan, today) -> KpiValue:
    return KpiValue(plan_kpis.days_left(plan, today))


def _deadline(plan, today) -> KpiValue:
    return KpiValue(None, text=plan_kpis.plan_end(plan).strftime("%d.%m.%y"))


def _start(plan, today) -> KpiValue:
    return KpiValue(None, text=parse_date(plan["settings"]["start"]).strftime("%d.%m.%y"))


# ---- the catalog ---------------------------------------------------------------------------------------------

def _gauge(key, en, de, kind, compute, unit="%", low=0, high=100, target=None) -> KpiDef:
    return KpiDef(key, en, de, kind, "gauge", unit, low, high, compute, target)


def _readout(key, en, de, kind, compute, unit=None) -> KpiDef:
    return KpiDef(key, en, de, kind, "digital", unit, None, None, compute)


CATALOG: dict[str, KpiDef] = {d.key: d for d in (
    _gauge("reading_target", "Reading target", "Leseziel", "research", _reading_target),
    _gauge("fields_answered", "Fields answered", "Felder beantwortet", "research", _fields_answered),
    _gauge("quotes_verified", "Quotes verified", "Zitate geprüft", "research", _quotes_verified),
    _gauge("reviewed", "Reviewed by you", "Von dir geprüft", "research", _reviewed),
    _gauge("reading_pace", "Reading pace", "Lesetempo", "research", _reading_pace, unit="/wk", high=5),
    _readout("papers_total", "Papers", "Papers", "research", _count("total"), "papers"),
    _readout("papers_unread", "Not read yet", "Noch nicht gelesen", "research", _papers_unread, "papers"),
    _readout("answers", "Answers", "Antworten", "research", _count("answers"), "answers"),
    _readout("quotes", "Quotes", "Zitate", "research", _count("quotes"), "quotes"),
    _readout("last_extraction", "Last extraction", "Letzte Extraktion", "research", _last_extraction),
    _readout("top_solver", "Most used solver", "Meistgenutzter Solver", "research", _top_solver, "papers"),
    _readout("long_books_unread", "Long books not read", "Lange Bücher ungelesen", "research",
             _count("long_unread"), "papers"),
    _gauge("time_used", "Time used", "Zeit verbraucht", "thesis", _plan_kpi(_time_used)),
    _gauge("schedule_performance", "Schedule performance", "Termintreue", "thesis",
           _plan_kpi(_schedule_performance), high=150, target=100),
    _gauge("progress", "Progress", "Fortschritt", "thesis", _plan_kpi(_progress)),
    _gauge("planned_progress", "Planned progress", "Geplanter Fortschritt", "thesis", _plan_kpi(_planned_progress)),
    _gauge("milestones_met", "Milestones met", "Meilensteine erreicht", "thesis", _plan_kpi(_milestones_met)),
    _gauge("tasks_done", "Tasks done", "Aufgaben erledigt", "thesis", _plan_kpi(_tasks_done)),
    _readout("days_left", "Days left", "Tage übrig", "thesis", _plan_kpi(_days_left), "days"),
    _readout("deadline", "Deadline", "Abgabe", "thesis", _plan_kpi(_deadline)),
    _readout("start", "Start", "Start", "thesis", _plan_kpi(_start)),
    _readout("tasks_open", "Open tasks", "Offene Aufgaben", "thesis", _plan_kpi(_tasks_open), "tasks"),
)}

# What a fresh install shows (spec section 11 as adjusted on 2026-11-09): gauges first, then the readouts.
DEFAULT_LAYOUT: dict[str, list[str]] = {
    "research": ["reading_target", "fields_answered", "quotes_verified", "reviewed", "reading_pace",
                 "papers_total", "papers_unread", "answers", "quotes", "last_extraction", "top_solver",
                 "long_books_unread"],
    "thesis": ["time_used", "schedule_performance", "progress", "milestones_met", "tasks_done",
               "days_left", "deadline", "start", "tasks_open"],
}


def widget_defaults() -> dict[str, dict]:
    """Each catalog key's default widget row (what the store seeds and what "reset widget" restores)."""
    return {k: {"display": d.default_display, "unit": d.default_unit, "scale_min": d.default_min,
                "scale_max": d.default_max, "target": d.default_target} for k, d in CATALOG.items()}


def _manual(widget: dict) -> KpiValue:
    value = widget.get("manual_value")
    if value is None:
        return KpiValue(None, None, widget.get("target"), missing="type a value")
    return KpiValue(value, value, widget.get("target"))


def compute_widget(conn: sqlite3.Connection, state: KpiState, widget: dict) -> KpiValue:
    """The value of one widget: a manual KPI's typed value, else its catalog KPI."""
    key = widget.get("key") or ""
    if key.startswith("manual:"):
        return _manual(widget)
    d = CATALOG.get(key)
    return d.compute(conn, state, widget) if d else KpiValue(None, missing="unknown KPI")
