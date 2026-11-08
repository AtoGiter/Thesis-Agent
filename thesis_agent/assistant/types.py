"""What the assistant returns. Plain frozen dataclasses; no voice or api types (layer rule)."""
from __future__ import annotations

from dataclasses import dataclass, field

from thesis_agent.core.schema import Evidence


@dataclass(frozen=True)
class PendingAction:
    """Minimal twin of `thesis_agent.voice.session.PendingAction` (the assistant may not import voice).
    The adapter that maps it to the voice type is built in a later task."""
    description: str
    payload: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Source:
    """One stored, code-verified answer the text rests on: its paper, its field and its quotes with pages."""
    paper_id: int
    paper: str
    field: str
    label: str
    evidence: tuple[Evidence, ...]
    # "value": the quotes back the value shown. "model_value": the owner edited the value, so these quotes back
    # the MODEL's answer only and must be shown as the model's sources, never as backing the edit.
    backs: str = "value"


@dataclass(frozen=True)
class Clarification:
    """An open "Which one?" question: the original text and the paper ids offered, in the order shown."""
    text: str
    paper_ids: tuple[int, ...]


@dataclass(frozen=True)
class Answer:
    text: str  # full answer for the screen, sources included
    spoken: str  # short version for speech (within the spoken-length setting, no source details)
    language: str  # "en" or "de"
    sources: tuple[Source, ...] = ()
    question: str | None = None  # set when the assistant needs clarification
    options: tuple[str, ...] = ()  # paper names offered with `question` (at most 3)
    pending_action: PendingAction | None = None
    paper_ids: tuple[int, ...] = ()  # the caller's new last_paper_ids (unchanged when the answer is a question)
    clarification: Clarification | None = None  # pass back to answer() so "the second one" resolves
    # No rule answers this, or it is analytical ("the most used solver", "compare", "why"): the API layer may
    # hand it to the thinking layer. `text` then holds the rule-based fallback ("I can answer questions about…").
    needs_thinking: bool = False
