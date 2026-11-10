"""POST /api/v1/exports/docx."""
import io
from datetime import date

import pytest
from docx import Document

from tests.conftest import make_lang_pdf
from tests.test_api_contract import _setup
from thesis_agent.store.db import connect

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
URL = "/api/v1/exports/docx"


@pytest.fixture
def env(tmp_path):
    settings, client = _setup(tmp_path)
    make_lang_pdf(tmp_path / "p" / "b.pdf", ["A second paper that has not been read by the model yet, text two."])
    assert client.post("/api/v1/scan", json={"folder": str(tmp_path / "p")}).json()["new"] == 1
    return settings, client, tmp_path


def _doc(r):
    return Document(io.BytesIO(r.content))


def test_post_returns_docx_with_headers(env):
    _, c, _ = env
    r = c.post(URL, json={"paper_ids": [1]})
    assert r.status_code == 200
    assert r.headers["content-type"] == DOCX
    assert r.headers["content-disposition"] == f'attachment; filename="thesis-results-{date.today().isoformat()}.docx"'
    assert r.headers["x-skipped-papers"] == "" and r.headers["x-exported-papers"] == "1"


def test_x_skipped_papers_header(env):
    _, c, _ = env
    r = c.post(URL, json={"paper_ids": [1, 2]})
    assert r.status_code == 200 and r.headers["x-skipped-papers"] == "2" and r.headers["x-exported-papers"] == "1"
    twice = c.post(URL, json={"paper_ids": [1, 1, 2]})  # a repeated id counts once
    assert twice.headers["x-exported-papers"] == "1" and twice.headers["x-skipped-papers"] == "2"
    everything = c.post(URL, json={"paper_ids": None})
    assert everything.headers["x-exported-papers"] == "1"
    assert "a.pdf" in [p.text for p in _doc(r).paragraphs] and "b.pdf" not in [p.text for p in _doc(r).paragraphs]


def test_empty_selection_422_and_none_eligible_400_plain(env):
    _, c, _ = env
    r = c.post(URL, json={"paper_ids": []})
    assert r.status_code == 422 and isinstance(r.json()["detail"], str)
    r = c.post(URL, json={"paper_ids": [2]})
    assert r.status_code == 400 and r.json()["detail"] == "No papers with results to export."
    r = c.post(URL, json={"field_names": []})
    assert r.status_code == 422 and isinstance(r.json()["detail"], str)


def test_unknown_paper_404_and_unknown_field_422(env):
    _, c, _ = env
    r = c.post(URL, json={"paper_ids": [1, 99]})
    assert r.status_code == 404 and r.json()["detail"] == "Paper 99 not found"
    r = c.post(URL, json={"paper_ids": [1], "field_names": ["solver", "nope"]})
    assert r.status_code == 422 and "nope" in r.json()["detail"]


def test_null_paper_ids_exports_every_paper_with_results(env):
    _, c, _ = env
    r = c.post(URL, json={"paper_ids": None})
    assert r.status_code == 200 and r.headers["x-skipped-papers"] == ""
    assert [p.text for p in _doc(r).paragraphs if p.style.name == "Heading 2"] == ["a.pdf"]
    assert c.post(URL, json={}).status_code == 200


def test_field_names_and_include_evidence_are_applied(env):
    _, c, _ = env
    r = c.post(URL, json={"field_names": ["solver"], "include_evidence": False})
    paras = [p.text for p in _doc(r).paragraphs]
    assert "Solver" in paras and not any("p. 1" in t for t in paras)
    assert len([t for t in paras if t in {f.label for f in c.app.state.fields}]) == 1


def test_limits_422(env):
    _, c, _ = env
    r = c.post(URL, json={"paper_ids": list(range(1, 502))})
    assert r.status_code == 422 and isinstance(r.json()["detail"], str)
    r = c.post(URL, json={"paper_ids": [1], "field_names": [f"f{i}" for i in range(61)]})
    assert r.status_code == 422 and isinstance(r.json()["detail"], str)


def test_foreign_origin_refused(env):
    _, c, _ = env
    assert c.post(URL, json={"paper_ids": [1]}, headers={"Origin": "http://evil.example"}).status_code == 403


def _snapshot(settings):
    conn = connect(settings.db_path)
    try:
        return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                for t in ("papers", "runs", "claims", "evidence", "reviews", "jobs")}
    finally:
        conn.close()


def _files(root):
    return sorted((str(p), p.stat().st_size) for p in root.rglob("*") if p.is_file() and p.suffix != ".db"
                  and not p.name.endswith(("-wal", "-shm", "-journal")))


def test_export_writes_nothing_to_disk_and_changes_no_rows(env, monkeypatch):
    settings, c, tmp = env
    rows, files = _snapshot(settings), _files(tmp)
    monkeypatch.chdir(tmp)
    assert c.post(URL, json={"paper_ids": [1]}).status_code == 200
    assert _snapshot(settings) == rows and _files(tmp) == files


def test_downloaded_bytes_open_with_python_docx(env):
    _, c, _ = env
    r = c.post(URL, json={"paper_ids": [1]})
    assert r.content[:2] == b"PK"
    doc = _doc(r)
    assert doc.paragraphs[0].text == "Thesis results"
    assert any("HiGHS0" in p.text for p in doc.paragraphs)


def test_old_path_does_not_exist(env):
    _, c, _ = env
    assert c.post("/exports/docx", json={"paper_ids": [1]}).status_code in (404, 405)
