import ast
import importlib
from pathlib import Path

import pytest

MODULES = [
    "thesis_agent.core.schema", "thesis_agent.core.quotes", "thesis_agent.core.guard",
    "thesis_agent.core.budget", "thesis_agent.core.policy",
    "thesis_agent.providers.base", "thesis_agent.providers.ollama", "thesis_agent.providers.registry",
    "thesis_agent.stages.ingest", "thesis_agent.stages.parse", "thesis_agent.stages.chunking",
    "thesis_agent.stages.prompts", "thesis_agent.stages.extract",
    "thesis_agent.store.db", "thesis_agent.api.app", "thesis_agent.assistant.thinking", "thesis_agent.api.thinking",
]


@pytest.mark.parametrize("name", MODULES)
def test_layer_modules_import(name):
    importlib.import_module(name)


def test_api_package_reexports():
    from thesis_agent.api import app, create_app  # noqa: F401


def test_core_imports_nothing_above_it():
    core = Path(__file__).parent.parent / "thesis_agent" / "core"
    forbidden = {"providers", "stages", "store", "jobs", "api"}
    files = list(core.glob("*.py"))
    assert files
    for path in files:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            for n in names:
                parts = n.split(".")
                layer = parts[1] if parts[0] == "thesis_agent" and len(parts) > 1 else parts[0]
                assert layer not in forbidden, f"{path.name} imports {n}"


def _import_targets(path: Path, package: str) -> list[str]:
    """Absolute dotted names every import in the file points at (relative imports resolved)."""
    targets = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            targets += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package.split(".")[: len(package.split(".")) - (node.level - 1)]
                mod = ".".join(base + ([node.module] if node.module else []))
            else:
                mod = node.module or ""
            targets.append(mod)
            targets += [f"{mod}.{a.name}" for a in node.names]  # from thesis_agent import config
    return targets


def test_providers_import_only_core_stdlib_and_themselves():
    providers = Path(__file__).parent.parent / "thesis_agent" / "providers"
    files = list(providers.glob("*.py"))
    assert files
    for path in files:
        for t in _import_targets(path, "thesis_agent.providers"):
            parts = t.split(".")
            if parts[0] != "thesis_agent" or parts == ["thesis_agent"]:
                continue  # standard library, third party, or the bare package of "from thesis_agent import x"
            assert parts[1] in {"core", "providers"}, f"{path.name} imports {t}"


def _layer_imports_ok(layer: str, allowed: set[str]):
    pkg = Path(__file__).parent.parent / "thesis_agent" / layer
    files = list(pkg.glob("*.py"))
    for path in files:
        for t in _import_targets(path, f"thesis_agent.{layer}"):
            parts = t.split(".")
            if parts[0] != "thesis_agent" or parts == ["thesis_agent"]:
                continue
            assert parts[1] not in {"api", "jobs"}, f"{path.name} imports {t}"
            assert parts[1] in allowed, f"{path.name} imports {t}"
    return files


def test_voice_and_assistant_layers_do_not_import_api_or_jobs():
    assert _layer_imports_ok("voice", {"core", "voice"})
    # the assistant package arrives in a later task; check it once it exists
    if (Path(__file__).parent.parent / "thesis_agent" / "assistant").is_dir():
        _layer_imports_ok("assistant", {"core", "store", "fields", "assistant"})


def test_voice_package_is_covered_by_packaging():
    import tomllib
    root = Path(__file__).parent.parent
    cfg = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    assert "thesis_agent*" in cfg["tool"]["setuptools"]["packages"]["find"]["include"]
    assert (root / "thesis_agent" / "voice" / "__init__.py").is_file()
    voice = " ".join(cfg["project"]["optional-dependencies"]["voice"])
    for pkg in ("pywhispercpp==1.5.1", "sounddevice", "numpy", "certifi"):
        assert pkg in voice


def test_thinking_layer_split_pure_part_and_model_call():
    """assistant/thinking.py is pure (no provider, model or network import); the call lives in api/thinking.py
    and reaches a model only through the provider registry and the policy, never Ollama or httpx directly."""
    root = Path(__file__).parent.parent / "thesis_agent"
    pure = _import_targets(root / "assistant" / "thinking.py", "thesis_agent.assistant")
    for t in pure:
        parts = t.split(".")
        assert parts[0] not in {"httpx", "requests", "urllib"}, t
        if parts[0] == "thesis_agent" and len(parts) > 1:
            assert parts[1] in {"core", "store", "fields", "assistant"}, t
    call = _import_targets(root / "api" / "thinking.py", "thesis_agent.api")
    assert "thesis_agent.providers.registry" in call and "thesis_agent.core.policy.ensure_allowed" in call
    assert not any(t.split(".")[0] == "httpx" or "ollama" in t for t in call), call
