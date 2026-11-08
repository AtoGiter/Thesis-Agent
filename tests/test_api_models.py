"""GET /api/v1/models: installed Ollama models. Tests use httpx.MockTransport via app.state.http_transport."""
import httpx
import pytest
from fastapi.testclient import TestClient

from thesis_agent.api import create_app
from thesis_agent.config import Settings


def _client(tmp_path, handler):
    app = create_app(Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c"))
    app.state.http_transport = httpx.MockTransport(handler)
    return TestClient(app, base_url="http://127.0.0.1")


def test_models_contract_keys_and_values(tmp_path):
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(200, json={"models": [{"name": "qwen3:8b", "size": 5200000000, "digest": "x"},
                                                    {"name": "llama3:latest"}]})

    body = _client(tmp_path, handler).get("/api/v1/models").json()
    assert set(body) == {"models", "error"} and body["error"] is None
    assert all(set(m) == {"name", "size_bytes"} for m in body["models"])
    assert body["models"] == [{"name": "qwen3:8b", "size_bytes": 5200000000},
                              {"name": "llama3:latest", "size_bytes": None}]
    assert seen == ["http://127.0.0.1:11434/api/tags"]


@pytest.mark.parametrize("exc", [httpx.ConnectError("refused"), httpx.ReadTimeout("slow")])
def test_ollama_not_running_message(tmp_path, exc):
    def handler(request):
        raise exc
    body = _client(tmp_path, handler).get("/api/v1/models").json()
    assert body == {"models": [], "error": "Ollama is not running. Start the Ollama app, then reload."}


@pytest.mark.parametrize("response", [httpx.Response(500, text="boom"), httpx.Response(200, text="not json"),
                                      httpx.Response(200, json={"nope": 1}), httpx.Response(200, json=[1])])
def test_other_problems_give_reading_error(tmp_path, response):
    body = _client(tmp_path, lambda r: response).get("/api/v1/models").json()
    assert body == {"models": [], "error": "Could not read the list of models from Ollama."}


@pytest.mark.parametrize("host", ["not a url", "http://", "ftp://example.org", "", "http://[::1", "http://x:abc"])
def test_malformed_ollama_host_is_a_plain_error_not_a_500(tmp_path, host):
    app = create_app(Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c", ollama_host=host))
    body = TestClient(app, base_url="http://127.0.0.1").get("/api/v1/models")
    assert body.status_code == 200
    assert body.json() == {"models": [], "error": "Could not read the list of models from Ollama."}
