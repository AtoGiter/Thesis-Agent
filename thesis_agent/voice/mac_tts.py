from __future__ import annotations

import re
import subprocess
import tempfile
from pathlib import Path


def resolve_voices(env, flag_en: str | None, flag_de: str | None) -> dict[str, str]:
    """Voice names: command-line flag, then environment variable, then the default."""
    defaults = MacSayTTS.DEFAULT_VOICES
    return {
        "en": flag_en or env.get("THESIS_VOICE_EN") or defaults["en"],
        "de": flag_de or env.get("THESIS_VOICE_DE") or defaults["de"],
    }


class MacSayTTS:
    """Text to speech with the macOS `say` command. Returns AIFF file bytes."""

    DEFAULT_VOICES = {"en": "Stephanie (Enhanced)", "de": "Markus (Enhanced)"}

    def __init__(self, voices: dict[str, str] | None = None, runner=subprocess.run):
        self._voices = dict(voices or self.DEFAULT_VOICES)
        self._runner = runner
        self._installed: set[str] = set()

    def _check_voice_installed(self, voice: str) -> None:
        # `say` silently uses the default voice for an unknown name (exit 0), so ask for the list.
        if voice in self._installed:
            return
        result = self._runner(["say", "-v", "?"], capture_output=True)
        listing = (result.stdout or b"").decode(errors="replace")
        if result.returncode == 0 and listing.strip():
            if not any(re.match(re.escape(voice) + r"\s", line) for line in listing.splitlines()):
                raise RuntimeError(
                    f'The voice "{voice}" is not installed. Run "say -v \'?\'" to see the installed '
                    "voices, or download it in System Settings > Accessibility > Spoken Content > "
                    "System Voice > Manage Voices.")
        self._installed.add(voice)

    def build_command(self, text: str, language: str, out_path: Path) -> list[str]:
        voice = self._voices.get(language) or self._voices.get("en") or self.DEFAULT_VOICES["en"]
        # the text goes in on stdin (`-f -`): no limit on its length from the argument size of a command
        return ["say", "-v", voice, "-o", str(out_path), "-f", "-"]

    def speak(self, text: str, language: str) -> bytes:
        if not text.strip():
            return b""
        self._check_voice_installed(self.build_command(text, language, Path("x"))[2])
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "speech.aiff"
            result = self._runner(self.build_command(text, language, out), input=text.encode("utf-8"),
                                  capture_output=True)
            if result.returncode != 0:
                detail = (result.stderr or b"").decode(errors="replace").strip()
                raise RuntimeError(
                    "The Mac could not speak this text with the `say` command"
                    + (f" ({detail})." if detail else ".")
                    + " Check that the voice is installed in System Settings > Accessibility > Spoken Content."
                )
            return out.read_bytes()
