from pathlib import Path

import pytest

from thesis_agent.fields import ConfigError, FieldSpec, load_fields

SHIPPED = Path(__file__).resolve().parent.parent / "config" / "fields.yaml"


def write(tmp_path, text):
    p = tmp_path / "fields.yaml"
    p.write_text(text, encoding="utf-8")
    return p


def entry(name, question, extra=""):
    return f'  - name: {name}\n    label: {name}\n    group: g\n    question: "{question}"\n{extra}'


def test_shipped_fields_file_matches_current_16_fields():
    names = ["contribution", "methodology", "main_results", "outlook_and_future_work", "formulation",
             "objective", "solver", "horizon_and_timestep", "forecasting", "system_assets",
             "setting_and_sector", "process_constraints", "fuels_and_emissions", "metrics_and_definitions",
             "economics", "validation_and_baseline"]
    assert [f.name for f in load_fields(SHIPPED)] == names


def test_duplicate_name_raises_config_error(tmp_path):
    p = write(tmp_path, "fields:\n" + entry("solver", "Q one?") + entry("solver", "Q two?"))
    with pytest.raises(ConfigError) as e:
        load_fields(p)
    assert "fields.yaml" in str(e.value) and '"solver"' in str(e.value)


def test_duplicate_question_raises(tmp_path):
    p = write(tmp_path, "fields:\n" + entry("objective", "Same?") + entry("solver", "Same?"))
    with pytest.raises(ConfigError) as e:
        load_fields(p)
    msg = str(e.value)
    assert "fields.yaml" in msg and '"objective"' in msg and '"solver"' in msg


def test_empty_question_raises(tmp_path):
    p = write(tmp_path, "fields:\n" + entry("solver", "  "))
    with pytest.raises(ConfigError) as e:
        load_fields(p)
    assert "fields.yaml" in str(e.value) and '"solver"' in str(e.value)


def test_unknown_key_raises(tmp_path):
    p = write(tmp_path, "fields:\n" + entry("solver", "Q?", "    quesiton: x\n"))
    with pytest.raises(ConfigError) as e:
        load_fields(p)
    msg = str(e.value)
    assert "fields.yaml" in msg and "solver" in msg and "quesiton" in msg and "Allowed" in msg


def test_disabled_field_is_left_out(tmp_path):
    p = write(tmp_path, "fields:\n" + entry("a", "Q a?") + entry("b", "Q b?", "    enabled: false\n"))
    assert [f.name for f in load_fields(p)] == ["a"]


def test_missing_file_raises_with_plain_message(tmp_path):
    with pytest.raises(ConfigError) as e:
        load_fields(tmp_path / "nope.yaml")
    assert "Fields file not found" in str(e.value) and "nope.yaml" in str(e.value)


def test_invalid_yaml_raises(tmp_path):
    p = write(tmp_path, "fields: [unclosed\n")
    with pytest.raises(ConfigError) as e:
        load_fields(p)
    assert "fields.yaml could not be read" in str(e.value)


def test_fieldspec_defaults():
    f = FieldSpec(name="a", label="A", group="g", question="Q?")
    assert f.hint == "" and f.enabled is True


def _question(fields, name):
    return next(f.question for f in fields if f.name == name).lower()


def check_solver(fields):
    q = _question(fields, "solver")
    assert "named solver" in q and "null" in q


def check_main_results(fields):
    q = _question(fields, "main_results")
    assert "numerical" in q and "units" in q and "results and conclusion" in q


def test_solver_question_demands_a_named_solver_and_allows_null():
    check_solver(load_fields(SHIPPED))


def test_main_results_question_asks_for_numbers_with_units_from_results_sections():
    check_main_results(load_fields(SHIPPED))


def test_shipped_questions_are_all_distinct():
    questions = [f.question for f in load_fields(SHIPPED)]
    assert len(questions) == len(set(questions)) == 16


def test_wording_checks_fail_when_wording_is_weakened(tmp_path):
    text = SHIPPED.read_text(encoding="utf-8")
    weak = tmp_path / "fields.yaml"
    weak.write_text(text.replace("named solver", "solver").replace("results and conclusion", "paper"), encoding="utf-8")
    fields = load_fields(weak)
    with pytest.raises(AssertionError):
        check_solver(fields)
    with pytest.raises(AssertionError):
        check_main_results(fields)
