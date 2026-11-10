import shutil
import subprocess
from pathlib import Path

import pytest

from thesis_agent.voice.mac_tts import MacSayTTS, resolve_voices


def test_build_command_german_uses_markus_english_uses_stephanie():
    tts = MacSayTTS()
    out = Path("/tmp/x.aiff")
    assert tts.build_command("Hallo", "de", out) == ["say", "-v", "Markus (Enhanced)", "-o", str(out), "-f", "-"]
    assert tts.build_command("Hello", "en", out) == ["say", "-v", "Stephanie (Enhanced)", "-o", str(out), "-f", "-"]


def test_unknown_language_falls_back_to_english_voice():
    assert MacSayTTS().build_command("Bonjour", "fr", Path("/tmp/x.aiff"))[2] == "Stephanie (Enhanced)"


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


def test_default_voices_are_stephanie_and_markus():
    assert MacSayTTS.DEFAULT_VOICES == {"en": "Stephanie (Enhanced)", "de": "Markus (Enhanced)"}


def test_resolve_voices_defaults():
    assert resolve_voices({}, None, None) == MacSayTTS.DEFAULT_VOICES


def test_resolve_voices_env_overrides_default_and_empty_env_is_ignored():
    env = {"THESIS_VOICE_EN": "Daniel", "THESIS_VOICE_DE": ""}
    assert resolve_voices(env, None, None) == {"en": "Daniel", "de": "Markus (Enhanced)"}


def test_resolve_voices_flag_overrides_env():
    env = {"THESIS_VOICE_EN": "Daniel", "THESIS_VOICE_DE": "Anna"}
    assert resolve_voices(env, "Samantha", None) == {"en": "Samantha", "de": "Anna"}


def test_missing_voice_gives_plain_message():
    def runner(cmd, **k):
        if "?" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout=b"Daniel   en_GB    # Hello\n", stderr=b"")
        raise AssertionError("must not speak with a missing voice")
    with pytest.raises(RuntimeError) as err:
        MacSayTTS(voices={"en": "Nobody (Enhanced)"}, runner=runner).speak("Hi", "en")
    assert str(err.value).startswith('The voice "Nobody (Enhanced)" is not installed.')
    assert "say -v '?'" in str(err.value) and "Manage Voices" in str(err.value)


@pytest.mark.skipif(shutil.which("say") is None, reason="macOS say not available")
def test_real_say_with_nonexistent_voice_gives_plain_message():
    with pytest.raises(RuntimeError, match="is not installed"):
        MacSayTTS(voices={"en": "NoSuchVoiceAnywhere"}).speak("Hello", "en")


def _installed(name):
    if shutil.which("say") is None:
        return False
    out = subprocess.run(["say", "-v", "?"], capture_output=True, text=True).stdout
    return any(line.startswith(name + " ") for line in out.splitlines())


@pytest.mark.skipif(not _installed("Stephanie (Enhanced)"), reason="voice not installed")
def test_real_stephanie_returns_aiff_bytes():
    assert MacSayTTS().speak("Hello", "en").startswith(b"FORM")


@pytest.mark.skipif(not _installed("Markus (Enhanced)"), reason="voice not installed")
def test_real_markus_returns_aiff_bytes():
    assert MacSayTTS().speak("Hallo", "de").startswith(b"FORM")


def test_very_long_text_goes_in_on_stdin_without_a_timeout():
    seen = {}

    def runner(cmd, **k):
        class R:
            returncode, stdout, stderr = 0, b"Stephanie (Enhanced) en_US    # Hello\n", b""
        if cmd[1:3] == ["-v", "?"]:
            return R()
        seen.update(cmd=cmd, kw=k)
        with open(cmd[cmd.index("-o") + 1], "wb") as f:
            f.write(b"AIFF")
        return R()
    text = "Ein sehr langer Satz. " * 20000  # over 400 000 characters
    assert MacSayTTS(runner=runner).speak(text, "en") == b"AIFF"
    assert sum(len(c) for c in seen["cmd"]) < 200 and seen["kw"]["input"] == text.encode("utf-8")
    assert "timeout" not in seen["kw"]
