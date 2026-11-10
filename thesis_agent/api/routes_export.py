"""Export routes (v1 only): the results as a Word document, built in memory and never written to disk."""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from thesis_agent.stages.export_docx import build_docx
from thesis_agent.stages.prompts import prompt_hash
from thesis_agent.store.runs import current_done_hashes

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MAX_PAPERS = 500
MAX_FIELDS = 60


class DocxRequest(BaseModel):
    paper_ids: list[int] | None = None
    include_evidence: bool = True
    field_names: list[str] | None = None


def routes(get_conn) -> APIRouter:
    router = APIRouter(prefix="/api/v1")

    @router.post("/exports/docx", responses={200: {"content": {DOCX: {}}, "description": "The .docx file"}})
    def export_docx(body: DocxRequest, request: Request, conn=Depends(get_conn)) -> Response:
        state = request.app.state
        if body.paper_ids is not None:
            if not body.paper_ids:
                raise HTTPException(422, "Choose at least one paper to export.")
            if len(body.paper_ids) > MAX_PAPERS:
                raise HTTPException(422, f"Too many papers: the limit is {MAX_PAPERS} per export.")
            known = {r[0] for r in conn.execute("SELECT id FROM papers")}
            for pid in body.paper_ids:
                if pid not in known:
                    raise HTTPException(404, f"Paper {pid} not found")
            ids = body.paper_ids
        else:
            ids = sorted(current_done_hashes(conn))
        fields = state.fields
        if body.field_names is not None:
            if not body.field_names:
                raise HTTPException(422, "Choose at least one field to export.")
            if len(body.field_names) > MAX_FIELDS:
                raise HTTPException(422, f"Too many fields: the limit is {MAX_FIELDS} per export.")
            wanted = set(body.field_names)
            known_names = {f.name for f in fields}
            for name in body.field_names:
                if name not in known_names:
                    raise HTTPException(422, f'Unknown field "{name}".')
            fields = [f for f in fields if f.name in wanted]
        data, skipped = build_docx(conn, ids, fields, include_evidence=body.include_evidence,
                                   current_hash=prompt_hash(state.template, state.fields))
        if len(skipped) == len(set(ids)):
            raise HTTPException(400, "No papers with results to export.")
        return Response(content=data, media_type=DOCX, headers={
            "Content-Disposition": f'attachment; filename="thesis-results-{date.today().isoformat()}.docx"',
            "X-Exported-Papers": str(len(set(ids)) - len(skipped)),
            "X-Skipped-Papers": ",".join(str(i) for i in skipped),
        })

    return router
