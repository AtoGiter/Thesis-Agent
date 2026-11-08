from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import re

from thesis_agent.core.limits import DEFAULT_VOICE_MAX_SPOKEN_CHARS

from .confirm import _MAX_WORDS, _NO, _YES, parse_confirmation, shorten
from .engines import SpeechToText, TextToSpeech


@dataclass(frozen=True)
class PendingAction:
    """A data-changing action awaiting confirmation.

    description is a short verb phrase in the conversation language, e.g.
    "delete note 3" / "Notiz 3 löschen"; it is spoken as "Shall I {description}?".
    """

    description: str
    payload: dict


@dataclass(frozen=True)
class AgentReply:
    text: str
    pending_action: PendingAction | None = None
    spoken: str | None = None  # a ready short version for speech; default is `text` shortened


AgentFn = Callable[[str, str], AgentReply]
ExecuteFn = Callable[[PendingAction], str]


@dataclass(frozen=True)
class VoiceTurn:
    user_text: str
    language: str
    display_text: str
    spoken_text: str
    audio: bytes
    state_after: str


_MESSAGES = {
    "en": {
        "ask": "Shall I {description}?",
        "more": "More on screen.",
        "ask_generic": "Shall I do that?",
        "cancelled": "Okay, cancelled.",
        "repeat": "Please say yes or no.",
        "empty": "I did not catch that.",
        "failed": "Sorry, something went wrong. The action was not completed.",
        "dropped": "Okay, I will not {description}.",
    },
    "de": {
        "ask": "Soll ich {description}?",
        "more": "Mehr auf dem Bildschirm.",
        "ask_generic": "Soll ich das tun?",
        "cancelled": "Okay, abgebrochen.",
        "repeat": "Bitte sagen Sie ja oder nein.",
        "empty": "Das habe ich nicht verstanden.",
        "failed": "Entschuldigung, es ist etwas schiefgelaufen. Die Aktion wurde nicht ausgeführt.",
        "dropped": "Okay, abgebrochen: {description}.",
    },
}


class VoiceSession:
    def __init__(self, stt: SpeechToText | None, tts: TextToSpeech | None, agent: AgentFn,
                 execute: ExecuteFn, *, max_spoken_chars: int = DEFAULT_VOICE_MAX_SPOKEN_CHARS):
        self._stt = stt
        self._tts = tts
        self._agent = agent
        self._execute = execute
        self._max_spoken_chars = max_spoken_chars
        self.state = "idle"
        self.pending: PendingAction | None = None
        self.last_interrupted = False
        self._unclear_count = 0

    def press(self) -> None:
        if self.state == "idle":
            self.state = "listening"
        elif self.state == "speaking":
            self.interrupt()

    def release(self, audio: bytes, sample_rate: int = 16000) -> VoiceTurn:
        if self.state != "listening":
            raise RuntimeError("release() called while not listening")
        self.state = "thinking"
        try:
            transcript = self._stt.transcribe(audio, sample_rate)
        except Exception:
            self.state = "idle"
            self.pending = None
            raise
        language = transcript.language if transcript.language in _MESSAGES else "en"
        return self.handle_text(transcript.text, language)

    def handle_text(self, text: str, language: str) -> VoiceTurn:
        """Everything after speech-to-text; also the entry point for typed input."""
        language = language if language in _MESSAGES else "en"
        self.state = "thinking"
        try:
            user_text = text.strip()
            if not user_text:
                display = spoken = _MESSAGES[language]["empty"]
            elif self.pending is not None and _new_topic(user_text):
                display, spoken = self._drop_and_answer(user_text, language)
            elif self.pending is not None:
                display = self._handle_confirmation(user_text, language)
                spoken = self._shorten(display, language)
            else:
                display, spoken = self._handle_agent(user_text, language)
            return self._speak(user_text, language, display, spoken)
        except Exception:
            # never stay wedged, never leave an action armed the user may not have heard about
            self.state = "idle"
            self.pending = None
            raise

    def finish_speaking(self) -> None:
        if self.state == "speaking":
            self.state = "idle"

    def interrupt(self) -> None:
        if self.state == "speaking":
            self.state = "idle"
            self.last_interrupted = True

    def _shorten(self, text: str, language: str) -> str:
        return shorten(text, self._max_spoken_chars, _MESSAGES[language]["more"])

    def _speak(self, user_text: str, language: str, display: str, spoken: str) -> VoiceTurn:
        audio = self._tts.speak(spoken, language) if self._tts is not None else b""
        self.state = "speaking"
        self.last_interrupted = False
        return VoiceTurn(user_text, language, display, spoken, audio, self.state)

    def _handle_agent(self, user_text: str, language: str) -> tuple[str, str]:
        reply = self._agent(user_text, language)
        spoken_text = self._shorten(reply.text if reply.spoken is None else reply.spoken, language)
        if reply.pending_action is None:
            return reply.text, spoken_text
        self.pending = reply.pending_action
        self._unclear_count = 0
        description = reply.pending_action.description.strip()
        messages = _MESSAGES[language]
        question = (messages["ask"].format(description=description) if description
                    else messages["ask_generic"])
        # shorten only the agent text: the question must always be spoken in full
        return _join(reply.text, question), _join(spoken_text, question)

    def _drop_and_answer(self, user_text: str, language: str) -> tuple[str, str]:
        """A real question while an action waits: the action is dropped (said aloud) and the question answered."""
        note = _MESSAGES[language]["dropped"].format(description=self.pending.description.strip())
        self.pending = None
        display, spoken = self._handle_agent(user_text, language)
        spoken = _join(note, spoken)
        if self.pending is None:  # a new question to confirm is always spoken in full
            spoken = self._shorten(spoken, language)
        return _join(note, display), spoken

    def _handle_confirmation(self, user_text: str, language: str) -> str:
        messages = _MESSAGES[language]
        answer = parse_confirmation(user_text)
        action = self.pending
        if answer == "unclear":
            self._unclear_count += 1
            if self._unclear_count == 1:
                return messages["repeat"]
            self.pending = None
            return messages["cancelled"]
        self.pending = None
        if answer == "no":
            return messages["cancelled"]
        try:
            return self._execute(action)
        except Exception:
            return messages["failed"]


def _join(*parts: str) -> str:
    return " ".join(p for p in parts if p)


def _new_topic(text: str) -> bool:
    """A real question or request (not a yes/no) while an action waits: it ends with "?", or it has more words
    than a confirmation and names neither yes nor no. A short unclear reply still gets "Please say yes or no"."""
    if parse_confirmation(text) != "unclear":
        return False
    words = re.findall(r"[\w']+", text.lower())
    padded = " " + " ".join(words) + " "
    if any(f" {p} " in padded for p in _YES | _NO):
        return False
    return text.rstrip().endswith("?") or len(words) > _MAX_WORDS
