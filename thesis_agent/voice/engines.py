from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Transcript:
    text: str
    language: str  # "en" or "de"


class SpeechToText(Protocol):
    def transcribe(self, audio: bytes, sample_rate: int) -> Transcript: ...


class TextToSpeech(Protocol):
    def speak(self, text: str, language: str) -> bytes: ...


class FakeSpeechToText:
    def __init__(self, transcripts: list[Transcript]):
        self._transcripts = list(transcripts)
        self._next = 0
        self.calls: list[tuple[bytes, int]] = []

    def transcribe(self, audio: bytes, sample_rate: int) -> Transcript:
        self.calls.append((audio, sample_rate))
        i = min(self._next, len(self._transcripts) - 1)
        self._next += 1
        return self._transcripts[i]


class FakeTextToSpeech:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def speak(self, text: str, language: str) -> bytes:
        self.calls.append((text, language))
        return f"{language}:{text}".encode()
