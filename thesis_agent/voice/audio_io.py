from __future__ import annotations

import subprocess
import threading
from pathlib import Path
from typing import Callable

import numpy as np


def pcm16_to_float32(pcm: bytes) -> np.ndarray:
    """Little-endian 16-bit mono PCM -> float32 samples in [-1, 1]."""
    if len(pcm) % 2:
        raise ValueError("Audio data has an odd number of bytes, so it is not 16-bit audio.")
    return np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0


def float32_to_pcm16(samples: np.ndarray) -> bytes:
    """float32 samples -> little-endian 16-bit PCM (values outside [-1, 1] are clipped)."""
    clipped = np.clip(np.asarray(samples, dtype=np.float32), -1.0, 1.0)
    return np.clip((clipped * 32768.0).round(), -32768, 32767).astype("<i2").tobytes()


def _import_sounddevice():
    try:
        import sounddevice
    except ImportError as exc:
        raise RuntimeError(
            "The microphone library is not installed. Run: pip install -e \".[voice]\""
        ) from exc
    return sounddevice


def _wait_for_enter() -> None:
    input()


def record_push_to_talk(sample_rate: int = 16000, *, start: Callable[[], None] | None = None,
                        stop: Callable[[], None] | None = None, max_seconds: float = 60.0) -> bytes:
    """Record mono 16-bit audio from the default microphone.

    `start` and `stop` block until the user presses Enter (default: input()).
    Recording ends when `stop` returns or after `max_seconds`, whichever is first.
    """
    sd = _import_sounddevice()
    start = start or _wait_for_enter
    stop = stop or _wait_for_enter
    max_bytes = int(max_seconds * sample_rate) * 2
    chunks: list[bytes] = []
    size = 0
    lock = threading.Lock()

    def on_audio(indata, frames, time_info, status) -> None:
        nonlocal size
        data = np.asarray(indata, dtype="<i2").tobytes()
        with lock:
            room = max_bytes - size
            if room <= 0:
                return
            data = data[:room]
            chunks.append(data)
            size += len(data)

    start()
    done = threading.Event()
    stop_error: list[BaseException] = []

    def wait_for_stop() -> None:
        try:
            stop()
        except BaseException as exc:  # hand it to the caller, e.g. EOFError with no keyboard
            stop_error.append(exc)
        finally:
            done.set()

    with sd.InputStream(samplerate=sample_rate, channels=1, dtype="int16",
                        blocksize=sample_rate // 10, callback=on_audio):
        threading.Thread(target=wait_for_stop, daemon=True).start()
        done.wait(timeout=max_seconds)
    if stop_error:
        raise stop_error[0]
    with lock:
        return b"".join(chunks)


def play_audio_file(path: Path) -> None:
    """Play a sound file with the macOS `afplay` tool."""
    result = subprocess.run(["afplay", str(path)], capture_output=True)
    if result.returncode != 0:
        raise RuntimeError("Could not play the sound with afplay (macOS built-in player).")
