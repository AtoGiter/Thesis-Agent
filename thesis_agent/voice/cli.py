"""Terminal push-to-talk demo: python -m thesis_agent.voice.cli [--model PATH]"""
from __future__ import annotations

import argparse
import tempfile
from pathlib import Path

from .audio_io import play_audio_file, record_push_to_talk
from .mac_tts import MacSayTTS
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


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--model", type=Path, default=DEFAULT_MODEL_PATH)
    args = ap.parse_args(argv)
    try:
        stt = WhisperCppSTT(args.model)
    except FileNotFoundError as exc:
        print(exc)
        return 1
    session = VoiceSession(stt, MacSayTTS(), demo_agent, demo_execute)
    print("Press Enter and speak, press Enter again to stop (Ctrl-C to quit)")
    try:
        while True:
            session.press()
            print("Listening... (press Enter to stop)")
            audio = record_push_to_talk(16000)
            turn = session.release(audio, 16000)
            print(f"Heard ({turn.language}): {turn.user_text}")
            if turn.audio:
                with tempfile.TemporaryDirectory() as tmp:
                    path = Path(tmp) / "reply.aiff"
                    path.write_bytes(turn.audio)
                    play_audio_file(path)
            session.finish_speaking()
            print(turn.display_text)
            print()
    except KeyboardInterrupt:
        print("\nBye.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
