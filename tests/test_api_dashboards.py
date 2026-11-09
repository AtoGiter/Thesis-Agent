"""/api/v1/dashboards (spec section 11): both dashboards with computed values, widget edits, move, delete, reset."""
from datetime import date

import pytest
from fastapi.testclient import TestClient

from thesis_agent.api import create_app
from thesis_agent.config import Settings

URL = "/api/v1/dashboards"
TODAY = date(2026, 11, 9)
WIDGET_KEYS = {"id", "key", "source", "position", "visible", "display", "label", "title_en", "title_de", "target",
               "scale_min", "scale_max", "unit", "config", "manual_value", "manual_note", "updated_at", "value",
               "hint", "defaults"}
DEFAULT_KEYS = {"label", "display", "target", "scale_min", "scale_max", "unit"}


@pytest.fixture
def client(tmp_path):
    settings = Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c", plan_today=TODAY)
    return TestClient(create_app(settings), base_url="http://127.0.0.1")


def widget(body, key):
    return next(w for w in body["widgets"] if w["key"] == key)


def test_get_put_post_move_delete_reset_roundtrip(client):
    both = client.get(URL)
    assert both.status_code == 200
    assert [d["kind"] for d in both.json()["dashboards"]] == ["research", "thesis"]
    thesis = client.get(URL + "/thesis").json()
    assert thesis == both.json()["dashboards"][1]
    time_used = widget(thesis, "time_used")
    assert time_used["value"] == {"value": 24.3, "n": 35, "of": 144, "text": None, "missing": None,
                                   "avg4": None}  # the plan seed
    assert widget(thesis, "deadline")["value"]["text"] == "26.02.27" and widget(thesis, "deadline")["unit"] is None
    assert widget(thesis, "days_left")["value"]["value"] == 109 and widget(thesis, "days_left")["unit"] == {"en": "days", "de": "Tage"}
    assert time_used["title_en"] == "Time used" and time_used["source"] == "builtin" and time_used["label"] is None
    assert time_used["hint"] == {"en": "days since the start / plan span", "de": "Tage seit Start / Plandauer"}
    assert time_used["unit"] == "%"

    r = client.put(f"{URL}/thesis/widgets/{time_used['id']}", json={"label": "Zeit", "display": "digital"})
    assert r.status_code == 200
    assert (widget(r.json(), "time_used")["label"], widget(r.json(), "time_used")["display"]) == ("Zeit", "digital")

    r = client.post(f"{URL}/thesis/widgets", json={"key": "planned_progress"})
    assert r.status_code == 200 and r.json()["widgets"][-1]["key"] == "planned_progress"
    assert "planned_progress" not in [c["key"] for c in r.json()["catalog"]]

    r = client.post(f"{URL}/thesis/widgets/{time_used['id']}/move", json={"delta": 1})
    assert [w["key"] for w in r.json()["widgets"]][:2] == ["schedule_performance", "time_used"]
    assert client.post(f"{URL}/thesis/widgets/{time_used['id']}/move", json={"delta": 3}).status_code == 422

    r = client.delete(f"{URL}/thesis/widgets/{time_used['id']}")
    assert widget(r.json(), "time_used")["visible"] is False
    assert "time_used" in [c["key"] for c in r.json()["catalog"]]  # hidden: can be added back

    client.post(f"{URL}/thesis/widgets", json={"manual": {"label": "Chapters", "unit": "chapters", "value": 2}})
    r = client.post(f"{URL}/thesis/reset")
    assert r.status_code == 200
    assert [w["key"] for w in r.json()["widgets"]] == ["time_used", "schedule_performance", "progress",
                                                       "milestones_met", "tasks_done", "days_left", "deadline",
                                                       "start", "tasks_open", "supervisor_meetings",
                                                       r.json()["widgets"][-1]["key"]]
    chapters = r.json()["widgets"][-1]  # reset keeps manual widgets with their values
    assert (chapters["label"], chapters["manual_value"], chapters["unit"]) == ("Chapters", 2, "chapters")
    assert widget(r.json(), "time_used")["label"] is None


def test_manual_value_and_note_roundtrip(client):
    r = client.post(f"{URL}/thesis/widgets", json={"manual": {"label": "Supervisor meetings", "unit": "meetings",
                                                              "value": 3, "target": 8}})
    w = r.json()["widgets"][-1]
    assert w["source"] == "manual" and w["key"] == f"manual:{w['id']}"
    assert w["value"] == {"value": 3, "n": 3, "of": 8, "text": None, "missing": None, "avg4": None}
    assert w["unit"] == {"en": "meetings", "de": "Termine"} and w["hint"] is None
    assert w["title_en"] == w["title_de"] == "Supervisor meetings"
    r = client.put(f"{URL}/thesis/widgets/{w['id']}", json={"manual_value": 4, "manual_note": "met on 06.11"})
    w2 = widget(r.json(), w["key"])
    assert (w2["manual_value"], w2["manual_note"], w2["value"]["value"]) == (4, "met on 06.11", 4)
    r = client.delete(f"{URL}/thesis/widgets/{w['id']}")
    assert w["key"] not in [x["key"] for x in r.json()["widgets"]]
    assert client.put(f"{URL}/thesis/widgets/{w['id']}", json={"manual_value": 1}).status_code == 404


def test_validation_is_a_plain_422(client):
    body = client.get(URL + "/research").json()
    wid = widget(body, "reading_target")["id"]
    r = client.put(f"{URL}/research/widgets/{wid}", json={"label": "x" * 41})
    assert r.status_code == 422 and "1 to 40" in r.json()["detail"]
    r = client.post(f"{URL}/research/widgets", json={"key": "nope"})
    assert r.status_code == 422 and "not a KPI" in r.json()["detail"]
    r = client.put(f"{URL}/research/widgets/{wid}", json={"config": {"deadline": "2027-13-01"}})
    assert r.status_code == 422 and "real date" in r.json()["detail"]
    for raw in ("[1]", "{", ""):  # not a JSON object: one plain sentence, not a list-shaped detail
        r = client.put(f"{URL}/research/widgets/{wid}", content=raw, headers={"content-type": "application/json"})
        assert (r.status_code, r.json()["detail"]) == (422, "The request must be a JSON object.")
    assert client.post(f"{URL}/research/widgets/{wid}/move", json={"delta": 1, "x": 1}).status_code == 422
    assert client.get(URL + "/research").json() == body  # nothing changed


def test_foreign_origin_refused_on_writes(client):
    wid = widget(client.get(URL + "/research").json(), "answers")["id"]
    evil = {"Origin": "http://evil.example"}
    for method, path, body in (("put", f"/research/widgets/{wid}", {"label": "x"}),
                               ("post", "/research/widgets", {"key": "planned_progress"}),
                               ("post", f"/research/widgets/{wid}/move", {"delta": 1}),
                               ("delete", f"/research/widgets/{wid}", None),
                               ("post", "/research/reset", None)):
        r = client.request(method, URL + path, json=body, headers=evil)
        assert r.status_code == 403, path
    assert widget(client.get(URL + "/research").json(), "answers")["label"] is None


def test_keys_pinned(client):
    body = client.get(URL).json()
    assert set(body) == {"dashboards"}
    d = body["dashboards"][0]
    assert set(d) == {"kind", "name", "today", "widgets", "catalog", "plan_exists"}
    assert set(d["widgets"][0]) == WIDGET_KEYS
    assert set(d["widgets"][0]["value"]) == {"value", "n", "of", "text", "missing", "avg4"}
    assert set(d["widgets"][0]["hint"]) == {"en", "de"}
    assert set(d["widgets"][0]["defaults"]) == DEFAULT_KEYS
    assert isinstance(d["plan_exists"], bool)
    client.delete(f"{URL}/research/widgets/{d['widgets'][0]['id']}")
    catalog = client.get(URL + "/research").json()["catalog"]
    assert set(catalog[0]) == {"key", "title_en", "title_de", "dashboard_kind", "display", "unit", "hint"}
    assert set(catalog[0]["hint"]) == {"en", "de"}


def test_unknown_dashboard_kind_404(client):
    assert client.get(URL + "/library").status_code == 404
    assert client.post(URL + "/library/reset").status_code == 404
    assert client.post(URL + "/library/widgets", json={"key": "answers"}).status_code == 404
    assert client.put(URL + "/library/widgets/1", json={"label": "x"}).status_code == 404
    research = client.get(URL + "/research").json()
    r = client.put(f"{URL}/thesis/widgets/{research['widgets'][0]['id']}", json={"label": "x"})
    assert r.status_code == 404  # a widget of another dashboard
    assert client.delete(URL + "/thesis/widgets/99999").status_code == 404


def test_empty_library_gives_zeros(client):
    research = client.get(URL + "/research").json()
    assert widget(research, "reading_target")["value"] == {"value": 0.0, "n": 0, "of": 0, "text": None,
                                                           "missing": None, "avg4": None}
    assert widget(research, "papers_total")["value"]["value"] == 0
    assert widget(research, "papers_total")["unit"] == {"en": "papers", "de": "Papers"}
    pace = widget(research, "reading_pace")["value"]
    assert (pace["value"], pace["avg4"], pace["text"]) == (0, 0, None)
    thesis_missing = [w["value"]["missing"] for w in client.get(URL + "/thesis").json()["widgets"]]
    assert set(thesis_missing) <= {None, "no_plan", "no_value", "no_dates", "no_target", "unknown"}


def test_widgets_carry_their_defaults(client):
    thesis = client.get(URL + "/thesis").json()
    assert widget(thesis, "schedule_performance")["defaults"] == {
        "label": None, "display": "gauge", "target": 100, "scale_min": 0, "scale_max": 150, "unit": "%"}
    assert widget(thesis, "days_left")["defaults"] == {
        "label": None, "display": "digital", "target": None, "scale_min": None, "scale_max": None,
        "unit": {"en": "days", "de": "Tage"}}
    r = client.post(URL + "/thesis/widgets", json={"manual": {"label": "Chapters", "unit": "chapters", "value": 2}})
    manual = r.json()["widgets"][-1]
    assert set(manual["defaults"]) == DEFAULT_KEYS and manual["defaults"]["label"] is None


def test_reset_one_widget_restores_the_catalog_defaults(client):
    thesis = client.get(URL + "/thesis").json()
    spi = widget(thesis, "schedule_performance")
    client.put(f"{URL}/thesis/widgets/{spi['id']}", json={"label": "SPI", "target": 90, "scale_max": 200,
                                                          "display": "digital", "unit": "pts"})
    r = client.post(f"{URL}/thesis/widgets/{spi['id']}/reset")
    assert r.status_code == 200
    w = widget(r.json(), "schedule_performance")
    assert (w["label"], w["target"], w["scale_min"], w["scale_max"], w["display"], w["unit"]) == (
        None, 100, 0, 150, "gauge", "%")
    assert w["id"] == spi["id"] and w["position"] == spi["position"]
    assert len(r.json()["widgets"]) == len(thesis["widgets"])


def test_reset_one_widget_refusals(client):
    thesis = client.get(URL + "/thesis").json()
    r = client.post(URL + "/thesis/widgets", json={"manual": {"label": "Chapters", "unit": "chapters", "value": 2}})
    mid = r.json()["widgets"][-1]["id"]
    r = client.post(f"{URL}/thesis/widgets/{mid}/reset")
    assert r.status_code == 422 and r.json()["detail"] == "Manual widgets have no defaults"
    assert client.post(f"{URL}/thesis/widgets/9999/reset").status_code == 404
    assert client.post(f"{URL}/nowhere/widgets/1/reset").status_code == 404
    wid = widget(thesis, "start")["id"]
    assert client.post(f"{URL}/thesis/widgets/{wid}/reset", headers={"Origin": "http://evil.example"}).status_code == 403


def test_plan_exists_flag_and_lazy_plan_seeding(client):
    body = client.get(URL).json()  # the first read seeds the plan as before
    assert all(d["plan_exists"] is True for d in body["dashboards"])
    assert client.get("/api/v1/plan").json()["tasks"]


def test_plan_exists_is_false_without_tasks_or_milestones(tmp_path):
    settings = Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c", plan_today=TODAY,
                        plan_seed_path=tmp_path / "missing.json")
    c = TestClient(create_app(settings), base_url="http://127.0.0.1")
    assert c.get(URL).json()["dashboards"][0]["plan_exists"] is False


def test_meetings_readout_reads_project_data(client):
    thesis = client.get(URL + "/thesis").json()
    w = widget(thesis, "supervisor_meetings")  # a fresh database gets it, after tasks_open
    assert [x["key"] for x in thesis["widgets"]][-2:] == ["tasks_open", "supervisor_meetings"]
    assert w["value"]["missing"] == "no_value" and w["unit"] == {"en": "meetings", "de": "Termine"}
    assert w["hint"] == {"en": "planned", "de": "geplant"}
    client.put("/api/v1/project-data", json={"meetings_planned": 8})
    assert widget(client.get(URL + "/thesis").json(), "supervisor_meetings")["value"]["value"] == 8


def test_an_already_seeded_database_keeps_its_dashboards(tmp_path):
    from thesis_agent.api.kpis import DEFAULT_LAYOUT, widget_defaults
    from thesis_agent.store import panel
    from thesis_agent.store.db import connect
    from thesis_agent.store.migrations import apply_migrations
    db = tmp_path / "t.db"
    conn = connect(db)
    apply_migrations(conn)
    old = {"research": DEFAULT_LAYOUT["research"],
           "thesis": [k for k in DEFAULT_LAYOUT["thesis"] if k != "supervisor_meetings"]}
    panel.ensure_dashboards(conn, old, widget_defaults())
    conn.close()
    c = TestClient(create_app(Settings(db_path=db, cache_dir=tmp_path / "c", plan_today=TODAY)),
                   base_url="http://127.0.0.1")
    thesis = c.get(URL + "/thesis").json()
    assert "supervisor_meetings" not in [w["key"] for w in thesis["widgets"]]
    assert "supervisor_meetings" in [x["key"] for x in thesis["catalog"]]  # addable from the catalog
