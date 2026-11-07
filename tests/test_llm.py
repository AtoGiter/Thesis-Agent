import json
from datetime import datetime

import httpx
import pytest

from tests.fakes import FakeProvider
from thesis_agent.budget import BudgetExceeded, BudgetGuard
from thesis_agent.guard import ConfidentialPaperError, set_confidentiality
from thesis_agent.llm import OllamaProvider, ProviderPolicyError, ProviderUnavailable, ensure_allowed


def _ollama(handler, **kw):
    return OllamaProvider("http://127.0.0.1:11434", "llama-test", transport=httpx.MockTransport(handler), **kw)


def test_ollama_sends_expected_request():
    seen = {}

    def handler(request):
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"message": {"content": "{}"}})

    _ollama(handler).complete_json("SYS", "USER")
    body = seen["body"]
    assert seen["path"] == "/api/chat"
    assert body["model"] == "llama-test" and body["stream"] is False and body["format"] == "json"
    assert body["options"]["temperature"] == 0
    assert [(m["role"], m["content"]) for m in body["messages"]] == [("system", "SYS"), ("user", "USER")]


def test_ollama_returns_message_content():
    p = _ollama(lambda r: httpx.Response(200, json={"message": {"content": '{"a": 1}'}}))
    assert p.complete_json("s", "u") == '{"a": 1}'
    assert (p.name, p.remote, p.model) == ("ollama", False, "llama-test")


def test_ollama_not_running_message():
    def handler(request):
        raise httpx.ConnectError("refused")

    with pytest.raises(ProviderUnavailable, match="Ollama is not running"):
        _ollama(handler).complete_json("s", "u")


def test_ollama_model_missing_message():
    with pytest.raises(ProviderUnavailable, match="ollama pull llama-test"):
        _ollama(lambda r: httpx.Response(404, json={"error": "model not found"})).complete_json("s", "u")


def test_ollama_timeout_message():
    def handler(request):
        raise httpx.ReadTimeout("slow")

    with pytest.raises(ProviderUnavailable, match="longer than 7 seconds"):
        _ollama(handler, timeout_s=7).complete_json("s", "u")


def test_ollama_other_http_error_is_unavailable():
    with pytest.raises(ProviderUnavailable, match="HTTP 500"):
        _ollama(lambda r: httpx.Response(500)).complete_json("s", "u")


def _paper(conn, label):
    cur = conn.execute("INSERT INTO papers (sha256, path, filename) VALUES ('s', '/x', 'a.pdf')")
    conn.commit()
    if label != "unreviewed":
        set_confidentiality(conn, cur.lastrowid, label)
    return cur.lastrowid


def _budget(conn, cap):
    return BudgetGuard(conn, cap_eur=cap, now=lambda: datetime(2026, 11, 8))


def test_local_provider_allowed_for_confidential_paper(conn):
    pid = _paper(conn, "confidential")
    ensure_allowed(conn, FakeProvider(["{}"], remote=False), pid, None)


@pytest.mark.parametrize("label", ["confidential", "unreviewed"])
def test_remote_provider_blocked_for_confidential_and_unreviewed(conn, label):
    pid = _paper(conn, label)
    with pytest.raises(ConfidentialPaperError):
        ensure_allowed(conn, FakeProvider(["{}"], remote=True), pid, _budget(conn, 10.0))


def test_remote_provider_blocked_when_cap_is_zero(conn):
    pid = _paper(conn, "unclassified")
    with pytest.raises(BudgetExceeded):
        ensure_allowed(conn, FakeProvider(["{}"], remote=True), pid, _budget(conn, 0.0), estimated_eur=0.01)


def test_remote_provider_without_budget_refused(conn):
    pid = _paper(conn, "unclassified")
    with pytest.raises(ProviderPolicyError):
        ensure_allowed(conn, FakeProvider(["{}"], remote=True), pid, None)


def test_remote_provider_allowed_for_unclassified_with_budget(conn):
    pid = _paper(conn, "unclassified")
    ensure_allowed(conn, FakeProvider(["{}"], remote=True), pid, _budget(conn, 10.0), estimated_eur=1.0)
