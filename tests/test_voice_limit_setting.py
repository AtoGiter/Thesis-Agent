"""THESIS_VOICE_MAX_SPOKEN_CHARS: one setting, validated, passed to the dialogue's voice session and assistant."""
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from thesis_agent.api import create_app
from thesis_agent.assistant.types import Answer
from thesis_agent.config import Settings

SENT = "This sentence is exactly fifty characters long, ok. "


def test_default_and_environment(monkeypatch):
    monkeypatch.delenv("THESIS_VOICE_MAX_SPOKEN_CHARS", raising=False)
    assert Settings().voice_max_spoken_chars == 0  # no limit
    monkeypatch.setenv("THESIS_VOICE_MAX_SPOKEN_CHARS", "900")
    assert Settings().voice_max_spoken_chars == 900


@pytest.mark.parametrize("bad", [1, 119, 5001, -5])
def test_invalid_values_are_rejected(bad):
    with pytest.raises(ValidationError, match="voice_max_spoken_chars"):
        Settings(voice_max_spoken_chars=bad)


@pytest.mark.parametrize("ok", [0, 120, 700, 5000])
def test_range_edges_are_accepted(ok):
    assert Settings(voice_max_spoken_chars=ok).voice_max_spoken_chars == ok


def _spoken(tmp_path, limit):
    settings = Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c", voice_max_spoken_chars=limit)
    app = create_app(settings)
    app.state.answer_fn = lambda conn, text, fields, language, last, clarification=None, **_: Answer(
        text="x", spoken=(SENT * 11).strip(), language="en")
    client = TestClient(app, base_url="http://127.0.0.1")
    return client.post("/api/v1/ask", json={"text": "hello"}).json()["spoken"]


def test_the_setting_reaches_the_voice_session(tmp_path):
    assert _spoken(tmp_path, 0) == (SENT * 11).strip()  # no limit: whole
    assert _spoken(tmp_path, 700) == (SENT * 11).strip()  # a cap that fits changes nothing
    short = _spoken(tmp_path, 150)
    assert len(short) <= 150 and short.endswith("More on screen.")


def test_the_setting_reaches_the_assistant(tmp_path):
    settings = Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c", voice_max_spoken_chars=321)
    app = create_app(settings)
    assert app.state.answer_fn.keywords == {"spoken_max": 321}
