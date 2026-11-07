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
