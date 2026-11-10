"""Reads config/pipeline.yaml: which model backend to use and how it is called."""
from pathlib import Path

import yaml

from thesis_agent.core.errors import ConfigError

ALLOWED = ("provider", "model", "think", "timeout_s", "num_ctx", "chunk_chars", "max_pages", "ollama_host",
           "thinking_enabled", "thinking_provider", "thinking_model", "thinking_max_context_chars")


def _number(v: object) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _int(v: object) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


# key -> (is the value acceptable, what to tell the owner)
RULES = {
    "provider": (lambda v: isinstance(v, str) and bool(v.strip()), "must be a name such as ollama"),
    "model": (lambda v: v is None or (isinstance(v, str) and bool(v.strip())), "must be a model name or null"),
    "think": (lambda v: isinstance(v, bool), "must be true or false without quotes"),
    "timeout_s": (lambda v: _number(v) and v > 0, "must be a number of seconds greater than 0"),
    "num_ctx": (lambda v: _int(v) and v > 0, "must be a whole number greater than 0"),
    "chunk_chars": (lambda v: _int(v) and v >= 1000, "must be a whole number of at least 1000"),
    "max_pages": (lambda v: _int(v) and v >= 1, "must be a whole number of at least 1"),
    "ollama_host": (lambda v: isinstance(v, str) and bool(v.strip()), "must be an address such as http://127.0.0.1:11434"),
    "thinking_enabled": (lambda v: isinstance(v, bool), "must be true or false without quotes"),
    "thinking_provider": (lambda v: v is None or (isinstance(v, str) and bool(v.strip())),
                          "must be a provider name such as ollama, or null for the provider above"),
    "thinking_model": (lambda v: v is None or (isinstance(v, str) and bool(v.strip())),
                       "must be a model name, or null for the model above"),
    "thinking_max_context_chars": (lambda v: _int(v) and v >= 1000, "must be a whole number of at least 1000"),
}


def load_pipeline(path: Path) -> dict:
    """Return the settings written in the file, checked. A missing or empty file gives {}.
    Any problem raises ConfigError with a plain message naming the real path."""
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except OSError as e:
        raise ConfigError(f"{path} could not be read: {e.strerror or type(e).__name__}.") from None
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError:
        raise ConfigError(f"{path} is not valid YAML. Check the indentation and the colons.") from None
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: expected lines like \"max_pages: 80\". Allowed settings: {', '.join(ALLOWED)}.")
    for key in data:
        if key not in ALLOWED:
            raise ConfigError(f'{path}: unknown setting "{key}". Allowed settings: {", ".join(ALLOWED)}.')
    for key, value in data.items():
        ok, hint = RULES[key]
        if not ok(value):
            raise ConfigError(f'{path}: "{key}" {hint}.')
    return data
