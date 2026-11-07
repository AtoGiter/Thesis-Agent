"""Model providers. A local provider never sends text off this machine; a remote one is policy-gated."""
import sqlite3
from typing import Protocol

import httpx

from thesis_agent.budget import BudgetGuard
from thesis_agent.guard import assert_sendable


class ProviderUnavailable(Exception):
    """The model cannot be reached or used right now (message tells the owner what to do)."""


class ProviderPolicyError(Exception):
    """The call is not allowed by the confidentiality or budget rules."""


class LLMProvider(Protocol):
    name: str
    model: str
    remote: bool

    def complete_json(self, system: str, user: str) -> str: ...


class OllamaProvider:
    name = "ollama"
    remote = False

    def __init__(
        self,
        host: str,
        model: str,
        timeout_s: float = 300.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.host = host.rstrip("/")
        self.model = model
        self.timeout_s = timeout_s
        self.transport = transport

    def complete_json(self, system: str, user: str) -> str:
        payload = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "stream": False,
            "format": "json",
            "options": {"temperature": 0},
        }
        try:
            with httpx.Client(transport=self.transport, timeout=self.timeout_s) as client:
                response = client.post(f"{self.host}/api/chat", json=payload)
        except httpx.ConnectError:
            raise ProviderUnavailable("Ollama is not running. Start the Ollama app, then try again.")
        except httpx.TimeoutException:
            raise ProviderUnavailable(f"The model took longer than {self.timeout_s:g} seconds.")
        if response.status_code == 404:
            raise ProviderUnavailable(
                f"Model '{self.model}' is not downloaded. Run: ollama pull {self.model}"
            )
        if response.status_code != 200:
            raise ProviderUnavailable(f"Ollama returned HTTP {response.status_code}.")
        return response.json()["message"]["content"]


def ensure_allowed(
    conn: sqlite3.Connection,
    provider: LLMProvider,
    paper_id: int,
    budget: BudgetGuard | None,
    estimated_eur: float = 0.0,
) -> None:
    """Local providers always pass. Remote ones need an 'unclassified' paper and budget headroom."""
    if not provider.remote:
        return
    if budget is None:
        raise ProviderPolicyError("A remote provider needs a budget guard.")
    assert_sendable(conn, paper_id)
    budget.check(estimated_eur)
