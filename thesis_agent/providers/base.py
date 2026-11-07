"""Provider interface shared by all model backends."""
from typing import Protocol


class ProviderUnavailable(Exception):
    """The model cannot be reached or used right now (message tells the owner what to do)."""


class LLMProvider(Protocol):
    name: str
    model: str
    remote: bool

    def complete_json(self, system: str, user: str) -> str: ...
