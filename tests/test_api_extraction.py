import json

from fastapi.testclient import TestClient

from tests.conftest import make_lang_pdf
from tests.fakes import FakeProvider
from thesis_agent.api import create_app
from thesis_agent.config import Settings
from thesis_agent.store.db import connect
from thesis_agent.fields import load_fields
from thesis_agent.stages.extract import extract_paper
from thesis_agent.stages.ingest import scan_folder

PAGE = "Method. We solve a linear program with the HiGHS solver over a rolling horizon of twenty-four hours."


def _client_with_extraction(tmp_path):
    settings = Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c")
    make_lang_pdf(tmp_path / "p" / "a.pdf", [PAGE])
    conn = connect(settings.db_path)
    scan_folder(tmp_path / "p", conn)
    reply = json.dumps({"fields": {"solver": {"value": "HiGHS", "evidence": [
        {"quote": "solve a linear program with the HiGHS solver", "page": 1}]}}, "limitations": [], "sector": None})
    extract_paper(conn, 1, FakeProvider([reply]), settings,
                  fields=load_fields(settings.fields_path), template=settings.template_path.read_text())
    conn.close()
    return TestClient(create_app(settings), base_url="http://127.0.0.1")


def test_extraction_endpoint_lists_every_field_with_question_and_evidence(tmp_path):
    c = _client_with_extraction(tmp_path)
    r = c.get("/papers/1/extraction")
    assert r.status_code == 200
    body = r.json()
    assert [f["name"] for f in body["fields"]] == [f.name for f in load_fields(Settings().fields_path)]
    solver = next(f for f in body["fields"] if f["name"] == "solver")
    assert solver["question"] == next(f.question for f in load_fields(Settings().fields_path) if f.name == "solver") and solver["value"] == "HiGHS"
    assert solver["evidence"] == [{"quote": "solve a linear program with the HiGHS solver", "page": 1}]
    assert next(f for f in body["fields"] if f["name"] == "economics")["evidence"] == []
    assert body["meta"]["prompt_version"] and body["meta"]["model"] == "fake-model"


def test_extraction_endpoint_404_when_not_extracted_or_unknown(tmp_path):
    c = _client_with_extraction(tmp_path)
    assert c.get("/papers/99/extraction").status_code == 404
    make_lang_pdf(tmp_path / "p" / "b.pdf", [PAGE + " extra"])
    c.post("/scan", json={"folder": str(tmp_path / "p")})
    assert c.get("/papers/2/extraction").status_code == 404


def test_paper_list_flags_extracted_papers(tmp_path):
    c = _client_with_extraction(tmp_path)
    assert c.get("/papers").json()[0]["extracted"] is True


def test_api_response_keeps_old_keys_and_adds_run_id_prompt_hash_out_of_date(tmp_path):
    c = _client_with_extraction(tmp_path)
    body = c.get("/papers/1/extraction").json()
    assert {"paper", "meta", "fields", "sector", "limitations", "stats"} <= set(body)
    assert set(body["meta"]) == {"status", "model", "prompt_version", "created_at", "error"}
    assert body["meta"]["status"] == "done" and body["meta"]["created_at"]
    assert isinstance(body["run_id"], int) and body["out_of_date"] is False
    assert body["prompt_hash"] == body["meta"]["prompt_version"]


def test_extraction_endpoint_marks_out_of_date_after_prompt_change(tmp_path):
    c = _client_with_extraction(tmp_path)
    c.app.state.template = c.app.state.template + "\nA new rule."
    body = c.get("/papers/1/extraction").json()
    assert body["out_of_date"] is True


def test_papers_list_extracted_flag_follows_done_runs(tmp_path):
    c = _client_with_extraction(tmp_path)
    conn = connect(tmp_path / "t.db")
    conn.execute("UPDATE runs SET status = 'failed'")
    conn.commit()
    conn.close()
    assert c.get("/papers").json()[0]["extracted"] is False
    assert c.get("/papers/1/extraction").status_code == 404
