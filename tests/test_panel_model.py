"""The panel `model` setting: the default model for every ask, voice and confirm turn.

Effective model = the model sent with the request, else the stored panel `model`, else settings.llm_model.
Fakes only (scripted provider, fake microphone/Whisper/speaker); the job runner is never started."""
import pytest
from fastapi.testclient import TestClient

from tests.test_api_thinking import ASK, fake, make, poll  # noqa: F401  (fake is a fixture)
from tests.test_api_thinking_voice import ask_by_voice, voice
from tests.test_assistant_actions import _app, _ask, _jobs
from thesis_agent.store.db import connect
from thesis_agent.store.panel import PANEL_DEFAULTS, PanelSettingsError, get_settings, set_settings

URL = "/api/v1/panel/settings"
CHOOSE = "Choose a model first in the Model box on the Papers page, then ask again."


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.db")
    yield c
    c.close()


def test_model_defaults_to_none_and_round_trips(conn):
    assert PANEL_DEFAULTS["model"] is None and get_settings(conn)["model"] is None
    assert set_settings(conn, {"model": "qwen3:8b"})["model"] == "qwen3:8b"
    assert get_settings(conn)["model"] == "qwen3:8b"
    assert set_settings(conn, {"model": None})["model"] is None
    set_settings(conn, {"model": "  llama3:8b  "})
    assert get_settings(conn)["model"] == "llama3:8b"  # surrounding spaces are dropped
    assert set_settings(conn, {"model": "   "})["model"] is None  # an emptied box means "none chosen"


@pytest.mark.parametrize("value", ["x" * 101, 5, True, ["m"], {"m": 1}, "bad\nname", "has space"])
def test_invalid_model_is_refused_plainly_and_nothing_changes(conn, value):
    set_settings(conn, {"model": "kept:1b"})
    with pytest.raises(PanelSettingsError, match="model"):
        set_settings(conn, {"model": value, "language": "de"})
    assert get_settings(conn)["model"] == "kept:1b" and get_settings(conn)["language"] == "auto"


def test_model_over_the_api(tmp_path):
    from thesis_agent.api import create_app
    from thesis_agent.config import Settings
    client = TestClient(create_app(Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c")), base_url="http://127.0.0.1")
    assert client.get(URL).json()["model"] is None
    assert client.put(URL, json={"model": "qwen3:8b"}).json()["model"] == "qwen3:8b"
    assert client.get(URL).json()["model"] == "qwen3:8b"
    r = client.put(URL, json={"model": "x" * 101})
    assert r.status_code == 422 and "model" in r.json()["detail"]
    assert client.get(URL).json()["model"] == "qwen3:8b"


# ---- precedence: request > stored panel model > settings.llm_model ----------------------------------

def _offer_and_yes(client, model):
    body = _ask(client, "extract paper 3", model=model)
    assert body["pending_action"], body["text"]
    _ask(client, "yes", body["conversation_id"])
    return _jobs(client)[0]["params"]["model"]


def test_stored_panel_model_is_used_when_the_request_sends_none(tmp_path):
    _, client = _app(tmp_path)
    client.put(URL, json={"model": "panel:1b"})
    assert _offer_and_yes(client, None) == "panel:1b"


def test_request_model_beats_the_stored_one_and_stored_beats_the_config(tmp_path):
    _, client = _app(tmp_path / "a", llm_model="config:1b")
    client.put(URL, json={"model": "panel:1b"})
    assert _offer_and_yes(client, "page:1b") == "page:1b"
    assert _offer_and_yes(client, None) == "panel:1b"
    client.put(URL, json={"model": None})
    assert _offer_and_yes(client, None) == "config:1b"


def test_without_any_model_the_owner_is_still_asked_to_choose(tmp_path):
    _, client = _app(tmp_path)
    body = _ask(client, "extract paper 3", model=None)
    assert body["pending_action"] is None and body["text"] == CHOOSE


def test_a_voice_turn_without_a_model_now_uses_the_stored_one(tmp_path):
    app, client = _app(tmp_path)
    voice(app, "extract paper 3")
    body = ask_by_voice(client)
    assert body["answer"]["text"] == CHOOSE  # nothing stored, nothing configured: asked to choose
    client.put(URL, json={"model": "panel:1b"})
    voice(app, "extract paper 3")
    body = ask_by_voice(client)
    assert body["answer"]["pending_action"], body["answer"]["text"]
    r = client.post("/api/v1/ask/confirm", json={"conversation_id": body["conversation_id"], "confirm": True})
    assert r.status_code == 200, r.text
    assert _jobs(client)[0]["params"]["model"] == "panel:1b"


def test_thinking_uses_the_stored_model_when_no_thinking_model_and_none_sent(tmp_path, fake):
    _, app, client = make(tmp_path, thinking_model=None, llm_model=None)
    client.put(URL, json={"model": "panel:14b"})
    body = client.post("/api/v1/ask", json={"text": ASK}).json()
    assert body["thinking"], body["text"]
    assert poll(client, body["thinking"]["id"])["state"] == "done"
    sent = client.post("/api/v1/ask", json={"text": ASK, "model": "page:14b"}).json()
    assert poll(client, sent["thinking"]["id"])["state"] == "done"
    assert fake["models"] == ["panel:14b", "page:14b"]
