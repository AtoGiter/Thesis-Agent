"""Job routes: start, list, look at and cancel background jobs."""

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from thesis_agent.api.schemas import JobCreatedOut, JobOut
from thesis_agent.jobs.runner import JobFinished, _decode

JOB_TYPES = ("extract",)


class JobRequest(BaseModel):
    type: str
    paper_ids: list[int] | None = None
    model: str | None = None
    force: bool = False


def routes(get_conn) -> APIRouter:
    router = APIRouter(prefix="/api/v1/jobs")

    @router.post("", status_code=201, response_model=JobCreatedOut)
    def create(body: JobRequest, request: Request, conn=Depends(get_conn)) -> dict:
        if body.type not in JOB_TYPES:
            raise HTTPException(400, f'Unknown job type "{body.type}". Use: {", ".join(JOB_TYPES)}.')
        if body.paper_ids is not None and not body.paper_ids:
            raise HTTPException(400, "paper_ids is empty. Name at least one paper, or leave it out for every paper.")
        model = body.model or request.app.state.settings.llm_model
        if not model:
            raise HTTPException(400, "Choose a model: run `ollama list` to see the ones you have.")
        if body.paper_ids is None:
            ids = [r[0] for r in conn.execute(
                "SELECT id FROM papers WHERE readable = 1 AND is_scanned = 0 ORDER BY filename")]
        else:
            ids = list(dict.fromkeys(body.paper_ids))
            known = {r[0] for r in conn.execute(
                f"SELECT id FROM papers WHERE id IN ({','.join('?' * len(ids))})", ids)}
            for pid in ids:
                if pid not in known:
                    raise HTTPException(404, f"Paper {pid} not found")
        job_id = request.app.state.jobs.enqueue(body.type, {"paper_ids": ids, "model": model, "force": body.force})
        return {"id": job_id}

    @router.get("", response_model=list[JobOut])
    def list_jobs(limit: int = 50, conn=Depends(get_conn)) -> list[dict]:
        rows = conn.execute("SELECT * FROM jobs ORDER BY id DESC LIMIT ?", (max(1, min(limit, 500)),)).fetchall()
        return [_decode(r) for r in rows]

    @router.get("/{job_id}", response_model=JobOut)
    def one(job_id: int, request: Request) -> dict:
        try:
            return request.app.state.jobs.get(job_id)
        except KeyError:
            raise HTTPException(404, f"Job {job_id} not found")

    @router.post("/{job_id}/cancel", response_model=JobOut)
    def cancel(job_id: int, request: Request) -> dict:
        try:
            request.app.state.jobs.cancel(job_id)
        except KeyError:
            raise HTTPException(404, f"Job {job_id} not found")
        except JobFinished as e:
            raise HTTPException(409, str(e))
        return request.app.state.jobs.get(job_id)

    return router
