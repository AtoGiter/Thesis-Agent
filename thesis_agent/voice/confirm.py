from __future__ import annotations

import re
from typing import Literal

from thesis_agent.core.limits import DEFAULT_VOICE_MAX_SPOKEN_CHARS

_YES = {"yes", "yeah", "yep", "ok", "okay", "confirm", "do it", "ja", "jawohl",
        "klar", "mach das", "bestätigt", "bestaetigt"}
_NO = {"no", "nope", "cancel", "stop", "never mind", "nein", "abbrechen", "lass das"}
_NEGATORS = {"not", "no", "never", "wait", "later", "nicht", "kein", "keine", "nie",
             "niemals", "warte", "später"}
_MAX_WORDS = 4


def _contains(phrase: str, padded: str) -> bool:
    return f" {phrase} " in padded


def parse_confirmation(text: str) -> Literal["yes", "no", "unclear"]:
    words = re.findall(r"[\w']+", text.lower().replace("\u2019", "'"))
    if not words or len(words) > _MAX_WORDS:
        return "unclear"
    if any(w in _NEGATORS or w.endswith("n't") for w in words):
        return "no"  # a negator anywhere wins: the safe direction
    padded = " " + " ".join(words) + " "
    yes = any(_contains(p, padded) for p in _YES)
    no = any(_contains(p, padded) for p in _NO)
    if yes == no:
        return "unclear"
    return "yes" if yes else "no"


def shorten(text: str, max_chars: int = DEFAULT_VOICE_MAX_SPOKEN_CHARS, more: str = "") -> str:
    """Text within `max_chars` (0: unchanged). With `more` (e.g. "More on screen."): whole sentences that fit, then `more`; a
    first sentence that is too long is cut at a word and also ends with `more`. Without it: the old cut."""
    if not max_chars or len(text) <= max_chars:  # 0: no limit
        return text
    if more:
        budget = max_chars - len(more) - 1
        ends = [m.end() for m in re.finditer(r"[.!?](?=\s|$)", text[: budget + 1])]
        if ends and ends[-1] <= budget:
            return text[: ends[-1]].rstrip() + " " + more
        head = text[:budget]
        if len(text) > budget and not text[budget].isspace() and " " in head:
            head = head[: head.rindex(" ")]
        return head.rstrip(" ,;:") + " " + more
    window = text[:max_chars]
    ends = [i for i, c in enumerate(window) if c in ".!?"]
    if ends:
        return window[: ends[-1] + 1]
    # reserve one char for the ellipsis so the result stays within max_chars
    head = text[: max_chars - 1]
    cut = head.rfind(" ")
    return (head[:cut] if cut > 0 else head).rstrip() + "…"
