import pytest
from fastapi.testclient import TestClient

from tests.conftest import DE, EN, make_pdf
from thesis_agent.api import create_app
from thesis_agent.config import Settings


@pytest.fixture
def folder(tmp_path):
    make_pdf(tmp_path / "papers" / "b_en.pdf", EN)
    make_pdf(tmp_path / "papers" / "a_de.pdf", DE)
    return tmp_path / "papers"


def _client(tmp_path, **kw):
    return TestClient(
        create_app(Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c", **kw)),
        base_url="http://127.0.0.1",
    )


def test_scan_then_list(tmp_path, folder):
    c = _client(tmp_path)
    r = c.post("/scan", json={"folder": str(folder)})
    assert r.status_code == 200 and r.json()["total"] == 2 and r.json()["new"] == 2
    rows = c.get("/papers").json()
    assert [p["filename"] for p in rows] == ["a_de.pdf", "b_en.pdf"]
    assert rows[0]["language"] == "de" and rows[0]["confidentiality"] == "unreviewed"


def test_scan_uses_configured_folder_when_none_given(tmp_path, folder):
    c = _client(tmp_path, papers_dir=folder)
    assert c.post("/scan", json={"folder": None}).json()["total"] == 2


def test_scan_without_folder_is_400(tmp_path):
    r = _client(tmp_path).post("/scan", json={"folder": None})
    assert r.status_code == 400 and "No papers folder set" in r.json()["detail"]


def test_scan_missing_folder_is_404(tmp_path):
    r = _client(tmp_path).post("/scan", json={"folder": str(tmp_path / "nope")})
    assert r.status_code == 404 and "not found" in r.json()["detail"]


def test_classify_updates_row(tmp_path, folder):
    c = _client(tmp_path)
    c.post("/scan", json={"folder": str(folder)})
    pid = c.get("/papers").json()[0]["id"]
    r = c.post(f"/papers/{pid}/confidentiality", json={"label": "confidential"})
    assert r.status_code == 200 and r.json()["confidentiality"] == "confidential"
    assert c.get("/papers").json()[0]["confidentiality"] == "confidential"


def test_classify_unknown_id_404(tmp_path):
    r = _client(tmp_path).post("/papers/999/confidentiality", json={"label": "unclassified"})
    assert r.status_code == 404


def test_classify_bad_label_422(tmp_path, folder):
    c = _client(tmp_path)
    c.post("/scan", json={"folder": str(folder)})
    pid = c.get("/papers").json()[0]["id"]
    assert c.post(f"/papers/{pid}/confidentiality", json={"label": "public"}).status_code == 422


def test_list_hides_absolute_paths(tmp_path, folder):
    c = _client(tmp_path)
    c.post("/scan", json={"folder": str(folder)})
    assert str(tmp_path) not in c.get("/papers").text


def test_index_page_served(tmp_path):
    r = _client(tmp_path).get("/")
    assert r.status_code == 200 and "/static/js/main.js" in r.text


def test_foreign_host_header_rejected(tmp_path):
    r = _client(tmp_path).get("/papers", headers={"Host": "evil.example:8000"})
    assert r.status_code == 400


def test_localhost_host_header_allowed(tmp_path):
    assert _client(tmp_path).get("/papers", headers={"Host": "localhost:8000"}).status_code == 200


def test_foreign_origin_post_rejected(tmp_path, folder):
    r = _client(tmp_path).post("/scan", json={"folder": str(folder)}, headers={"Origin": "http://evil.example"})
    assert r.status_code == 403


def test_same_origin_post_allowed(tmp_path, folder):
    r = _client(tmp_path).post(
        "/scan", json={"folder": str(folder)}, headers={"Origin": "http://127.0.0.1:8000"}
    )
    assert r.status_code == 200


def test_bulk_classify(tmp_path, folder):
    c = _client(tmp_path)
    c.post("/scan", json={"folder": str(folder)})
    ids = [p["id"] for p in c.get("/papers").json()]
    r = c.post("/papers/confidentiality", json={"ids": ids, "label": "unclassified"})
    assert r.status_code == 200 and r.json() == {"updated": 2}
    assert {p["confidentiality"] for p in c.get("/papers").json()} == {"unclassified"}


def test_bulk_unknown_id_404_and_nothing_changes(tmp_path, folder):
    c = _client(tmp_path)
    c.post("/scan", json={"folder": str(folder)})
    ids = [p["id"] for p in c.get("/papers").json()]
    r = c.post("/papers/confidentiality", json={"ids": [*ids, 999], "label": "unclassified"})
    assert r.status_code == 404
    assert {p["confidentiality"] for p in c.get("/papers").json()} == {"unreviewed"}


def test_bulk_empty_ids_and_bad_label_422(tmp_path):
    c = _client(tmp_path)
    assert c.post("/papers/confidentiality", json={"ids": [], "label": "confidential"}).status_code == 422
    assert c.post("/papers/confidentiality", json={"ids": [1], "label": "public"}).status_code == 422


def test_classify_returns_paper_as_stored_and_the_page_refetches_the_list(tmp_path, folder):
    """classify answers with extracted as stored and out_of_date false (it does not look at runs);
    the page therefore re-fetches the list after classifying, which carries the real flags."""
    c = _client(tmp_path)
    c.post("/scan", json={"folder": str(folder)})
    pid = c.get("/papers").json()[0]["id"]
    one = c.post(f"/papers/{pid}/confidentiality", json={"label": "confidential"}).json()
    assert one["out_of_date"] is False and one["extracted"] is False
    listed = c.get("/papers").json()[0]
    assert listed["confidentiality"] == "confidential" and listed["out_of_date"] is False
