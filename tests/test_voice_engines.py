from thesis_agent.voice.engines import FakeSpeechToText, FakeTextToSpeech, Transcript


def test_fake_stt_returns_in_order_and_repeats_last():
    a, b = Transcript("one", "en"), Transcript("zwei", "de")
    stt = FakeSpeechToText([a, b])
    assert [stt.transcribe(b"x", 16000) for _ in range(3)] == [a, b, b]
    assert stt.calls == [(b"x", 16000)] * 3


def test_fake_tts_records_language():
    tts = FakeTextToSpeech()
    assert tts.speak("hallo", "de") == b"de:hallo"
    assert tts.calls == [("hallo", "de")]
