import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from thesis_agent.voice.whisper_stt import DEFAULT_MODEL_PATH, WhisperCppSTT

needs_model = pytest.mark.skipif(not DEFAULT_MODEL_PATH.exists(), reason="Whisper model not downloaded")


def test_missing_model_gives_plain_message_naming_the_download_script(tmp_path):
    with pytest.raises(FileNotFoundError, match="download_whisper_model.py"):
        WhisperCppSTT(tmp_path / "nope.bin")


@pytest.fixture(scope="module")
def stt():
    return WhisperCppSTT()


def _pcm_of(voice, sentence):
    with tempfile.TemporaryDirectory() as d:
        aiff, wav = Path(d) / "a.aiff", Path(d) / "a.wav"
        subprocess.run(["say", "-v", voice, "-o", str(aiff), "--", sentence], check=True)
        subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", str(aiff), str(wav)], check=True)
        return wav.read_bytes()[44:]  # skip the 44-byte WAV header


@needs_model
def test_wrong_sample_rate_raises(stt):
    with pytest.raises(ValueError, match="16000"):
        stt.transcribe(b"\x00\x00" * 10, 44100)


@needs_model
def test_empty_audio_returns_empty_transcript(stt):
    t = stt.transcribe(b"", 16000)
    assert (t.text, t.language) == ("", "en")


@needs_model
@pytest.mark.skipif(shutil.which("say") is None, reason="say missing")
def test_german_sentence_round_trip(stt):
    t = stt.transcribe(_pcm_of("Anna", "Welcher Solver wird im Paper fünf verwendet"), 16000)
    print("DE:", t)
    assert t.language == "de" and "solver" in t.text.lower()


@needs_model
@pytest.mark.skipif(shutil.which("say") is None, reason="say missing")
def test_english_sentence_round_trip(stt):
    t = stt.transcribe(_pcm_of("Daniel", "Which solver does paper five use"), 16000)
    print("EN:", t)
    assert t.language == "en" and "solver" in t.text.lower()
