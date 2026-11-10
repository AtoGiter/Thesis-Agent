"""Model list: the models installed in the local Ollama app.

Tests never reach a real Ollama: set `app.state.http_transport` to an `httpx.MockTransport`
(it is None in production, which means a normal network connection).
"""
import httpx
from fastapi import APIRouter, Request

from thesis_agent.api.schemas import ModelsOut

NOT_RUNNING = "Ollama is not running. Start the Ollama app, then reload."
UNREADABLE = "Could not read the list of models from Ollama."
TIMEOUT_S = 2.0


def routes() -> APIRouter:
    router = APIRouter(prefix="/api/v1")

    @router.get("/models", response_model=ModelsOut)
    def models(request: Request) -> dict:
        host = request.app.state.settings.ollama_host.rstrip("/")
        transport = getattr(request.app.state, "http_transport", None)
        try:
            with httpx.Client(transport=transport, timeout=TIMEOUT_S) as client:
                res = client.get(host + "/api/tags")
            res.raise_for_status()
            items = res.json()["models"]
            found = [{"name": str(m["name"]), "size_bytes": m.get("size") if isinstance(m.get("size"), int) else None}
                     for m in items]
        except httpx.InvalidURL:  # a malformed ollama_host (not a url, bad port): a plain message, not a 500
            return {"models": [], "error": UNREADABLE}
        except (httpx.ConnectError, httpx.TimeoutException):
            return {"models": [], "error": NOT_RUNNING}
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
            return {"models": [], "error": UNREADABLE}
        return {"models": found, "error": None}

    return router
