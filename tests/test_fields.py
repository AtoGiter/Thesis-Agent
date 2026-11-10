from pathlib import Path

import pytest

import os
import stat

from thesis_agent import fields as fields_mod
from thesis_agent.fields import ConfigError, FieldSpec, HEADER, check_fields, load_all_fields, load_fields, write_fields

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


def err(tmp_path, text, fn=load_fields):
    p = write(tmp_path, text)
    with pytest.raises(ConfigError) as e:
        fn(p)
    return str(e.value)


def test_empty_file_raises(tmp_path):
    assert "fields.yaml" in err(tmp_path, "")


def test_non_list_and_non_mapping_yaml_raise(tmp_path):
    assert "fields.yaml" in err(tmp_path, "- a\n- b\n")
    assert "fields.yaml" in err(tmp_path, "fields: hello\n")
    assert "fields.yaml" in err(tmp_path, "fields: []\n")


def test_non_string_question_raises(tmp_path):
    msg = err(tmp_path, "fields:\n  - name: a\n    label: A\n    group: g\n    question: 42\n")
    assert "fields.yaml" in msg and '"a"' in msg and "question" in msg


def test_missing_name_raises(tmp_path):
    msg = err(tmp_path, "fields:\n  - label: A\n    group: g\n    question: Q?\n")
    assert "fields.yaml" in msg and "name" in msg


def test_empty_name_and_label_raise(tmp_path):
    assert "empty name" in err(tmp_path, 'fields:\n  - name: "  "\n    label: A\n    group: g\n    question: Q?\n')
    assert "empty label" in err(tmp_path, 'fields:\n  - name: a\n    label: " "\n    group: g\n    question: Q?\n')


def test_disabled_field_with_duplicate_name_still_raises(tmp_path):
    msg = err(tmp_path, "fields:\n" + entry("a", "Q a?") + entry("a", "Q b?", "    enabled: false\n"))
    assert '"a"' in msg and "unique" in msg


def test_question_variants_count_as_duplicates(tmp_path):
    msg = err(tmp_path, "fields:\n" + entry("a", "What is  the Solver?") + entry("b", " what is the solver? "))
    assert '"a"' in msg and '"b"' in msg


def test_enabled_maybe_and_quoted_values_rejected_with_plain_message(tmp_path):
    for bad in ['"no"', '"false"', '"false "', '"yes"', "maybe", "1"]:
        msg = err(tmp_path, "fields:\n" + entry("a", "Q a?") + entry("solver", "Q b?", f"    enabled: {bad}\n"))
        assert "fields.yaml" in msg and 'field "solver"' in msg and "Use true or false without quotes" in msg, bad
    p = write(tmp_path, "fields:\n" + entry("a", "Q a?") + entry("b", "Q b?", "    enabled: false\n"))
    assert [f.enabled for f in load_all_fields(p)] == [True, False]


def test_all_disabled_list_is_refused_by_check_fields(tmp_path):
    p = tmp_path / "f.yaml"
    with pytest.raises(ConfigError) as e:
        check_fields([{"name": "a", "label": "A", "group": "g", "question": "Q?", "enabled": False}], str(p))
    assert "At least one field must be enabled." in str(e.value) and str(p) in str(e.value)
    with pytest.raises(ConfigError):
        write_fields(p, [_spec(enabled=False)])
    assert not p.exists()


def test_hand_edited_file_with_all_fields_disabled_loads_for_the_editor_but_is_refused_elsewhere(tmp_path):
    p = write(tmp_path, "fields:\n" + entry("a", "Q a?", "    enabled: false\n") + entry("b", "Q b?", "    enabled: false\n"))
    assert [f.name for f in load_all_fields(p)] == ["a", "b"]
    with pytest.raises(ConfigError) as e:
        load_fields(p)
    assert "At least one field must be enabled." in str(e.value) and str(p) in str(e.value)
    with pytest.raises(ConfigError, match="At least one field must be enabled."):
        write_fields(tmp_path / "out.yaml", load_all_fields(p))
    assert not (tmp_path / "out.yaml").exists()


def test_write_fields_fsyncs_before_replace(tmp_path, monkeypatch):
    p = tmp_path / "f.yaml"
    calls = []
    real_fsync, real_replace = os.fsync, os.replace
    monkeypatch.setattr(fields_mod.os, "fsync", lambda fd: (calls.append("fsync"), real_fsync(fd))[1])
    monkeypatch.setattr(fields_mod.os, "replace", lambda a, b: (calls.append("replace"), real_replace(a, b))[1])
    write_fields(p, [_spec()])
    assert calls[0] == "fsync" and "replace" in calls and calls.index("fsync") < calls.index("replace")
    assert load_all_fields(p)[0].name == "a"


def test_load_all_fields_includes_disabled(tmp_path):
    p = write(tmp_path, "fields:\n" + entry("a", "Q a?") + entry("b", "Q b?", "    enabled: false\n"))
    assert [f.name for f in load_all_fields(p)] == ["a", "b"]
    assert [f.name for f in load_fields(p)] == ["a"]


def test_error_messages_name_the_real_path(tmp_path):
    sub = tmp_path / "sub"
    sub.mkdir()
    p = sub / "my-fields.yaml"
    for text in ["", "fields: [", "fields:\n" + entry("a", "Q?") + entry("a", "R?"),
                 "fields:\n" + entry("a", "Q?", "    x: 1\n"), "fields:\n" + entry("a", " ")]:
        p.write_text(text, encoding="utf-8")
        with pytest.raises(ConfigError) as e:
            load_fields(p)
        assert str(p) in str(e.value) and "config/fields.yaml" not in str(e.value)
    with pytest.raises(ConfigError) as e:
        write_fields(p, [FieldSpec(name="a", label="A", group="g", question=" ")])
    assert str(p) in str(e.value) and ".tmp" not in str(e.value)


def _spec(**kw):
    base = dict(name="a", label="A", group="g", question="Q?")
    base.update(kw)
    return FieldSpec(**base)


def test_name_pattern_and_limits(tmp_path):
    p = tmp_path / "f.yaml"
    for bad in ["Solver", "1a", "a-b", "a b", "x" * 41, "_a"]:
        with pytest.raises(ConfigError):
            write_fields(p, [_spec(name=bad)])
    write_fields(p, [_spec(name="x" * 40, label="L" * 80, group="g" * 40, question="q" * 1000, hint="h" * 400)])
    for kw in [dict(label="L" * 81), dict(group="g" * 41), dict(question="q" * 1001), dict(hint="h" * 401)]:
        with pytest.raises(ConfigError):
            write_fields(p, [_spec(**kw)])
    write_fields(p, [_spec(name=f"f{i}", question=f"Q{i}?") for i in range(60)])
    with pytest.raises(ConfigError) as e:
        write_fields(p, [_spec(name=f"f{i}", question=f"Q{i}?") for i in range(61)])
    assert "60" in str(e.value)
    assert len(load_all_fields(p)) == 60


def test_write_fields_roundtrips_and_is_atomic(tmp_path, monkeypatch):
    p = tmp_path / "f.yaml"
    items = [_spec(name="b", question='Qb: with "quotes" and ünïcode?', hint="a hint"),
             _spec(name="a", question="Qa?", enabled=False)]
    write_fields(p, items)
    assert load_all_fields(p) == items
    first = p.read_text(encoding="utf-8")
    assert "enabled" not in first.split("name: a")[0] and "ünïcode" in first
    before = p.read_bytes()

    def boom(src, dst):
        raise OSError("disk full")
    monkeypatch.setattr(fields_mod.os, "replace", boom)
    with pytest.raises(OSError):
        write_fields(p, [_spec(name="z", question="Other?")])
    assert p.read_bytes() == before
    assert [x.name for x in tmp_path.iterdir()] == ["f.yaml"]  # no temp file left behind


def test_write_fields_preserves_file_mode(tmp_path):
    p = tmp_path / "f.yaml"
    write_fields(p, [_spec()])
    os.chmod(p, 0o640)
    write_fields(p, [_spec(label="B")])
    assert stat.S_IMODE(p.stat().st_mode) == 0o640


def test_write_fields_rejects_invalid_and_leaves_file_unchanged(tmp_path):
    p = tmp_path / "f.yaml"
    write_fields(p, [_spec()])
    before = p.read_bytes()
    for bad in [[], [_spec(), _spec()], [_spec(), _spec(name="b")], [_spec(label=" ")]]:
        with pytest.raises(ConfigError):
            write_fields(p, bad)
        assert p.read_bytes() == before
    assert [x.name for x in tmp_path.iterdir()] == ["f.yaml"]


def test_header_comment_written(tmp_path):
    p = tmp_path / "f.yaml"
    write_fields(p, [_spec()])
    text = p.read_text(encoding="utf-8")
    assert text.startswith(HEADER)
    assert HEADER.startswith("# Edited from the Fields page or by hand. Saving from the page rewrites this file, so hand-written comments are lost.")
    assert "\nfields:\n  - name: a\n" in text


def test_shipped_file_survives_a_write_roundtrip(tmp_path):
    p = tmp_path / "f.yaml"
    write_fields(p, load_all_fields(SHIPPED))
    assert load_all_fields(p) == load_all_fields(SHIPPED)


# ---- aliases: words the assistant understands for a field (never part of the prompt) -------------------

def test_aliases_key_loads_and_unknown_keys_still_rejected(tmp_path):
    p = write(tmp_path, "fields:\n" + entry("solver", "Q?", "    aliases: [Löser, optimiser]\n"))
    assert load_fields(p)[0].aliases == ["Löser", "optimiser"]
    assert FieldSpec(name="a", label="A", group="g", question="Q?").aliases == []
    p = write(tmp_path, "fields:\n" + entry("solver", "Q?", "    aliases: [x]\n    alias: [y]\n"))
    with pytest.raises(ConfigError) as e:
        load_fields(p)
    assert '"alias"' in str(e.value) and "aliases" in str(e.value)
    for bad in ("    aliases: Löser\n", "    aliases: [1]\n", '    aliases: [""]\n', "    aliases: [{a: b}]\n",
                f"    aliases: [{'x' * 81}]\n", "    aliases: [" + ", ".join(f"a{i}" for i in range(31)) + "]\n"):
        p = write(tmp_path, "fields:\n" + entry("solver", "Q?", bad))
        with pytest.raises(ConfigError) as e:
            load_fields(p)
        assert "solver" in str(e.value) and "aliases" in str(e.value), bad


def test_aliases_survive_a_write_roundtrip_and_are_left_out_when_empty(tmp_path):
    p = tmp_path / "f.yaml"
    write_fields(p, [_spec(aliases=["Löser", "optimiser"]), _spec(name="b", question="Qb?")])
    text = p.read_text(encoding="utf-8")
    assert "aliases:" in text and text.count("aliases:") == 1 and "Löser" in text
    assert load_all_fields(p)[0].aliases == ["Löser", "optimiser"]


def test_editing_an_alias_does_not_change_the_prompt_or_mark_papers_out_of_date():
    from thesis_agent.config import Settings
    from thesis_agent.stages.prompts import build_system_prompt, prompt_hash
    template = Settings().template_path.read_text(encoding="utf-8")
    fields = load_fields(SHIPPED)
    edited = [f.model_copy(update={"aliases": f.aliases + ["brand new word"]}) for f in fields]
    assert prompt_hash(template, edited) == prompt_hash(template, fields)
    assert build_system_prompt(template, edited, ("s",)) == build_system_prompt(template, fields, ("s",))
    assert "brand new word" not in build_system_prompt(template, edited, ("s",))


# At least two English and one German alias per field, pinned here because the file does not tag languages.
REQUIRED_ALIASES = {
    "contribution": ("novelty", "innovation", "Beitrag"),
    "methodology": ("method", "approach", "Methodik"),
    "main_results": ("results", "findings", "Ergebnisse"),
    "outlook_and_future_work": ("outlook", "future work", "Ausblick"),
    "formulation": ("problem type", "decision variables", "Problemformulierung"),
    "objective": ("objective function", "goal", "Zielfunktion"),
    "solver": ("software", "optimizer", "Löser"),
    "horizon_and_timestep": ("prediction horizon", "time step", "Zeitschritt"),
    "forecasting": ("forecast", "prediction", "Prognose"),
    "system_assets": ("equipment", "components", "Anlagen"),
    "setting_and_sector": ("industry", "case study", "Branche"),
    "process_constraints": ("constraints", "limits", "Nebenbedingungen"),
    "fuels_and_emissions": ("emissions", "energy carriers", "Emissionen"),
    "metrics_and_definitions": ("KPIs", "performance indicators", "Kennzahlen"),
    "economics": ("costs", "prices", "Kosten"),
    "validation_and_baseline": ("validation", "baseline", "Validierung"),
}


def test_shipped_fields_have_english_and_german_aliases():
    fields = load_all_fields(SHIPPED)
    assert {f.name for f in fields} == set(REQUIRED_ALIASES)
    for f in fields:
        for word in REQUIRED_ALIASES[f.name]:
            assert word in f.aliases, f"{f.name} is missing the alias {word!r}"
        assert len({a.lower() for a in f.aliases}) == len(f.aliases), f"{f.name} lists an alias twice"
