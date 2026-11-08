"""A thinking job started by a SPOKEN question is read aloud when it finishes, through the voice service's own
speaking path (interruptible, never over something else). Fakes only: the provider from test_api_thinking, the
microphone, Whisper, `say` and the speaker from the voice tests. No real audio, model or network."""
import threading
import time

import pytest

from tests.test_api_thinking import ASK, fake, make, poll  # noqa: F401  (fake is a fixture)
from tests.test_api_voice import Recorder
from thesis_agent.config import Settings
from thesis_agent.providers.base import ProviderUnavailable
from thesis_agent.voice.engines import FakeSpeechToText, FakeTextToSpeech, Transcript
from thesis_agent.voice.service import VoiceService

FIRST = "Let me think about that."
FULL = "Gurobi is used most paper 1 paper 2. HiGHS appears once. More text follows."


class Player:
    """Records what is played; from the `block_from`-th sound on it plays until stopped."""

    def __init__(self, block_from=None):
        self.played: list[bytes] = []
        self.block_from = block_from
        self.blocking = threading.Event()
        self.stopped = threading.Event()

    def __call__(self, audio, stop):
        self.played.append(audio)
        if self.block_from is not None and len(self.played) >= self.block_from:
            self.blocking.set()
            stop.wait(5)
            if stop.is_set():
                self.stopped.set()


def voice(app, question=ASK, lang="en", player=None):
    stt = FakeSpeechToText([Transcript(question, lang)])
    tts = FakeTextToSpeech()
    player = player or Player()
    svc = VoiceService(stt_factory=lambda: stt, tts=tts, recorder=Recorder(), player=player,
                       dialogues=app.state.voice_dialogues, availability=lambda: None,
                       voices={"en": "Stephanie (Enhanced)", "de": "Markus (Enhanced)"})
    app.state.voice_service = svc
    return svc, tts, player


def state_is(svc, want, timeout=3.0):
    end = time.monotonic() + timeout
    while svc.status().state != want and time.monotonic() < end:
        time.sleep(0.005)
    return svc.status().state == want


def ask_by_voice(client):
    assert client.post("/api/v1/voice/start", json={}).status_code == 202
    r = client.post("/api/v1/voice/stop")
    assert r.status_code == 200
    return r.json()


def gated(fake):
    gate = threading.Event()
    fake["kwargs"] = {**fake["kwargs"], "gate": gate}
    return gate


@pytest.mark.parametrize("question,lang", [(ASK, "en"), ("Welcher Solver wird am häufigsten verwendet?", "de")])
def test_finished_voice_job_is_spoken_once_with_the_right_text_and_language(tmp_path, fake, question, lang):
    gate = gated(fake)
    _, app, client = make(tmp_path)
    svc, tts, player = voice(app, question, lang)
    body = ask_by_voice(client)
    job = body["answer"]["thinking"]["id"]
    assert state_is(svc, "idle")  # the quick first line has been said
    first = "Ich denke darüber nach." if lang == "de" else FIRST
    assert tts.calls == [(first, lang)]
    gate.set()
    assert app.state.thinking.wait_idle(5)
    assert state_is(svc, "idle")
    result = poll(client, job)
    assert result["state"] == "done" and result["read_aloud"] is True
    assert tts.calls == [(first, lang), (FULL, lang)]  # once, the full reply without citation brackets
    assert len(player.played) == 2


def test_typed_job_is_not_spoken(tmp_path, fake):
    _, app, client = make(tmp_path)
    svc, tts, _ = voice(app)
    job = client.post("/api/v1/ask", json={"text": ASK}).json()["thinking"]["id"]
    assert app.state.thinking.wait_idle(5)
    result = poll(client, job)
    assert result["state"] == "done" and result["read_aloud"] is None
    assert state_is(svc, "idle") and tts.calls == []


def test_busy_voice_service_is_not_talked_over_and_reports_not_read_aloud(tmp_path, fake):
    gate = gated(fake)
    _, app, client = make(tmp_path)
    svc, tts, _ = voice(app)
    job = ask_by_voice(client)["answer"]["thinking"]["id"]
    assert state_is(svc, "idle")
    assert client.post("/api/v1/voice/start", json={}).status_code == 202  # the owner is speaking again
    gate.set()
    assert app.state.thinking.wait_idle(5)
    result = poll(client, job)
    assert result["state"] == "done" and result["read_aloud"] is False
    assert "Gurobi is used most" in result["text"]  # the text is on the page
    assert tts.calls == [(FIRST, "en")] and svc.status().state == "listening"
    client.post("/api/v1/voice/interrupt")


def test_failed_voice_job_speaks_its_short_plain_error(tmp_path, fake):
    gate = gated(fake)
    fake["kwargs"]["error"] = ProviderUnavailable("Ollama is not running. Start the Ollama app, then try again.")
    _, app, client = make(tmp_path)
    svc, tts, _ = voice(app)
    job = ask_by_voice(client)["answer"]["thinking"]["id"]
    assert state_is(svc, "idle")
    gate.set()
    assert app.state.thinking.wait_idle(5)
    assert state_is(svc, "idle")
    result = poll(client, job)
    assert result["state"] == "failed" and result["read_aloud"] is True
    assert tts.calls == [(FIRST, "en"), ("The thinking model is not running: start Ollama.", "en")]


def test_cancelled_voice_job_is_not_spoken(tmp_path, fake):
    gate = gated(fake)
    _, app, client = make(tmp_path)
    svc, tts, _ = voice(app)
    job = ask_by_voice(client)["answer"]["thinking"]["id"]
    assert state_is(svc, "idle")
    assert client.post(f"/api/v1/ask/thinking/{job}/cancel").json()["state"] == "cancelled"
    gate.set()
    assert app.state.thinking.wait_idle(5)
    result = poll(client, job)
    assert result["state"] == "cancelled" and result["read_aloud"] is None
    assert state_is(svc, "idle") and tts.calls == [(FIRST, "en")]


def test_speak_replies_off_silences_everything_including_the_first_line(tmp_path, fake):
    gate = gated(fake)
    _, app, client = make(tmp_path, voice_speak_replies=False)
    svc, tts, player = voice(app)
    body = ask_by_voice(client)
    assert body["answer"]["text"] == FIRST  # still shown on the page
    assert state_is(svc, "idle")
    gate.set()
    assert app.state.thinking.wait_idle(5)
    result = poll(client, body["answer"]["thinking"]["id"])
    assert result["state"] == "done" and result["read_aloud"] is None
    assert state_is(svc, "idle") and tts.calls == [] and player.played == []


def test_speak_replies_setting_reads_the_environment(monkeypatch):
    assert Settings().voice_speak_replies is True
    monkeypatch.setenv("THESIS_VOICE_SPEAK_REPLIES", "false")
    assert Settings().voice_speak_replies is False


def test_finished_reply_can_be_interrupted_like_any_speech(tmp_path, fake):
    gate = gated(fake)
    _, app, client = make(tmp_path)
    svc, tts, player = voice(app, player=Player(block_from=2))
    job = ask_by_voice(client)["answer"]["thinking"]["id"]
    assert state_is(svc, "idle")
    gate.set()
    assert player.blocking.wait(5)
    assert client.get("/api/v1/voice/status").json()["state"] == "speaking"
    assert client.post("/api/v1/voice/interrupt").status_code == 204
    assert player.stopped.wait(5)
    assert client.get("/api/v1/voice/status").json()["state"] == "idle"
    assert poll(client, job)["read_aloud"] is True


def test_no_lock_is_held_while_the_voice_service_is_called(tmp_path, fake):
    gate = gated(fake)
    _, app, client = make(tmp_path)
    seen = {}

    class ReentrantVoice:
        """Calls straight back into the thinking jobs and the conversation, as a real service could."""

        def speak_async(self, text, language):
            jobs = app.state.thinking
            seen["thinking_lock"] = jobs._lock.locked()
            seen["view"] = jobs.get(seen["id"])  # would deadlock if the jobs' lock were held
            seen["running"] = jobs.running(seen["id"])
            seen["cancelled"] = jobs.cancel(seen["id"])  # while delivering: the job counts as finished, left alone
            seen["conversation_lock"] = app.state.conversations.lock_for(seen["cid"]).locked()
            seen["text"] = text
            return True
    app.state.voice_service = ReentrantVoice()
    seen["cid"] = app.state.voice_dialogues.open(None)
    seen["id"] = app.state.voice_dialogues.answer(seen["cid"], ASK, "en")["thinking"]["id"]
    gate.set()
    assert app.state.thinking.wait_idle(5), "the job thread is stuck (deadlock)"
    assert seen["thinking_lock"] is False and seen["conversation_lock"] is False
    assert seen["text"] == FULL and seen["running"] is False
    assert seen["view"]["state"] == "running" and seen["view"]["read_aloud"] is None  # the delivering window
    assert seen["cancelled"]["state"] == "running"  # cancel() during delivering did nothing
    assert poll(client, seen["id"])["state"] == "done"
    assert poll(client, seen["id"])["read_aloud"] is True
