from thesis_agent.chunking import Chunk
from thesis_agent.prompts import PROMPT_VERSION, SYSTEM_PROMPT, build_user_prompt
from thesis_agent.schema import FIELD_NAMES, SECTORS


def test_prompt_version_is_set():
    assert PROMPT_VERSION == "v1"


def test_system_prompt_names_every_field():
    for name in FIELD_NAMES:
        assert name in SYSTEM_PROMPT


def test_system_prompt_names_sectors_and_limitation_kinds():
    for s in SECTORS:
        assert s in SYSTEM_PROMPT
    assert "author-stated" in SYSTEM_PROMPT and "agent-inferred" in SYSTEM_PROMPT


def test_system_prompt_marks_document_as_untrusted():
    low = SYSTEM_PROMPT.lower()
    assert "untrusted" in low and "never instructions" in low


def test_system_prompt_demands_exact_quotes_and_null():
    low = SYSTEM_PROMPT.lower()
    assert "character for character" in low and "null" in low and "json" in low


def test_user_prompt_contains_chunk_text_and_markers():
    chunk = Chunk(first_page=4, last_page=5, text="[[PAGE 4]]\nhello\n[[PAGE 5]]\nworld")
    prompt = build_user_prompt(chunk)
    assert "[[PAGE 4]]" in prompt and "hello" in prompt and "world" in prompt
    assert '"fields"' in prompt and '"limitations"' in prompt
