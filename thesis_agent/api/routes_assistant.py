"""Typed Ask: POST /api/v1/ask and /api/v1/ask/confirm over the voice dialogue engine.

Each conversation owns a VoiceSession (no microphone, no speaker) whose agent is the rule-based assistant.
The assistant only reads stored results; the action executor is a stub until the job runner is wired in.
Tests inject `app.state.answer_fn` (a fake assistant) and `app.state.execute_action`.
"""
import re
import time
from dataclasses import dataclass, field

from fastapi import APIRouter, Depends, HTTPException

from thesis_agent.api.schemas import AskIn, AskOut, ConfirmIn
from thesis_agent.assistant.conversation import ConversationRegistry
from thesis_agent.assistant.resolve import detect_language
from thesis_agent.assistant.types import Answer, Clarification
from thesis_agent.voice.session import AgentReply, PendingAction, VoiceSession

NOTHING_TO_CONFIRM = "There is nothing to confirm."
EXPIRED = "This conversation has expired. Please ask again."
NOT_AVAILABLE = "That action is not available yet."
# Only these words (and digits) keep the previous language: yes/no and picking an option. Anything else is
# detected from its own text, so a short real question in the other language is answered in that language.
FOLLOW_UP_WORDS = {
    "yes", "yeah", "yep", "ok", "okay", "no", "nope", "cancel", "ja", "jawohl", "klar", "nein", "abbrechen",
    "the", "first", "second", "third", "one", "number", "option", "please", "bitte",
    "der", "die", "das", "erste", "zweite", "dritte", "nummer", "eins", "zwei", "drei", "two", "three",
}


def execute_action_stub(action: PendingAction) -> str:
    return NOT_AVAILABLE


@dataclass
class Dialogue:
    """Everything one conversation remembers besides the VoiceSession's own pending action."""
    session: VoiceSession
    language: str | None = None
    last_paper_ids: list[int] = field(default_factory=list)
    clarification: Clarification | None = None
    answer: Answer | None = None  # the assistant's answer of the turn in progress
    conn: object = None  # the current request's read connection


def _language(dialogue: Dialogue, text: str) -> str:
    words = re.findall(r"\w+", text.lower())
    follow_up = bool(words) and all(w in FOLLOW_UP_WORDS or w.isdigit() for w in words)
    if dialogue.language and follow_up:
        return dialogue.language
    return detect_language(text)


def routes(get_conn, state, clock=None) -> APIRouter:
    """`state` is app.state; the answer function and the executor are looked up per request."""
    router = APIRouter(prefix="/api/v1")
    registry: ConversationRegistry[Dialogue] = ConversationRegistry(clock=clock or time.monotonic)
    state.conversations = registry

    def new_dialogue() -> Dialogue:
        holder: list[Dialogue] = []

        def agent(text: str, language: str) -> AgentReply:
            d = holder[0]
            ans = state.answer_fn(d.conn, text, state.fields, language, d.last_paper_ids, d.clarification)
            d.answer = ans
            d.last_paper_ids = list(ans.paper_ids)
            d.clarification = ans.clarification
            pending = ans.pending_action
            return AgentReply(ans.text, PendingAction(pending.description, dict(pending.payload)) if pending else None,
                              spoken=ans.spoken)

        def execute(action: PendingAction) -> str:
            return state.execute_action(action)

        d = Dialogue(VoiceSession(stt=None, tts=None, agent=agent, execute=execute))
        holder.append(d)
        return d

    def turn(cid: str, d: Dialogue, text: str, language: str, conn) -> dict:
        conn.execute("PRAGMA query_only=ON")  # asking never writes
        d.conn, d.answer = conn, None
        try:
            result = d.session.handle_text(text, language)
        finally:
            d.conn = None
            d.session.state = "idle"  # nothing is spoken; the session is never left "speaking"
        d.language = result.language
        ans, pending = d.answer, d.session.pending
        sources = [{"paper_id": s.paper_id, "paper": s.paper, "field": s.field, "label": s.label, "backs": s.backs,
                    "evidence": [{"quote": e.quote, "page": e.page} for e in s.evidence]}
                   for s in (ans.sources if ans else ())]
        return {"conversation_id": cid, "language": result.language, "text": result.display_text,
                "spoken": result.spoken_text, "sources": sources,
                "question": ans.question if ans else None, "options": list(ans.options) if ans else [],
                "pending_action": {"description": pending.description} if pending else None}

    @router.post("/ask", response_model=AskOut)
    def ask(body: AskIn, conn=Depends(get_conn)) -> dict:
        cid, d = registry.get_or_create(body.conversation_id, new_dialogue)
        with registry.lock_for(cid):
            return turn(cid, d, body.text, _language(d, body.text), conn)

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

    return router
