"""Ollama provider. A local server never sends text off this machine."""
from urllib.parse import urlparse

import httpx

from thesis_agent.providers.base import ProviderUnavailable


LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


class OllamaProvider:
    name = "ollama"

    def __init__(
        self,
        host: str,
        model: str,
        timeout_s: float = 300.0,
        transport: httpx.BaseTransport | None = None,
        num_ctx: int = 16384,
        think: bool = False,
    ) -> None:
        self.host = host.rstrip("/")
        self.model = model
        self.timeout_s = timeout_s
        self.transport = transport
        self.num_ctx = num_ctx
        self.think = think

    @property
    def remote(self) -> bool:
        """True when the text may leave this machine: an Ollama cloud model, or a non-local server."""
        return "cloud" in self.model.lower() or urlparse(self.host).hostname not in LOOPBACK_HOSTS

    def complete_json(self, system: str, user: str) -> str:
        payload = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "stream": False,
            "format": "json",
            "think": self.think,  # False by default: qwen3-style models otherwise spend minutes "thinking"
            "options": {"temperature": 0, "num_ctx": self.num_ctx},
        }
        try:
            with httpx.Client(transport=self.transport, timeout=self.timeout_s) as client:
                response = client.post(f"{self.host}/api/chat", json=payload)
        except httpx.ConnectError:
            raise ProviderUnavailable("Ollama is not running. Start the Ollama app, then try again.")
        except httpx.TimeoutException:
            raise ProviderUnavailable(f"The model took longer than {self.timeout_s:g} seconds.")
        except (httpx.HTTPError, httpx.InvalidURL) as e:
            raise ProviderUnavailable(
                f"Could not talk to Ollama at {self.host} ({type(e).__name__}). Check that it is running."
            )
        if response.status_code == 404:
            raise ProviderUnavailable(
                f"Model '{self.model}' is not downloaded. Run: ollama pull {self.model}"
            )
        if response.status_code != 200:
            detail = _error_text(response)
            raise ProviderUnavailable(
                f"Ollama returned HTTP {response.status_code}" + (f": {detail}" if detail else ".")
            )
        try:
            data = response.json()
        except ValueError:
            raise ProviderUnavailable("Unexpected reply from Ollama (not JSON).")
        if isinstance(data, dict) and data.get("error"):
            raise ProviderUnavailable(f"Ollama error: {data['error']}")
        try:
            return data["message"]["content"]
        except (KeyError, TypeError):
            raise ProviderUnavailable("Unexpected reply from Ollama (no message in the answer).")


def _error_text(response: httpx.Response) -> str:
    try:
        data = response.json()
        return str(data.get("error", "")) if isinstance(data, dict) else ""
    except ValueError:
        return ""
