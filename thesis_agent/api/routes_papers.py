"""Paper routes. Each handler is served on /api/v1/... and, hidden from the docs, on its old path."""
from dataclasses import asdict
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from thesis_agent.api.schemas import (ExtractionOut, FolderOut, PaperOut, RunOut, ScanOut, UpdatedOut)
from thesis_agent.core.guard import Confidentiality, set_confidentiality, set_confidentiality_many
from thesis_agent.folder_picker import pick_folder
from thesis_agent.stages.ingest import scan_folder
from thesis_agent.stages.prompts import prompt_hash
from thesis_agent.store.reviews import claim_ids, effective_value, latest_note, own_notes, review_state
from thesis_agent.store.runs import current_done_hashes, current_run, list_runs, load_record

PAPER_FIELDS = "id, filename, pages, language, is_scanned, readable, confidentiality"
NO_RESULTS = "That run has no results for this paper."


class ScanRequest(BaseModel):
    folder: str | None = None


class ClassifyRequest(BaseModel):
    label: Confidentiality


class BulkClassifyRequest(BaseModel):
    ids: list[int] = Field(min_length=1)
    label: Confidentiality


def _paper(row) -> dict:
    d = dict(row)
    d["is_scanned"] = bool(d["is_scanned"])
    d["readable"] = bool(d["readable"])
    d["extracted"] = bool(d.get("extracted"))
    return d


def routes(get_conn) -> APIRouter:
    router = APIRouter()

    def both(method: str, path: str, **kw):
        """Register a handler on /api/v1<path> and, hidden from the docs, on <path>."""
        def deco(fn):
            add = getattr(router, method)
            add("/api/v1" + path, **kw)(fn)
            add(path, include_in_schema=False, **kw)(fn)
            return fn
        return deco

    @both("get", "/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @both("post", "/pick-folder", response_model=FolderOut)
    def pick() -> dict:
        try:
            return {"folder": pick_folder()}
        except NotImplementedError:
            raise HTTPException(501, "Folder dialog is not available here; type the folder path instead.")
        except RuntimeError as e:
            raise HTTPException(500, str(e))

    @both("post", "/scan", response_model=ScanOut)
    def scan(body: ScanRequest, request: Request, conn=Depends(get_conn)) -> dict:
        folder = body.folder or request.app.state.settings.papers_dir
        if not folder:
            raise HTTPException(400, "No papers folder set. Enter a folder path first.")
        try:
            return asdict(scan_folder(Path(folder), conn))
        except FileNotFoundError as e:
            raise HTTPException(404, str(e))

    @both("get", "/papers", response_model=list[PaperOut])
    def papers(request: Request, conn=Depends(get_conn)) -> list[dict]:
        rows = conn.execute(
            f"SELECT {PAPER_FIELDS}, (SELECT 1 FROM runs r WHERE r.paper_id = papers.id AND r.status = 'done' LIMIT 1) "
            "AS extracted FROM papers ORDER BY filename"
        ).fetchall()
        now = prompt_hash(request.app.state.template, request.app.state.fields)
        hashes = current_done_hashes(conn)
        return [{**_paper(r), "out_of_date": hashes.get(r["id"], now) != now} for r in rows]

    @both("get", "/papers/{paper_id}/extraction", response_model=ExtractionOut)
    def extraction(paper_id: int, request: Request, run_id: int | None = None, conn=Depends(get_conn)) -> dict:
        state = request.app.state
        paper = conn.execute("SELECT id, filename FROM papers WHERE id = ?", (paper_id,)).fetchone()
        if paper is None:
            raise HTTPException(404, f"Paper {paper_id} not found")
        if run_id is None:
            run = current_run(conn, paper_id)
            if run is None:
                raise HTTPException(404, "This paper has not been extracted yet. Run the extraction first.")
        else:
            run = conn.execute("SELECT * FROM runs WHERE id = ? AND paper_id = ? AND status = 'done'",
                               (run_id, paper_id)).fetchone()
            if run is None:
                raise HTTPException(404, NO_RESULTS)
        record = load_record(conn, run["id"])
        field_ids, lim_ids = claim_ids(conn, run["id"])
        notes = own_notes(conn, run["id"])
        fields = []
        for spec in state.fields:
            claim = record.fields.get(spec.name)
            cid = field_ids.get(spec.name) if claim else None
            fields.append({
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
            "out_of_date": run["prompt_hash"] != prompt_hash(state.template, state.fields),
            "fields": fields, "sector": record.sector,
            "limitations": limitations, "stats": record.stats,
        }

    @router.get("/api/v1/papers/{paper_id}/runs", response_model=list[RunOut])
    def runs(paper_id: int, request: Request, conn=Depends(get_conn)) -> list[dict]:
        if conn.execute("SELECT 1 FROM papers WHERE id = ?", (paper_id,)).fetchone() is None:
            raise HTTPException(404, f"Paper {paper_id} not found")
        state = request.app.state
        now = prompt_hash(state.template, state.fields)
        cur = current_run(conn, paper_id)
        cur_id = cur["id"] if cur else None
        return [{
            "id": r["id"], "status": r["status"], "provider": r["provider"], "model": r["model"],
            "prompt_hash": r["prompt_hash"], "error": r["error"], "started_at": r["started_at"],
            "finished_at": r["finished_at"], "out_of_date": r["prompt_hash"] != now,
            "is_current": r["id"] == cur_id,
        } for r in list_runs(conn, paper_id)]

    @both("post", "/papers/confidentiality", response_model=UpdatedOut)
    def classify_many(body: BulkClassifyRequest, conn=Depends(get_conn)) -> dict:
        try:
            return {"updated": set_confidentiality_many(conn, body.ids, body.label)}
        except KeyError as e:
            raise HTTPException(404, f"Paper {e.args[0]} not found")

    @both("post", "/papers/{paper_id}/confidentiality", response_model=PaperOut)
    def classify(paper_id: int, body: ClassifyRequest, conn=Depends(get_conn)) -> dict:
        try:
            set_confidentiality(conn, paper_id, body.label)
        except KeyError:
            raise HTTPException(404, f"Paper {paper_id} not found")
        return _paper(conn.execute(f"SELECT {PAPER_FIELDS} FROM papers WHERE id = ?", (paper_id,)).fetchone())

    return router
