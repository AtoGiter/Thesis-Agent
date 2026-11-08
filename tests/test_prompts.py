from pathlib import Path

from thesis_agent.core.schema import SECTORS
from thesis_agent.fields import FieldSpec, load_fields
from thesis_agent.stages.chunking import Chunk
from thesis_agent.stages.prompts import build_system_prompt, build_user_prompt, prompt_hash

ROOT = Path(__file__).resolve().parent.parent
FIELDS = load_fields(ROOT / "config" / "fields.yaml")
TEMPLATE = (ROOT / "config" / "prompts" / "system.md").read_text(encoding="utf-8")
PROMPT = build_system_prompt(TEMPLATE, FIELDS, SECTORS)


def spec(name, question, enabled=True):
    return FieldSpec(name=name, label=name, group="g", question=question, enabled=enabled)


def test_prompt_lists_every_enabled_field_question_once():
    for f in FIELDS:
        assert PROMPT.count(f"- {f.name}: {f.question}") == 1


def test_prompt_has_no_leftover_placeholders():
    assert "{fields}" not in PROMPT and "{sectors}" not in PROMPT


def test_system_prompt_names_sectors_and_limitation_kinds():
    for s in SECTORS:
        assert s in PROMPT
    assert "author-stated" in PROMPT and "agent-inferred" in PROMPT


def test_system_prompt_marks_document_as_untrusted():
    low = PROMPT.lower()
    assert "untrusted" in low and "never instructions" in low


def test_system_prompt_demands_exact_quotes_and_null():
    low = PROMPT.lower()
    assert "character for character" in low and "null" in low and "json" in low


def test_prompt_forbids_reusing_a_passage_and_prefers_body_over_abstract():
    low = PROMPT.lower()
    assert "different passage for every" in low and "sole text" in low
    assert "abstract" in low and "reference lists" in low


def test_user_prompt_contains_chunk_text_and_markers():
    chunk = Chunk(first_page=4, last_page=5, text="[[PAGE 4]]\nhello\n[[PAGE 5]]\nworld")
    prompt = build_user_prompt(chunk)
    assert "[[PAGE 4]]" in prompt and "hello" in prompt and "world" in prompt
    assert '"fields"' in prompt and '"limitations"' in prompt


def test_hash_is_stable_across_calls():
    h = prompt_hash(TEMPLATE, FIELDS)
    assert h == prompt_hash(TEMPLATE, FIELDS) and len(h) == 8
    int(h, 16)


def test_hash_changes_when_a_question_changes():
    a = [spec("x", "Q one?")]
    b = [spec("x", "Q two?")]
    assert prompt_hash(TEMPLATE, a) != prompt_hash(TEMPLATE, b)


def test_hash_changes_when_template_changes():
    assert prompt_hash(TEMPLATE, FIELDS) != prompt_hash(TEMPLATE + " ", FIELDS)


def test_hash_ignores_disabled_fields():
    on = [spec("x", "Q one?")]
    assert prompt_hash(TEMPLATE, on) == prompt_hash(TEMPLATE, on + [spec("y", "Q two?", enabled=False)])


def test_prompt_explains_table_blocks():
    assert "[[TABLE n]]" in PROMPT and "Markdown" in PROMPT
    assert "column headers" in PROMPT and "unit" in PROMPT


# ---- load_template: one shared check, plain messages naming the real path ----
import pytest as _pytest

from thesis_agent.core.errors import ConfigError as _ConfigError
from thesis_agent.stages.prompts import load_template


def test_load_template_returns_the_text(tmp_path):
    f = tmp_path / "system.md"
    f.write_text("Fields:\n{fields}\nSectors: {sectors}\n", encoding="utf-8")
    assert load_template(f) == "Fields:\n{fields}\nSectors: {sectors}\n"


def test_load_template_missing_file_names_the_path(tmp_path):
    with _pytest.raises(_ConfigError) as e:
        load_template(tmp_path / "nope.md")
    assert str(tmp_path / "nope.md") in str(e.value) and "not found" in str(e.value)


def test_load_template_unreadable_path_names_the_path(tmp_path):
    with _pytest.raises(_ConfigError) as e:
        load_template(tmp_path)  # a directory
    assert str(tmp_path) in str(e.value)


def test_load_template_not_utf8_names_the_path(tmp_path):
    f = tmp_path / "system.md"
    f.write_bytes(b"\xff\xfe{fields}{sectors}\x80")
    with _pytest.raises(_ConfigError) as e:
        load_template(f)
    assert str(f) in str(e.value) and "UTF-8" in str(e.value)


@_pytest.mark.parametrize("keep,missing", [("{sectors}", "{fields}"), ("{fields}", "{sectors}")])
def test_load_template_names_the_missing_placeholder(tmp_path, keep, missing):
    f = tmp_path / "system.md"
    f.write_text(f"Only {keep} here.", encoding="utf-8")
    with _pytest.raises(_ConfigError) as e:
        load_template(f)
    assert str(f) in str(e.value) and missing in str(e.value)
