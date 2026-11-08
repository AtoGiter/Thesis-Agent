"""/api/v1/voice/*: status, start, stop, interrupt. No microphone, no model: the service is a fake or uses fakes."""
import subprocess
import sys
import threading

import pytest
from fastapi.testclient import TestClient

from tests.test_api_ask import _fake, _pending_answer, _setup
from thesis_agent.api import create_app
from thesis_agent.assistant.types import Answer, PendingAction
from thesis_agent.config import Settings
from thesis_agent.voice.engines import FakeSpeechToText, FakeTextToSpeech, Transcript
from thesis_agent.voice.service import (
    VoiceBusyError, VoiceCancelled, VoiceDeviceError, VoiceNotListening, VoiceResult, VoiceService, VoiceStatus, VoiceUnavailable,
)
from thesis_agent.voice.whisper_stt import DEFAULT_MODEL_PATH

ANSWER = {"conversation_id": "c1", "language": "en", "text": "a.pdf uses HiGHS.", "spoken": "HiGHS.", "sources": [],
          "question": None, "options": [], "pending_action": None}


class FakeVoice:
    def __init__(self, reason=None):
        self.reason, self.state, self.cid = reason, "idle", None

    def status(self):
        return VoiceStatus(available=self.reason is None, reason=self.reason, state=self.state, model_loaded=False,
                           voices={"en": "Stephanie (Enhanced)", "de": "Markus (Enhanced)"}, last_error=None)

    def start(self, conversation_id):
        if self.reason:
            raise VoiceUnavailable(self.reason)
        if self.state != "idle":
            raise VoiceBusyError("Already listening.")
        self.state, self.cid = "listening", conversation_id or "c1"
        return self.cid

    def stop(self):
        if self.state != "listening":
            raise VoiceNotListening("Not listening.")
        self.state = "idle"
        return VoiceResult(self.cid, "what solver?", "en", dict(ANSWER, conversation_id=self.cid))

    def interrupt(self):
        self.state = "idle"


def _client(tmp_path, voice):
    settings = Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c")
    return TestClient(create_app(settings, voice_service=voice), base_url="http://127.0.0.1")


def test_status_keys_pinned(tmp_path):
    body = _client(tmp_path, FakeVoice()).get("/api/v1/voice/status").json()
    assert set(body) == {"available", "reason", "state", "model_loaded", "voices", "last_error"}
    assert set(body["voices"]) == {"en", "de"}
    assert body["available"] is True and body["state"] == "idle"


def test_start_stop_roundtrip_with_fake_service(tmp_path):
    client = _client(tmp_path, FakeVoice())
    r = client.post("/api/v1/voice/start", json={})
    assert r.status_code == 202 and r.json() == {"conversation_id": "c1", "state": "listening"}
    r = client.post("/api/v1/voice/stop")
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"conversation_id", "heard", "language", "answer"}
    assert set(body["answer"]) == {"conversation_id", "language", "text", "spoken", "sources", "question", "options",
                                   "pending_action", "thinking"}
    assert body["heard"] == "what solver?" and body["answer"]["text"] == "a.pdf uses HiGHS."
    assert client.post("/api/v1/voice/start").status_code == 202  # the body is optional
    assert client.post("/api/v1/voice/interrupt").status_code == 204


def test_start_when_unavailable_is_503_with_reason(tmp_path):
    reason = "The speech model file was not found. Download it once by running: python scripts/download_whisper_model.py"
    client = _client(tmp_path, FakeVoice(reason))
    r = client.post("/api/v1/voice/start", json={})
    assert r.status_code == 503 and r.json()["detail"] == reason
    st = client.get("/api/v1/voice/status").json()
    assert st["available"] is False and st["reason"] == reason


def test_double_start_is_409(tmp_path):
    client = _client(tmp_path, FakeVoice())
    assert client.post("/api/v1/voice/start", json={}).status_code == 202
    r = client.post("/api/v1/voice/start", json={})
    assert r.status_code == 409 and r.json()["detail"] == "Already listening."


def test_stop_when_idle_is_409(tmp_path):
    r = _client(tmp_path, FakeVoice()).post("/api/v1/voice/stop")
    assert r.status_code == 409 and r.json()["detail"] == "Not listening."


def test_microphone_error_is_plain_503(tmp_path):
    class Denied(FakeVoice):
        def start(self, conversation_id):
            raise VoiceDeviceError("The microphone could not be used. Check System Settings > Privacy & Security > "
                                   "Microphone and allow the Terminal app.")
    r = _client(tmp_path, Denied()).post("/api/v1/voice/start", json={})
    assert r.status_code == 503 and "System Settings" in r.json()["detail"]


def test_foreign_origin_refused_on_voice_posts(tmp_path):
    voice = FakeVoice()
    client = _client(tmp_path, voice)
    for path in ("/api/v1/voice/start", "/api/v1/voice/stop", "/api/v1/voice/interrupt"):
        r = client.post(path, json={}, headers={"Origin": "http://evil.example"})
        assert r.status_code == 403
    assert voice.state == "idle"


def test_real_service_is_lazy_and_reports_a_missing_model(tmp_path):
    settings = Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c", whisper_model_path=tmp_path / "none.bin")
    app = create_app(settings)
    assert app.state.voice_service is None  # nothing built at app start
    client = TestClient(app, base_url="http://127.0.0.1")
    body = client.get("/api/v1/voice/status").json()
    assert body["available"] is False and "scripts/download_whisper_model.py" in body["reason"]
    assert body["voices"]["en"] and body["voices"]["de"]
    r = client.post("/api/v1/voice/start", json={})
    assert r.status_code == 503 and "download_whisper_model.py" in r.json()["detail"]
    # typing still works without voice
    assert client.post("/api/v1/ask", json={"text": "help"}).status_code == 200


def test_voice_can_be_turned_off(tmp_path):
    settings = Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c", voice_enabled=False)
    body = TestClient(create_app(settings), base_url="http://127.0.0.1").get("/api/v1/voice/status").json()
    assert body["available"] is False and "turned off" in body["reason"]


def test_settings_default_model_path_matches_the_voice_layer():
    assert Settings().whisper_model_path == DEFAULT_MODEL_PATH and Settings().voice_enabled is True


def test_creating_the_app_and_asking_status_loads_no_audio_libraries(tmp_path):
    code = ("import sys; from fastapi.testclient import TestClient; from thesis_agent.api import create_app; "
            "from thesis_agent.config import Settings; "
            f"c = TestClient(create_app(Settings(db_path={str(tmp_path / 't.db')!r})), base_url='http://127.0.0.1'); "
            "assert c.get('/api/v1/voice/status').status_code == 200; "
            "print([m for m in ('pywhispercpp', 'sounddevice') if m in sys.modules])")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.strip()
    assert out.splitlines()[-1] == "[]"


# --- the real VoiceService over the API's own dialogue engine (fakes for microphone, model, voice, speaker) ---

class Recorder:
    def __call__(self, wait_for_stop):
        wait_for_stop()
        return b"\x00\x10" * 10


def _real(app, transcripts, lang="en"):
    stt = FakeSpeechToText([t if isinstance(t, Transcript) else Transcript(t, lang) for t in transcripts])
    tts = FakeTextToSpeech()
    played = threading.Event()
    svc = VoiceService(stt_factory=lambda: stt, tts=tts, recorder=Recorder(),
                       player=lambda audio, stop: played.set(), dialogues=app.state.voice_dialogues,
                       availability=lambda: None, voices={"en": "Stephanie (Enhanced)", "de": "Markus (Enhanced)"})
    app.state.voice_service = svc
    return svc, tts


def _wait_idle(svc):
    import time
    end = time.monotonic() + 2
    while svc.status().state != "idle" and time.monotonic() < end:
        time.sleep(0.005)


@pytest.fixture
def env(tmp_path):
    return _setup(tmp_path)


def test_spoken_and_typed_questions_share_one_conversation(env):
    _, app, client = env
    calls = []
    app.state.answer_fn = _fake(calls, [
        Answer(text="a.pdf uses HiGHS.", spoken="HiGHS.", language="en", paper_ids=(1,)),
        Answer(text="It is a linear program.", spoken="LP.", language="en", paper_ids=(1,)),
    ])
    svc, tts = _real(app, ["what solver does paper 1 use?"])
    cid = client.post("/api/v1/ask", json={"text": "hello there"}).json()["conversation_id"]
    assert client.post("/api/v1/voice/start", json={"conversation_id": cid}).json()["conversation_id"] == cid
    body = client.post("/api/v1/voice/stop").json()
    assert body["conversation_id"] == cid and body["answer"]["conversation_id"] == cid
    assert body["heard"] == "what solver does paper 1 use?" and body["answer"]["text"] == "It is a linear program."
    assert calls[1]["last"] == [1]  # the spoken question saw the typed turn's paper
    _wait_idle(svc)
    assert tts.calls == [("LP.", "en")]


def test_spoken_yes_over_the_api_executes_once(env):
    _, app, client = env
    executed = []
    app.state.execute_action = lambda action: executed.append(action.payload) or "Done."
    app.state.answer_fn = _fake([], [_pending_answer(), Answer(text="Hm.", spoken="Hm.", language="en")])
    svc, _ = _real(app, ["cancel the job", "yes", "yes"])
    cid = client.post("/api/v1/voice/start", json={}).json()["conversation_id"]
    first = client.post("/api/v1/voice/stop").json()
    assert first["answer"]["pending_action"] == {"description": "cancel the job"} and executed == []
    heard = []
    for _ in range(2):
        _wait_idle(svc)
        assert client.post("/api/v1/voice/start", json={"conversation_id": cid}).status_code == 202
        r = client.post("/api/v1/voice/stop")
        assert r.status_code == 200
        heard.append((r.json()["heard"], r.json()["answer"]["text"]))
    assert heard == [("yes", "Done."), ("yes", "Hm.")]  # the second spoken yes ran, and was only a question
    assert executed == [{"kind": "cancel"}]


def test_typed_yes_while_listening_then_spoken_yes_does_not_execute_twice(env):
    _, app, client = env
    executed = []
    app.state.execute_action = lambda action: executed.append(1) or "Done."
    app.state.answer_fn = _fake([], [_pending_answer(), Answer(text="Hm.", spoken="Hm.", language="en")])
    svc, _ = _real(app, ["yes"])
    cid = client.post("/api/v1/ask", json={"text": "cancel the job"}).json()["conversation_id"]
    client.post("/api/v1/voice/start", json={"conversation_id": cid})
    typed = client.post("/api/v1/ask/confirm", json={"conversation_id": cid, "confirm": True}).json()
    assert typed["text"] == "Done."  # typing is answered while the microphone is open
    spoken = client.post("/api/v1/voice/stop").json()
    assert spoken["answer"]["text"] == "Hm." and executed == [1]


def test_spoken_german_short_yes_keeps_conversation_language(env):
    _, app, client = env
    calls = []
    app.state.answer_fn = _fake(calls, [Answer(text="Welches?", spoken="Welches?", language="de")])
    # Whisper often labels a lone "ja" as English: the conversation's language wins for follow-up words
    svc, _ = _real(app, [Transcript("Welchen Solver nutzt Paper fünf?", "de"), Transcript("das zweite", "en")])
    cid = client.post("/api/v1/voice/start", json={}).json()["conversation_id"]
    body = client.post("/api/v1/voice/stop").json()
    assert body["language"] == "de" and calls[0]["language"] == "de"
    _wait_idle(svc)
    assert client.post("/api/v1/voice/start", json={"conversation_id": cid}).status_code == 202
    app.state.answer_fn = _fake(calls, [Answer(text="Okay", spoken="Okay", language="de")])
    assert client.post("/api/v1/voice/stop").json()["language"] == "de"
    assert calls[1]["language"] == "de"


def test_not_heard_over_the_api_reports_language_and_pending_action(env):
    _, app, client = env
    app.state.answer_fn = _fake([], [Answer(text="Ich kann den Auftrag abbrechen.", spoken="x", language="de",
                                            pending_action=PendingAction("den Auftrag abbrechen"))])
    svc, _ = _real(app, [Transcript("Auftrag abbrechen bitte", "de"), Transcript("[BLANK_AUDIO]", "en")])
    cid = client.post("/api/v1/voice/start", json={}).json()["conversation_id"]
    client.post("/api/v1/voice/stop")
    _wait_idle(svc)
    client.post("/api/v1/voice/start", json={"conversation_id": cid})
    body = client.post("/api/v1/voice/stop").json()
    assert body["heard"] == "" and body["language"] == "de"
    assert body["answer"]["text"] == "Ich habe nichts gehört."
    assert body["answer"]["pending_action"] == {"description": "den Auftrag abbrechen"}


def test_broken_model_is_503_and_cancelled_start_is_409(tmp_path):
    class Broken(FakeVoice):
        def stop(self):
            raise VoiceUnavailable("The speech model could not be loaded. Download it again by running: "
                                   "python scripts/download_whisper_model.py")

        def start(self, conversation_id):
            if self.state == "cancel":
                raise VoiceCancelled("Listening was cancelled.")
            return super().start(conversation_id)
    voice = Broken()
    client = _client(tmp_path, voice)
    client.post("/api/v1/voice/start", json={})
    r = client.post("/api/v1/voice/stop")
    assert r.status_code == 503 and "download_whisper_model.py" in r.json()["detail"]
    voice.state = "cancel"
    r = client.post("/api/v1/voice/start", json={})
    assert r.status_code == 409 and r.json()["detail"] == "Listening was cancelled."
