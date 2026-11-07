"""Review routes: approve, edit or note a claim, and add the author's own note to an unanswered field.
v1 only. Nothing here changes a model claim row; see store/reviews.py."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from thesis_agent.api.schemas import OwnNoteOut, ReviewOut
from thesis_agent.store.reviews import (ReviewError, add_own_note, add_review, effective_value, latest_note,
                                        review_state)

HAS_ANSWER = "This field already has an answer; use Add note on it instead."


class ReviewRequest(BaseModel):
    action: Literal["approve", "edit", "note"]
    edited_value: str | None = None
    note: str | None = None


class NoteRequest(BaseModel):
    text: str


def routes(get_conn, state) -> APIRouter:
    router = APIRouter(prefix="/api/v1")

    @router.patch("/claims/{claim_id}/review", response_model=ReviewOut)
    def review(claim_id: int, body: ReviewRequest, conn=Depends(get_conn)) -> dict:
        row = conn.execute(
            "SELECT c.value, c.supporting_note, r.status FROM claims c JOIN runs r ON r.id = c.run_id "
            "WHERE c.id = ?", (claim_id,)).fetchone()
        if row is None:
            raise HTTPException(404, f"Claim {claim_id} not found.")
        if row[2] != "done":
            raise HTTPException(409, "This claim belongs to a run that has no finished results.")
        try:
            add_review(conn, claim_id, body.action, body.edited_value, body.note)
        except ReviewError as e:
            raise HTTPException(422, str(e))
        return {"claim_id": claim_id, "review": review_state(conn, claim_id),
                "value": effective_value(conn, claim_id), "model_value": row[0],
                "note": latest_note(conn, claim_id)}

    @router.post("/runs/{run_id}/fields/{field}/note", status_code=201, response_model=OwnNoteOut)
    def own_note(run_id: int, field: str, body: NoteRequest, conn=Depends(get_conn)) -> dict:
        if conn.execute("SELECT 1 FROM runs WHERE id = ?", (run_id,)).fetchone() is None:
            raise HTTPException(404, f"Run {run_id} not found.")
        if field not in {f.name for f in state.fields}:
            raise HTTPException(404, f'Field "{field}" not found.')
        try:
            cid = add_own_note(conn, run_id, field, body.text)
        except ReviewError as e:
            code = 409 if str(e) == HAS_ANSWER else 422
            raise HTTPException(code, str(e))
        text = conn.execute("SELECT supporting_note FROM claims WHERE id = ?", (cid,)).fetchone()[0]
        return {"claim_id": cid, "field": field, "text": text}

    return router
