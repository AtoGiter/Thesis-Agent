import subprocess

import pytest

from thesis_agent.voice import cli
from thesis_agent.voice.engines import Transcript


class PortAudioError(Exception):
    pass


def test_explain_error_for_each_class():
    assert "microphone" in cli.explain_error(PortAudioError("x")).lower()
    assert "Privacy & Security" in cli.explain_error(PortAudioError("x"))
    assert "speak" in cli.explain_error(subprocess.CalledProcessError(1, "say")).lower()
    assert "sound" in cli.explain_error(FileNotFoundError("afplay")).lower()
    assert "x" in cli.explain_error(RuntimeError("x"))
    assert cli.explain_error(ValueError("boom"))


def test_is_device_error():
    assert cli.is_device_error(PortAudioError("x"))
    assert not cli.is_device_error(RuntimeError("x"))


class SpySession:
    def __init__(self):
        self.calls = []

    def press(self):
        self.calls.append("press")


def test_empty_recording_says_nothing_heard_and_skips_session(capsys):
    session = SpySession()
    cli.run_turn(session, record=lambda: b"", play=lambda b: None)
    assert "I did not hear anything." in capsys.readouterr().out
    assert session.calls == []


def test_recording_error_is_one_plain_line(capsys):
    def record():
        raise OSError("no device")
    with pytest.raises(cli.DeviceError):
        cli.run_turn(SpySession(), record=record, play=lambda b: None)
    out = capsys.readouterr().out
    assert "Privacy & Security" in out


def test_real_style_portaudio_error_ends_loop_with_hint(capsys):
    def record():
        raise PortAudioError("Error opening InputStream")  # derives from Exception only
    with pytest.raises(cli.DeviceError):
        cli.run_turn(SpySession(), record=record, play=lambda b: None)
    out = capsys.readouterr().out
    assert "microphone could not be used" in out
    assert "Privacy & Security" in out


def test_other_recording_error_continues_the_loop(capsys):
    def record():
        raise ValueError("odd")
    cli.run_turn(SpySession(), record=record, play=lambda b: None)  # does not raise
    assert "went wrong" in capsys.readouterr().out


def _delete_session(executed):
    from thesis_agent.voice.engines import FakeSpeechToText, FakeTextToSpeech
    from thesis_agent.voice.session import VoiceSession

    stt = FakeSpeechToText([Transcript("delete note 3", "en"), Transcript("yes", "en")])
    return VoiceSession(stt, FakeTextToSpeech(), cli.demo_agent,
                        lambda action: executed.append(action) or "done")


def test_playback_failure_prints_the_question_before_failing(capsys):
    session = _delete_session([])

    def play(data):
        raise RuntimeError("afplay broke")

    cli.run_turn(session, record=lambda: b"\x01\x00" * 10, play=play)
    out = capsys.readouterr().out
    assert "Shall I delete note 3?" in out


def test_playback_failure_disarms_pending_action(capsys):
    executed = []
    session = _delete_session(executed)

    def play(data):
        raise RuntimeError("afplay broke")

    cli.run_turn(session, record=lambda: b"\x01\x00" * 10, play=play)
    assert session.pending is None
    cli.run_turn(session, record=lambda: b"\x01\x00" * 10, play=lambda b: None)
    assert executed == []
