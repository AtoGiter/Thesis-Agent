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
    "thesis_agent.store.db", "thesis_agent.api.app",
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
