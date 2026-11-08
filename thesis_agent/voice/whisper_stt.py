from __future__ import annotations

from pathlib import Path

from .audio_io import pcm16_to_float32
from .engines import Transcript, strip_non_speech

DEFAULT_MODEL_PATH = Path.home() / ".thesis-agent" / "models" / "ggml-large-v3-turbo-q5_0.bin"


class WhisperCppSTT:
    """Speech to text with whisper.cpp (via pywhispercpp). Language is auto-detected unless a hint ("en"/"de",
    the panel's language knob) is given; then that language is used and no detection runs.

    Only German and English are supported by the voice session: any other
    detected language is reported as "en".
    """

    def __init__(self, model_path: Path = DEFAULT_MODEL_PATH, *, n_threads: int = 4):
        model_path = Path(model_path)
        if not model_path.exists():
            raise FileNotFoundError(
                f"The speech model file was not found at {model_path}. "
                "Download it once by running: python scripts/download_whisper_model.py"
            )
        from pywhispercpp.model import Model

        self._model = Model(str(model_path), n_threads=n_threads, print_progress=False, redirect_whispercpp_logs_to=None,
                            print_realtime=False, print_timestamps=False)

    def transcribe(self, audio: bytes, sample_rate: int, language: str | None = None) -> Transcript:
        if sample_rate != 16000:
            raise ValueError(f"The speech model needs 16000 Hz audio, but got {sample_rate} Hz.")
        if not audio:
            return Transcript("", language if language in ("en", "de") else "en")
        samples = pcm16_to_float32(audio)
        if language not in ("en", "de"):
            (detected, _prob), _all = self._model.auto_detect_language(samples)
            language = "de" if detected == "de" else "en"
        segments = self._model.transcribe(samples, language=language)
        text = strip_non_speech(" ".join(s.text.strip() for s in segments))
        return Transcript(text, language)
