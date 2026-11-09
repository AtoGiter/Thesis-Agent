"""The recipes in ARCHITECTURE.md are executed or checked here so they cannot rot."""
import json
import re
import shutil
import sqlite3
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.conftest import make_lang_pdf
from tests.fakes import FakeProvider
from thesis_agent.api import create_app
from thesis_agent.config import Settings
from thesis_agent.fields import FieldSpec, load_all_fields, load_fields, write_fields
from thesis_agent.jobs.runner import JobRunner
from thesis_agent.providers import registry
from thesis_agent.stages.extract import extract_paper
from thesis_agent.stages.ingest import scan_folder
from thesis_agent.stages.prompts import build_system_prompt, prompt_hash
from thesis_agent.store.db import connect
from thesis_agent.store.migrations import MIGRATIONS_DIR, apply_migrations

ROOT = Path(__file__).resolve().parent.parent
PAGE = "Method. We solve a linear program with the HiGHS solver over a rolling horizon of twenty-four hours."
QUOTE = "solve a linear program with the HiGHS solver"
NEW_QUESTION = "Which programming language is the software written in?"


def _reply(field: str) -> str:
    return json.dumps({"fields": {field: {"value": "HiGHS", "evidence": [{"quote": QUOTE, "page": 1}]}},
                       "limitations": [], "sector": None})


def _settings(tmp_path, **kw) -> Settings:
    shutil.copy(ROOT / "config" / "fields.yaml", tmp_path / "fields.yaml")
    shutil.copy(ROOT / "config" / "prompts" / "system.md", tmp_path / "system.md")
    return Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c", fields_path=tmp_path / "fields.yaml",
                    template_path=tmp_path / "system.md", pipeline_path=tmp_path / "none.yaml", **kw)


def _with_paper(settings, tmp_path):
    make_lang_pdf(tmp_path / "p" / "a.pdf", [PAGE])
    conn = connect(settings.db_path)
    scan_folder(tmp_path / "p", conn)
    return conn


# ---- Add or reword a field -------------------------------------------------------------------

def test_adding_a_field_in_yaml_appears_in_prompt_and_api(tmp_path):
    settings = _settings(tmp_path)
    template = settings.template_path.read_text(encoding="utf-8")
    old = load_all_fields(settings.fields_path)
    old_hash = prompt_hash(template, old)
    write_fields(settings.fields_path, old + [FieldSpec(name="language", label="Language", group="Model details",
                                                        question=NEW_QUESTION)])
    fields = load_fields(settings.fields_path)
    assert len(fields) == 17
    prompt = build_system_prompt(template, fields, ("a", "b"))
    assert prompt.count("- language: " + NEW_QUESTION) == 1
    assert prompt_hash(template, fields) != old_hash

    conn = _with_paper(settings, tmp_path)
    provider = FakeProvider([_reply("language")])
    extract_paper(conn, 1, provider, settings, fields=fields, template=template)
    conn.close()
    assert provider.calls[0][0].count(NEW_QUESTION) == 1

    with TestClient(create_app(settings), base_url="http://127.0.0.1") as client:
        listed = client.get("/api/v1/fields").json()
        assert [f["name"] for f in listed["fields"]][-1] == "language"
        assert listed["prompt_hash"] == prompt_hash(template, fields) != old_hash
        body = client.get("/api/v1/papers/1/extraction").json()
    assert len(body["fields"]) == 17
    lang = body["fields"][-1]
    assert lang["name"] == "language" and lang["question"] == NEW_QUESTION and lang["value"] == "HiGHS"
    assert lang["evidence"] == [{"quote": QUOTE, "page": 1}]


# ---- Add a provider ---------------------------------------------------------------------------

@pytest.fixture
def clean_registry():
    before = dict(registry._FACTORIES)
    yield
    registry._FACTORIES.clear()
    registry._FACTORIES.update(before)


def test_registering_a_fake_provider_makes_it_selectable(tmp_path, clean_registry):
    fake = FakeProvider([_reply("solver")])
    registry.register("scripted", lambda settings, model: fake)
    settings = _settings(tmp_path, llm_provider="scripted")
    assert "scripted" in registry.registered_names()
    assert registry.make_provider("scripted", "m", settings) is fake

    conn = _with_paper(settings, tmp_path)
    conn.close()
    runner = JobRunner(settings.db_path, settings)  # no factory given: the registry decides
    runner.start()
    try:
        job_id = runner.enqueue("extract", {"paper_ids": [1], "model": "m", "force": False})
        end = time.monotonic() + 10
        while runner.get(job_id)["status"] not in ("done", "failed", "interrupted") and time.monotonic() < end:
            time.sleep(0.02)
        job = runner.get(job_id)
    finally:
        runner.stop(timeout=5)
    assert job["status"] == "done", job
    assert fake.calls
    conn = connect(settings.db_path)
    assert conn.execute("SELECT status FROM runs").fetchall()[0][0] == "done"
    conn.close()


# ---- Change the database ----------------------------------------------------------------------

def test_new_migration_file_is_applied(tmp_path):
    for p in MIGRATIONS_DIR.iterdir():
        if re.match(r"^\d{3}_", p.name) and p.suffix in (".sql", ".py"):
            shutil.copy(p, tmp_path / p.name)
    (tmp_path / "009_extra.sql").write_text("CREATE TABLE extra_notes (id INTEGER PRIMARY KEY, body TEXT);")
    conn = sqlite3.connect(":memory:")
    assert apply_migrations(conn, tmp_path)[-1] == "009_extra"
    assert apply_migrations(conn, tmp_path) == []
    assert conn.execute("SELECT COUNT(*) FROM schema_version WHERE name = '009_extra'").fetchone()[0] == 1
    assert conn.execute("SELECT name FROM sqlite_master WHERE name = 'extra_notes'").fetchone()


# ---- ARCHITECTURE.md and README.md ------------------------------------------------------------

ARCH = (ROOT / "ARCHITECTURE.md").read_text(encoding="utf-8")
HEADINGS = ["Add or reword a field", "Change the prompt", "Add a provider", "Change a setting", "Add a job type",
            "Add a view", "Restyle", "Change the database", "Change the Word layout", "Change the PDF layout",
            "Teach the page a new API field", "Teach the assistant a word",
            "The thinking layer (\"think with me\")", "Plug in a paid model for thinking",
            "Add a panel switch"]


def _recipes() -> str:
    m = re.search(r"^## Recipes\n(.*?)(?=^## |\Z)", ARCH, re.S | re.M)
    assert m, "ARCHITECTURE.md has no '## Recipes' section"
    return m.group(1)


def test_architecture_md_has_a_recipe_for_each_change_type():
    found = re.findall(r"^### (.+)$", _recipes(), re.M)
    assert found == HEADINGS


KNOWN = (".py", ".js", ".css", ".html", ".yaml", ".yml", ".md", ".sql", ".toml", ".json")


def test_every_recipe_names_existing_files():
    checked = 0
    for token in re.findall(r"`([^`\n]+)`", _recipes()):
        if " " in token or "/" not in token or token.startswith("/") or "<" in token or "NN" in token or "*" in token:
            continue
        if not (token.endswith("/") or token.endswith(KNOWN)):
            continue
        assert (ROOT / token).exists(), f"recipe names a path that does not exist: {token}"
        checked += 1
    assert checked >= 25


def test_bare_module_names_and_test_function_names_in_recipes_exist():
    files = {p.name for p in ROOT.rglob("*.py") if ".venv" not in p.parts and "egg-info" not in str(p)}
    tests_text = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "tests").glob("*.py"))
    bare = [t for t in re.findall(r"`([^`\n]+)`", _recipes()) if re.fullmatch(r"[\w.]+\.py", t) and "/" not in t and "NN" not in t]
    for name in bare:
        assert name in files, f"recipe names a module that does not exist anywhere: {name}"
    functions = [t for t in re.findall(r"`([^`\n]+)`", _recipes()) if re.fullmatch(r"test_\w+", t)]
    assert functions, "the recipes should name at least one test function"
    for fn in functions:
        assert re.search(rf"^def {fn}\(", tests_text, re.M), f"recipe names a test that does not exist: {fn}"


def test_docs_state_the_rules_the_code_follows():
    assert "Three rules are enforced by a test" in ARCH
    assert "never commit, roll back or call `executescript`" in ARCH and "`store/migrations/*.py`" in ARCH
    assert "every 2 s" in ARCH and "pauses while the browser tab is hidden" in ARCH and "newest job" in ARCH
    assert "`params.id`" in ARCH and "`remote=False`" in ARCH and "X-Exported-Papers" in ARCH
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "wins; then `.env`, then `config/pipeline.yaml`, then built-in defaults" in readme


# Every command line the README had before it was restructured (copied exactly).
OLD_COMMANDS = [
    'python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"',
    ".venv/bin/uvicorn thesis_agent.api.app:app --host 127.0.0.1 --port 8000",
    "scripts/check",
    'THESIS_PAPERS_DIR="/path/to/pdfs" .venv/bin/uvicorn ...',
    ".venv/bin/playwright install chromium",
    ".venv/bin/python -m thesis_agent.extract_cli --paper 3 --model NAME",
    ".venv/bin/python -m thesis_agent.extract_cli --all --model NAME",
    "ollama list",
    "ollama ps",
    """curl -X POST http://127.0.0.1:8000/api/v1/jobs -H 'Content-Type: application/json' -d '{"type": "extract", "model": "NAME"}'""",
    "curl http://127.0.0.1:8000/api/v1/jobs/1",
    "curl -X POST http://127.0.0.1:8000/api/v1/jobs/1/cancel",
]


def test_readme_keeps_every_command_line():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for line in OLD_COMMANDS:
        assert line in readme, f"README lost: {line}"
    assert "python -m thesis_agent.check_config" in readme
    assert "## Voice (experimental)" in readme


def test_decision_records_exist_and_are_linked_from_architecture_md():
    records = sorted((ROOT / "docs" / "decisions").glob("*.md"))
    assert len(records) >= 6
    for r in records:
        assert f"docs/decisions/{r.name}" in ARCH, f"{r.name} is not linked from ARCHITECTURE.md"
        text = r.read_text(encoding="utf-8")
        assert all(h in text for h in ("## Context", "## Decision", "## Consequences"))


def test_script_check_is_a_working_shell_script():
    assert subprocess.run(["bash", "-n", str(ROOT / "scripts" / "check")]).returncode == 0


def test_readme_tells_how_to_update_and_how_old_and_new_code_share_a_database():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "After updating the code" in readme
    assert '.venv/bin/pip install -e ".[dev]"' in readme and "pyyaml" in readme and "python-docx" in readme
    assert "Old and new code on one database" in readme and "do not alternate" in readme
    assert "not run yet" not in readme
