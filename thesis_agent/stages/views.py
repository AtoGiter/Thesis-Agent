"""The effective view of one finished run: the model's answers with the author's reviews applied.
Used by the extraction route and the Word export, so both show the same thing."""
import sqlite3

from thesis_agent.fields import FieldSpec
from thesis_agent.store.reviews import claim_ids, effective_value, latest_note, own_notes, review_state
from thesis_agent.store.runs import load_record


def build_extraction_view(conn: sqlite3.Connection, paper_id: int, run_id: int, fields: list[FieldSpec],
                          current_hash: str) -> dict:
    """The ExtractionOut dict for a done run of a paper, fields in the order of `fields`."""
    paper = conn.execute("SELECT id, filename FROM papers WHERE id = ?", (paper_id,)).fetchone()
    run = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
    record = load_record(conn, run["id"])
    field_ids, lim_ids = claim_ids(conn, run["id"])
    notes = own_notes(conn, run["id"])
    out = []
    for spec in fields:
        claim = record.fields.get(spec.name)
        cid = field_ids.get(spec.name) if claim else None
        out.append({
            "name": spec.name, "question": spec.question, "label": spec.label, "group": spec.group,
            "value": effective_value(conn, cid) if cid else None,
            "evidence": [e.model_dump() for e in claim.evidence] if claim else [],
            "claim_id": cid, "model_value": claim.value if claim else None,
            "review": review_state(conn, cid) if cid else "none",
            "note": latest_note(conn, cid) if cid else None,
            "own_note": effective_value(conn, notes[spec.name][0]) if not claim and spec.name in notes else None,
            "own_note_id": notes[spec.name][0] if not claim and spec.name in notes else None,
        })
    limitations = [{**c.model_dump(), "claim_id": cid, "model_value": c.value,
                    "value": effective_value(conn, cid), "review": review_state(conn, cid),
                    "note": latest_note(conn, cid)} for c, cid in zip(record.limitations, lim_ids)]
    return {
        "paper": dict(paper),
        "meta": {"status": run["status"], "model": run["model"], "prompt_version": run["prompt_hash"],
                 "created_at": run["finished_at"], "error": run["error"]},
        "run_id": run["id"], "prompt_hash": run["prompt_hash"],
        "out_of_date": run["prompt_hash"] != current_hash,
        "fields": out, "sector": record.sector,
        "limitations": limitations, "stats": record.stats,
    }
