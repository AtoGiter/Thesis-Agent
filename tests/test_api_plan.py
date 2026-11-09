"""/api/v1/plan: the thesis plan (spec section 15). Rules live in store/plan.py, numbers in api/plan_kpis.py."""
from datetime import date

import pytest
from fastapi.testclient import TestClient

from thesis_agent.api import create_app, plan_kpis
from thesis_agent.config import Settings
from thesis_agent.store import plan as store
from thesis_agent.store.db import connect

URL = "/api/v1/plan"
TODAY = date(2026, 11, 9)


@pytest.fixture
def settings(tmp_path):
    return Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c", plan_today=TODAY)


@pytest.fixture
def client(settings):
    return TestClient(create_app(settings), base_url="http://127.0.0.1")


def _task(body, code):
    return next(t for t in body["tasks"] if t["code"] == code)


def test_first_read_seeds_the_plan(client):
    body = client.get(URL).json()
    assert len(body["phases"]) == 6 and len(body["milestones"]) == 7
    assert len([t for t in body["tasks"] if t["kind"] == "plan"]) == 27
    assert body["settings"]["start"] == "2026-10-05" and body["undo_count"] == 0
    assert client.get(URL).json() == body


def test_task_roundtrip_add_update_progress_delete(client):
    r = client.post(URL + "/tasks", json={"code": "R1", "kind": "read_paper", "name_en": "Read <script>x</script>"})
    assert r.status_code == 200 and _task(r.json(), "R1")["name_en"] == "Read <script>x</script>"
    r = client.put(URL + "/tasks/R1", json={"notes": "chapter 3", "start": "2026-11-10"})
    assert _task(r.json(), "R1")["notes"] == "chapter 3" and _task(r.json(), "R1")["start"] == "2026-11-10"
    r = client.post(URL + "/tasks/A1/progress", json={"progress": 100})
    assert (_task(r.json(), "A1")["status"], _task(r.json(), "A1")["progress"]) == ("done", 100)
    r = client.post(URL + "/tasks/A2/progress", json={"progress": 30})
    assert _task(r.json(), "A2")["status"] == "doing"
    r = client.delete(URL + "/tasks/R1")
    assert r.status_code == 200 and "R1" not in [t["code"] for t in r.json()["tasks"]]
    assert client.get(URL).json()["undo_count"] == 5


def test_phase_and_milestone_roundtrip(client):
    r = client.post(URL + "/phases", json={"code": "G", "name_de": "Verteidigung", "name_en": "Defence"})
    assert r.json()["phases"][-1] == {"code": "G", "name_de": "Verteidigung", "name_en": "Defence", "position": 7}
    r = client.put(URL + "/phases/G", json={"name_en": "Defense"})
    assert r.json()["phases"][-1]["name_en"] == "Defense"
    assert client.delete(URL + "/phases/G").status_code == 200
    r = client.put(URL + "/milestones/M1", json={"done": True})
    assert next(m for m in r.json()["milestones"] if m["code"] == "M1")["done"] is True
    r = client.post(URL + "/milestones", json={"code": "M8", "date": "2027-02-26", "name_en": "Party"})
    assert "M8" in [m["code"] for m in r.json()["milestones"]]
    assert client.delete(URL + "/milestones/M8").status_code == 200


def test_settings_and_undo_roundtrip(client):
    r = client.put(URL + "/settings", json={"stand": "2026-11-09", "title_en": "My plan"})
    assert r.status_code == 200 and r.json()["settings"]["stand"] == "2026-11-09"
    r = client.post(URL + "/undo")
    assert r.status_code == 200 and r.json()["settings"]["stand"] == "2026-10-07"
    assert r.json()["settings"]["title_en"] == "Bachelor thesis schedule (draft)"
    r = client.post(URL + "/undo")
    assert r.status_code == 409 and r.json()["detail"] == "There is nothing to undo."


@pytest.mark.parametrize("method,path,body,word", [
    ("post", "/tasks", {"code": "A1", "kind": "note", "name_en": "x"}, "already"),
    ("put", "/tasks/A1", {"end": "2026-10-01"}, "before"),
    ("post", "/tasks/A1/progress", {"progress": 101}, "progress"),
    ("post", "/tasks/A1/progress", {}, "progress"),
    ("put", "/settings", {"start": "2026-10-06"}, "Monday"),
    ("post", "/milestones", {"code": "M9", "date": "2027-02-30", "name_en": "x"}, "date"),
    ("delete", "/phases/A", None, "tasks"),
])
def test_plain_422_and_nothing_changes(client, method, path, body, word):
    before = client.get(URL).json()
    r = client.request(method.upper(), URL + path, json=body)
    assert r.status_code == 422 and isinstance(r.json()["detail"], str) and word in r.json()["detail"]
    assert client.get(URL).json() == before


def test_unknown_codes_are_404(client):
    client.get(URL)
    assert client.put(URL + "/tasks/NOPE", json={"progress": 5}).status_code == 404
    assert client.delete(URL + "/milestones/NOPE").status_code == 404
    assert client.post(URL + "/tasks/NOPE/progress", json={"progress": 5}).status_code == 404


@pytest.mark.parametrize("path", ["/tasks", "/tasks/A1", "/tasks/A1/progress", "/settings", "/phases/A",
                                  "/milestones"])
@pytest.mark.parametrize("content", ["[1]", '"x"', "null", "{not json", "", "\xff"])
def test_non_object_bodies_get_a_plain_422(client, path, content):
    before = client.get(URL).json()
    method = "PUT" if path in ("/tasks/A1", "/settings", "/phases/A") else "POST"
    r = client.request(method, URL + path, content=content.encode("latin-1"),
                       headers={"Content-Type": "application/json"})
    assert r.status_code == 422 and r.json()["detail"] == "The request must be a JSON object."
    assert client.get(URL).json() == before


def test_edit_a_phase_that_has_tasks_and_undo_it(client):
    r = client.put(URL + "/phases/A", json={"name_de": "Abgrenzung", "name_en": "Scoping"})
    assert r.status_code == 200 and r.json()["phases"][0]["name_en"] == "Scoping"
    assert r.json()["phases"][0]["name_de"] == "Abgrenzung"
    r = client.post(URL + "/undo")
    assert r.status_code == 200 and r.json()["phases"][0]["name_en"] == "Scoping and as-is analysis"
    r = client.delete(URL + "/phases/A")
    assert r.status_code == 422 and r.json()["detail"] == "Phase A still has 3 tasks; move or delete them first."


def test_foreign_origin_refused(client):
    client.get(URL)
    evil = {"Origin": "http://evil.example"}
    assert client.post(URL + "/tasks/A1/progress", json={"progress": 50}, headers=evil).status_code == 403
    assert client.post(URL + "/tasks", json={"code": "X", "kind": "note", "name_en": "x"}, headers=evil).status_code == 403
    assert client.put(URL + "/settings", json={"weeks": 30}, headers=evil).status_code == 403
    assert client.delete(URL + "/tasks/A1", headers=evil).status_code == 403
    assert client.post(URL + "/undo", headers=evil).status_code == 403
    body = client.get(URL).json()
    assert _task(body, "A1")["progress"] == 0 and body["undo_count"] == 0


PLAN_KEYS = {"settings", "phases", "tasks", "milestones", "undo_count"}
SETTINGS_KEYS = {"start", "weeks", "non_working_weeks", "stand", "title_de", "title_en", "subtitle_de", "subtitle_en"}
PHASE_KEYS = {"code", "name_de", "name_en", "position"}
TASK_KEYS = {"code", "kind", "phase", "name_de", "name_en", "result_de", "result_en", "start", "end", "status",
             "progress", "notes", "paper_id", "position", "updated_at"}
MILESTONE_KEYS = {"code", "date", "name_de", "name_en", "result_de", "result_en", "done"}
STATS_KEYS = {"today", "start", "end", "planned_progress", "progress", "schedule_performance", "milestones_met",
              "milestones_total", "tasks_done", "time_used", "days_left"}


def test_keys_pinned(client):
    body = client.get(URL).json()
    assert set(body) == PLAN_KEYS and set(body["settings"]) == SETTINGS_KEYS
    assert set(body["phases"][0]) == PHASE_KEYS and set(body["tasks"][0]) == TASK_KEYS
    assert set(body["milestones"][0]) == MILESTONE_KEYS
    assert set(client.get(URL + "/stats").json()) == STATS_KEYS


def test_plan_stats_matches_kpi_catalog(client, settings):
    client.post(URL + "/tasks/A1/progress", json={"progress": 100})
    client.post(URL + "/tasks/B1/progress", json={"progress": 50})
    client.put(URL + "/milestones/M1", json={"done": True})
    stats = client.get(URL + "/stats").json()
    conn = connect(settings.db_path)
    try:
        expected = plan_kpis.plan_stats(store.get_plan(conn), TODAY)
    finally:
        conn.close()
    assert stats == expected
    assert stats["today"] == "2026-11-09" and stats["milestones_met"] == 1 and stats["milestones_total"] == 7
    assert 0 < stats["progress"] < stats["planned_progress"] and stats["schedule_performance"] < 100


def test_stats_use_the_injected_clock(tmp_path):
    early = Settings(db_path=tmp_path / "e.db", cache_dir=tmp_path / "c", plan_today=date(2026, 10, 1))
    stats = TestClient(create_app(early), base_url="http://127.0.0.1").get(URL + "/stats").json()
    assert stats["schedule_performance"] is None and stats["planned_progress"] == 0 and stats["time_used"] == 0
