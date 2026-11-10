"""Shared helpers for browser tests: a real local server with a scripted model, and a gated provider."""
import socket
import threading
import time

import httpx
import uvicorn

from tests.fakes import FakeProvider
from thesis_agent.api import create_app


class GatedProvider(FakeProvider):
    """A scripted model that waits for `gate` before it answers, so a test can watch a job while it runs."""

    def __init__(self, responses):
        super().__init__(responses)
        self.gate = threading.Event()
        self.started = threading.Event()

    def complete_json(self, system, user):
        self.started.set()
        if not self.gate.wait(30):
            raise RuntimeError("test gate was never opened")
        return super().complete_json(system, user)


def serve(settings, provider_factory=None, **app_kwargs):
    """Start the app on a free port. Returns (base_url, server, app); set server.should_exit = True to stop."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    app = create_app(settings, provider_factory=provider_factory, **app_kwargs)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    for _ in range(50):
        try:
            httpx.get(base + "/health")
            break
        except httpx.HTTPError:
            time.sleep(0.1)
    return base, server, app
