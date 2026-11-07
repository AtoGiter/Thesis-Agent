"""FastAPI app: health, folder scan, paper list, confidentiality labels, and the papers page."""
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Callable, Iterator
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel

from thesis_agent.config import Settings, get_settings
from thesis_agent.store.db import connect
from pydantic import Field

from thesis_agent.folder_picker import pick_folder
from thesis_agent.core.guard import Confidentiality, set_confidentiality, set_confidentiality_many
from thesis_agent.stages.prompts import prompt_hash
from thesis_agent.store.runs import current_run, load_record
from thesis_agent.stages.ingest import scan_folder
from thesis_agent.fields import ConfigError, load_fields
from thesis_agent.api.routes_jobs import routes as job_routes
from thesis_agent.jobs.runner import JobRunner
from thesis_agent.providers.base import LLMProvider

STATIC = Path(__file__).parent.parent / "static"
LOCAL_HOSTS = ["127.0.0.1", "localhost"]
PAPER_FIELDS = "id, filename, pages, language, is_scanned, readable, confidentiality"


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


def create_app(settings: Settings | None = None,
               provider_factory: Callable[[str], LLMProvider] | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.jobs.start()
        try:
            yield
        finally:
            app.state.jobs.stop()

    app = FastAPI(title="Thesis Agent", lifespan=lifespan)
    app.state.settings = settings or get_settings()
    app.state.jobs = JobRunner(app.state.settings.db_path, app.state.settings, provider_factory)
    app.state.fields = load_fields(app.state.settings.fields_path)  # ConfigError stops the server at start
    try:
        app.state.template = app.state.settings.template_path.read_text(encoding="utf-8")
    except OSError:
        raise ConfigError(f"Prompt template not found: {app.state.settings.template_path}.") from None

    # Local single-user tool: refuse DNS-rebinding (foreign Host) and cross-site writes (foreign Origin).
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=LOCAL_HOSTS)

    @app.middleware("http")
    async def same_origin_writes_only(request: Request, call_next):
        origin = request.headers.get("origin")
        if request.method not in ("GET", "HEAD", "OPTIONS") and origin:
            if urlparse(origin).hostname not in LOCAL_HOSTS:
                return JSONResponse({"detail": "Cross-site request refused"}, status_code=403)
        return await call_next(request)

    def get_conn(request: Request) -> Iterator:
        conn = connect(request.app.state.settings.db_path)
        try:
            yield conn
        finally:
            conn.close()

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/", response_class=HTMLResponse)
    def index() -> str:
        return (STATIC / "index.html").read_text(encoding="utf-8")

    @app.post("/pick-folder")
    def pick() -> dict:
        try:
            return {"folder": pick_folder()}
        except NotImplementedError:
            raise HTTPException(501, "Folder dialog is not available here; type the folder path instead.")
        except RuntimeError as e:
            raise HTTPException(500, str(e))

    @app.post("/scan")
    def scan(body: ScanRequest, request: Request, conn=Depends(get_conn)) -> dict:
        folder = body.folder or request.app.state.settings.papers_dir
        if not folder:
            raise HTTPException(400, "No papers folder set. Enter a folder path first.")
        try:
            return asdict(scan_folder(Path(folder), conn))
        except FileNotFoundError as e:
            raise HTTPException(404, str(e))

    @app.get("/papers")
    def papers(conn=Depends(get_conn)) -> list[dict]:
        rows = conn.execute(
            f"SELECT {PAPER_FIELDS}, (SELECT 1 FROM runs r WHERE r.paper_id = papers.id AND r.status = 'done' LIMIT 1) "
            "AS extracted FROM papers ORDER BY filename"
        ).fetchall()
        return [_paper(r) for r in rows]

    @app.get("/papers/{paper_id}/extraction")
    def extraction(paper_id: int, conn=Depends(get_conn)) -> dict:
        paper = conn.execute("SELECT id, filename FROM papers WHERE id = ?", (paper_id,)).fetchone()
        if paper is None:
            raise HTTPException(404, f"Paper {paper_id} not found")
        run = current_run(conn, paper_id)
        if run is None:
            raise HTTPException(404, "This paper has not been extracted yet. Run the extraction first.")
        record = load_record(conn, run["id"])
        fields = []
        for spec in app.state.fields:
            claim = record.fields.get(spec.name)
            fields.append({
                "name": spec.name, "question": spec.question, "label": spec.label, "group": spec.group,
                "value": claim.value if claim else None,
                "evidence": [e.model_dump() for e in claim.evidence] if claim else [],
            })
        return {
            "paper": dict(paper),
            "meta": {"status": run["status"], "model": run["model"], "prompt_version": run["prompt_hash"],
                     "created_at": run["finished_at"], "error": run["error"]},
            "run_id": run["id"], "prompt_hash": run["prompt_hash"],
            "out_of_date": run["prompt_hash"] != prompt_hash(app.state.template, app.state.fields),
            "fields": fields, "sector": record.sector,
            "limitations": [c.model_dump() for c in record.limitations], "stats": record.stats,
        }

    @app.post("/papers/confidentiality")
    def classify_many(body: BulkClassifyRequest, conn=Depends(get_conn)) -> dict:
        try:
            return {"updated": set_confidentiality_many(conn, body.ids, body.label)}
        except KeyError as e:
            raise HTTPException(404, f"Paper {e.args[0]} not found")

    @app.post("/papers/{paper_id}/confidentiality")
    def classify(paper_id: int, body: ClassifyRequest, conn=Depends(get_conn)) -> dict:
        try:
            set_confidentiality(conn, paper_id, body.label)
        except KeyError:
            raise HTTPException(404, f"Paper {paper_id} not found")
        return _paper(conn.execute(f"SELECT {PAPER_FIELDS} FROM papers WHERE id = ?", (paper_id,)).fetchone())

    app.include_router(job_routes(get_conn))
    return app


app = create_app()
