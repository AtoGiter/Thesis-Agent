from thesis_agent.stages.chunking import Chunk
from thesis_agent.stages.prompts import PROMPT_VERSION, SYSTEM_PROMPT, build_user_prompt
from thesis_agent.core.schema import FIELD_NAMES, SECTORS


def test_prompt_version_is_set():
    assert PROMPT_VERSION == "v3"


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


def test_every_field_has_its_own_distinct_question_in_the_prompt():
    from thesis_agent.core.schema import FIELD_QUESTIONS
    assert set(FIELD_QUESTIONS) == set(FIELD_NAMES)
    assert len(set(FIELD_QUESTIONS.values())) == len(FIELD_NAMES)
    for name, question in FIELD_QUESTIONS.items():
        assert f"- {name}: {question}" in SYSTEM_PROMPT


def test_prompt_forbids_reusing_a_passage_and_prefers_body_over_abstract():
    low = SYSTEM_PROMPT.lower()
    assert "different passage for every" in low and "sole text" in low
    assert "abstract" in low and "reference lists" in low


def test_solver_question_demands_a_named_solver():
    from thesis_agent.core.schema import FIELD_QUESTIONS
    assert "named solver" in FIELD_QUESTIONS["solver"] and "null" in FIELD_QUESTIONS["solver"]


def test_main_results_question_asks_for_numbers_with_units():
    from thesis_agent.core.schema import FIELD_QUESTIONS
    q = FIELD_QUESTIONS["main_results"].lower()
    assert "numerical" in q and "units" in q and "results and conclusion" in q
