"""The value the assistant shows for each field of a run: the owner's review wins over the model's answer.

States: "model" (verified model answer, no review), "approved" (the owner approved it), "edited" (the owner's
edit; the model's value and its verified quotes are kept, labelled as the model's), "own_note" (the owner's
own note, or an edit of an unverified model answer: no quote checked it). An unverified model answer without
an edit is never shown.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field

from thesis_agent.core.schema import Claim, Evidence
from thesis_agent.store.reviews import claim_ids, own_notes, review_overview
from thesis_agent.store.runs import load_record


@dataclass(frozen=True)
class Value:
    text: str  # what to show
    state: str  # "model", "approved", "edited" or "own_note"
    model_value: str | None = None  # the model's answer, set when state is "edited"
    evidence: tuple[Evidence, ...] = ()  # the model's verified quotes (empty for "own_note")


@dataclass
class RunValues:
    fields: dict[str, Value] = field(default_factory=dict)  # only fields with something to show
    limitations: list[Value] = field(default_factory=list)


def _verified(claim: Claim | None) -> Claim | None:
    if claim is None or not claim.verified or not claim.value.strip() or not claim.evidence:
        return None
    return claim


def _value(claim: Claim, review: tuple[str, str | None, str | None] | None) -> Value | None:
    state, edited, _ = review or ("none", None, None)
    good = _verified(claim)
    if edited is not None:  # an approve after an edit keeps the edited text (store/reviews.py)
        if good is None:
            return Value(edited, "own_note")
        return Value(edited, "edited", good.value, tuple(good.evidence))
    if good is None:
        return None
    return Value(good.value, "approved" if state == "approved" else "model", None, tuple(good.evidence))


def run_values(conn: sqlite3.Connection, run_id: int) -> RunValues:
    record = load_record(conn, run_id)
    field_ids, limitation_ids = claim_ids(conn, run_id)
    reviews = review_overview(conn, run_id)
    out = RunValues()
    for name, claim in record.fields.items():
        if claim is not None and (v := _value(claim, reviews.get(field_ids.get(name, -1)))) is not None:
            out.fields[name] = v
    for name, (cid, note) in own_notes(conn, run_id).items():
        if name not in out.fields:
            edited = (reviews.get(cid) or ("none", None, None))[1]
            out.fields[name] = Value(edited or note, "own_note")
    for claim, cid in zip(record.limitations, limitation_ids):
        if (v := _value(claim, reviews.get(cid))) is not None:
            out.limitations.append(v)
    return out
