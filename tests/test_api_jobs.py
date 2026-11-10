import json
import time

import pytest
from fastapi.testclient import TestClient

from tests.conftest import make_lang_pdf, make_scanned_pdf
from tests.fakes import FakeProvider
from thesis_agent.api import create_app
from thesis_agent.config import Settings
from thesis_agent.stages.ingest import scan_folder
from thesis_agent.store.db import connect

REPLY = json.dumps({"fields": {}, "limitations": [], "sector": None})
PAGE = "Method. We solve a linear program with the HiGHS solver over a rolling horizon of twenty-four hours."


@pytest.fixture
def client(tmp_path):
    settings = Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c")
    make_lang_pdf(tmp_path / "p" / "a.pdf", [PAGE])
    make_lang_pdf(tmp_path / "p" / "b.pdf", [PAGE + " two"])
    make_scanned_pdf(tmp_path / "p" / "c.pdf")
    conn = connect(settings.db_path)
    scan_folder(tmp_path / "p", conn)
    conn.close()
    app = create_app(settings, provider_factory=lambda model: FakeProvider([REPLY]))
    with TestClient(app, base_url="http://127.0.0.1") as c:
        yield c


def _wait(client, job_id):
    end = time.monotonic() + 10
    while time.monotonic() < end:
        job = client.get(f"/api/v1/jobs/{job_id}").json()
        if job["status"] not in ("queued", "running"):
            return job
        time.sleep(0.02)
    pytest.fail(f"job {job_id} did not finish within 10s")


def test_post_job_returns_201_and_id(client):
    r = client.post("/api/v1/jobs", json={"type": "extract", "paper_ids": [1], "model": "m"})
    assert r.status_code == 201 and set(r.json()) == {"id"}
    assert _wait(client, r.json()["id"])["status"] == "done"


def test_null_paper_ids_means_every_readable_non_scanned_paper(client):
    r = client.post("/api/v1/jobs", json={"type": "extract", "model": "m"})
    job = _wait(client, r.json()["id"])
    assert job["params"]["paper_ids"] == [1, 2] and job["status"] == "done"


def test_post_job_validation_errors(client):
    post = lambda **b: client.post("/api/v1/jobs", json=b)
    assert post(type="nope", model="m").status_code == 400
    assert post(type="extract", paper_ids=[], model="m").status_code == 400
    r = post(type="extract", paper_ids=[1, 77], model="m")
    assert r.status_code == 404 and "77" in r.json()["detail"]
    r = post(type="extract", paper_ids=[1])
    assert r.status_code == 400 and r.json()["detail"] == "Choose a model: run `ollama list` to see the ones you have."


def test_get_job_404(client):
    assert client.get("/api/v1/jobs/99").status_code == 404
    assert client.post("/api/v1/jobs/99/cancel").status_code == 404


def test_list_jobs_newest_first(client):
    a = client.post("/api/v1/jobs", json={"type": "extract", "paper_ids": [1], "model": "m"}).json()["id"]
    b = client.post("/api/v1/jobs", json={"type": "extract", "paper_ids": [2], "model": "m"}).json()["id"]
    assert [j["id"] for j in client.get("/api/v1/jobs").json()] == [b, a]
    assert len(client.get("/api/v1/jobs?limit=1").json()) == 1
    _wait(client, b)


def test_cancel_finished_job_409(client):
    jid = client.post("/api/v1/jobs", json={"type": "extract", "paper_ids": [1], "model": "m"}).json()["id"]
    _wait(client, jid)
    r = client.post(f"/api/v1/jobs/{jid}/cancel")
    assert r.status_code == 409 and r.json()["detail"] == "This job already finished."


def test_foreign_origin_refused_on_post_jobs(client):
    r = client.post("/api/v1/jobs", json={"type": "extract", "paper_ids": [1], "model": "m"},
                    headers={"Origin": "http://evil.example"})
    assert r.status_code == 403
    assert client.get("/api/v1/jobs").json() == []


def test_job_json_keys_pinned(client):
    jid = client.post("/api/v1/jobs", json={"type": "extract", "paper_ids": [1], "model": "m"}).json()["id"]
    job = _wait(client, jid)
    assert set(job) == {"id", "type", "status", "progress", "error", "created_at", "finished_at", "params"}
    assert job["params"] == {"paper_ids": [1], "model": "m", "force": False}
    assert isinstance(job["progress"], dict)


def test_creating_many_apps_does_not_accumulate_job_routes(tmp_path):
    settings = Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c")
    for _ in range(3):
        app = create_app(settings)
        flat = []
        for r in app.routes:
            flat.extend(r.original_router.routes if hasattr(r, "original_router") else [r])
        routes = [(m, r.path) for r in flat if r.path.startswith("/api/v1/jobs") for m in r.methods]
        assert sorted(routes) == sorted([
            ("POST", "/api/v1/jobs"), ("GET", "/api/v1/jobs"),
            ("GET", "/api/v1/jobs/{job_id}"), ("POST", "/api/v1/jobs/{job_id}/cancel")])
