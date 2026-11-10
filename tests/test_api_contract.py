"""The API contract: exact JSON keys of every response. Add a field to a model and to its test together."""
import json
import sys

import pytest
from fastapi.testclient import TestClient

from tests.conftest import make_lang_pdf
from tests.fakes import FakeProvider
from thesis_agent.api import create_app
from thesis_agent.config import Settings
from thesis_agent.fields import load_fields
from thesis_agent.stages.extract import extract_paper
from thesis_agent.stages.ingest import scan_folder
from thesis_agent.store.db import connect

import thesis_agent.api  # noqa: F401
routes_papers = sys.modules["thesis_agent.api.routes_papers"]

PAGE = "Method. We solve a linear program with the HiGHS solver over a rolling horizon of twenty-four hours."
QUOTE = "solve a linear program with the HiGHS solver"
LIMIT = "The model ignores network losses entirely in this study of the system."


def _reply(solver="HiGHS"):
    return json.dumps({"fields": {"solver": {"value": solver, "evidence": [{"quote": QUOTE, "page": 1}]}},
                       "limitations": [{"value": "ignores losses", "quote": "ignores network losses entirely", "page": 1}],
                       "sector": "energy"})


def _setup(tmp_path, replies=1):
    settings = Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c")
    make_lang_pdf(tmp_path / "p" / "a.pdf", [PAGE + " " + LIMIT])
    conn = connect(settings.db_path)
    scan_folder(tmp_path / "p", conn)
    for i in range(replies):
        extract_paper(conn, 1, FakeProvider([_reply(f"HiGHS{i}")]), settings, force=True,
                      fields=load_fields(settings.fields_path), template=settings.template_path.read_text())
    conn.close()
    return settings, TestClient(create_app(settings), base_url="http://127.0.0.1")


@pytest.fixture
def client(tmp_path):
    return _setup(tmp_path)[1]


def test_paper_out_keys(client):
    body = client.get("/api/v1/papers").json()
    assert set(body[0]) == {"id", "filename", "pages", "language", "is_scanned", "readable",
                            "confidentiality", "extracted", "out_of_date"}
    r = client.post("/api/v1/papers/1/confidentiality", json={"label": "unclassified"}).json()
    assert set(r) == {"id", "filename", "pages", "language", "is_scanned", "readable", "confidentiality", "extracted", "out_of_date"}
    assert r["confidentiality"] == "unclassified" and r["extracted"] is False


def test_extraction_out_keys(client):
    body = client.get("/api/v1/papers/1/extraction").json()
    assert set(body) == {"paper", "meta", "run_id", "prompt_hash", "out_of_date", "fields", "sector",
                         "limitations", "stats"}
    assert set(body["paper"]) == {"id", "filename"}
    assert set(body["meta"]) == {"status", "model", "prompt_version", "created_at", "error"}
    solver = next(f for f in body["fields"] if f["name"] == "solver")
    assert set(solver) == {"name", "label", "group", "question", "value", "evidence", "claim_id", "model_value",
                      "review", "note", "own_note", "own_note_id"}
    assert set(solver["evidence"][0]) == {"quote", "page"}
    assert set(body["limitations"][0]) == {"value", "quote", "page", "verified", "kind", "evidence", "claim_id", "review",
                                           "model_value", "note"}
    assert set(body["limitations"][0]["evidence"][0]) == {"quote", "page"}
    assert any(f["value"] is None for f in body["fields"])
    review = client.patch(f"/api/v1/claims/{solver['claim_id']}/review", json={"action": "approve"}).json()
    assert set(review) == {"claim_id", "review", "value", "model_value", "note"}
    empty = next(f for f in body["fields"] if f["value"] is None)
    own = client.post(f"/api/v1/runs/{body['run_id']}/fields/{empty['name']}/note", json={"text": "x"})
    assert set(own.json()) == {"claim_id", "field", "text"}
    assert all(isinstance(v, int) for v in body["stats"].values())


def test_job_out_keys(client):
    conn = connect(client.app.state.settings.db_path)
    conn.close()
    job_id = client.app.state.jobs.enqueue("extract", {"paper_ids": [1], "model": "m", "force": False})
    keys = {"id", "type", "status", "progress", "error", "created_at", "finished_at", "params"}
    assert set(client.get(f"/api/v1/jobs/{job_id}").json()) == keys
    assert set(client.get("/api/v1/jobs").json()[0]) == keys
    assert set(client.post(f"/api/v1/jobs/{job_id}/cancel").json()) == keys
    assert set(client.post("/api/v1/jobs", json={"type": "extract", "model": "m", "paper_ids": [1]}).json()) == {"id"}


def test_scan_out_keys(tmp_path, client):
    r = client.post("/api/v1/scan", json={"folder": str(tmp_path / "p")}).json()
    assert set(r) == {"total", "new", "duplicates", "scanned", "unreadable", "by_language"}


def test_bulk_classify_and_pick_folder_shapes(client, monkeypatch):
    assert client.post("/api/v1/papers/confidentiality", json={"ids": [1], "label": "confidential"}).json() == {"updated": 1}
    monkeypatch.setattr(routes_papers, "pick_folder", lambda: "/x")
    assert client.post("/api/v1/pick-folder").json() == {"folder": "/x"}
    monkeypatch.setattr(routes_papers, "pick_folder", lambda: None)
    assert client.post("/api/v1/pick-folder").json() == {"folder": None}
    assert client.get("/api/v1/health").json() == {"status": "ok"}


PAIRS = [
    ("get", "/health", None), ("get", "/papers", None), ("get", "/papers/1/extraction", None),
    ("get", "/papers/99/extraction", None), ("get", "/papers/1/extraction?run_id=99", None),
    ("post", "/scan", {"folder": "/nonexistent-folder-xyz"}), ("post", "/scan", {}),
    ("post", "/papers/1/confidentiality", {"label": "confidential"}),
    ("post", "/papers/99/confidentiality", {"label": "confidential"}),
    ("post", "/papers/confidentiality", {"ids": [1], "label": "unclassified"}),
    ("post", "/papers/confidentiality", {"ids": [99], "label": "unclassified"}),
]


@pytest.mark.parametrize("method,path,body", PAIRS)
def test_old_paths_return_the_same_json_as_v1(client, method, path, body):
    old = client.request(method, path, json=body)
    new = client.request(method, "/api/v1" + path, json=body)
    assert old.status_code == new.status_code
    assert old.json() == new.json()


def test_old_and_v1_pick_folder_match(client, monkeypatch):
    monkeypatch.setattr(routes_papers, "pick_folder", lambda: "/x")
    assert client.post("/pick-folder").json() == client.post("/api/v1/pick-folder").json()


def test_openapi_lists_v1_routes_and_hides_aliases(client):
    paths = set(client.get("/openapi.json").json()["paths"])
    assert {"/api/v1/health", "/api/v1/pick-folder", "/api/v1/scan", "/api/v1/papers",
            "/api/v1/papers/{paper_id}/extraction", "/api/v1/papers/confidentiality",
            "/api/v1/papers/{paper_id}/confidentiality", "/api/v1/papers/{paper_id}/runs",
            "/api/v1/jobs"} <= paths
    assert not {"/health", "/pick-folder", "/scan", "/papers", "/papers/{paper_id}/extraction",
                "/papers/confidentiality", "/papers/{paper_id}/confidentiality"} & paths


def test_extraction_for_chosen_run_id(tmp_path):
    _, c = _setup(tmp_path, replies=2)
    assert c.get("/api/v1/papers/1/extraction").json()["run_id"] == 2
    old = c.get("/api/v1/papers/1/extraction?run_id=1").json()
    assert old["run_id"] == 1
    assert next(f for f in old["fields"] if f["name"] == "solver")["value"] == "HiGHS0"
    assert c.get("/papers/1/extraction?run_id=1").json() == old
    assert c.get("/api/v1/papers/1/extraction?run_id=abc").status_code == 422


def test_runs_endpoint_lists_runs_newest_first_with_is_current_and_out_of_date(tmp_path):
    settings, c = _setup(tmp_path, replies=2)
    conn = connect(settings.db_path)
    conn.execute("UPDATE runs SET prompt_hash = 'old' WHERE id = 1")
    conn.commit()
    conn.close()
    runs = c.get("/api/v1/papers/1/runs").json()
    assert [r["id"] for r in runs] == [2, 1]
    assert set(runs[0]) == {"id", "status", "provider", "model", "prompt_hash", "error", "started_at",
                            "finished_at", "out_of_date", "is_current"}
    assert [r["is_current"] for r in runs] == [True, False]
    assert [r["out_of_date"] for r in runs] == [False, True]
    assert c.get("/api/v1/papers/99/runs").status_code == 404


def test_run_id_of_another_papers_run_is_404(tmp_path):
    settings, c = _setup(tmp_path)
    make_lang_pdf(tmp_path / "p" / "b.pdf", [PAGE + " other paper text here"])
    c.post("/api/v1/scan", json={"folder": str(tmp_path / "p")})
    r = c.get("/api/v1/papers/2/extraction?run_id=1")
    assert r.status_code == 404 and r.json()["detail"] == "That run has no results for this paper."


def test_run_id_of_failed_run_is_404(tmp_path):
    settings, c = _setup(tmp_path)
    conn = connect(settings.db_path)
    conn.execute("UPDATE runs SET status = 'failed' WHERE id = 1")
    conn.commit()
    conn.close()
    r = c.get("/api/v1/papers/1/extraction?run_id=1")
    assert r.status_code == 404 and r.json()["detail"] == "That run has no results for this paper."


def test_creating_many_apps_does_not_accumulate_papers_routes(tmp_path):
    for i in range(3):
        app = create_app(Settings(db_path=tmp_path / f"t{i}.db", cache_dir=tmp_path / "c"))
    paths = []
    for r in app.routes:  # included routers are wrapped; look inside them
        paths += [x.path for x in getattr(r, "original_router", r).routes] if hasattr(r, "original_router") else [r.path]
    for path in ("/api/v1/papers", "/api/v1/scan", "/api/v1/papers/{paper_id}/runs", "/papers", "/api/v1/health"):
        assert paths.count(path) == 1, path


def test_export_docx_contract(client):
    r = client.post("/api/v1/exports/docx", json={"paper_ids": [1], "include_evidence": True, "field_names": None})
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    assert r.headers["content-disposition"].startswith('attachment; filename="thesis-results-')
    assert r.headers["content-disposition"].endswith('.docx"')
    assert r.headers["x-skipped-papers"] == "" and r.content[:2] == b"PK"
    assert client.post("/api/v1/exports/docx", json={"paper_ids": []}).status_code == 422
    assert client.post("/api/v1/exports/docx", json={"paper_ids": [99]}).status_code == 404
    assert "/api/v1/exports/docx" in client.get("/openapi.json").json()["paths"]


def test_voice_out_keys(tmp_path):
    from tests.test_api_voice import FakeVoice
    settings = Settings(db_path=tmp_path / "v.db", cache_dir=tmp_path / "c")
    client = TestClient(create_app(settings, voice_service=FakeVoice()), base_url="http://127.0.0.1")
    status = client.get("/api/v1/voice/status").json()
    assert set(status) == {"available", "reason", "state", "model_loaded", "voices", "last_error"}
    assert set(status["voices"]) == {"en", "de"}
    assert set(client.post("/api/v1/voice/start", json={}).json()) == {"conversation_id", "state"}
    result = client.post("/api/v1/voice/stop").json()
    assert set(result) == {"conversation_id", "heard", "language", "answer"}
    assert set(result["answer"]) == {"conversation_id", "language", "text", "spoken", "sources", "question", "options",
                                     "pending_action", "thinking"}


def test_ask_request_fields_pinned():
    from thesis_agent.api.schemas import AskIn, ConfirmIn
    assert set(AskIn.model_fields) == {"text", "conversation_id", "model"}
    assert AskIn(text="hi").model is None  # optional: the page's chosen model, else settings.llm_model
    assert set(ConfirmIn.model_fields) == {"conversation_id", "confirm"}


def test_thinking_result_keys_pinned():
    """GET /api/v1/ask/thinking/{id} (the full round trip is in test_api_thinking.py)."""
    from thesis_agent.api.schemas import ThinkingOut
    assert set(ThinkingOut.model_fields) == {"state", "text", "spoken", "sources", "label", "error", "read_aloud"}


def test_panel_settings_contract(client):
    body = client.get("/api/v1/panel/settings").json()
    assert set(body) == {"language", "read_aloud", "read_quotes", "mode", "show_sources", "model", "locked",
                         "coming_soon"}
    assert body["model"] is None  # nothing stored: the request's model, else settings.llm_model
    assert body["locked"] == {"confirm_actions": True}


def test_plan_models_keys_pinned():
    """GET /api/v1/plan and /plan/stats (the full round trips are in test_api_plan.py)."""
    from thesis_agent.api.schemas import (PlanMilestoneOut, PlanOut, PlanPhaseOut, PlanSettingsOut, PlanStatsOut,
                                          PlanTaskOut)
    assert set(PlanOut.model_fields) == {"settings", "phases", "tasks", "milestones", "undo_count"}
    assert set(PlanSettingsOut.model_fields) == {"start", "weeks", "non_working_weeks", "stand", "title_de",
                                                 "title_en", "subtitle_de", "subtitle_en"}
    assert set(PlanPhaseOut.model_fields) == {"code", "name_de", "name_en", "position"}
    assert set(PlanTaskOut.model_fields) == {"code", "kind", "phase", "name_de", "name_en", "result_de", "result_en",
                                             "start", "end", "status", "progress", "notes", "paper_id", "position",
                                             "updated_at"}
    assert set(PlanMilestoneOut.model_fields) == {"code", "date", "name_de", "name_en", "result_de", "result_en",
                                                  "done"}
    assert set(PlanStatsOut.model_fields) == {"today", "start", "end", "planned_progress", "progress",
                                              "schedule_performance", "milestones_met", "milestones_total",
                                              "tasks_done", "time_used", "days_left"}


def test_plan_contract(client):
    body = client.get("/api/v1/plan").json()
    assert set(body) == {"settings", "phases", "tasks", "milestones", "undo_count"}
    assert set(client.get("/api/v1/plan/stats").json()) == {
        "today", "start", "end", "planned_progress", "progress", "schedule_performance", "milestones_met",
        "milestones_total", "tasks_done", "time_used", "days_left"}


def test_dashboard_models_keys_pinned():
    """GET /api/v1/dashboards (the full round trips are in test_api_dashboards.py)."""
    from thesis_agent.api.schemas import (BilingualOut, CatalogItemOut, DashboardOut, DashboardsOut, KpiValueOut,
                                          WidgetDefaultsOut, WidgetOut)
    assert set(DashboardsOut.model_fields) == {"dashboards"}
    assert set(DashboardOut.model_fields) == {"kind", "name", "today", "widgets", "catalog", "plan_exists"}
    assert set(WidgetOut.model_fields) == {"id", "key", "source", "position", "visible", "display", "label",
                                           "title_en", "title_de", "target", "scale_min", "scale_max", "unit",
                                           "config", "manual_value", "manual_note", "updated_at", "value", "hint", "defaults"}
    assert set(KpiValueOut.model_fields) == {"value", "n", "of", "text", "missing", "avg4"}
    assert set(CatalogItemOut.model_fields) == {"key", "title_en", "title_de", "dashboard_kind", "display", "unit",
                                                "hint"}
    assert set(WidgetDefaultsOut.model_fields) == {"label", "display", "target", "scale_min", "scale_max", "unit"}
    assert set(BilingualOut.model_fields) == {"en", "de"}


def test_dashboards_contract(client):
    body = client.get("/api/v1/dashboards").json()
    assert set(body) == {"dashboards"}
    research = client.get("/api/v1/dashboards/research").json()
    assert set(research) == {"kind", "name", "today", "widgets", "catalog", "plan_exists"}
    assert set(research["widgets"][0]["defaults"]) == {"label", "display", "target", "scale_min", "scale_max", "unit"}
    assert {w["key"] for w in research["widgets"]} >= {"reading_target", "top_solver"}
    solver = next(w for w in research["widgets"] if w["key"] == "top_solver")
    assert solver["value"]["text"] == "HiGHS0" and solver["value"]["value"] == 1  # the extracted paper's solver
    # the unit rule: a word unit is {en, de}; a symbol (or the owner's own text) is a plain string; none is null
    units = {w["key"]: w["unit"] for w in research["widgets"]}
    assert units["papers_total"] == {"en": "papers", "de": "Papers"} and units["reading_target"] == "%"
    assert units["reading_pace"] == "/wk" and units["last_extraction"] is None
    assert solver["hint"] == {"en": "named in most read papers", "de": "in den meisten gelesenen Papers genannt"}
    assert "/api/v1/dashboards/{kind}/widgets/{widget_id}/reset" in client.get("/openapi.json").json()["paths"]
    assert "/api/v1/dashboards/{kind}/widgets/{widget_id}" in client.get("/openapi.json").json()["paths"]


def test_project_data_models_keys_pinned():
    from thesis_agent.api.schemas import ProjectDataOut, ProjectFieldOut
    assert set(ProjectDataOut.model_fields) == {"fields"}
    assert set(ProjectFieldOut.model_fields) == {"key", "label", "type", "value", "builtin", "position"}


def test_project_data_contract(client):
    body = client.get("/api/v1/project-data").json()
    assert set(body) == {"fields"} and body["fields"][0]["key"] == "title"
