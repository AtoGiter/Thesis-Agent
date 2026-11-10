"""Ask by typing or by voice, over ONE dialogue engine.

Typed: POST /api/v1/ask and /api/v1/ask/confirm. Voice: /api/v1/voice/{status,start,stop,interrupt}.
Each conversation owns a VoiceSession (no microphone, no speaker) whose agent is the rule-based assistant; the
voice service reaches it through `VoiceDialogues`, so a spoken and a typed question share a conversation id, its
per-conversation lock and the same confirmation rules (a typed yes and a spoken yes can never both execute).
The assistant only reads stored results. A pending action is carried out by `app.state.execute_action` (the job
runner, api/actions.py) only after an explicit yes/ja; an extraction uses the model the page chose (AskIn.model,
remembered per conversation), else the panel's stored `model` setting, else settings.llm_model, and without any
the owner is asked to choose one (a thinking job: `thinking_model` first, then the same order).
Tests inject `app.state.answer_fn` (a fake assistant), `app.state.execute_action` and `app.state.voice_service`.
An answer with `needs_thinking` starts a thinking job (`app.state.thinking`, api/thinking.py) and returns at once
with its id and "Let me think about that."; the page polls /api/v1/ask/thinking/{id}. The job runs without the
conversation lock, so the same conversation can be used while it runs; one job at a time (a typed second one is
a 409, a spoken one hears the same sentence).
A job started by a spoken turn is marked `voice_originated`; when it ends, `speak_thinking_reply` (the jobs'
`on_done`, wired in app.py) reads the reply (or a failure's one-sentence error) aloud through the voice service,
only when the service is idle and reading aloud is on. Typed jobs are never spoken.
The panel switches (api/routes_panel.py `live_settings`) are read from SQLite on every turn and every speech, never
cached: the language knob ("en"/"de" force the turn's language, so the answer phrasing, the voice and Whisper's
hint; "auto" detects), the mode ("rules": `thinking_allowed=False`, no thinking job), read aloud (replaces the
env-only `voice_speak_replies`, which stays its default) and read quotes (the spoken form only).
"""
import re
import threading
import time
from dataclasses import asdict, dataclass, field, replace

from fastapi import APIRouter, Body, Depends, HTTPException, Response

from thesis_agent.api.schemas import (AskIn, AskOut, ConfirmIn, ThinkingOut, VoiceResultOut, VoiceStartIn, VoiceStartOut,
                                      VoiceStatusOut)
from thesis_agent.api.routes_panel import live_settings
from thesis_agent.api.thinking import ThinkingBusy, ThinkingDone, ThinkingUnavailable
from thesis_agent.assistant.messages import msg
from thesis_agent.assistant.actions import choose_model_answer
from thesis_agent.assistant.conversation import ConversationRegistry
from thesis_agent.assistant.resolve import detect_language, forced_language
from thesis_agent.assistant.thinking import is_stop_thinking
from thesis_agent.assistant.types import Answer, Clarification
from thesis_agent.store.db import connect
from thesis_agent.voice.service import (
    VoiceBusyError, VoiceCancelled, VoiceDeviceError, VoiceError, VoiceNotListening, VoiceUnavailable, build_voice_service,
)
from thesis_agent.voice.session import AgentReply, PendingAction, VoiceSession

NOTHING_TO_CONFIRM = "There is nothing to confirm."
EXPIRED = "This conversation has expired. Please ask again."
NO_THINKING = "There is no such thinking job (it may have been forgotten). Please ask again."
# Only these words (and digits) keep the previous language: yes/no and picking an option. Anything else is
# detected from its own text, so a short real question in the other language is answered in that language.
FOLLOW_UP_WORDS = {
    "yes", "yeah", "yep", "ok", "okay", "no", "nope", "cancel", "ja", "jawohl", "klar", "nein", "abbrechen",
    "the", "first", "second", "third", "one", "number", "option", "please", "bitte",
    "der", "die", "das", "erste", "zweite", "dritte", "nummer", "eins", "zwei", "drei", "two", "three",
}


@dataclass
class Dialogue:
    """Everything one conversation remembers besides the VoiceSession's own pending action."""
    session: VoiceSession
    language: str | None = None
    last_paper_ids: list[int] = field(default_factory=list)
    clarification: Clarification | None = None
    answer: Answer | None = None  # the assistant's answer of the turn in progress
    conn: object = None  # the current request's read connection
    model: str | None = None  # the model the page last sent (typed turns); voice turns reuse it
    thinking_id: str | None = None  # the thinking job started by the turn in progress
    thinking_busy: bool = False  # the turn in progress asked to think while another job was running
    last_thinking_id: str | None = None  # this conversation's latest thinking job (a typed "cancel" stops it)
    voice: bool = False  # the turn in progress was spoken (its thinking job may be read aloud when done)
    panel: dict = field(default_factory=dict)  # the panel switches, read for the turn in progress


def _language(dialogue: Dialogue, text: str, heard_as: str | None = None) -> str:
    """Follow-up words keep the conversation's language; otherwise Whisper's language (voice) or detection (typed)."""
    words = re.findall(r"\w+", text.lower())
    follow_up = bool(words) and all(w in FOLLOW_UP_WORDS or w.isdigit() for w in words)
    if dialogue.language and follow_up:
        return dialogue.language
    return heard_as if heard_as in ("en", "de") else detect_language(text)


def routes(get_conn, state, clock=None) -> APIRouter:
    """`state` is app.state; the answer function and the executor are looked up per request."""
    router = APIRouter(prefix="/api/v1")
    registry: ConversationRegistry[Dialogue] = ConversationRegistry(clock=clock or time.monotonic)
    state.conversations = registry

    def new_dialogue() -> Dialogue:
        holder: list[Dialogue] = []

        def said_only(d: Dialogue, said: str, language: str) -> AgentReply:
            d.answer = Answer(text=said, spoken=said, language=language, paper_ids=tuple(d.last_paper_ids))
            return AgentReply(said, None, spoken=said)

        def agent(text: str, language: str) -> AgentReply:
            d = holder[0]
            stop = is_stop_thinking(text)  # a bare "cancel"/"stop": this conversation's thinking, never a new job
            if stop and state.thinking.running(d.last_thinking_id):
                state.thinking.cancel(d.last_thinking_id)
                return said_only(d, msg(language, "thinking_stopped"), language)
            thinking_allowed = d.panel.get("mode") != "rules"
            ans = state.answer_fn(d.conn, text, state.fields, language, d.last_paper_ids, d.clarification,
                                  thinking_allowed=thinking_allowed, read_quotes=bool(d.panel.get("read_quotes")))
            if stop and ans.pending_action is None:  # unless the assistant offers an action (cancel a job)
                return said_only(d, msg(language, "thinking_nothing"), language)
            pending = ans.pending_action
            payload = dict(pending.payload) if pending else {}
            if payload.get("kind") == "extract":
                model = effective_model(d)
                if not model:  # never offer a job that cannot start: ask for a model instead
                    ans, pending = choose_model_answer(ans.language, ans.paper_ids), None
                else:
                    payload["model"] = model  # fixed now: the yes runs exactly what was asked
            if getattr(ans, "needs_thinking", False):
                # mode "rules": never a thinking job, whatever the assistant asked for
                ans = start_thinking(d, ans, text) if thinking_allowed else replace(ans, needs_thinking=False)
            d.answer = ans
            d.last_paper_ids = list(ans.paper_ids)
            d.clarification = ans.clarification
            return AgentReply(ans.text, PendingAction(pending.description, payload) if pending else None,
                              spoken=ans.spoken)

        def execute(action: PendingAction) -> str:
            return state.execute_action(action)

        d = Dialogue(VoiceSession(stt=None, tts=None, agent=agent, execute=execute,
                                       max_spoken_chars=state.settings.voice_max_spoken_chars))
        holder.append(d)
        return d

    def effective_model(d: Dialogue) -> str | None:
        """The model sent with the request (remembered per conversation), else the panel's stored model, else
        settings.llm_model; None when there is none at all (the owner is then asked to choose one)."""
        return d.model or d.panel.get("model") or state.settings.llm_model

    def start_thinking(d: Dialogue, ans: Answer, text: str) -> Answer:
        """Hand the question to the thinking layer; the reply says so, or carries the plain note why not."""
        lang = ans.language
        try:
            page_model = d.model or d.panel.get("model")  # thinking.py puts thinking_model first, llm_model last
            d.thinking_id = d.last_thinking_id = state.thinking.start(text, lang, d.last_paper_ids, page_model,
                                                                      voice_originated=d.voice)
        except ThinkingBusy as e:
            d.thinking_busy = True
            return replace(ans, text=str(e), spoken=str(e), needs_thinking=False)
        except ThinkingUnavailable as e:
            full = f"{ans.text}\n{e}"
            return replace(ans, text=full, spoken=f"{ans.spoken} {e}", needs_thinking=False)
        said = msg(lang, "thinking_start")
        return replace(ans, text=said, spoken=said)

    def turn(cid: str, d: Dialogue, text: str, language: str, conn, typed: bool = False, voice: bool = False) -> dict:
        conn.execute("PRAGMA query_only=ON")  # asking never writes
        d.panel = live_settings(conn, state.settings)  # read live: a switch applies at the next turn
        language = forced_language(d.panel["language"]) or language
        d.conn, d.answer, d.thinking_id, d.thinking_busy, d.voice = conn, None, None, False, voice
        try:
            result = d.session.handle_text(text, language)
        finally:
            d.conn = None
            d.session.state = "idle"  # nothing is spoken; the session is never left "speaking"
        d.language = result.language
        if typed and d.thinking_busy:  # the text says why (and that a waiting action was dropped, if one was)
            raise HTTPException(409, result.display_text)
        ans, pending = d.answer, d.session.pending
        sources = [_source_out(s) for s in (ans.sources if ans else ())]
        return {"conversation_id": cid, "language": result.language, "text": result.display_text,
                "spoken": result.spoken_text, "sources": sources,
                "question": ans.question if ans else None, "options": list(ans.options) if ans else [],
                "pending_action": {"description": pending.description} if pending else None,
                "thinking": {"id": d.thinking_id} if d.thinking_id else None}

    def answer_text(conversation_id: str | None, text: str, conn, heard_as: str | None = None,
                    model: str | None = None, typed: bool = False, voice: bool = False) -> dict:
        """One turn of a conversation, typed or spoken, serialised by the conversation's lock. A typed turn
        carries the page's chosen model (None: none chosen); a spoken turn keeps the one remembered."""
        cid, d = registry.get_or_create(conversation_id, new_dialogue)
        with registry.lock_for(cid):
            if typed:
                d.model = model or None
            return turn(cid, d, text, _language(d, text, heard_as), conn, typed=typed, voice=voice)

    state.voice_dialogues = VoiceDialogues(registry, new_dialogue, answer_text,
                                           lambda: connect(state.settings.db_path, check_same_thread=False),
                                           lambda: read_panel(state))

    @router.post("/ask", response_model=AskOut)
    def ask(body: AskIn, conn=Depends(get_conn)) -> dict:
        return answer_text(body.conversation_id, body.text, conn, model=body.model, typed=True)

    @router.post("/ask/confirm", response_model=AskOut)
    def confirm(body: ConfirmIn, conn=Depends(get_conn)) -> dict:
        created: list[bool] = []

        def factory() -> Dialogue:
            created.append(True)
            return new_dialogue()
        cid, d = registry.get_or_create(body.conversation_id, factory)
        if created:  # unknown or expired id: do not keep the probe
            registry.drop(cid)
            raise HTTPException(404, EXPIRED)
        with registry.lock_for(cid):
            if d.session.pending is None:
                raise HTTPException(409, NOTHING_TO_CONFIRM)
            return turn(cid, d, "yes" if body.confirm else "no", d.language or "en", conn)

    @router.get("/ask/thinking/{job_id}", response_model=ThinkingOut)
    def thinking_result(job_id: str) -> dict:
        try:
            return _thinking_out(state.thinking.get(job_id))
        except KeyError:
            raise HTTPException(404, NO_THINKING) from None

    @router.post("/ask/thinking/{job_id}/cancel", response_model=ThinkingOut)
    def thinking_cancel(job_id: str) -> dict:
        try:
            return _thinking_out(state.thinking.cancel(job_id))
        except KeyError:
            raise HTTPException(404, NO_THINKING) from None

    return router


def speak_thinking_reply(state, done: ThinkingDone) -> bool | None:
    """`on_done` of the thinking jobs: read a voice-originated job's reply (done) or one-sentence error (failed)
    aloud. Called from the job thread with no lock held (api/thinking.py). None: not attempted (typed job, reading
    aloud off, no voice service, nothing to say); False: the voice was busy, so nothing was said over it."""
    if not done.voice_originated or done.state not in ("done", "failed") or not read_panel(state)["read_aloud"]:
        return None
    service = state.voice_service
    if service is None or not done.spoken.strip():
        return None
    return service.speak_async(done.spoken, done.language)


def read_panel(state) -> dict:
    """The panel switches, read live on a connection of its own (for paths without a request connection)."""
    conn = connect(state.settings.db_path, check_same_thread=False)
    try:
        return live_settings(conn, state.settings)
    finally:
        conn.close()


def _thinking_out(view: dict) -> dict:
    return {**view, "sources": [_source_out(s) for s in view["sources"]]}


def _source_out(s) -> dict:
    return {"paper_id": s.paper_id, "paper": s.paper, "field": s.field, "label": s.label, "backs": s.backs,
            "evidence": [{"quote": e.quote, "page": e.page} for e in s.evidence]}


class VoiceDialogues:
    """The voice service's door into the typed dialogue engine (the voice layer cannot import this layer)."""

    def __init__(self, registry, new_dialogue, answer_text, open_conn, panel):
        self._registry = registry
        self._new_dialogue = new_dialogue
        self._answer_text = answer_text
        self._open_conn = open_conn
        self._panel = panel  # () -> the panel switches, read live

    def speak_replies(self) -> bool:
        """The owner's read-aloud switch, read live (its default is THESIS_VOICE_SPEAK_REPLIES)."""
        return bool(self._panel()["read_aloud"])

    def language_hint(self) -> str | None:
        """The language knob for Whisper: "en"/"de" when forced, None for "auto" (Whisper detects)."""
        return forced_language(self._panel()["language"])

    def open(self, conversation_id: str | None) -> str:
        return self._registry.get_or_create(conversation_id, self._new_dialogue)[0]

    def describe(self, conversation_id: str) -> dict:
        """Language and open action of a conversation, for the "nothing heard" reply (no turn is taken)."""
        forced = forced_language(self._panel()["language"])  # read before taking the conversation's lock
        cid, d = self._registry.get_or_create(conversation_id, self._new_dialogue)
        with self._registry.lock_for(cid):
            pending = d.session.pending
            language = forced or d.language or "en"
            return {"conversation_id": cid, "language": language,
                    "pending_action": {"description": pending.description} if pending else None}

    def answer(self, conversation_id: str, text: str, language: str) -> dict:
        conn = self._open_conn()
        try:
            return self._answer_text(conversation_id, text, conn, heard_as=language, voice=True)
        finally:
            conn.close()


def _voice_http_error(exc: VoiceError) -> HTTPException:
    if isinstance(exc, (VoiceBusyError, VoiceNotListening, VoiceCancelled)):
        return HTTPException(409, str(exc))
    if isinstance(exc, (VoiceUnavailable, VoiceDeviceError)):
        return HTTPException(503, str(exc))
    return HTTPException(500, str(exc))


def voice_routes(state) -> APIRouter:
    """`state.voice_service` is injected by tests; otherwise the real one is built on the first voice request."""
    router = APIRouter(prefix="/api/v1/voice")
    build_lock = threading.Lock()

    def service():
        with build_lock:
            if state.voice_service is None:
                settings = state.settings
                state.voice_service = build_voice_service(model_path=settings.whisper_model_path,
                                                          enabled=settings.voice_enabled,
                                                          dialogues=state.voice_dialogues)
            return state.voice_service

    @router.get("/status", response_model=VoiceStatusOut)
    def status() -> dict:
        return asdict(service().status())

    @router.post("/start", status_code=202, response_model=VoiceStartOut)
    def start(body: VoiceStartIn | None = Body(None)) -> dict:
        try:
            cid = service().start(body.conversation_id if body else None)
        except VoiceError as exc:
            raise _voice_http_error(exc) from exc
        return {"conversation_id": cid, "state": "listening"}

    @router.post("/stop", response_model=VoiceResultOut)
    def stop() -> dict:
        try:
            return asdict(service().stop())
        except VoiceError as exc:
            raise _voice_http_error(exc) from exc

    @router.post("/interrupt", status_code=204)
    def interrupt() -> Response:
        service().interrupt()
        return Response(status_code=204)

    return router
