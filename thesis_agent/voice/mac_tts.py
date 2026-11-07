from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path


class MacSayTTS:
    """Text to speech with the macOS `say` command. Returns AIFF file bytes."""

    DEFAULT_VOICES = {"en": "Daniel", "de": "Anna"}

    def __init__(self, voices: dict[str, str] | None = None, runner=subprocess.run):
        self._voices = dict(voices or self.DEFAULT_VOICES)
        self._runner = runner

    def build_command(self, text: str, language: str, out_path: Path) -> list[str]:
        voice = self._voices.get(language) or self._voices.get("en") or self.DEFAULT_VOICES["en"]
        return ["say", "-v", voice, "-o", str(out_path), "--", text]

    def speak(self, text: str, language: str) -> bytes:
        if not text.strip():
            return b""
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "speech.aiff"
            result = self._runner(self.build_command(text, language, out), capture_output=True)
            if result.returncode != 0:
                detail = (result.stderr or b"").decode(errors="replace").strip()
                raise RuntimeError(
                    "The Mac could not speak this text with the `say` command"
                    + (f" ({detail})." if detail else ".")
                    + " Check that the voice is installed in System Settings > Accessibility > Spoken Content."
                )
            return out.read_bytes()
