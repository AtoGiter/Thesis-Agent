"""GET/PUT /api/v1/panel/settings."""
import pytest
from fastapi.testclient import TestClient

from thesis_agent.api import create_app
from thesis_agent.config import Settings

URL = "/api/v1/panel/settings"


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c")), base_url="http://127.0.0.1")


def test_get_put_roundtrip(client):
    body = client.get(URL).json()
    assert body["language"] == "auto" and body["mode"] == "think"
    assert body["locked"] == {"confirm_actions": True}
    assert body["coming_soon"] == ["wake_word", "planner", "mode_plan"]
    r = client.put(URL, json={"language": "de", "read_quotes": True})
    assert r.status_code == 200 and r.json()["language"] == "de" and r.json()["read_quotes"] is True
    assert client.get(URL).json() == r.json()


def test_put_partial_keeps_other_keys(client):
    client.put(URL, json={"language": "en", "show_sources": True})
    out = client.put(URL, json={"mode": "rules"}).json()
    assert out["language"] == "en" and out["show_sources"] is True and out["mode"] == "rules"


@pytest.mark.parametrize("body,word", [({"mode": "plan"}, "not available yet"), ({"confirm_actions": False}, "locked"),
                                       ({"language": "fr"}, "language"), ({"bogus": 1}, "bogus")])
def test_put_plain_422_and_nothing_changes(client, body, word):
    r = client.put(URL, json={**body, "show_sources": True})
    assert r.status_code == 422 and word in r.json()["detail"]
    assert client.get(URL).json()["show_sources"] is False


def test_put_non_object_is_422(client):
    assert client.put(URL, json=[1]).status_code == 422


def test_foreign_origin_refused(client):
    assert client.put(URL, json={"language": "de"}, headers={"Origin": "http://evil.example"}).status_code == 403
    assert client.get(URL).json()["language"] == "auto"


def test_settings_keys_pinned(client):
    assert set(client.get(URL).json()) == {"language", "read_aloud", "read_quotes", "mode", "show_sources",
                                           "model", "locked", "coming_soon"}
