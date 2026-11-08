"""VoiceService: one recording at a time, Whisper loaded once, answers through the shared dialogue engine.

No microphone, no speaker, no model: the recorder, player, speech-to-text and text-to-speech are fakes.
"""
import os
import tempfile
import threading
import time

import pytest

from thesis_agent.voice.engines import FakeSpeechToText, FakeTextToSpeech, Transcript, strip_non_speech
from thesis_agent.voice.mac_tts import MacSayTTS
from thesis_agent.voice.service import (
    MacPlayer, NOT_HEARD, VoiceBusyError, VoiceCancelled, VoiceDeviceError, VoiceNotListening, VoiceService, VoiceUnavailable,
    voice_availability,
)
from thesis_agent.voice.session import AgentReply, PendingAction, VoiceSession


class FakeRecorder:
    """Calls the service's wait-for-stop like the real recorder does once the microphone is open."""

    def __init__(self, audio=b"\x00\x10\x00\xf0" * 100, error: BaseException | None = None):
        self.audio, self.error, self.calls = audio, error, 0

    def __call__(self, wait_for_stop):
        self.calls += 1
        if self.error is not None:
            raise self.error
        wait_for_stop()
        return self.audio


class FakePlayer:
    def __init__(self, block=False):
        self.played: list[bytes] = []
        self.block = block
        self.stopped = threading.Event()
        self.done = threading.Event()

    def __call__(self, audio, stop):
        self.played.append(audio)
        if self.block:
            stop.wait(5)
            if stop.is_set():
                self.stopped.set()
        self.done.set()


class Dialogues:
    """Test stand-in for the API's dialogue accessor: one VoiceSession per conversation, like typing."""

    def __init__(self, reply=None, execute=None):
        self.sessions: dict[str, VoiceSession] = {}
        self.agent_calls: list[tuple[str, str]] = []
        self.executed: list[dict] = []
        self._reply = reply or (lambda text, lang: AgentReply(("Antwort: " if lang == "de" else "Answer: ") + text))
        self._execute = execute or (lambda action: self.executed.append(action.payload) or "Done.")
        self.lock = threading.Lock()
        self.languages: dict[str, str] = {}
        self.speak = True

    def speak_replies(self):
        return self.speak

    def language_hint(self):
        return None

    def open(self, conversation_id):
        cid = conversation_id if conversation_id in self.sessions else f"c{len(self.sessions) + 1}"

        def agent(text, lang):
            self.agent_calls.append((text, lang))
            return self._reply(text, lang)
        self.sessions.setdefault(cid, VoiceSession(None, None, agent, self._execute))
        return cid

    def describe(self, conversation_id):
        cid = self.open(conversation_id)
        s = self.sessions[cid]
        return {"conversation_id": cid, "language": self.languages.get(cid, "en"),
                "pending_action": {"description": s.pending.description} if s.pending else None}

    def answer(self, conversation_id, text, language):
        cid = self.open(conversation_id)
        self.languages[cid] = language
        with self.lock:
            s = self.sessions[cid]
            turn = s.handle_text(text, language)
            s.state = "idle"
            return {"conversation_id": cid, "language": turn.language, "text": turn.display_text,
                    "spoken": turn.spoken_text, "sources": [], "question": None, "options": [],
                    "pending_action": {"description": s.pending.description} if s.pending else None}


def make(transcripts=("what solver?",), lang="en", recorder=None, player=None, dialogues=None, stt_factory=None,
         availability=lambda: None, tts=None):
    stt = FakeSpeechToText([Transcript(t, lang) for t in transcripts])
    loads = []

    def factory():
        loads.append(1)
        return stt
    svc = VoiceService(stt_factory=stt_factory or factory, tts=tts or FakeTextToSpeech(), recorder=recorder or FakeRecorder(),
                       player=player or FakePlayer(), dialogues=dialogues or Dialogues(), availability=availability,
                       voices={"en": "Stephanie (Enhanced)", "de": "Markus (Enhanced)"})
    return svc, stt, loads


def wait_idle(svc, timeout=2.0):
    end = time.monotonic() + timeout
    while svc.status().state != "idle" and time.monotonic() < end:
        time.sleep(0.005)
    return svc.status().state


def test_start_stop_runs_stt_assistant_and_speaks():
    tts, player, dialogues = FakeTextToSpeech(), FakePlayer(), Dialogues()
    svc, stt, _ = make(tts=tts, player=player, dialogues=dialogues)
    cid = svc.start(None)
    result = svc.stop()
    assert result.conversation_id == cid and result.heard == "what solver?" and result.language == "en"
    assert result.answer["text"] == "Answer: what solver?"
    assert stt.calls and stt.calls[0][1] == 16000
    assert dialogues.agent_calls == [("what solver?", "en")]
    assert player.done.wait(2)
    assert tts.calls == [("Answer: what solver?", "en")] and player.played == [b"en:Answer: what solver?"]
    assert wait_idle(svc) == "idle"


def test_speak_async_speaks_only_when_idle_and_is_interruptible():
    tts, player = FakeTextToSpeech(), FakePlayer(block=True)
    svc, _, _ = make(tts=tts, player=player)
    assert svc.speak_async("A finished brainstorm.", "de") is True
    assert svc.status().state == "speaking"
    assert svc.speak_async("Another one.", "en") is False  # never over itself
    svc.interrupt()
    assert player.stopped.wait(2) and wait_idle(svc) == "idle"
    assert tts.calls == [("A finished brainstorm.", "de")]


def test_speak_async_refuses_while_listening_and_with_speaking_off():
    tts, dialogues = FakeTextToSpeech(), Dialogues()
    svc, _, _ = make(tts=tts, dialogues=dialogues)
    svc.start(None)
    assert svc.speak_async("Done thinking.", "en") is False and svc.status().state == "listening"
    svc.interrupt()
    dialogues.speak = False
    assert svc.speak_async("Done thinking.", "en") is None and svc.status().state == "idle"  # off, not busy
    dialogues.speak = True
    assert svc.speak_async("  ", "en") is None  # nothing to say
    assert tts.calls == []


def test_speaking_off_silences_the_turn_reply_but_still_answers():
    tts, dialogues = FakeTextToSpeech(), Dialogues()
    dialogues.speak = False
    svc, _, _ = make(tts=tts, dialogues=dialogues)
    svc.start(None)
    assert svc.stop().answer["text"] == "Answer: what solver?"
    assert wait_idle(svc) == "idle" and tts.calls == []


def test_state_goes_idle_listening_thinking_speaking_idle():
    seen = []
    svc_box = []
    release_play = threading.Event()

    class Recording(FakeRecorder):
        def __call__(self, wait_for_stop):
            seen.append(svc_box[0].status().state)
            return super().__call__(wait_for_stop)

    def reply(text, lang):
        seen.append(svc_box[0].status().state)
        return AgentReply("ok")

    def player(audio, stop):
        seen.append(svc_box[0].status().state)
        release_play.wait(2)
    svc, _, _ = make(recorder=Recording(), player=player, dialogues=Dialogues(reply=reply))
    svc_box.append(svc)
    seen.append(svc.status().state)
    svc.start(None)
    svc.stop()
    release_play.set()
    seen.append(wait_idle(svc))
    assert seen == ["idle", "listening", "thinking", "speaking", "idle"]


def test_second_start_while_listening_is_busy_error():
    svc, _, _ = make()
    svc.start(None)
    with pytest.raises(VoiceBusyError, match="^Already listening.$"):
        svc.start(None)
    svc.stop()


def test_start_while_answering_is_busy_with_plain_message():
    player = FakePlayer(block=True)
    svc, _, _ = make(player=player)
    svc.start(None)
    svc.stop()
    with pytest.raises(VoiceBusyError, match="^Busy answering the last question.$"):
        svc.start(None)
    svc.interrupt()


def test_concurrent_starts_give_exactly_one_recording():
    rec = FakeRecorder()
    svc, _, _ = make(recorder=rec)
    results, barrier = [], threading.Barrier(8)

    def go():
        barrier.wait()
        try:
            results.append(svc.start(None))
        except VoiceBusyError:
            results.append("busy")
    threads = [threading.Thread(target=go) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert results.count("busy") == 7 and rec.calls == 1
    svc.stop()


def test_stop_without_start_is_plain_error():
    svc, _, _ = make()
    with pytest.raises(VoiceNotListening, match="^Not listening.$"):
        svc.stop()
    svc.start(None)
    svc.stop()
    wait_idle(svc)
    with pytest.raises(VoiceNotListening):  # a double-click on stop
        svc.stop()


def test_empty_recording_does_not_call_the_assistant():
    dialogues, tts = Dialogues(), FakeTextToSpeech()
    svc, stt, _ = make(recorder=FakeRecorder(audio=b""), dialogues=dialogues, tts=tts)
    cid = svc.start(None)
    result = svc.stop()
    assert result.heard == "" and result.answer["text"] == NOT_HEARD == "I did not hear anything."
    assert result.conversation_id == cid and dialogues.agent_calls == [] and stt.calls == []
    assert svc.status().state == "idle"


def test_silence_transcribed_as_empty_does_not_call_the_assistant():
    dialogues = Dialogues()
    svc, _, _ = make(transcripts=("  ",), dialogues=dialogues)
    svc.start(None)
    assert svc.stop().answer["text"] == NOT_HEARD and dialogues.agent_calls == []


def test_microphone_error_gives_plain_message_and_state_idle():
    class PortAudioError(Exception):
        pass
    svc, _, _ = make(recorder=FakeRecorder(error=PortAudioError("Error opening InputStream")))
    with pytest.raises(VoiceDeviceError) as err:
        svc.start(None)
    assert "microphone could not be used" in str(err.value)
    assert "System Settings > Privacy & Security > Microphone" in str(err.value)
    assert svc.status().state == "idle"
    with pytest.raises(VoiceDeviceError):  # still idle: the next try reports the same, never "Already listening"
        svc.start(None)


def test_microphone_error_after_start_is_reported_by_stop_and_state_idle():
    class LateFail(FakeRecorder):
        def __call__(self, wait_for_stop):
            wait_for_stop()
            raise OSError("device unplugged")
    svc, _, _ = make(recorder=LateFail())
    svc.start(None)
    with pytest.raises(VoiceDeviceError, match="System Settings"):
        svc.stop()
    assert svc.status().state == "idle"


def test_model_missing_makes_status_unavailable_with_reason_naming_the_download_script(tmp_path):
    reason = voice_availability(enabled=True, model_path=tmp_path / "missing.bin", find_spec=lambda name: object())
    assert reason and "scripts/download_whisper_model.py" in reason
    svc, _, _ = make(availability=lambda: reason)
    st = svc.status()
    assert st.available is False and st.reason == reason and st.state == "idle"
    with pytest.raises(VoiceUnavailable) as err:
        svc.start(None)
    assert str(err.value) == reason


def test_availability_reasons_are_plain(tmp_path):
    model = tmp_path / "m.bin"
    model.write_bytes(b"x")
    assert voice_availability(enabled=True, model_path=model, find_spec=lambda name: object()) is None
    off = voice_availability(enabled=False, model_path=model, find_spec=lambda name: object())
    assert "turned off" in off and "THESIS_VOICE_ENABLED" in off
    extras = voice_availability(enabled=True, model_path=model,
                                find_spec=lambda name: None if name == "sounddevice" else object())
    assert 'pip install -e ".[voice]"' in extras


def test_model_file_removed_after_start_gives_unavailable_and_idle():
    def factory():
        raise FileNotFoundError("The speech model file was not found at /x. Download it once by running: "
                                "python scripts/download_whisper_model.py")
    svc, _, _ = make(stt_factory=factory)
    svc.start(None)
    with pytest.raises(VoiceUnavailable, match="download_whisper_model.py"):
        svc.stop()
    assert svc.status().state == "idle"


def test_model_loads_once_across_turns():
    player = FakePlayer()
    svc, _, loads = make(transcripts=("one", "two", "three"), player=player)
    assert svc.status().model_loaded is False
    for _ in range(3):
        svc.start(None)
        svc.stop()
        assert wait_idle(svc) == "idle"
    assert loads == [1] and svc.status().model_loaded is True


def test_status_stays_responsive_while_model_loads():
    release, loading = threading.Event(), threading.Event()
    stt = FakeSpeechToText([Transcript("hello", "en")])

    def slow_factory():
        loading.set()
        release.wait(5)  # stands in for the 8 s Whisper load
        return stt
    svc, _, _ = make(stt_factory=slow_factory)
    svc.start(None)
    stopper = threading.Thread(target=svc.stop)
    stopper.start()
    assert loading.wait(2)
    t0 = time.monotonic()
    st = svc.status()
    assert time.monotonic() - t0 < 0.5
    assert st.model_loaded is False and st.state in ("listening", "thinking")
    with pytest.raises(VoiceBusyError):  # a second start while loading is refused at once, not queued
        svc.start(None)
    release.set()
    stopper.join(5)
    assert svc.status().model_loaded is True


def test_interrupt_stops_speaking():
    player = FakePlayer(block=True)
    svc, _, _ = make(player=player)
    svc.start(None)
    svc.stop()
    assert svc.status().state == "speaking"
    svc.interrupt()
    assert svc.status().state == "idle"
    assert player.stopped.wait(2)
    svc.start(None)  # immediately usable again
    svc.stop()
    svc.interrupt()


def test_interrupt_while_listening_discards_the_recording():
    dialogues = Dialogues()
    svc, _, _ = make(dialogues=dialogues)
    svc.start(None)
    svc.interrupt()
    assert svc.status().state == "idle" and dialogues.agent_calls == []
    with pytest.raises(VoiceNotListening):
        svc.stop()


def test_speech_failure_is_reported_in_status_and_state_idle():
    class BrokenTTS:
        def speak(self, text, language):
            raise RuntimeError('The voice "Markus (Enhanced)" is not installed.')
    svc, _, _ = make(tts=BrokenTTS())
    svc.start(None)
    result = svc.stop()
    assert result.answer["text"]  # the answer text is still returned
    assert wait_idle(svc) == "idle"
    assert "not installed" in svc.status().last_error
    svc.start(None)
    assert svc.status().last_error is None  # cleared by the next turn
    svc.interrupt()


def test_german_utterance_is_answered_and_spoken_in_german():
    tts, player = FakeTextToSpeech(), FakePlayer()
    svc, _, _ = make(transcripts=("Welchen Solver nutzt Paper fünf?",), lang="de", tts=tts, player=player)
    svc.start(None)
    result = svc.stop()
    assert result.language == "de" and result.heard == "Welchen Solver nutzt Paper fünf?"
    assert result.answer["text"] == "Antwort: Welchen Solver nutzt Paper fünf?"
    assert player.done.wait(2)
    assert tts.calls == [("Antwort: Welchen Solver nutzt Paper fünf?", "de")]
    assert svc.status().voices == {"en": "Stephanie (Enhanced)", "de": "Markus (Enhanced)"}


def test_spoken_confirmation_yes_executes_pending_action_once():
    def reply(text, lang):
        return AgentReply("I can cancel the job.", PendingAction("cancel the job", {"kind": "cancel"}))
    dialogues = Dialogues(reply=reply)
    svc, _, _ = make(transcripts=("cancel the job", "yes", "yes"), dialogues=dialogues)
    cid = svc.start(None)
    first = svc.stop()
    assert first.answer["pending_action"] == {"description": "cancel the job"}
    assert "Shall I cancel the job?" in first.answer["text"] and dialogues.executed == []
    wait_idle(svc)
    assert svc.start(cid) == cid
    second = svc.stop()
    assert second.answer["text"] == "Done." and dialogues.executed == [{"kind": "cancel"}]
    wait_idle(svc)
    assert svc.start(cid) == cid
    third = svc.stop()  # a stray second yes is a new question, never a second execution
    assert third.heard == "yes" and len(dialogues.agent_calls) == 2
    assert dialogues.executed == [{"kind": "cancel"}]


def test_start_reuses_a_known_conversation_id():
    dialogues = Dialogues()
    cid = dialogues.open(None)
    svc, _, _ = make(dialogues=dialogues)
    assert svc.start(cid) == cid
    assert svc.stop().conversation_id == cid


def test_no_audio_is_written_to_disk(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    before = sorted(os.listdir(tmp_path))
    seen_during_play = []

    class Proc:
        def __init__(self, cmd, **kw):
            seen_during_play.append(os.path.exists(cmd[1]))
            self.returncode = 0

        def poll(self):
            return 0

        def wait(self, timeout=None):
            return 0

        def terminate(self):
            pass
    player = MacPlayer(popen=Proc)
    done = threading.Event()

    def play(audio, stop):
        try:
            player(audio, stop)
        finally:
            done.set()
    said = []

    def fake_say(cmd, capture_output=True, input=None):
        class R:
            returncode, stdout, stderr = 0, b"Stephanie (Enhanced) en_US    # Hello\n", b""
        if cmd[1:3] == ["-v", "?"]:
            return R()
        out = cmd[cmd.index("-o") + 1]
        said.append(os.path.dirname(out).startswith(str(tmp_path)))
        with open(out, "wb") as f:
            f.write(b"AIFF")
        return R()
    svc, _, _ = make(player=play, tts=MacSayTTS({"en": "Stephanie (Enhanced)", "de": "Markus (Enhanced)"},
                                                runner=fake_say))
    svc.start(None)
    svc.stop()
    assert done.wait(2)
    assert said == [True]  # `say` wrote its file into the temporary folder ...
    assert seen_during_play == [True]  # afplay got a real temporary file ...
    assert sorted(os.listdir(tmp_path)) == before  # ... and it is gone afterwards


def test_mac_player_stops_afplay_on_interrupt_and_removes_the_file(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    procs = []

    class Proc:
        def __init__(self, cmd, **kw):
            self.cmd, self.terminated = cmd, False
            procs.append(self)

        def poll(self):
            return 0 if self.terminated else None

        def wait(self, timeout=None):
            return 0

        def terminate(self):
            self.terminated = True
    stop = threading.Event()
    t = threading.Thread(target=MacPlayer(popen=Proc), args=(b"aiff", stop))
    t.start()
    time.sleep(0.05)
    stop.set()
    t.join(2)
    assert not t.is_alive() and procs[0].terminated and procs[0].cmd[0] == "afplay"
    assert os.listdir(tmp_path) == []


def test_importing_the_service_loads_no_audio_libraries():
    import subprocess
    import sys
    code = ("import sys, thesis_agent.voice.service as s; "
            "bad = [m for m in ('pywhispercpp', 'sounddevice', 'numpy') if m in sys.modules]; print(bad)")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.strip()
    assert out == "[]"


def test_all_zero_recording_is_a_microphone_error_and_state_idle():
    # macOS often hands a denied microphone back as pure digital silence instead of raising
    dialogues = Dialogues()
    svc, stt, _ = make(recorder=FakeRecorder(audio=b"\x00\x00" * 16000), dialogues=dialogues)
    svc.start(None)
    with pytest.raises(VoiceDeviceError, match="System Settings > Privacy & Security > Microphone"):
        svc.stop()
    assert svc.status().state == "idle" and stt.calls == [] and dialogues.agent_calls == []


def test_quiet_but_real_recording_is_transcribed():
    svc, stt, _ = make(recorder=FakeRecorder(audio=b"\x05\x00\xfb\xff" * 8000))  # a very quiet room, not zeros
    svc.start(None)
    assert svc.stop().heard == "what solver?" and stt.calls


@pytest.mark.parametrize("junk", ["[BLANK_AUDIO]", "(silence)", " [Music] ", "(music)", "[ Silence ] (Musik)"])
def test_non_speech_tokens_are_reported_as_not_heard(junk):
    dialogues = Dialogues()
    svc, _, _ = make(transcripts=(junk,), dialogues=dialogues)
    svc.start(None)
    result = svc.stop()
    assert result.heard == "" and result.answer["text"] == NOT_HEARD and dialogues.agent_calls == []


def test_speech_with_an_embedded_non_speech_token_keeps_the_speech():
    dialogues = Dialogues()
    svc, _, _ = make(transcripts=("what solver [pause] does paper one use?",), dialogues=dialogues)
    svc.start(None)
    assert svc.stop().heard == "what solver does paper one use?"
    assert dialogues.agent_calls == [("what solver does paper one use?", "en")]
    assert strip_non_speech("(laughs) hello  [Music]") == "hello"


def test_a_broken_model_file_is_unavailable_naming_the_download_script():
    def factory():
        raise RuntimeError("whisper_init_from_file_with_params_no_state: failed to load model")
    svc, _, _ = make(stt_factory=factory)
    svc.start(None)
    with pytest.raises(VoiceUnavailable, match="scripts/download_whisper_model.py"):
        svc.stop()
    assert svc.status().state == "idle"


def test_interrupt_during_the_microphone_open_wait_cancels_start():
    svc_box, release = [], threading.Event()

    class SlowOpen(FakeRecorder):
        def __call__(self, wait_for_stop):
            svc_box[0].interrupt()  # e.g. the page is closed while the microphone is still opening
            release.wait(2)
            return b""
    svc, _, _ = make(recorder=SlowOpen())
    svc._start_wait_s = 0.2
    svc_box.append(svc)
    with pytest.raises(VoiceCancelled, match="^Listening was cancelled.$"):
        svc.start(None)
    release.set()
    assert svc.status().state == "idle"


def test_not_heard_uses_the_conversation_language_and_keeps_the_pending_action():
    def reply(text, lang):
        return AgentReply("Ich kann den Auftrag abbrechen.", PendingAction("den Auftrag abbrechen", {"k": 1}))
    dialogues = Dialogues(reply=reply)
    svc, _, _ = make(transcripts=("Auftrag abbrechen bitte", "[BLANK_AUDIO]"), lang="de", dialogues=dialogues)
    cid = svc.start(None)
    assert svc.stop().answer["pending_action"] == {"description": "den Auftrag abbrechen"}
    wait_idle(svc)
    svc.start(cid)
    result = svc.stop()
    assert result.heard == "" and result.language == "de" and result.answer["language"] == "de"
    assert result.answer["text"] == "Ich habe nichts gehört."
    assert result.answer["pending_action"] == {"description": "den Auftrag abbrechen"}
    assert dialogues.executed == []


def test_start_opens_the_conversation_outside_the_state_lock():
    svc_box, held = [], []

    class Probe(Dialogues):
        def open(self, conversation_id):
            held.append(svc_box[0]._lock.locked())
            return super().open(conversation_id)
    svc, _, _ = make(dialogues=Probe())
    svc_box.append(svc)
    svc.start(None)
    svc.stop()
    assert held and not any(held)


def test_a_very_long_audio_is_played_without_a_timeout_and_still_stops_on_interrupt(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    waits = []

    class Proc:
        def __init__(self, cmd, **kw):
            self.terminated = False
            self.kw = kw
            assert "timeout" not in kw

        def poll(self):
            return 0 if self.terminated else None

        def wait(self, timeout=None):
            waits.append(timeout)
            return 0

        def terminate(self):
            self.terminated = True
    stop = threading.Event()
    t = threading.Thread(target=MacPlayer(popen=Proc), args=(b"x" * 20_000_000, stop))  # minutes of audio
    t.start()
    time.sleep(0.2)
    assert t.is_alive()  # nothing ends the playback by itself
    stop.set()
    t.join(2)
    assert not t.is_alive() and os.listdir(tmp_path) == []
