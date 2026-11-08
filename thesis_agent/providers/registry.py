"""Model backends by name. To add one: write a file in providers/ and add a register(...) line."""
from collections.abc import Callable

from thesis_agent.config import Settings
from thesis_agent.core.errors import ConfigError
from thesis_agent.providers.base import LLMProvider
from thesis_agent.providers.ollama import OllamaProvider

Factory = Callable[[Settings, str], LLMProvider]
_FACTORIES: dict[str, Factory] = {}


def register(name: str, factory: Factory) -> None:
    if name in _FACTORIES:
        raise ValueError(f'A provider called "{name}" is already registered.')
    _FACTORIES[name] = factory


def unregister(name: str) -> None:
    _FACTORIES.pop(name, None)


def registered_names() -> list[str]:
    return sorted(_FACTORIES)


def make_provider(name: str, model: str, settings: Settings) -> LLMProvider:
    factory = _FACTORIES.get(name)
    if factory is None:
        raise ConfigError(f'Unknown provider "{name}". Available: {", ".join(registered_names())}. See config/pipeline.yaml.')
    return factory(settings, model)


register("ollama", lambda settings, model: OllamaProvider(
    settings.ollama_host, model, timeout_s=settings.ollama_timeout_s,
    num_ctx=settings.ollama_num_ctx, think=settings.ollama_think))
