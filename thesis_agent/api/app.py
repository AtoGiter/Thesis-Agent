"""FastAPI app: health, folder scan, paper list, confidentiality labels, and the papers page."""
import mimetypes
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path
from typing import Callable, Iterator
from urllib.parse import urlparse

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from thesis_agent.config import Settings, get_settings
from thesis_agent.store.db import connect
from thesis_agent.fields import ConfigError, load_fields
from thesis_agent.stages.prompts import THINKING_PLACEHOLDERS, load_template
from thesis_agent.api.routes_jobs import routes as job_routes
from thesis_agent.api.routes_models import routes as model_routes
from thesis_agent.api.routes_dashboards import routes as dashboard_routes
from thesis_agent.api.routes_panel import routes as panel_routes
from thesis_agent.api.routes_plan import routes as plan_routes
from thesis_agent.api.routes_project_data import routes as project_data_routes
from thesis_agent.api.routes_review import routes as review_routes
from thesis_agent.api.routes_papers import routes as paper_routes
from thesis_agent.api.routes_fields import routes as field_routes
from thesis_agent.api.routes_export import routes as export_routes
from thesis_agent.api.actions import execute_action
from thesis_agent.api.routes_assistant import routes as assistant_routes, speak_thinking_reply, voice_routes
from thesis_agent.api.thinking import ThinkingJobs
from thesis_agent.assistant.answers import answer
from thesis_agent.jobs.runner import JobRunner
from thesis_agent.providers.base import LLMProvider

STATIC = Path(__file__).parent.parent / "static"
LOCAL_HOSTS = ["127.0.0.1", "localhost"]
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")


class RevalidatedStatic(StaticFiles):
    """StaticFiles that tells the browser to re-check with the ETag on every load, so edited JS/CSS shows at once."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


def create_app(settings: Settings | None = None,
               provider_factory: Callable[[str], LLMProvider] | None = None,
               conversation_clock: Callable[[], float] | None = None,
               voice_service=None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.jobs.start()
        try:
            yield
        finally:
            app.state.thinking.cancel_all()
            app.state.jobs.stop()

    app = FastAPI(title="Thesis Agent", lifespan=lifespan)
    app.state.settings = settings or get_settings()
    app.state.jobs = JobRunner(app.state.settings.db_path, app.state.settings, provider_factory)
    app.state.http_transport = None  # tests set an httpx.MockTransport so no real Ollama is contacted
    app.state.fields = load_fields(app.state.settings.fields_path)  # ConfigError stops the server at start
    app.state.template = load_template(app.state.settings.template_path)  # ConfigError stops the server at start
    app.state.thinking_template = load_template(app.state.settings.thinking_template_path,
                                                THINKING_PLACEHOLDERS)  # ConfigError stops the server at start
    # The thinking layer: provider from the registry and Settings, policy per paper (api/thinking.py). A finished
    # voice-originated job is read aloud by the voice service (speak_thinking_reply, called with no lock held).
    app.state.thinking = ThinkingJobs(lambda: app.state.settings, lambda: app.state.fields,
                                      lambda: app.state.thinking_template,
                                      on_done=lambda done: speak_thinking_reply(app.state, done))

    # the spoken-reply limit is the one setting; tests inject a fake assistant
    app.state.answer_fn = partial(answer, spoken_max=app.state.settings.voice_max_spoken_chars)
    # Called by the dialogue engine only after an explicit yes/ja; tests inject a fake.
    app.state.execute_action = lambda action: execute_action(app.state.jobs, app.state.settings, action.payload)
    app.state.voice_service = voice_service  # None: the real one is built on the first voice request (lazily)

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
        # FastAPI may run a dependency's setup, the handler and its cleanup on different worker threads;
        # the connection is still used by one request at a time, so cross-thread use is safe here.
        conn = connect(request.app.state.settings.db_path, check_same_thread=False)
        try:
            yield conn
        finally:
            conn.close()

    @app.get("/", response_class=HTMLResponse)
    def index() -> str:
        return (STATIC / "index.html").read_text(encoding="utf-8")

    app.mount("/static", RevalidatedStatic(directory=STATIC), name="static")
    app.include_router(paper_routes(get_conn))
    app.include_router(job_routes(get_conn))
    app.include_router(review_routes(get_conn, app.state))
    app.include_router(model_routes())
    app.include_router(panel_routes(get_conn, app.state))
    app.include_router(plan_routes(get_conn, app.state))
    app.include_router(dashboard_routes(get_conn, app.state))
    app.include_router(project_data_routes(get_conn, app.state))
    app.include_router(field_routes(get_conn))
    app.include_router(export_routes(get_conn))
    app.include_router(assistant_routes(get_conn, app.state, conversation_clock))
    app.include_router(voice_routes(app.state))
    return app


app = create_app()
