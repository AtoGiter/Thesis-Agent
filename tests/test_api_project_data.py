"""/api/v1/project-data (spec section 12): read, partial write, custom fields, delete, Origin refusal."""
import pytest
from fastapi.testclient import TestClient

from thesis_agent.api import create_app
from thesis_agent.config import Settings

URL = "/api/v1/project-data"
FIELD_KEYS = {"key", "label", "type", "value", "builtin", "position"}


@pytest.fixture
def client(tmp_path):
    settings = Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c")
    return TestClient(create_app(settings), base_url="http://127.0.0.1")


def by_key(body) -> dict:
    return {f["key"]: f for f in body["fields"]}


def test_get_put_post_delete_roundtrip(client):
    body = client.get(URL).json()
    assert [f["key"] for f in body["fields"]][:3] == ["title", "start", "end"] and len(body["fields"]) == 9
    assert all(f["value"] is None for f in body["fields"])
    put = client.put(URL, json={"start": "05.10.2026", "end": "26.02.2027", "target_papers": 40, "title": "T"})
    assert put.status_code == 200
    f = by_key(put.json())
    assert (f["start"]["value"], f["end"]["value"], f["target_papers"]["value"]) == ("2026-10-05", "2027-02-26", 40)
    assert client.get(URL).json() == put.json()
    post = client.post(URL + "/fields", json={"label": "Defence date", "type": "date"})
    assert post.status_code == 200
    assert by_key(post.json())["custom_defence_date"]["builtin"] is False
    assert client.put(URL, json={"custom_defence_date": "01.03.2027"}).status_code == 200
    gone = client.delete(URL + "/fields/custom_defence_date")
    assert gone.status_code == 200 and "custom_defence_date" not in by_key(gone.json())


def test_errors_are_plain_and_change_nothing(client):
    before = client.get(URL).json()
    r = client.put(URL, json={"title": "x", "end": "01.01.2020", "start": "01.01.2021"})
    assert r.status_code == 422 and "after the start" in r.json()["detail"]
    assert client.put(URL, json={"word_target": -1}).status_code == 422
    assert client.put(URL, json={"nope": 1}).status_code == 422
    for body in ([1], "x", None):
        r = client.put(URL, json=body)
        assert r.status_code == 422 and r.json()["detail"] == "The request must be a JSON object."
    assert client.post(URL + "/fields", json={"label": "", "type": "text"}).status_code == 422
    assert client.post(URL + "/fields", json={"label": "A", "type": "text", "extra": 1}).status_code == 422
    assert client.post(URL + "/fields", json={"label": "Supervisor", "type": "text"}).status_code == 422
    assert client.delete(URL + "/fields/title").status_code == 422
    assert client.delete(URL + "/fields/custom_nope").status_code == 404
    assert client.get(URL).json() == before


def test_foreign_origin_refused(client):
    evil = {"Origin": "http://evil.example"}
    assert client.put(URL, json={"title": "x"}, headers=evil).status_code == 403
    assert client.post(URL + "/fields", json={"label": "A", "type": "text"}, headers=evil).status_code == 403
    assert client.delete(URL + "/fields/custom_a", headers=evil).status_code == 403
    assert by_key(client.get(URL).json())["title"]["value"] is None
    assert client.put(URL, json={"title": "x"}, headers={"Origin": "http://127.0.0.1:8000"}).status_code == 200


def test_keys_pinned(client):
    from thesis_agent.api.schemas import ProjectDataOut, ProjectFieldOut
    assert set(ProjectDataOut.model_fields) == {"fields"}
    assert set(ProjectFieldOut.model_fields) == FIELD_KEYS
    body = client.get(URL).json()
    assert set(body) == {"fields"} and all(set(f) == FIELD_KEYS for f in body["fields"])
    assert "/api/v1/project-data/fields/{key}" in client.get("/openapi.json").json()["paths"]
