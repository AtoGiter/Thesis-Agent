"""The KPI catalog (spec sections 9, 10, 11, 13 and 15): the ONLY place that knows how each dashboard KPI is
computed. A new KPI is one CATALOG entry plus one test. Every compute is read-only (the catalog never writes).

Research KPIs read the CURRENT finished run of each paper (its latest 'done' run): "read" papers have one.
Current-run claims are that run's field answers; limitations and the owner's own notes are not claims here.
Which value counts (decided):
- answers, fields_answered, quotes_verified, reviewed and quotes count the stored CLAIMS as the model wrote them
  (the raw claim value; an owner edit does not make an empty answer count, nor a filled one stop counting);
- own notes are excluded from all of them (fields_answered too: an own note is the owner's text, not something
  the extraction answered), so a note never inflates completeness, rigour or review share;
- top_solver counts the value the owner sees (assistant/values.run_values: the owner's edit wins, own notes
  included), with the thinking layer's tally (assistant/thinking.tally_values), so the dashboard and the
  assistant count names the same way.
Run dates (reading pace, last extraction) are the LOCAL calendar date of the stored UTC time.

Thesis date KPIs (time_used, days_left, deadline, start) come from the thesis plan through api/plan_kpis.py (plan
start; plan end = the last milestone's date). PRECEDENCE: the plan is the source of truth while it exists; the
Project data start/end (spec section 12) are used ONLY when no plan exists; with neither the widget says
"no_dates". The other thesis KPIs need the plan ("no_plan").
Project data also feeds the reading target (`target_papers`, else the older panel setting, else all papers
unless the widget has `config.require_target`) and a manual widget's target (`config.target_from` = a number
field key, used only when the widget has no target of its own). Every share is 0 when its denominator is 0: no division by zero anywhere. Percentages have one decimal;
counts are whole numbers.

Language-neutral output (the page words it, in English or German):
- `missing` is a stable CODE or None, never a sentence: "no_plan" (no thesis plan yet), "no_value" (a manual
  widget without a typed value), "no_dates" and "no_target" (reserved for the Project data inputs, D1b),
  "unknown" (a widget whose KPI is no longer in the catalog);
- titles and one-line hints come in both languages (title_en/title_de, hint_en/hint_de);
- the unit rule (`unit_out`): a unit that is a WORD (papers, answers, quotes, days, tasks, meetings) is given as
  {"en", "de"}; anything else (a symbol: "%" for gauges, "/wk" for reading pace; or the owner's own typed unit,
  which is data) is the plain string; no unit is None (dates: deadline, start, last extraction).
- the reading pace's 4-week average is the number `avg4`; dates are written DD.MM.YY (last extraction DD.MM)."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Callable

from thesis_agent.api import plan_kpis
from thesis_agent.assistant.thinking import tally_values
from thesis_agent.assistant.values import run_values
from thesis_agent.store.panel import project_reading_target, project_values
from thesis_agent.store.plan import get_plan, parse_date

LONG_BOOK_PAGES = 80
PACE_DAYS = 7
PACE_WEEKS = 4
MISSING_CODES = ("no_plan", "no_value", "no_dates", "no_target", "unknown")
NO_PLAN, NO_VALUE, NO_DATES, NO_TARGET, UNKNOWN = MISSING_CODES
UNIT_WORDS = {
    "papers": {"en": "papers", "de": "Papers"}, "answers": {"en": "answers", "de": "Antworten"},
    "quotes": {"en": "quotes", "de": "Zitate"}, "days": {"en": "days", "de": "Tage"},
    "tasks": {"en": "tasks", "de": "Aufgaben"}, "meetings": {"en": "meetings", "de": "Termine"},
}
SOLVER_FIELD = "solver"


@dataclass(frozen=True)
class KpiValue:
    value: int | float | None  # the number shown (None: nothing to show, see text or missing)
    n: int | float | None = None  # the fraction in small print: n of `of`
    of: int | float | None = None
    text: str | None = None  # a date, a name, or "–" (no ratio yet); language-neutral
    missing: str | None = None  # a code from MISSING_CODES: what the owner must give first
    avg4: int | float | None = None  # reading pace only: the 4-week average per week


@dataclass
class KpiState:
    """What a compute needs besides the database: the enabled field names, "today" and the plan (None: none
    yet). `cache` holds the research facts, computed once per request."""
    fields: tuple[str, ...]
    today: date
    plan: dict | None
    project: dict = field(default_factory=dict)  # Project data: {key: typed value}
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
    hint_en: str = ""  # one line, shown under the title
    hint_de: str = ""


def unit_out(unit: str | None) -> dict | str | None:
    """The unit rule: a word unit as {"en", "de"}; a symbol or the owner's own text as the plain string."""
    if unit is None:
        return None
    return dict(UNIT_WORDS[unit]) if unit in UNIT_WORDS else unit


def make_state(conn: sqlite3.Connection, fields, today: date) -> KpiState:
    """`fields`: the enabled fields (FieldSpec objects or names)."""
    names = tuple(getattr(f, "name", f) for f in fields)
    plan = None
    if conn.execute("SELECT 1 FROM plan_settings WHERE key = 'start'").fetchone():
        plan = get_plan(conn)
        if not plan["settings"].get("start"):
            plan = None
    return KpiState(names, today, plan, project_values(conn))


def _number(x):
    return int(x) if isinstance(x, float) and x.is_integer() else x


def _pct(n, of) -> float:
    return round(100 * n / of, 1) if of else 0.0


def _day(stamp: str | None) -> date | None:
    if not stamp:
        return None
    try:
        return datetime.fromisoformat(stamp).astimezone().date()  # the local calendar day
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
    target = project_reading_target(conn)
    if target is None and (widget.get("config") or {}).get("require_target") is True:
        return KpiValue(None, f["read"], None, missing=NO_TARGET)
    of = target or f["total"]  # no target set: all papers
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
    avg = _number(round(f["pace_month"] / PACE_WEEKS, 2))
    return KpiValue(f["pace_week"], f["pace_week"], None, avg4=avg)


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
    """A plan KPI: missing "no_plan" when there is none."""
    def compute(conn, state, widget) -> KpiValue:
        if state.plan is None:
            return KpiValue(None, missing=NO_PLAN)
        return fn(state.plan, state.today)
    return compute


def _date_kpi(plan_fn, project_fn):
    """A date KPI: from the plan while one exists, else from the Project data dates, else "no_dates"."""
    def compute(conn, state, widget) -> KpiValue:
        if state.plan is not None:
            return plan_fn(state.plan, state.today)
        start, end = _project_date(state, "start"), _project_date(state, "end")
        result = project_fn(start, end, state.today)
        return result if result is not None else KpiValue(None, missing=NO_DATES)
    return compute


def _project_date(state: KpiState, key: str) -> date | None:
    try:
        return date.fromisoformat(state.project.get(key) or "")
    except ValueError:
        return None


def _time_used_project(start, end, today) -> KpiValue | None:
    if start is None or end is None:
        return None
    span = (end - start).days
    used = max(0, min(span, (today - start).days))
    return KpiValue(round(100 * used / span, 1) if span > 0 else 0.0, used, span)


def _days_left_project(start, end, today) -> KpiValue | None:
    return None if end is None else KpiValue(max(0, (end - today).days))


def _deadline_project(start, end, today) -> KpiValue | None:
    return None if end is None else KpiValue(None, text=end.strftime("%d.%m.%y"))


def _start_project(start, end, today) -> KpiValue | None:
    return None if start is None else KpiValue(None, text=start.strftime("%d.%m.%y"))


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
    done, total = plan_kpis.tasks_done_counts(plan)  # plan tasks only, as spec section 15
    return KpiValue(plan_kpis.tasks_done(plan) or 0.0, done, total)


def _tasks_open(plan, today) -> KpiValue:
    return KpiValue(sum(1 for t in plan["tasks"] if t["status"] != "done"))  # plan and free tasks


def _meetings_planned(conn, state, widget) -> KpiValue:
    """The Project data field `meetings_planned` as a whole number (half rounds up); no_value while empty."""
    value = state.project.get("meetings_planned")
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return KpiValue(None, missing=NO_VALUE)
    return KpiValue(int(value + 0.5))


def _days_left(plan, today) -> KpiValue:
    return KpiValue(plan_kpis.days_left(plan, today))


def _deadline(plan, today) -> KpiValue:
    return KpiValue(None, text=plan_kpis.plan_end(plan).strftime("%d.%m.%y"))


def _start(plan, today) -> KpiValue:
    return KpiValue(None, text=parse_date(plan["settings"]["start"]).strftime("%d.%m.%y"))


# ---- the catalog ---------------------------------------------------------------------------------------------

def _gauge(key, en, de, kind, compute, hint, unit="%", low=0, high=100, target=None) -> KpiDef:
    return KpiDef(key, en, de, kind, "gauge", unit, low, high, compute, target, *hint)


def _readout(key, en, de, kind, compute, hint, unit=None) -> KpiDef:
    return KpiDef(key, en, de, kind, "digital", unit, None, None, compute, None, *hint)


CATALOG: dict[str, KpiDef] = {d.key: d for d in (
    _gauge("reading_target", "Reading target", "Leseziel", "research", _reading_target,
           ("papers read / target", "gelesene Papers / Ziel")),
    _gauge("fields_answered", "Fields answered", "Felder beantwortet", "research", _fields_answered,
           ("completeness of extraction", "Vollständigkeit der Extraktion")),
    _gauge("quotes_verified", "Quotes verified", "Zitate geprüft", "research", _quotes_verified,
           ("answers backed by a quote", "Antworten mit belegtem Zitat")),
    _gauge("reviewed", "Reviewed by you", "Von dir geprüft", "research", _reviewed,
           ("approved or edited answers", "bestätigte oder bearbeitete Antworten")),
    _gauge("reading_pace", "Reading pace", "Lesetempo", "research", _reading_pace,
           ("papers per week", "Papers pro Woche"), unit="/wk", high=5),
    _readout("papers_total", "Papers", "Papers", "research", _count("total"),
             ("in your library", "in deiner Bibliothek"), "papers"),
    _readout("papers_unread", "Not read yet", "Noch nicht gelesen", "research", _papers_unread,
             ("no finished extraction yet", "noch ohne fertige Extraktion"), "papers"),
    _readout("answers", "Answers", "Antworten", "research", _count("answers"),
             ("extracted from read papers", "aus gelesenen Papers extrahiert"), "answers"),
    _readout("quotes", "Quotes", "Zitate", "research", _count("quotes"),
             ("verbatim, with pages", "wörtlich, mit Seiten"), "quotes"),
    _readout("last_extraction", "Last extraction", "Letzte Extraktion", "research", _last_extraction,
             ("day.month", "Tag.Monat")),
    _readout("top_solver", "Most used solver", "Meistgenutzter Solver", "research", _top_solver,
             ("named in most read papers", "in den meisten gelesenen Papers genannt"), "papers"),
    _readout("long_books_unread", "Long books not read", "Lange Bücher ungelesen", "research",
             _count("long_unread"), ("over 80 pages, not read", "über 80 Seiten, ungelesen"), "papers"),
    _gauge("time_used", "Time used", "Zeit verbraucht", "thesis", _date_kpi(_time_used, _time_used_project),
           ("days since the start / plan span", "Tage seit Start / Plandauer")),
    _gauge("schedule_performance", "Schedule performance", "Termintreue", "thesis",
           _plan_kpi(_schedule_performance),
           ("progress / plan, above 100 = ahead", "Fortschritt / Plan, über 100 = voraus"), high=150, target=100),
    _gauge("progress", "Progress", "Fortschritt", "thesis", _plan_kpi(_progress),
           ("weighted work done", "gewichtete erledigte Arbeit")),
    _gauge("planned_progress", "Planned progress", "Geplanter Fortschritt", "thesis", _plan_kpi(_planned_progress),
           ("planned by today", "bis heute geplant")),
    _gauge("milestones_met", "Milestones met", "Meilensteine erreicht", "thesis", _plan_kpi(_milestones_met),
           ("milestones reached", "erreichte Meilensteine")),
    _gauge("tasks_done", "Tasks done", "Aufgaben erledigt", "thesis", _plan_kpi(_tasks_done),
           ("plan tasks done", "erledigte Planaufgaben")),
    _readout("days_left", "Days left", "Tage übrig", "thesis", _date_kpi(_days_left, _days_left_project),
             ("until the deadline", "bis zur Abgabe"), "days"),
    _readout("deadline", "Deadline", "Abgabe", "thesis", _date_kpi(_deadline, _deadline_project), ("day.month.year", "Tag.Monat.Jahr")),
    _readout("start", "Start", "Start", "thesis", _date_kpi(_start, _start_project), ("day.month.year", "Tag.Monat.Jahr")),
    _readout("tasks_open", "Open tasks", "Offene Aufgaben", "thesis", _plan_kpi(_tasks_open),
             ("in the agenda", "in der Agenda"), "tasks"),
    _readout("supervisor_meetings", "Supervisor meetings", "Betreuungstermine", "thesis", _meetings_planned,
             ("planned", "geplant"), "meetings"),
)}

# What a fresh install shows (spec section 11 as adjusted on 2026-11-09): gauges first, then the readouts.
DEFAULT_LAYOUT: dict[str, list[str]] = {
    "research": ["reading_target", "fields_answered", "quotes_verified", "reviewed", "reading_pace",
                 "papers_total", "papers_unread", "answers", "quotes", "last_extraction", "top_solver",
                 "long_books_unread"],
    "thesis": ["time_used", "schedule_performance", "progress", "milestones_met", "tasks_done",
               "days_left", "deadline", "start", "tasks_open", "supervisor_meetings"],
}


def widget_defaults() -> dict[str, dict]:
    """Each catalog key's default widget row (what the store seeds and what "reset widget" restores)."""
    return {k: {"display": d.default_display, "unit": d.default_unit, "scale_min": d.default_min,
                "scale_max": d.default_max, "target": d.default_target} for k, d in CATALOG.items()}


def _manual_target(state: KpiState, widget: dict):
    """The widget's own target, else (config.target_from = a number field of the Project data) that field's
    value when it is above 0, else None."""
    if widget.get("target") is not None:
        return widget["target"]
    source = (widget.get("config") or {}).get("target_from")
    value = state.project.get(source) if isinstance(source, str) and source in state.project else None
    return value if isinstance(value, (int, float)) and value > 0 else None


def _manual(state: KpiState, widget: dict) -> KpiValue:
    value, target = widget.get("manual_value"), _manual_target(state, widget)
    if value is None:
        return KpiValue(None, None, target, missing=NO_VALUE)
    return KpiValue(value, value, target)


def compute_widget(conn: sqlite3.Connection, state: KpiState, widget: dict) -> KpiValue:
    """The value of one widget: a manual KPI's typed value, else its catalog KPI."""
    key = widget.get("key") or ""
    if key.startswith("manual:"):
        return _manual(state, widget)
    d = CATALOG.get(key)
    return d.compute(conn, state, widget) if d else KpiValue(None, missing=UNKNOWN)
