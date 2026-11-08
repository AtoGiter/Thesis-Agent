"""Model backends by name. To add one: write a file in providers/ and add a register(...) line."""
from collections.abc import Callable
from typing import Protocol

from thesis_agent.core.errors import ConfigError
from thesis_agent.providers.base import LLMProvider
from thesis_agent.providers.ollama import OllamaProvider

class SettingsLike(Protocol):
    """What factories read from the app settings (the real Settings fits; providers must not import config)."""
    ollama_host: str
    ollama_timeout_s: float
    ollama_num_ctx: int
    ollama_think: bool


Factory = Callable[[SettingsLike, str], LLMProvider]
_FACTORIES: dict[str, Factory] = {}


def register(name: str, factory: Factory) -> None:
    if name in _FACTORIES:
        raise ValueError(f'A provider called "{name}" is already registered.')
    _FACTORIES[name] = factory


def unregister(name: str) -> None:
    _FACTORIES.pop(name, None)


def registered_names() -> list[str]:
    return sorted(_FACTORIES)


def make_provider(name: str, model: str, settings: SettingsLike) -> LLMProvider:
    factory = _FACTORIES.get(name)
    if factory is None:
        raise ConfigError(f'Unknown provider "{name}". Available: {", ".join(registered_names())}. See config/pipeline.yaml.')
    return factory(settings, model)


register("ollama", lambda settings, model: OllamaProvider(
    settings.ollama_host, model, timeout_s=settings.ollama_timeout_s,
    num_ctx=settings.ollama_num_ctx, think=settings.ollama_think))
