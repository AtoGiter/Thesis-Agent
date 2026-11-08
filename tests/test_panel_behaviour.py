"""The panel switches change what the assistant and the voice do, read live from SQLite on every request.

Fakes only: the provider from test_api_thinking, the microphone, Whisper, `say` and the speaker from the voice
tests. No real audio, model or network."""
from pathlib import Path

import pytest

from tests.test_api_ask import QUOTE, _pending_answer, _setup
from tests.test_api_thinking import ASK, fake, make, poll  # noqa: F401  (fake is a fixture)
from tests.test_api_thinking_voice import FIRST, ask_by_voice, gated, state_is, voice
from tests.test_api_voice import Recorder
from tests.test_assistant_answers import FIELDS, LIMIT, _cid, db  # noqa: F401  (db is a fixture)
from thesis_agent.assistant.answers import answer
from thesis_agent.assistant.messages import msg
from thesis_agent.assistant.types import Answer
from thesis_agent.store.reviews import add_own_note, add_review
from thesis_agent.store.runs import current_run
from thesis_agent.voice.engines import FakeSpeechToText, FakeTextToSpeech, Transcript
from thesis_agent.voice.mac_tts import MacSayTTS
from thesis_agent.voice.service import VoiceService

OFF_EN = "Thinking mode is off."
OFF_DE = "Der Denkmodus ist aus."
VOICES = {"en": "Stephanie (Enhanced)", "de": "Markus (Enhanced)"}


@pytest.fixture
def env(tmp_path):
    return _setup(tmp_path)


def ask(conn, text, language="en", spoken_max=LIMIT, **kw) -> Answer:
    return answer(conn, text, FIELDS, language, [], spoken_max=spoken_max, **kw)


def put(client, **patch):
    r = client.put("/api/v1/panel/settings", json=patch)
    assert r.status_code == 200, r.text
    return r.json()


def typed(client, text, cid=None):
    r = client.post("/api/v1/ask", json={"text": text, "conversation_id": cid})
    assert r.status_code == 200, r.text
    return r.json()


# ---- language ---------------------------------------------------------------------------------------

def test_forced_german_answers_in_german_for_english_text(env):
    _, _, client = env
    put(client, language="de")
    body = typed(client, "summarise paper 1")
    assert body["language"] == "de" and "in Kürze" in body["text"] and "in short" not in body["text"]


def test_forced_english_for_german_text(env):
    _, _, client = env
    put(client, language="en")
    body = typed(client, "Fasse Paper 1 zusammen")
    assert body["language"] == "en" and "in short" in body["text"] and "in Kürze" not in body["text"]


def test_auto_keeps_detection(env):
    _, _, client = env
    assert client.get("/api/v1/panel/settings").json()["language"] == "auto"
    assert typed(client, "summarise paper 1")["language"] == "en"
    assert typed(client, "Fasse Paper 1 zusammen")["language"] == "de"


@pytest.mark.parametrize("knob,word,done", [("en", "ja", True), ("de", "yes", True), ("en", "nein", False),
                                            ("de", "no", False)])
def test_confirmation_words_work_in_both_languages_whatever_the_knob_says(env, knob, word, done):
    _, app, client = env
    executed = []
    app.state.execute_action = lambda action: executed.append(action.payload) or "Done."
    app.state.answer_fn = lambda *a, **kw: _pending_answer()
    put(client, language=knob)
    first = typed(client, "cancel the job")
    assert first["pending_action"] == {"description": "cancel the job"}
    second = typed(client, word, first["conversation_id"])
    assert executed == ([{"kind": "cancel"}] if done else [])
    assert second["pending_action"] is None and second["language"] == knob


def _hint_voice(app, transcripts):
    stt, tts = FakeSpeechToText(transcripts), FakeTextToSpeech()
    svc = VoiceService(stt_factory=lambda: stt, tts=tts, recorder=Recorder(), player=lambda audio, stop: None,
                       dialogues=app.state.voice_dialogues, availability=lambda: None, voices=VOICES)
    app.state.voice_service = svc
    return svc, stt, tts


def _spoken_turn(client, svc):
    assert client.post("/api/v1/voice/start", json={}).status_code == 202
    r = client.post("/api/v1/voice/stop")
    assert r.status_code == 200, r.text
    assert state_is(svc, "idle")
    return r.json()


def test_forced_language_reaches_the_speech_recogniser_and_the_voice(env):
    _, app, client = env
    svc, stt, tts = _hint_voice(app, [Transcript("summarise paper 1", "en"), Transcript("[BLANK_AUDIO]", "en")])
    put(client, language="de")
    body = _spoken_turn(client, svc)
    assert stt.hints == ["de"]  # Whisper is told the language, not left to guess
    assert body["language"] == "de" and "in Kürze" in body["answer"]["text"]
    assert [lang for _, lang in tts.calls] == ["de"]  # spoken with the German voice
    assert svc.status().voices["de"] == "Markus (Enhanced)"
    assert MacSayTTS(VOICES).build_command("x", "de", Path("o"))[2] == "Markus (Enhanced)"
    nothing = _spoken_turn(client, svc)  # "nothing heard" is said in the forced language too
    assert nothing["answer"]["text"] == "Ich habe nichts gehört." and stt.hints == ["de", "de"]
    put(client, language="auto")
    svc2, stt2, tts2 = _hint_voice(app, [Transcript("summarise paper 1", "en")])
    assert _spoken_turn(client, svc2)["language"] == "en"
    assert stt2.hints == [None] and [lang for _, lang in tts2.calls] == ["en"]


# ---- mode --------------------------------------------------------------------------------------------

def test_rules_mode_never_starts_thinking_and_says_so(tmp_path, fake, db):
    _, app, client = make(tmp_path)
    put(client, mode="rules")
    for question in (ASK, "think about the solvers"):
        body = typed(client, question)
        assert body["thinking"] is None
        assert body["text"].startswith(msg("en", "unknown")) and body["text"].endswith(OFF_EN)
        assert OFF_EN in body["spoken"]
    put(client, language="de")
    body = typed(client, ASK)
    assert body["thinking"] is None and body["text"].endswith(OFF_DE)
    assert fake["built"] == [] and app.state.thinking.wait_idle(1)  # no provider was ever built: no model call
    # the assistant itself: never needs_thinking when thinking is not allowed
    a = ask(db, "which solver is used most?", thinking_allowed=False)
    assert a.needs_thinking is False and a.text.endswith(OFF_EN)
    assert ask(db, "which solver is used most?").needs_thinking is True


def test_think_mode_still_routes_analytical_questions(tmp_path, fake):
    gate = gated(fake)
    _, app, client = make(tmp_path)
    assert client.get("/api/v1/panel/settings").json()["mode"] == "think"
    body = typed(client, ASK)
    assert body["thinking"] and body["text"] == FIRST
    gate.set()
    assert poll(client, body["thinking"]["id"])["state"] == "done"


# ---- read aloud --------------------------------------------------------------------------------------

def test_read_aloud_off_silences_voice_replies_and_the_first_thinking_line(tmp_path, fake):
    gate = gated(fake)
    _, app, client = make(tmp_path)  # the config default is on
    put(client, read_aloud=False)
    svc, tts, player = voice(app)
    body = ask_by_voice(client)
    assert body["answer"]["text"] == FIRST  # still shown on the page
    assert state_is(svc, "idle")
    gate.set()
    assert app.state.thinking.wait_idle(5)
    result = poll(client, body["answer"]["thinking"]["id"])
    assert result["state"] == "done" and result["read_aloud"] is None
    assert tts.calls == [] and player.played == []


def test_stored_read_aloud_wins_over_the_config_default(tmp_path, fake):
    _, app, client = make(tmp_path, voice_speak_replies=False)
    assert client.get("/api/v1/panel/settings").json()["read_aloud"] is False  # nothing stored: the config default
    put(client, read_aloud=True)
    svc, tts, _ = voice(app)
    gate = gated(fake)
    body = ask_by_voice(client)
    assert state_is(svc, "idle") and tts.calls == [(FIRST, "en")]
    gate.set()
    assert poll(client, body["answer"]["thinking"]["id"])["state"] == "done"


# ---- read quotes -------------------------------------------------------------------------------------

def test_read_quotes_appends_stored_quotes_with_pages_to_spoken_only(env, db):
    _, _, client = env
    off = typed(client, "what solver does paper 1 use?")
    put(client, read_quotes=True)
    on = typed(client, "what solver does paper 1 use?")
    assert on["text"] == off["text"] and on["sources"] == off["sources"]  # the screen is unchanged
    assert on["spoken"].startswith(off["spoken"].rstrip("."))
    assert QUOTE in on["spoken"] and "page 1" in on["spoken"] and QUOTE not in off["spoken"]
    put(client, language="de")
    de = typed(client, "what solver does paper 1 use?")
    assert QUOTE in de["spoken"] and "Seite 1" in de["spoken"]
    # every quote of the source, each with its own page, exactly as stored
    a = ask(db, "which solver does paper 1 use?", spoken_max=0, read_quotes=True)
    assert "we use Gurobi 9.5" in a.spoken and "page 4" in a.spoken
    assert "Gurobi solves the MILP" in a.spoken and "page 6" in a.spoken
    # an edited value: the quotes are spoken as the MODEL's source, never as backing the edit
    add_review(db, _cid(db, 1, "solver"), "edit", edited_value="HiGHS")
    edited = ask(db, "which solver does paper 1 use?", spoken_max=0, read_quotes=True)
    assert "The model's source, page 4: we use Gurobi 9.5" in edited.spoken
    assert "Quote, page 4" not in edited.spoken


def test_read_quotes_never_speaks_own_notes_as_quotes(db):
    add_own_note(db, current_run(db, 2)["id"], "solver", "CPLEX, says the appendix")
    a = ask(db, "which solver does paper 2 use", spoken_max=0, read_quotes=True)
    assert "your own note" in a.spoken
    assert "Quote" not in a.spoken and "page" not in a.spoken and "source" not in a.spoken


def test_read_quotes_off_is_the_default_and_unchanged(env, db):
    _, _, client = env
    assert client.get("/api/v1/panel/settings").json()["read_quotes"] is False
    assert QUOTE not in typed(client, "what solver does paper 1 use?")["spoken"]
    for question in ("which solver does paper 1 use?", "summarise paper 1", "which papers use MILP?"):
        default = ask(db, question)
        assert ask(db, question, read_quotes=False) == default
        assert "Quote, page" not in default.spoken


def test_read_quotes_respects_an_optional_spoken_cap(db):
    a = ask(db, "summarise paper 1", spoken_max=200, read_quotes=True)
    assert len(a.spoken) <= 200 and a.spoken.endswith("More on screen.")


# ---- live --------------------------------------------------------------------------------------------

def test_settings_apply_on_the_next_request_without_restart(tmp_path, fake):
    gate = gated(fake)
    gate.set()
    _, app, client = make(tmp_path)
    cid = typed(client, "which solver does paper 1 use?")["conversation_id"]
    assert typed(client, "which solver does paper 1 use?", cid)["language"] == "en"
    put(client, language="de")
    assert typed(client, "which solver does paper 1 use?", cid)["language"] == "de"
    put(client, mode="rules")
    ruled = typed(client, ASK, cid)
    assert ruled["thinking"] is None and ruled["text"].endswith(OFF_DE)
    put(client, mode="think", language="auto")
    thought = typed(client, ASK, cid)
    assert thought["language"] == "en" and thought["thinking"]
    assert poll(client, thought["thinking"]["id"])["state"] == "done"
    put(client, read_quotes=True)
    assert "we solve it with Gurobi" in typed(client, "which solver does paper 1 use?", cid)["spoken"]


def test_a_fake_assistant_asking_to_think_in_rules_mode_starts_no_job(tmp_path, fake):
    _, app, client = make(tmp_path)
    app.state.answer_fn = lambda *a, **kw: Answer(text="?", spoken="?", language="en", needs_thinking=True)
    put(client, mode="rules")
    assert typed(client, ASK)["thinking"] is None and fake["built"] == []


def test_whisper_uses_the_hint_and_skips_detection():
    from thesis_agent.voice.whisper_stt import WhisperCppSTT

    class Model:
        def __init__(self):
            self.detected, self.languages = 0, []

        def auto_detect_language(self, samples):
            self.detected += 1
            return ("de", 0.9), {}

        def transcribe(self, samples, language):
            self.languages.append(language)
            return []

    stt = WhisperCppSTT.__new__(WhisperCppSTT)  # no model file: only the language logic is tested
    stt._model = Model()
    assert stt.transcribe(b"\x00\x10" * 8, 16000, "en").language == "en"
    assert (stt._model.detected, stt._model.languages) == (0, ["en"])
    assert stt.transcribe(b"\x00\x10" * 8, 16000).language == "de"  # no hint: detected as before
    assert (stt._model.detected, stt._model.languages) == (1, ["en", "de"])
