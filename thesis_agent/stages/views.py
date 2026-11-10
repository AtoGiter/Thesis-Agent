"""The effective view of one finished run: the model's answers with the author's reviews applied.
Used by the extraction route and the Word export, so both show the same thing."""
import sqlite3

from thesis_agent.fields import FieldSpec
from thesis_agent.store.reviews import claim_ids, own_notes, review_overview
from thesis_agent.store.runs import load_record


def build_extraction_view(conn: sqlite3.Connection, paper_id: int, run_id: int, fields: list[FieldSpec],
                          current_hash: str) -> dict:
    """The ExtractionOut dict for a done run of a paper, fields in the order of `fields`."""
    paper = conn.execute("SELECT id, filename FROM papers WHERE id = ?", (paper_id,)).fetchone()
    run = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
    record = load_record(conn, run["id"])
    field_ids, lim_ids = claim_ids(conn, run["id"])
    notes = own_notes(conn, run["id"])
    reviews = review_overview(conn, run["id"])  # one query for the whole run, not four per claim
    none = ("none", None, None)

    def effective(cid: int, model_value: str) -> str:
        edited = reviews.get(cid, none)[1]
        return edited if edited is not None else model_value
    out = []
    for spec in fields:
        claim = record.fields.get(spec.name)
        cid = field_ids.get(spec.name) if claim else None
        out.append({
            "name": spec.name, "question": spec.question, "label": spec.label, "group": spec.group,
            "value": effective(cid, claim.value) if cid else None,
            "evidence": [e.model_dump() for e in claim.evidence] if claim else [],
            "claim_id": cid, "model_value": claim.value if claim else None,
            "review": reviews.get(cid, none)[0] if cid else "none",
            "note": reviews.get(cid, none)[2] if cid else None,
            "own_note": effective(notes[spec.name][0], notes[spec.name][1]) if not claim and spec.name in notes else None,
            "own_note_id": notes[spec.name][0] if not claim and spec.name in notes else None,
        })
    limitations = [{**c.model_dump(), "claim_id": cid, "model_value": c.value,
                    "value": effective(cid, c.value), "review": reviews.get(cid, none)[0],
                    "note": reviews.get(cid, none)[2]} for c, cid in zip(record.limitations, lim_ids)]
    return {
        "paper": dict(paper),
        "meta": {"status": run["status"], "model": run["model"], "prompt_version": run["prompt_hash"],
                 "created_at": run["finished_at"], "error": run["error"]},
        "run_id": run["id"], "prompt_hash": run["prompt_hash"],
        "out_of_date": run["prompt_hash"] != current_hash,
        "fields": out, "sector": record.sector,
        "limitations": limitations, "stats": record.stats,
    }
