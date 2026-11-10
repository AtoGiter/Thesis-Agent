from unittest.mock import Mock

import pytest

from thesis_agent.voice.engines import FakeSpeechToText, FakeTextToSpeech, Transcript
from thesis_agent.voice.session import AgentReply, PendingAction, VoiceSession

ACTION = PendingAction("delete note 3", {"id": 3})


def make(transcripts, reply=None, execute=None, **kw):
    agent = Mock(return_value=reply or AgentReply("Hello there."))
    execute = execute or Mock(return_value="Done.")
    tts = FakeTextToSpeech()
    s = VoiceSession(FakeSpeechToText(transcripts), tts, agent, execute, **kw)
    return s, agent, execute, tts


def say(s):
    s.press()
    turn = s.release(b"a")
    s.finish_speaking()
    return turn


def T(text, lang="en"):
    return Transcript(text, lang)


def test_reply_language_follows_spoken_language():
    s, agent, _, tts = make([T("Hallo", "de")])
    turn = say(s)
    agent.assert_called_once_with("Hallo", "de")
    assert tts.calls[-1] == ("Hello there.", "de")
    assert turn.language == "de" and turn.audio == b"de:Hello there."


def test_display_text_is_full_spoken_text_is_short():
    long = "First sentence. " + "word " * 100
    s, *_ = make([T("hi")], AgentReply(long), max_spoken_chars=40)
    turn = say(s)
    assert turn.display_text == long
    assert turn.spoken_text == "First sentence. More on screen."
    assert turn.state_after == "speaking"


def test_data_changing_action_is_not_executed_before_confirmation():
    s, _, execute, _ = make([T("delete it")], AgentReply("I can.", ACTION))
    turn = say(s)
    assert execute.call_count == 0
    assert s.pending == ACTION
    assert turn.spoken_text == "I can. Shall I delete note 3?"


def test_yes_executes_exactly_once():
    s, agent, execute, _ = make([T("delete it"), T("yes")], AgentReply("I can.", ACTION))
    say(s)
    turn = say(s)
    execute.assert_called_once_with(ACTION)
    assert turn.spoken_text == "Done."
    assert s.pending is None
    say(s)
    assert execute.call_count == 1


def test_no_cancels_without_executing():
    s, _, execute, _ = make([T("delete it"), T("no")], AgentReply("I can.", ACTION))
    say(s)
    turn = say(s)
    assert execute.call_count == 0 and s.pending is None
    assert turn.spoken_text == "Okay, cancelled."


def test_unclear_twice_cancels():
    s, _, execute, _ = make([T("delete it"), T("hmm"), T("hmm")], AgentReply("I can.", ACTION))
    say(s)
    assert say(s).spoken_text == "Please say yes or no."
    assert s.pending == ACTION
    assert say(s).spoken_text == "Okay, cancelled."
    assert s.pending is None and execute.call_count == 0


def test_confirmation_utterance_is_not_sent_to_agent():
    s, agent, _, _ = make([T("delete it"), T("yes")], AgentReply("I can.", ACTION))
    say(s)
    before = agent.call_count
    say(s)
    assert agent.call_count == before


def test_empty_transcript_is_not_sent_to_agent():
    s, agent, _, _ = make([T("   ", "de"), T("", "de")], AgentReply("I can.", ACTION))
    assert say(s).spoken_text == "Das habe ich nicht verstanden."
    assert say(s).spoken_text == "Das habe ich nicht verstanden."
    assert agent.call_count == 0


def test_empty_transcript_keeps_pending():
    s, _, _, _ = make([T("go"), T(""), T("yes")], AgentReply("I can.", ACTION))
    say(s)
    assert say(s).spoken_text == "I did not catch that."
    assert s.pending == ACTION


def test_execute_exception_is_spoken_not_raised():
    execute = Mock(side_effect=RuntimeError("boom"))
    s, _, _, _ = make([T("go"), T("yes")], AgentReply("I can.", ACTION), execute)
    say(s)
    turn = say(s)
    assert execute.call_count == 1 and s.pending is None
    assert "wrong" in turn.spoken_text


def test_press_while_speaking_interrupts():
    s, *_ = make([T("hi")])
    s.press()
    s.release(b"a")
    assert s.state == "speaking"
    s.press()
    assert s.state == "idle" and s.last_interrupted is True


def test_press_ignored_when_not_idle():
    s, *_ = make([T("hi")])
    s.press()
    s.press()
    assert s.state == "listening"


def test_release_without_press_raises():
    s, *_ = make([T("hi")])
    with pytest.raises(RuntimeError):
        s.release(b"a")


def test_german_confirmation_flow_end_to_end():
    s, _, execute, _ = make([T("Lösche es", "de"), T("Ja", "de")], AgentReply("Das geht.", ACTION))
    turn = say(s)
    assert turn.spoken_text == "Das geht. Soll ich delete note 3?"
    turn = say(s)
    assert execute.call_count == 1 and turn.language == "de"


@pytest.mark.parametrize("lang,question", [("en", "Shall I delete note 3?"), ("de", "Soll ich delete note 3?")])
def test_confirmation_question_survives_shortening(lang, question):
    long = "Sentence one. " + "word " * 100
    s, *_ = make([T("go", lang)], AgentReply(long, ACTION), max_spoken_chars=60)
    turn = say(s)
    assert turn.spoken_text.startswith("Sentence one.")
    assert turn.spoken_text.endswith(question)
    assert question in turn.spoken_text
    assert turn.display_text.startswith(long)


def test_stt_failure_does_not_wedge_session():
    s, *_ = make([T("hi")])
    s._stt = Mock(transcribe=Mock(side_effect=OSError("mic")))
    s.press()
    with pytest.raises(OSError):
        s.release(b"a")
    assert s.state == "idle"
    s.press()
    assert s.state == "listening"


def test_agent_failure_clears_pending_and_never_executes():
    s, agent, execute, _ = make([T("go")])
    agent.side_effect = RuntimeError("llm")
    s.press()
    with pytest.raises(RuntimeError):
        s.release(b"a")
    assert s.pending is None and s.state == "idle"
    assert execute.call_count == 0


def test_error_while_pending_disarms_action():
    s, _, execute, _ = make([T("go"), T("yes")], AgentReply("I can.", ACTION))
    say(s)
    assert s.pending == ACTION
    s._stt = Mock(transcribe=Mock(side_effect=OSError("mic")))
    s.press()
    with pytest.raises(OSError):
        s.release(b"a")
    assert s.pending is None and s.state == "idle"
    assert execute.call_count == 0


def test_tts_failure_while_asking_clears_pending():
    s, _, execute, _ = make([T("go")], AgentReply("I can.", ACTION))
    s._tts = Mock(speak=Mock(side_effect=OSError("speaker")))
    s.press()
    with pytest.raises(OSError):
        s.release(b"a")
    assert s.pending is None and s.state == "idle"
    assert execute.call_count == 0


@pytest.mark.parametrize("lang,question", [("en", "Shall I do that?"), ("de", "Soll ich das tun?")])
def test_empty_description_falls_back_to_generic_question(lang, question):
    s, *_ = make([T("go", lang)], AgentReply("Ok.", PendingAction("", {})))
    assert say(s).spoken_text.endswith(question)


# ---- V2: handle_text (shared by voice and typing) ----

def typed(s, text, lang="en"):
    turn = s.handle_text(text, lang)
    s.finish_speaking()
    return turn


def test_handle_text_runs_the_same_confirmation_rules_as_release():
    s, _, execute, _ = make([], AgentReply("I can.", ACTION))
    turn = typed(s, "delete it")
    assert turn.spoken_text == "I can. Shall I delete note 3?"
    assert execute.call_count == 0
    assert typed(s, "yes").spoken_text == "Done."
    execute.assert_called_once_with(ACTION)
    # no / don't cancel
    for no in ("no", "don't"):
        s, _, execute, _ = make([], AgentReply("I can.", ACTION))
        typed(s, "delete it")
        assert typed(s, no).spoken_text == "Okay, cancelled."
        assert s.pending is None and execute.call_count == 0
    # unclear twice cancels
    s, _, execute, _ = make([], AgentReply("I can.", ACTION))
    typed(s, "delete it")
    assert typed(s, "banana").spoken_text == "Please say yes or no."
    assert typed(s, "banana").spoken_text == "Okay, cancelled."
    assert s.pending is None and execute.call_count == 0
    # empty text
    assert typed(s, "   ").spoken_text == "I did not catch that."


def test_release_is_stt_plus_handle_text():
    s, agent, _, tts = make([T("Hallo", "de")])
    s.press()
    turn = s.release(b"a")
    agent.assert_called_once_with("Hallo", "de")
    assert turn.user_text == "Hallo" and turn.language == "de"
    assert turn.audio == b"de:Hello there." and turn.state_after == "speaking"


def test_handle_text_without_tts_returns_no_audio():
    agent = Mock(return_value=AgentReply("Hello there."))
    s = VoiceSession(None, None, agent, Mock())
    turn = s.handle_text("hi", "en")
    assert turn.audio == b"" and turn.display_text == "Hello there."


@pytest.mark.parametrize("lang,more", [("en", "More on screen."), ("de", "Mehr auf dem Bildschirm.")])
def test_session_default_is_unlimited_and_a_cap_cuts_at_a_sentence(lang, more):
    sent = "This sentence is exactly fifty characters long, ok. "
    long = (sent * 60).strip()
    s, *_ = make([T("hi", lang)], AgentReply(long))
    assert say(s).spoken_text == long
    s, *_ = make([T("hi", lang)], AgentReply(long), max_spoken_chars=700)
    out = say(s).spoken_text
    assert len(out) <= 700 and out.endswith(more) and out[: -len(more)].rstrip().endswith(".")


def test_session_unlimited_speaks_a_long_answer_and_the_whole_question():
    long = ("A long sentence about nothing much. " * 100).strip()
    s, *_ = make([T("go")], AgentReply(long, ACTION))
    assert say(s).spoken_text == long + " Shall I delete note 3?"


def test_session_limit_follows_the_argument_and_question_stays_whole():
    sent = "This sentence is exactly fifty characters long, ok. "
    s, *_ = make([T("go")], AgentReply(sent * 12, ACTION), max_spoken_chars=150)
    out = say(s).spoken_text
    assert out.endswith("Shall I delete note 3?") and out.count("More on screen.") == 1
    assert len(out.split(" Shall I")[0]) <= 150
