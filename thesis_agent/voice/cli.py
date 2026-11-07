"""Terminal push-to-talk demo: python -m thesis_agent.voice.cli [--model PATH]"""
from __future__ import annotations

import argparse
import os
import subprocess
import tempfile
from pathlib import Path

from .audio_io import play_audio_file, record_push_to_talk
from .mac_tts import MacSayTTS, resolve_voices
from .session import AgentReply, PendingAction, VoiceSession
from .whisper_stt import DEFAULT_MODEL_PATH, WhisperCppSTT


def demo_agent(text: str, language: str) -> AgentReply:
    """A tiny stand-in agent: echoes the text, proposes a (fake) delete on request."""
    lowered = text.lower()
    reply = f"You said: {text}" if language == "en" else f"Du hast gesagt: {text}"
    if "delete" in lowered or "lösch" in lowered:
        description = "delete note 3" if language == "en" else "Notiz 3 löschen"
        return AgentReply(reply, PendingAction(description, {"note": 3}))
    return AgentReply(reply)


def demo_execute(action: PendingAction) -> str:
    print("(demo) would delete note 3")
    return "Done (demo only, nothing was changed)."


class DeviceError(Exception):
    """The microphone could not be used; retrying will not help."""


def is_device_error(exc: BaseException) -> bool:
    return type(exc).__name__ == "PortAudioError"


MIC_HINT = ("Check System Settings > Privacy & Security > Microphone and allow the Terminal app.")


def explain_error(exc: BaseException) -> str:
    """One plain-English line for an error."""
    if is_device_error(exc):
        return f"The microphone could not be used. {MIC_HINT}"
    if isinstance(exc, subprocess.CalledProcessError):
        return "The Mac could not speak the answer."
    if isinstance(exc, FileNotFoundError):
        return "A macOS sound tool was not found, so the answer could not be played."
    if isinstance(exc, RuntimeError):
        return f"Something went wrong: {exc}"
    return f"Something unexpected went wrong ({type(exc).__name__}: {exc})."


NO_KEYBOARD_MESSAGE = ("No keyboard is attached to this window, so I cannot wait for Enter. "
                       "Open the Terminal app and run the demo there.")


class NoKeyboardError(Exception):
    """input() hit end-of-file: there is no keyboard to wait on."""


MAX_ERRORS_IN_A_ROW = 3


def run_turn(session, record, play) -> bool:
    """One push-to-talk round. Errors are printed as one plain line and the loop goes on,
    except a microphone failure, which raises DeviceError (retrying a denied mic is pointless)."""
    try:
        audio = record()
    except EOFError as exc:
        print(NO_KEYBOARD_MESSAGE)
        raise NoKeyboardError() from exc
    except Exception as exc:  # not BaseException: Ctrl-C must still reach main()
        print(explain_error(exc))
        if is_device_error(exc) or isinstance(exc, OSError):
            print(MIC_HINT)
            raise DeviceError() from exc
        return False
    if not audio:
        print("I did not hear anything.")
        return True
    try:
        session.press()
        turn = session.release(audio, 16000)
        if not turn.user_text:
            print("I did not hear anything.")
            session.finish_speaking()
            return True
        print(f"Heard ({turn.language}): {turn.user_text}")
        print(turn.display_text)  # show the answer (and any question) before playback can fail
        if turn.audio:
            play(turn.audio)
        session.finish_speaking()
        print()
        return True
    except KeyboardInterrupt:
        raise
    except EOFError as exc:
        print(NO_KEYBOARD_MESSAGE)
        raise NoKeyboardError() from exc
    except Exception as exc:
        session.state = "idle"
        session.pending = None  # never leave an action armed after a failed turn
        print(explain_error(exc))
        return False


def run_loop(session, record, play, turn=run_turn) -> int:
    """Run turns until Ctrl-C (0), a microphone failure (1), too many errors (1) or no keyboard (2)."""
    errors_in_a_row = 0
    try:
        while True:
            try:
                ok = turn(session, record, play)
            except DeviceError:
                return 1
            except NoKeyboardError:
                return 2
            errors_in_a_row = 0 if ok else errors_in_a_row + 1
            if errors_in_a_row >= MAX_ERRORS_IN_A_ROW:
                print("Too many errors in a row, stopping.")
                return 1
    except KeyboardInterrupt:
        print("\nBye.")
        return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--model", type=Path, default=DEFAULT_MODEL_PATH)
    ap.add_argument("--voice-en", help="English voice name (see `say -v '?'`)")
    ap.add_argument("--voice-de", help="German voice name (see `say -v '?'`)")
    args = ap.parse_args(argv)
    try:
        stt = WhisperCppSTT(args.model)
    except FileNotFoundError as exc:
        print(exc)
        return 1
    session = VoiceSession(stt, MacSayTTS(resolve_voices(os.environ, args.voice_en, args.voice_de)), demo_agent, demo_execute)

    def record() -> bytes:
        print("Listening... press Enter, speak, press Enter again to stop")
        return record_push_to_talk(16000)

    def play(data: bytes) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "reply.aiff"
            path.write_bytes(data)
            play_audio_file(path)

    print("Press Enter and speak, press Enter again to stop (Ctrl-C to quit)")
    return run_loop(session, record, play)


if __name__ == "__main__":
    raise SystemExit(main())
