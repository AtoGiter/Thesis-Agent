"""The server-side voice loop behind the page's microphone button.

start() opens the Mac's default microphone in a worker thread; stop() ends the recording, transcribes it with
Whisper (loaded once, on first use), answers it through the SAME dialogue engine as typing (injected as
`dialogues`, so a spoken and a typed question share one conversation and one confirmation rule), and speaks the
short answer in a background thread. Exactly one recording at a time.

Nothing heavy is imported here: pywhispercpp, sounddevice and numpy are imported only when the model is loaded or
the microphone is opened. Audio is never stored: recordings live in memory only, and the one temporary sound
file handed to `afplay` is deleted when playback ends.

Locks: `_lock` guards the state and is only ever held for a few lines, so status() is always quick. The Whisper
model is loaded under its own `_model_lock`, never under `_lock`. `_lock` is the innermost lock: nothing outside
this class is called while it is held (the dialogue engine is asked before it is taken).

speak_async() reads a finished thinking reply aloud through the same speaking path (and the same interrupt) as a
turn's answer, but only when the service is idle: it never talks over listening, thinking or speaking. Whether
replies are spoken at all is the dialogue engine's `speak_replies()` (the owner's read-aloud setting), and which
language Whisper is told to hear is its `language_hint()` (the panel's language knob: "en"/"de", None = detect);
both are asked on every use, so a changed switch applies at the next turn. The voice that speaks follows the
answer's language (Stephanie for "en", Markus for "de"), which the dialogue engine already forces.
"""
from __future__ import annotations

import array
import importlib.util
import math
import os
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal, Protocol

from .engines import SpeechToText, TextToSpeech, strip_non_speech
from .mac_tts import MacSayTTS, resolve_voices

State = Literal["idle", "listening", "thinking", "speaking"]

SAMPLE_RATE = 16000
MAX_RECORDING_S = 60.0
NOT_HEARD = "I did not hear anything."
NOT_HEARD_DE = "Ich habe nichts gehört."
CANCELLED = "Listening was cancelled."
# A denied microphone on macOS often records pure digital silence instead of raising. Any real microphone, even
# in a silent room, has a noise floor well above this (typically RMS 5-50 of 32768); below 1.0 is (near) all zeros.
SILENT_RMS = 1.0
ALREADY_LISTENING = "Already listening."
BUSY_ANSWERING = "Busy answering the last question."
NOT_LISTENING = "Not listening."
MIC_ERROR = ("The microphone could not be used. Check System Settings > Privacy & Security > Microphone and allow "
             "the Terminal app (the app that started the server), then try again.")
EXTRAS_MISSING = 'The voice extras are not installed. Run: pip install -e ".[voice]"'
VOICE_OFF = "Voice is turned off (THESIS_VOICE_ENABLED=false). Typing still works."


MODEL_BROKEN = ("The speech model could not be loaded ({detail}). The file may be incomplete: download it again "
                "by running: python scripts/download_whisper_model.py")


def pcm16_rms(pcm: bytes) -> float:
    """Root mean square of little-endian 16-bit samples, without numpy."""
    samples = array.array("h")
    samples.frombytes(pcm[: len(pcm) - len(pcm) % 2])
    if sys.byteorder == "big":
        samples.byteswap()
    if not samples:
        return 0.0
    return math.sqrt(sum(s * s for s in samples) / len(samples))


def model_missing(model_path: Path) -> str:
    return (f"The speech model file was not found at {model_path}. "
            "Download it once by running: python scripts/download_whisper_model.py")


class VoiceError(Exception):
    """A plain-English voice failure; str(exc) is shown to the owner as is."""


class VoiceUnavailable(VoiceError):
    pass


class VoiceBusyError(VoiceError):
    pass


class VoiceNotListening(VoiceError):
    pass


class VoiceDeviceError(VoiceError):
    pass


class VoiceCancelled(VoiceError):
    pass


@dataclass(frozen=True)
class VoiceStatus:
    available: bool
    reason: str | None
    state: State
    model_loaded: bool
    voices: dict[str, str]
    last_error: str | None = None  # e.g. the answer could not be spoken; cleared by the next start


@dataclass(frozen=True)
class VoiceResult:
    conversation_id: str
    heard: str
    language: str
    answer: dict  # the same shape as the typed Ask answer


class Dialogues(Protocol):
    """The shared dialogue engine, supplied by the API layer (this layer does not import it)."""

    def open(self, conversation_id: str | None) -> str: ...

    def answer(self, conversation_id: str, text: str, language: str) -> dict: ...

    def describe(self, conversation_id: str) -> dict:
        """{conversation_id, language, pending_action} of the conversation, without a turn."""
        ...

    def speak_replies(self) -> bool:
        """False when the owner switched reading aloud off: answers are still given, never spoken."""
        ...

    def language_hint(self) -> str | None:
        """"en"/"de" when the owner forced the language (Whisper then hears only that language), else None."""
        ...


Recorder = Callable[[Callable[[], None]], bytes]  # record(wait_for_stop) -> 16 kHz mono PCM16
Player = Callable[[bytes, threading.Event], None]  # play(audio, stop) returns early once stop is set


def voice_availability(*, enabled: bool, model_path: Path, find_spec=importlib.util.find_spec) -> str | None:
    """None when voice can be used, else the plain reason. Imports nothing (find_spec only looks)."""
    if not enabled:
        return VOICE_OFF
    if any(find_spec(name) is None for name in ("pywhispercpp", "sounddevice", "numpy")):
        return EXTRAS_MISSING
    if not Path(model_path).is_file():
        return model_missing(model_path)
    return None


class _Recording:
    def __init__(self, conversation_id: str):
        self.conversation_id = conversation_id
        self.ready = threading.Event()  # the microphone stream is open, or the recorder has ended
        self.finished = threading.Event()
        self.stop_requested = threading.Event()
        self.cancelled = False  # set by interrupt()
        self.audio = b""
        self.error: BaseException | None = None

    def wait_for_stop(self) -> None:
        self.ready.set()
        self.stop_requested.wait()

    def run(self, recorder: Recorder) -> None:
        try:
            self.audio = recorder(self.wait_for_stop)
        except BaseException as exc:  # handed to start()/stop(), which turn it into the plain microphone message
            self.error = exc
        finally:
            self.finished.set()
            self.ready.set()


class VoiceService:
    def __init__(self, *, stt_factory: Callable[[], SpeechToText], tts: TextToSpeech, recorder: Recorder,
                 player: Player, dialogues: Dialogues, availability: Callable[[], str | None],
                 voices: dict[str, str], start_wait_s: float = 2.0, stop_wait_s: float = 5.0):
        self._stt_factory = stt_factory
        self._tts = tts
        self._recorder = recorder
        self._player = player
        self._dialogues = dialogues
        self._availability = availability
        self._voices = dict(voices)
        self._start_wait_s = start_wait_s
        self._stop_wait_s = stop_wait_s
        self._lock = threading.Lock()  # state only; never held while loading, recording, transcribing or speaking
        self._model_lock = threading.Lock()
        self._stt: SpeechToText | None = None
        self._state: State = "idle"
        self._recording: _Recording | None = None
        self._play_stop: threading.Event | None = None
        self._speech_turn = 0
        self._skip_speech = False
        self._last_error: str | None = None

    def status(self) -> VoiceStatus:
        reason = self._availability()
        with self._lock:
            state, last_error = self._state, self._last_error
        return VoiceStatus(reason is None, reason, state, self._stt is not None, dict(self._voices), last_error)

    def start(self, conversation_id: str | None) -> str:
        reason = self._availability()
        if reason:
            raise VoiceUnavailable(reason)
        # opened before taking the state lock (it takes the registry's lock); a refused start leaves at most an
        # unused conversation, which the registry's idle timeout removes
        cid = self._dialogues.open(conversation_id)
        with self._lock:
            if self._state != "idle":
                raise VoiceBusyError(ALREADY_LISTENING if self._state == "listening" else BUSY_ANSWERING)
            rec = _Recording(cid)
            self._recording, self._state = rec, "listening"
            self._last_error, self._skip_speech = None, False
        threading.Thread(target=rec.run, args=(self._recorder,), daemon=True, name="voice-recorder").start()
        if self._stt is None:  # load Whisper while the owner speaks; stop() waits for it if needed
            threading.Thread(target=self._preload, daemon=True, name="voice-model-load").start()
        rec.ready.wait(self._start_wait_s)  # the microphone is open, or has failed (a denied one fails at once)
        if rec.error is not None:
            with self._lock:
                if self._recording is rec:
                    self._recording, self._state = None, "idle"
            raise VoiceDeviceError(MIC_ERROR) from rec.error
        with self._lock:
            # interrupted while the microphone was opening (a stop() meanwhile is fine: it answers this recording)
            if rec.cancelled and self._recording is not rec:
                raise VoiceCancelled(CANCELLED)
        # Known limitation (left for the page, V6): if the page is closed after start, the recording stays open until
        # stop/interrupt (the page calls interrupt on unload); a recorder that never returns makes stop() report the
        # microphone error after `stop_wait_s` and frees the state, but its thread is left behind (daemon).
        return rec.conversation_id

    def stop(self) -> VoiceResult:
        with self._lock:
            rec = self._recording
            if self._state != "listening" or rec is None:
                raise VoiceNotListening(NOT_LISTENING)
            self._recording, self._state = None, "thinking"
        rec.stop_requested.set()
        speaking = False
        try:
            if not rec.finished.wait(self._stop_wait_s) or rec.error is not None:
                raise VoiceDeviceError(MIC_ERROR) from rec.error
            audio, rec.audio = rec.audio, b""  # keep no reference to the recording
            if not audio:
                return self._not_heard(rec.conversation_id)
            if pcm16_rms(audio) < SILENT_RMS:
                raise VoiceDeviceError(MIC_ERROR)
            hint = self._dialogues.language_hint()  # asked before transcribing, never under `_lock`
            transcript = self._load_model().transcribe(audio, SAMPLE_RATE, hint if hint in ("en", "de") else None)
            del audio
            text = strip_non_speech(transcript.text)
            if not text:
                return self._not_heard(rec.conversation_id)
            answer = self._dialogues.answer(rec.conversation_id, text, transcript.language)
            speaking = self._speak(answer["spoken"], answer["language"])
            return VoiceResult(answer["conversation_id"], text, answer["language"], answer)
        except VoiceError:
            raise
        except Exception as exc:
            raise VoiceError(f"Sorry, the spoken question could not be answered ({type(exc).__name__}: {exc}).") from exc
        finally:
            if not speaking:
                with self._lock:
                    if self._state == "thinking":
                        self._state = "idle"

    def interrupt(self) -> None:
        """Stop speaking (or discard a recording in progress); the state goes back to idle."""
        with self._lock:
            if self._state == "speaking" and self._play_stop is not None:
                self._play_stop.set()
                self._play_stop, self._state = None, "idle"
            elif self._state == "listening" and self._recording is not None:
                self._recording.cancelled = True
                self._recording.stop_requested.set()
                self._recording, self._state = None, "idle"
            elif self._state == "thinking":
                self._skip_speech = True  # the answer is still returned, just not spoken

    def speak_async(self, text: str, language: str) -> bool | None:
        """Speak `text` in the background, interruptible like any answer, but only when the service is idle.
        True: speaking. False: not said because the service was busy (listening, thinking or speaking).
        None: nothing to say, or reading aloud is off (the page then shows nothing)."""
        if not text.strip() or not self._dialogues.speak_replies():  # asked before taking `_lock`
            return None
        return self._speak(text, language, only_when_idle=True)

    def _not_heard(self, conversation_id: str) -> VoiceResult:
        """Nothing heard: the assistant is not asked; the conversation's language and open action are reported."""
        info = self._dialogues.describe(conversation_id)
        language = info["language"] if info["language"] in ("en", "de") else "en"
        text = NOT_HEARD_DE if language == "de" else NOT_HEARD
        answer = {"conversation_id": info["conversation_id"], "language": language, "text": text, "spoken": text,
                  "sources": [], "question": None, "options": [], "pending_action": info["pending_action"]}
        return VoiceResult(info["conversation_id"], "", language, answer)

    def _preload(self) -> None:
        try:
            self._load_model()
        except Exception:
            pass  # stop() loads again and reports the plain reason

    def _load_model(self) -> SpeechToText:
        with self._model_lock:
            if self._stt is None:
                try:
                    self._stt = self._stt_factory()
                except FileNotFoundError as exc:
                    raise VoiceUnavailable(str(exc)) from exc
                except ImportError as exc:
                    raise VoiceUnavailable(EXTRAS_MISSING) from exc
                except Exception as exc:  # e.g. a truncated .bin
                    raise VoiceUnavailable(MODEL_BROKEN.format(detail=f"{type(exc).__name__}: {exc}")) from exc
            return self._stt

    def _speak(self, text: str, language: str, only_when_idle: bool = False) -> bool:
        if not text.strip() or not self._dialogues.speak_replies():  # asked before taking `_lock`
            return False
        with self._lock:
            busy = self._state != "idle" if only_when_idle else self._skip_speech  # a turn's answer: not skipped
            if busy:
                return False
            stop = threading.Event()
            self._speech_turn += 1
            turn, self._play_stop, self._state = self._speech_turn, stop, "speaking"
        threading.Thread(target=self._speak_worker, args=(turn, text, language, stop), daemon=True,
                         name="voice-speaker").start()
        return True

    def _speak_worker(self, turn: int, text: str, language: str, stop: threading.Event) -> None:
        try:
            audio = self._tts.speak(text, language)
            if audio and not stop.is_set():
                self._player(audio, stop)
        except Exception as exc:
            with self._lock:
                self._last_error = f"The answer could not be spoken: {exc}"
        finally:
            with self._lock:
                if self._speech_turn == turn and self._state == "speaking":
                    self._state, self._play_stop = "idle", None


class MacPlayer:
    """Plays sound bytes with macOS `afplay` from a temporary file that is always deleted; stoppable."""

    def __init__(self, popen=subprocess.Popen, poll_s: float = 0.05):
        self._popen = popen
        self._poll_s = poll_s

    def __call__(self, audio: bytes, stop: threading.Event) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "reply.aiff"
            path.write_bytes(audio)
            proc = self._popen(["afplay", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                while proc.poll() is None:
                    if stop.wait(self._poll_s):
                        return
                if proc.returncode != 0:
                    raise RuntimeError("Could not play the sound with afplay (macOS built-in player).")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(timeout=2)


def build_voice_service(*, model_path: Path, enabled: bool, dialogues: Dialogues, env=os.environ) -> VoiceService:
    """The real service: Mac default microphone, Whisper, `say` voices (Stephanie / Markus), `afplay`.

    Building it imports and loads nothing heavy: the model loads on first use, the microphone opens on start().
    """
    voices = resolve_voices(env, None, None)

    def stt_factory() -> SpeechToText:
        from .whisper_stt import WhisperCppSTT
        return WhisperCppSTT(model_path)

    def recorder(wait_for_stop: Callable[[], None]) -> bytes:
        from .audio_io import record_push_to_talk
        return record_push_to_talk(SAMPLE_RATE, start=lambda: None, stop=wait_for_stop, max_seconds=MAX_RECORDING_S)

    return VoiceService(stt_factory=stt_factory, tts=MacSayTTS(voices), recorder=recorder, player=MacPlayer(),
                        dialogues=dialogues, availability=lambda: voice_availability(enabled=enabled, model_path=model_path),
                        voices=voices)
