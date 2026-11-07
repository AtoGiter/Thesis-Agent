import shutil
import subprocess
from pathlib import Path

import pytest

from thesis_agent.voice.mac_tts import MacSayTTS


def test_build_command_german_uses_anna_english_uses_daniel():
    tts = MacSayTTS()
    out = Path("/tmp/x.aiff")
    assert tts.build_command("Hallo", "de", out) == ["say", "-v", "Anna", "-o", str(out), "--", "Hallo"]
    assert tts.build_command("Hello", "en", out)[2] == "Daniel"


def test_unknown_language_falls_back_to_english_voice():
    assert MacSayTTS().build_command("Bonjour", "fr", Path("/tmp/x.aiff"))[2] == "Daniel"


def test_empty_text_returns_empty_bytes_without_running():
    def runner(*a, **k):
        raise AssertionError("must not run")
    assert MacSayTTS(runner=runner).speak("   ", "en") == b""


def test_nonzero_exit_raises_plain_runtime_error():
    def runner(cmd, **k):
        return subprocess.CompletedProcess(cmd, 1, stdout=b"", stderr=b"voice not found")
    with pytest.raises(RuntimeError, match="could not speak"):
        MacSayTTS(runner=runner).speak("Hello", "en")


@pytest.mark.skipif(shutil.which("say") is None, reason="macOS say not available")
def test_speak_real_say_returns_aiff_bytes():
    assert MacSayTTS().speak("Hello", "en").startswith(b"FORM")
