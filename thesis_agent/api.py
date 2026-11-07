"""FastAPI app. Routes are added task by task."""
from fastapi import FastAPI

from thesis_agent.config import Settings, get_settings


def create_app(settings: Settings | None = None) -> FastAPI:
    app = FastAPI(title="Thesis Agent")
    app.state.settings = settings or get_settings()

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
