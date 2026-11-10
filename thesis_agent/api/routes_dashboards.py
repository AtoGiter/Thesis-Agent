"""The two dashboards (spec section 11): widgets with their computed values, and the owner's edits (show/hide,
move, display, label, target, scale, unit, config, manual KPIs, reset). Rules live in store/panel.py, the KPIs in
api/kpis.py (read-only).

The first read seeds the default widgets (and, like GET /api/v1/plan, the plan from its seed file), so a fresh
database shows the defaults. Every write returns the whole dashboard, so the page re-renders from one answer.
"Today" is Settings.plan_today (tests), else the real date. Foreign-Origin writes are refused by the app's
middleware; all writes come from the owner's clicks (no assistant or voice writes)."""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException

from thesis_agent.api.kpis import CATALOG, DEFAULT_LAYOUT, compute_widget, make_state, unit_out, widget_defaults
from thesis_agent.api.routes_plan import json_object
from thesis_agent.api.schemas import DashboardOut, DashboardsOut
from thesis_agent.store import panel as store
from thesis_agent.store.panel import DASHBOARD_KINDS, DashboardError, DashboardNotFound
from thesis_agent.store.plan import PlanError, ensure_seeded


def routes(get_conn, state) -> APIRouter:
    router = APIRouter(prefix="/api/v1/dashboards")
    defaults = widget_defaults()

    def today() -> date:
        return state.settings.plan_today or date.today()

    def dash_conn(conn=Depends(get_conn)):
        store.ensure_dashboards(conn, DEFAULT_LAYOUT, defaults)
        try:
            ensure_seeded(conn, state.settings.plan_seed_path, today())
        except PlanError:
            pass  # an unreadable seed file: the plan KPIs say "set up the plan"; GET /api/v1/plan names the error
        return conn

    def widget_default_out(key: str) -> dict:
        d = defaults.get(key)
        if d is None:  # a manual widget (or an unknown key) has no defaults
            return {"label": None, "display": None, "target": None, "scale_min": None, "scale_max": None,
                    "unit": None}
        return {"label": None, "display": d["display"], "target": d["target"], "scale_min": d["scale_min"],
                "scale_max": d["scale_max"], "unit": unit_out(d["unit"])}

    def plan_exists(conn) -> bool:
        """Read-only: never seeds (the seeding happens in dash_conn, as before)."""
        return any(conn.execute(f"SELECT 1 FROM {t} LIMIT 1").fetchone() for t in ("plan_tasks", "plan_milestones"))

    def view(conn, raw: dict, kpi_state) -> dict:
        shown = {w["key"] for w in raw["widgets"] if w["visible"]}
        widgets = []
        for w in raw["widgets"]:
            d = CATALOG.get(w["key"])
            manual = w["key"].startswith("manual:")
            title = w["label"] or w["key"]
            widgets.append({**w, "source": "manual" if manual else "builtin",
                            "title_en": d.title_en if d else title, "title_de": d.title_de if d else title,
                            "unit": unit_out(w["unit"]),
                            "hint": {"en": d.hint_en, "de": d.hint_de} if d else None,
                            "defaults": widget_default_out(w["key"]),
                            "value": vars(compute_widget(conn, kpi_state, w))})
        catalog = [{"key": k, "title_en": d.title_en, "title_de": d.title_de, "dashboard_kind": d.dashboard_kind,
                    "display": d.default_display, "unit": unit_out(d.default_unit),
                    "hint": {"en": d.hint_en, "de": d.hint_de}}
                   for k, d in CATALOG.items() if k not in shown]
        return {"kind": raw["kind"], "name": raw["name"], "today": kpi_state.today.isoformat(),
                "widgets": widgets, "catalog": catalog, "plan_exists": plan_exists(conn)}

    def one(conn, kind: str) -> dict:
        return view(conn, call(store.get_dashboard, conn, kind), make_state(conn, state.fields, today()))

    def call(fn, conn, kind, *args):
        try:
            return fn(conn, kind, *args)
        except DashboardNotFound as e:
            raise HTTPException(404, str(e))
        except DashboardError as e:
            raise HTTPException(422, str(e))

    @router.get("", response_model=DashboardsOut)
    def read_all(conn=Depends(dash_conn)) -> dict:
        kpi_state = make_state(conn, state.fields, today())  # one state: the research facts are computed once
        return {"dashboards": [view(conn, store.get_dashboard(conn, kind), kpi_state) for kind in DASHBOARD_KINDS]}

    @router.get("/{kind}", response_model=DashboardOut)
    def read(kind: str, conn=Depends(dash_conn)) -> dict:
        return one(conn, kind)

    @router.put("/{kind}/widgets/{widget_id}", response_model=DashboardOut)
    def change(kind: str, widget_id: int, body: dict = Depends(json_object), conn=Depends(dash_conn)) -> dict:
        call(store.update_widget, conn, kind, widget_id, body)
        return one(conn, kind)

    @router.post("/{kind}/widgets", response_model=DashboardOut)
    def add(kind: str, body: dict = Depends(json_object), conn=Depends(dash_conn)) -> dict:
        call(store.add_widget, conn, kind, body, defaults)
        return one(conn, kind)

    @router.post("/{kind}/widgets/{widget_id}/move", response_model=DashboardOut)
    def move(kind: str, widget_id: int, body: dict = Depends(json_object), conn=Depends(dash_conn)) -> dict:
        if set(body) != {"delta"}:
            call(store.get_dashboard, conn, kind)  # an unknown dashboard is still a 404
            raise HTTPException(422, 'Send {"delta": -1} (earlier) or {"delta": 1} (later).')
        call(store.move_widget, conn, kind, widget_id, body["delta"])
        return one(conn, kind)

    @router.delete("/{kind}/widgets/{widget_id}", response_model=DashboardOut)
    def remove(kind: str, widget_id: int, conn=Depends(dash_conn)) -> dict:
        call(store.delete_widget, conn, kind, widget_id)
        return one(conn, kind)

    @router.post("/{kind}/widgets/{widget_id}/reset", response_model=DashboardOut)
    def reset_one(kind: str, widget_id: int, conn=Depends(dash_conn)) -> dict:
        call(store.reset_widget, conn, kind, widget_id, defaults)
        return one(conn, kind)

    @router.post("/{kind}/reset", response_model=DashboardOut)
    def reset(kind: str, conn=Depends(dash_conn)) -> dict:
        call(store.reset_dashboard, conn, kind, DEFAULT_LAYOUT, defaults)
        return one(conn, kind)

    return router
